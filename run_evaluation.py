"""Evaluación con historial largo (MEX.csv + MySQL) y selección de mejoras.

Regla principal: la temporada 2024 es la prueba final. Nada se elige con ella.

  python run_evaluation.py seleccion   # temporadas 2016–2023; 2024 ni se carga
  python run_evaluation.py final       # una sola evaluación de 2024 con lo elegido
  python run_evaluation.py reporte     # vuelve a escribir reports/mejoras.md

`seleccion`:
  1. Historial: MEX.csv 2012/2013–2021/2022 + MySQL 2022–2023 (los partidos de
     2024 se quitan antes de empezar). 2012–2015 solo son historial inicial.
  2. Walk-forward por día sobre 2016/2017–2023/2024 (temporadas de selección):
     búsqueda de parámetros de Elo y Dixon-Coles (incluye el arranque de
     equipos nuevos), criterio = log loss total.
  3. Mejoras, cada una por separado contra su modelo base: ventaja de local por
     equipo, efecto de liguilla, ensamble Elo + Dixon-Coles, recalibración.
     Se queda solo lo que baja el log loss en las temporadas de selección (la
     recalibración, solo si baja fuera de muestra).
  4. Comparación contra Pinnacle al cierre por temporada y en total (bootstrap
     pareado). Escribe reports/params-v2.json, reports/seleccion.json y
     reports/predictions-seleccion.csv.

`final`: lee reports/params-v2.json (ya congelado) y evalúa 2024 con el modelo
elegido, los modelos actuales (reports/params-v1.json, solo MySQL) y Pinnacle.
reports/params.json es lo que usa el servicio y este script no lo toca: pasar
a la versión 2 es copiar params-v2.json a params.json, y solo conviene si gana.
Escribe reports/final-2024.json, reports/predictions-2024.csv y reports/mejoras.md.
"""
import argparse
import hashlib
import itertools
import json
import math
import sys
import time

import numpy as np
import pandas as pd

from analisis_model.combine import Calibrator, blend, mean_log_loss
from analisis_model.config import PARAMS_FILE, model_version
from analisis_model.evaluation import PROB_COLS, calibration_table, walk_forward
from analisis_model.history import load_all_matches
from analisis_model.market import MarketIndex, load_odds, load_team_map, pinnacle_for
from analisis_model.parallel import run_specs

REPORTS = PARAMS_FILE.parent
PARAMS_V1_FILE = REPORTS / "params-v1.json"
PARAMS_V2_FILE = REPORTS / "params-v2.json"  # lo elegido; el servicio usa reports/params.json
SEL_JSON = REPORTS / "seleccion.json"
SEL_PRED = REPORTS / "predictions-seleccion.csv"
FINAL_JSON = REPORTS / "final-2024.json"
FINAL_PRED = REPORTS / "predictions-2024.csv"
REPORT_MD = REPORTS / "mejoras.md"

FIRST_HISTORY_SEASON = 2012
SELECTION_SEASONS = list(range(2016, 2024))
TEST_SEASON = 2024
BOOT = 10000
SEED = 2024

ELO_GRID = {
    "k": [3.0, 4.0, 5.0, 7.5, 10.0, 15.0, 20.0, 30.0],
    "season_regression": [0.0, 0.15, 0.25, 0.4, 0.55],
    "newcomer_offset": [0.0, 50.0, 100.0, 150.0, 200.0],
}
ELO_HOME_ADVANTAGE = [0.0, 20.0, 50.0, 100.0, 150.0, 200.0]
DC_GRID = {
    "xi": [0.0005, 0.001, 0.0015, 0.002, 0.003, 0.005],
    "ridge": [2.0, 5.0, 10.0, 20.0, 40.0],
    "newcomer_prior": [0.0, 0.1, 0.2, 0.3],
}
ELO_TEAM_HOME = {"team_home_k": [1.0, 2.0, 4.0, 8.0, 12.0, 16.0, 24.0], "team_home_regression": [0.0, 0.1, 0.25, 0.5, 1.0]}
DC_TEAM_HOME = {"team_home_ridge": [2.0, 5.0, 10.0, 20.0, 50.0, 100.0, 200.0]}
ENSEMBLE_WEIGHTS = [round(w, 2) for w in np.arange(0, 1.0001, 0.05)]


# ------------------------------------------------------------------- utilidades
def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def y_index(result: pd.Series) -> np.ndarray:
    return result.map({"H": 0, "D": 1, "A": 2}).to_numpy()


def probs(df: pd.DataFrame) -> np.ndarray:
    return df[list(PROB_COLS)].to_numpy(float)


def losses(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return -np.log(np.clip(p[np.arange(len(y)), y], 1e-15, None))


def brier(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    o = np.eye(3)[y]
    return ((p - o) ** 2).sum(axis=1)


def bootstrap(d: np.ndarray, n_boot: int = BOOT, seed: int = SEED) -> dict:
    """Media de d (diferencia pareada por partido) con IC 95 % por bootstrap de
    partidos. p_better = fracción de remuestreos con media < 0."""
    rng = np.random.default_rng(seed)
    means = np.concatenate([
        d[rng.integers(0, len(d), size=(min(1000, n_boot - i), len(d)))].mean(axis=1)
        for i in range(0, n_boot, 1000)
    ])
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"mean": float(d.mean()), "low": float(lo), "high": float(hi), "p_better": float((means < 0).mean()), "n": int(len(d))}


def season_ll(pred: pd.DataFrame, p: np.ndarray | None = None) -> dict:
    p = probs(pred) if p is None else p
    l = losses(p, y_index(pred["result"]))
    out = {int(s): float(l[(pred["season"] == s).to_numpy()].mean()) for s in sorted(pred["season"].unique())}
    out["total"] = float(l.mean())
    return out


def grid_specs(kind: str, base: dict, grid: dict) -> list[dict]:
    return [{"kind": kind, "params": {**base, **dict(zip(grid, vals))}} for vals in itertools.product(*grid.values())]


def evaluate(matches, specs, workers) -> tuple[pd.DataFrame, list[pd.DataFrame]]:
    t0 = time.time()
    preds = run_specs(matches, specs, SELECTION_SEASONS, workers)
    rows = []
    for s, p in zip(specs, preds):
        ll = season_ll(p)
        rows.append({**s["params"], "log_loss": ll["total"], "_seasons": ll})
    log(f"  {len(specs)} configuraciones × {len(SELECTION_SEASONS)} temporadas en {time.time() - t0:.0f} s")
    return pd.DataFrame(rows), preds


def align(pred: pd.DataFrame, ref: pd.DataFrame) -> pd.DataFrame:
    """`pred` en el orden de fixture_id de `ref`."""
    return pred.set_index("fixture_id").loc[ref["fixture_id"]].reset_index()


def paired(pa: np.ndarray, pb: np.ndarray, y: np.ndarray, seasons: np.ndarray | None = None) -> dict:
    d = losses(pa, y) - losses(pb, y)
    out = bootstrap(d)
    if seasons is not None:
        per = {int(s): float(d[seasons == s].mean()) for s in np.unique(seasons)}
        out["per_season"] = per
        out["seasons_better"] = int(sum(v < 0 for v in per.values()))
    return out


def params_hash(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]


# -------------------------------------------------------------------- selección
def phase_analysis(pred: pd.DataFrame) -> list[dict]:
    """Residuos (real − predicho) por fase con IC por bootstrap."""
    rows = []
    y = y_index(pred["result"])
    o = np.eye(3)[y]
    p = probs(pred)
    for phase, mask in (("Fase regular", ~pred["playoff"].to_numpy()), ("Liguilla y repechaje", pred["playoff"].to_numpy())):
        r = {"fase": phase, "n": int(mask.sum()), "log_loss": float(losses(p[mask], y[mask]).mean())}
        for k, name in enumerate(("local", "empate", "visitante")):
            b = bootstrap(o[mask, k] - p[mask, k])
            r[f"real_{name}"] = float(o[mask, k].mean())
            r[f"pred_{name}"] = float(p[mask, k].mean())
            r[f"dif_{name}"] = b["mean"]
            r[f"dif_{name}_ic"] = [b["low"], b["high"]]
        rows.append(r)
    return rows


def run_selection(workers: int) -> None:
    t0 = time.time()
    allm = load_all_matches(first_season=FIRST_HISTORY_SEASON)
    matches = allm[allm["season"] < TEST_SEASON].reset_index(drop=True)  # 2024 fuera desde el inicio
    assert matches["season"].max() < TEST_SEASON
    log(f"Historial de selección: {len(matches)} partidos ({matches['season'].min()}–{matches['season'].max()}), "
        f"sin la temporada {TEST_SEASON}")
    if FINAL_JSON.exists():
        log("AVISO: ya existe reports/final-2024.json. Volver a elegir después de ver 2024 rompe la regla de la prueba final.")
    data_summary = (
        matches.groupby(["season", "source"]).agg(partidos=("fixture_id", "size"), liguilla=("playoff", "sum"),
                                                   desde=("date", "min"), hasta=("date", "max"))
        .reset_index().assign(desde=lambda d: d["desde"].dt.strftime("%Y-%m-%d"), hasta=lambda d: d["hasta"].dt.strftime("%Y-%m-%d"))
        .to_dict("records")
    )
    out: dict = {"selection_seasons": SELECTION_SEASONS, "test_season": TEST_SEASON, "data": data_summary,
                 "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M")}

    # ---- 1. Elo base ---------------------------------------------------------
    log("Elo: búsqueda de k, regresión y arranque de equipos nuevos (ventaja 20)…")
    elo_tbl, elo_preds = evaluate(matches, grid_specs("elo", {"home_advantage": 20.0}, ELO_GRID), workers)
    best = elo_tbl["log_loss"].idxmin()
    elo_p = {k: float(elo_tbl.loc[best, k]) for k in ELO_GRID}
    log(f"  mejor: {elo_p} → {elo_tbl.loc[best, 'log_loss']:.5f}")
    log("Elo: ventaja de local…")
    ha_tbl, ha_preds = evaluate(matches, [{"kind": "elo", "params": {**elo_p, "home_advantage": h}} for h in ELO_HOME_ADVANTAGE], workers)
    hb = ha_tbl["log_loss"].idxmin()
    elo_base = {**elo_p, "home_advantage": float(ha_tbl.loc[hb, "home_advantage"])}
    elo_base_pred = ha_preds[hb]
    no_new = elo_tbl[elo_tbl["newcomer_offset"] == 0]["log_loss"].idxmin()
    out["elo_grid"] = {
        "top": elo_tbl.drop(columns="_seasons").sort_values("log_loss").head(10).to_dict("records"),
        "home_advantage": ha_tbl.drop(columns="_seasons").to_dict("records"),
        "best_without_newcomer_offset": {**elo_tbl.drop(columns="_seasons").loc[no_new].to_dict(),
                                          "delta_vs_paired": None},
        "by_newcomer_offset": elo_tbl.groupby("newcomer_offset")["log_loss"].min().reset_index().to_dict("records"),
        "chosen": elo_base,
    }
    nn_pred = elo_preds[no_new]
    ref = elo_base_pred
    y_sel = y_index(ref["result"])
    out["elo_grid"]["best_without_newcomer_offset"]["delta_vs_paired"] = paired(
        probs(ref), probs(align(nn_pred, ref)), y_sel, ref["season"].to_numpy())

    # ---- 2. Dixon-Coles base ----------------------------------------------------
    log("Dixon-Coles: búsqueda de ξ, L2 y prior de equipos nuevos…")
    dc_tbl, dc_preds = evaluate(matches, grid_specs("dc", {}, DC_GRID), workers)
    best = dc_tbl["log_loss"].idxmin()
    dc_base = {k: float(dc_tbl.loc[best, k]) for k in DC_GRID}
    dc_base_pred = dc_preds[best]
    log(f"  mejor: {dc_base} → {dc_tbl.loc[best, 'log_loss']:.5f}")
    dc_no_new = dc_tbl[dc_tbl["newcomer_prior"] == 0]["log_loss"].idxmin()
    out["dc_grid"] = {
        "top": dc_tbl.drop(columns="_seasons").sort_values("log_loss").head(10).to_dict("records"),
        "best_without_newcomer_prior": dc_tbl.drop(columns="_seasons").loc[dc_no_new].to_dict(),
        "by_newcomer_prior": dc_tbl.groupby("newcomer_prior")["log_loss"].min().reset_index().to_dict("records"),
        "chosen": dc_base,
    }
    out["dc_grid"]["best_without_newcomer_prior"]["delta_vs_paired"] = paired(
        probs(align(dc_base_pred, ref)), probs(align(dc_preds[dc_no_new], ref)), y_sel, ref["season"].to_numpy())

    # alinear todo a un mismo orden de partidos
    elo_base_pred = align(elo_base_pred, ref)
    dc_base_pred = align(dc_base_pred, ref)
    seasons_arr = ref["season"].to_numpy()

    # ---- 3. mejoras de cada modelo, por separado ---------------------------------
    log("Análisis por fase con los modelos base…")
    out["phase_analysis"] = {"Elo": phase_analysis(elo_base_pred), "Dixon-Coles": phase_analysis(dc_base_pred)}

    log("Mejora: ventaja de local por equipo (Elo)…")
    th_elo_tbl, th_elo_preds = evaluate(matches, grid_specs("elo", elo_base, ELO_TEAM_HOME), workers)
    log("Mejora: ventaja de local por equipo (Dixon-Coles)…")
    th_dc_tbl, th_dc_preds = evaluate(matches, grid_specs("dc", dc_base, DC_TEAM_HOME), workers)
    log("Mejora: liguilla (Elo y Dixon-Coles)…")
    ph_tbl, ph_preds = evaluate(matches, [{"kind": "elo", "params": {**elo_base, "use_phase": True}},
                                          {"kind": "dc", "params": {**dc_base, "use_phase": True}}], workers)

    improvements = []

    def record(model, name, params, pred, base_pred, extra=None, grid=None):
        pred = align(pred, ref)
        cmp = paired(probs(pred), probs(base_pred), y_sel, seasons_arr)
        row = {"model": model, "name": name, "params": params, "log_loss": float(losses(probs(pred), y_sel).mean()),
               "base_log_loss": float(losses(probs(base_pred), y_sel).mean()), "vs_base": cmp,
               "kept": bool(cmp["mean"] < 0), **(extra or {})}
        if grid is not None:
            row["grid"] = grid
        improvements.append(row)
        return row, pred

    i = th_elo_tbl["log_loss"].idxmin()
    th_elo_p = {k: float(th_elo_tbl.loc[i, k]) for k in ELO_TEAM_HOME}
    r_th_elo, p_th_elo = record("Elo", "Ventaja de local por equipo", th_elo_p, th_elo_preds[i], elo_base_pred,
                                grid=th_elo_tbl.drop(columns="_seasons").to_dict("records"))
    i = th_dc_tbl["log_loss"].idxmin()
    th_dc_p = {k: float(th_dc_tbl.loc[i, k]) for k in DC_TEAM_HOME}
    r_th_dc, p_th_dc = record("Dixon-Coles", "Ventaja de local por equipo", th_dc_p, th_dc_preds[i], dc_base_pred,
                              grid=th_dc_tbl.drop(columns="_seasons").to_dict("records"))
    r_ph_elo, p_ph_elo = record("Elo", "Liguilla distinta de fase regular", {"use_phase": True}, ph_preds[0], elo_base_pred)
    r_ph_dc, p_ph_dc = record("Dixon-Coles", "Liguilla distinta de fase regular", {"use_phase": True}, ph_preds[1], dc_base_pred)

    def combine_kept(kind, base_params, base_pred, singles):
        kept = [(r, p) for r, p in singles if r["kept"]]
        if not kept:
            return base_params, base_pred, None
        if len(kept) == 1:
            r, p = kept[0]
            return {**base_params, **r["params"]}, p, None
        both = {**base_params, **{k: v for r, _ in kept for k, v in r["params"].items()}}
        log(f"Combinación de mejoras de {kind}…")
        (tbl, preds) = evaluate(matches, [{"kind": kind, "params": both}], workers)
        pb = align(preds[0], ref)
        best_single = min(kept, key=lambda rp: rp[0]["log_loss"])
        ll_both = float(losses(probs(pb), y_sel).mean())
        info = {"params": both, "log_loss": ll_both,
                "vs_best_single": paired(probs(pb), probs(best_single[1]), y_sel, seasons_arr),
                "vs_base": paired(probs(pb), probs(base_pred), y_sel, seasons_arr)}
        if ll_both < best_single[0]["log_loss"]:
            info["kept"] = True
            return both, pb, info
        info["kept"] = False
        return {**base_params, **best_single[0]["params"]}, best_single[1], info

    elo_final, elo_pred, elo_combo = combine_kept("elo", elo_base, elo_base_pred, [(r_th_elo, p_th_elo), (r_ph_elo, p_ph_elo)])
    dc_final, dc_pred, dc_combo = combine_kept("dc", dc_base, dc_base_pred, [(r_th_dc, p_th_dc), (r_ph_dc, p_ph_dc)])
    out["improvements"] = improvements
    out["combinations"] = {"Elo": elo_combo, "Dixon-Coles": dc_combo}
    out["elo_final"], out["dc_final"] = elo_final, dc_final

    # ---- 4. ensamble ------------------------------------------------------------
    log("Ensamble Elo + Dixon-Coles…")
    pe, pdc = probs(elo_pred), probs(dc_pred)
    ens_grid = [{"weight_elo": w, "log_loss": mean_log_loss(blend(pe, pdc, w), y_sel)} for w in ENSEMBLE_WEIGHTS]
    w_best = min(ens_grid, key=lambda r: r["log_loss"])["weight_elo"]
    # verificación fuera de muestra: el peso de cada temporada se elige con las anteriores
    rolling = []
    for s in SELECTION_SEASONS[1:]:
        past, cur = seasons_arr < s, seasons_arr == s
        w_s = min(ENSEMBLE_WEIGHTS, key=lambda w: mean_log_loss(blend(pe[past], pdc[past], w), y_sel[past]))
        rolling.append({"season": s, "weight_elo": w_s,
                        "ensemble": mean_log_loss(blend(pe[cur], pdc[cur], w_s), y_sel[cur]),
                        "elo": mean_log_loss(pe[cur], y_sel[cur]), "dc": mean_log_loss(pdc[cur], y_sel[cur])})
    roll_mask = seasons_arr >= SELECTION_SEASONS[1]
    w_roll = np.array([next(r["weight_elo"] for r in rolling if r["season"] == s) if s >= SELECTION_SEASONS[1] else np.nan
                       for s in seasons_arr])
    p_roll = blend(pe, pdc, np.nan_to_num(w_roll)[:, None])
    ll_e, ll_d = mean_log_loss(pe, y_sel), mean_log_loss(pdc, y_sel)
    best_single_name = "elo" if ll_e <= ll_d else "dixon_coles"
    p_best_single = pe if ll_e <= ll_d else pdc
    p_ens = blend(pe, pdc, w_best)
    ens_vs_single = paired(p_ens, p_best_single, y_sel, seasons_arr)
    roll_vs_single = paired(p_roll[roll_mask], p_best_single[roll_mask], y_sel[roll_mask], seasons_arr[roll_mask])
    ens_kept = 0 < w_best < 1 and ens_vs_single["mean"] < 0
    out["ensemble"] = {"grid": ens_grid, "weight_elo": w_best, "vs_best_single": ens_vs_single,
                       "best_single": best_single_name, "rolling": rolling, "rolling_vs_best_single": roll_vs_single,
                       "kept": bool(ens_kept)}
    if ens_kept:
        main = {"model": "ensemble", "weight_elo": float(w_best)}
        p_main = p_ens
        p_main_roll = p_roll
    else:
        w = 1.0 if best_single_name == "elo" else 0.0
        main = {"model": best_single_name, "weight_elo": w}
        p_main = p_best_single
        p_main_roll = p_best_single

    # ---- 5. recalibración (fuera de muestra) ---------------------------------------
    log("Recalibración (fuera de muestra, temporada por temporada)…")
    cal_rows, p_cal_oos = [], np.full_like(p_main, np.nan)
    cal_seasons = SELECTION_SEASONS[2:]  # necesita al menos dos temporadas previas con peso fuera de muestra
    for s in cal_seasons:
        past = (seasons_arr < s) & roll_mask
        cur = seasons_arr == s
        c = Calibrator().fit(p_main_roll[past], y_sel[past])
        p_cal_oos[cur] = c.apply(p_main_roll[cur])
        cal_rows.append({"season": s, **c.to_dict(), "calibrated": mean_log_loss(p_cal_oos[cur], y_sel[cur]),
                         "uncalibrated": mean_log_loss(p_main_roll[cur], y_sel[cur])})
    cm = np.isin(seasons_arr, cal_seasons)
    cal_cmp = paired(p_cal_oos[cm], p_main_roll[cm], y_sel[cm], seasons_arr[cm])
    cal_kept = cal_cmp["mean"] < 0
    cal_all = Calibrator().fit(p_main, y_sel)
    out["calibration"] = {"rolling": cal_rows, "vs_uncalibrated": cal_cmp, "kept": bool(cal_kept),
                          "fit_on_all_selection": cal_all.to_dict()}
    main["calibration"] = cal_all.to_dict() if cal_kept else None
    if cal_kept:
        p_main = cal_all.apply(p_main)

    # ---- 6. resultados por temporada y contra Pinnacle ----------------------------------
    log("Comparación contra Pinnacle al cierre…")
    odds = load_odds()
    index = MarketIndex(odds, load_team_map())
    base_pred = align(run_specs(matches, [{"kind": "base"}], SELECTION_SEASONS, workers)[0], ref)
    pin = probs(pinnacle_for(ref, odds, index))
    has = ~np.isnan(pin).any(axis=1)
    sources = {"Base": probs(base_pred), "Elo": pe, "Dixon-Coles": pdc, "Principal": p_main, "Pinnacle": pin}
    per_season = []
    for s in SELECTION_SEASONS + ["total"]:
        m = has & ((seasons_arr == s) if s != "total" else True)
        row = {"season": s, "n": int((seasons_arr == s).sum()) if s != "total" else len(ref), "n_pinnacle": int(m.sum())}
        allm_mask = (seasons_arr == s) if s != "total" else np.ones(len(ref), bool)
        for name, p in sources.items():
            if name != "Pinnacle":
                row[f"ll_{name}"] = float(losses(p[allm_mask], y_sel[allm_mask]).mean())
            row[f"llp_{name}"] = float(losses(p[m], y_sel[m]).mean())
            row[f"br_{name}"] = float(brier(p[m], y_sel[m]).mean())
        for name in ("Base", "Elo", "Dixon-Coles", "Principal"):
            row[f"vs_pin_{name}"] = bootstrap(losses(sources[name][m], y_sel[m]) - losses(pin[m], y_sel[m]))
        per_season.append(row)
    out["per_season"] = per_season
    out["main"] = main
    cal_main = calibration_table(pd.DataFrame(p_main, columns=list(PROB_COLS)).assign(result=ref["result"].to_numpy()))
    out["main_calibration_table"] = cal_main.to_dict("records")

    # ---- 7. guardar -----------------------------------------------------------------------
    params = {
        "version": 2,
        "elo": elo_final,
        "dixon_coles": dc_final,
        "main": main,
        "history": {"csv": "data/MEX.csv", "first_season": FIRST_HISTORY_SEASON},
        "tuned_on_seasons": [SELECTION_SEASONS[0], SELECTION_SEASONS[-1]],
    }
    params["model_version"] = model_version(params)
    out["params"] = params
    out["params_hash"] = params_hash(params)
    out["seconds"] = time.time() - t0
    PARAMS_V2_FILE.write_text(json.dumps(params, indent=2), encoding="utf-8")
    SEL_JSON.write_text(json.dumps(out, indent=2, default=_json_default), encoding="utf-8")
    detail = ref[["fixture_id", "season", "date", "round", "playoff", "source", "home_id", "away_id",
                  "home_goals", "away_goals", "result"]].copy()
    for name, p in sources.items():
        tag = name.lower().replace("-", "_")
        for j, c in enumerate(PROB_COLS):
            detail[f"{c}_{tag}"] = p[:, j]
    detail.to_csv(SEL_PRED, index=False)
    log(f"Elegido: {params['model_version']}")
    log(f"Escrito {PARAMS_V2_FILE}, {SEL_JSON} y {SEL_PRED} ({time.time() - t0:.0f} s)")


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, pd.Timestamp):
        return o.strftime("%Y-%m-%d")
    raise TypeError(type(o))


# --------------------------------------------------------------------- prueba final
def run_final(workers: int) -> None:
    from analisis_model.combine import main_probabilities  # noqa: F401  (misma fórmula que el servicio)

    if not SEL_JSON.exists() or not PARAMS_V2_FILE.exists():
        sys.exit("Primero corre: python run_evaluation.py seleccion")
    params = json.loads(PARAMS_V2_FILE.read_text(encoding="utf-8"))
    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    if params.get("version") != 2 or params_hash(params) != sel["params_hash"]:
        sys.exit("reports/params-v2.json no es el que escribió `seleccion` (cambió a mano).")
    v1 = json.loads(PARAMS_V1_FILE.read_text(encoding="utf-8"))
    if FINAL_JSON.exists():
        prev = json.loads(FINAL_JSON.read_text(encoding="utf-8"))
        if prev.get("params_hash") != sel["params_hash"]:
            log("AVISO: 2024 ya se evaluó con otros parámetros; esta ya no es una prueba limpia.")
    t0 = time.time()
    allm = load_all_matches(first_season=FIRST_HISTORY_SEASON)
    mysql = allm[allm["source"] == "mysql"].reset_index(drop=True)
    log(f"Evaluación final de {TEST_SEASON} (una sola vez) con {params['model_version']}")
    specs_all = [{"kind": "base"}, {"kind": "elo", "params": params["elo"]}, {"kind": "dc", "params": params["dixon_coles"]}]
    specs_v1 = [{"kind": "elo", "params": v1["elo"]}, {"kind": "dc", "params": v1["dixon_coles"]}]
    p_base, p_elo, p_dc = run_specs(allm, specs_all, [TEST_SEASON], workers)
    p_elo1, p_dc1 = run_specs(mysql, specs_v1, [TEST_SEASON], workers)
    ref = p_elo
    p_base, p_dc, p_elo1, p_dc1 = (align(p, ref) for p in (p_base, p_dc, p_elo1, p_dc1))
    main = params["main"]
    pm = blend(probs(p_elo), probs(p_dc), main["weight_elo"])
    if main.get("calibration"):
        pm = Calibrator(**main["calibration"]).apply(pm)
    y = y_index(ref["result"])
    odds = load_odds()
    pin = probs(pinnacle_for(ref, odds, MarketIndex(odds, load_team_map())))
    has = ~np.isnan(pin).any(axis=1)
    sources = {"Base": probs(p_base), "Elo actual (v1)": probs(p_elo1), "Dixon-Coles actual (v1)": probs(p_dc1),
               "Elo nuevo": probs(p_elo), "Dixon-Coles nuevo": probs(p_dc), "Principal (nuevo)": pm, "Pinnacle": pin}
    rows = []
    for name, p in sources.items():
        r = {"source": name, "n": int(has.sum()), "log_loss": float(losses(p[has], y[has]).mean()),
             "brier": float(brier(p[has], y[has]).mean()),
             "accuracy": float((p[has].argmax(axis=1) == y[has]).mean())}
        if name != "Pinnacle":
            r["log_loss_all"] = float(losses(p, y).mean())
            r["vs_pinnacle"] = bootstrap(losses(p[has], y[has]) - losses(pin[has], y[has]))
        rows.append(r)
    vs_current = {n: bootstrap(losses(pm, y) - losses(sources[n], y))
                  for n in ("Elo actual (v1)", "Dixon-Coles actual (v1)", "Elo nuevo", "Dixon-Coles nuevo", "Base")}
    torneo = ref["round"].str.split(" - ").str[0].str.strip()
    phase = np.where(ref["playoff"], "Liguilla y repechaje", "Fase regular")
    by_group = []
    for (t, f), idx in pd.Series(range(len(ref))).groupby([torneo, phase]):
        ii = idx.to_numpy()
        by_group.append({"torneo": t, "fase": f, "n": len(ii),
                         **{n: float(losses(p[ii], y[ii]).mean()) for n, p in sources.items() if n != "Pinnacle"},
                         "Pinnacle": float(losses(pin[ii][has[ii]], y[ii][has[ii]]).mean()) if has[ii].any() else None})
    real = ref["result"].value_counts(normalize=True).to_dict()

    # Diagnóstico (no decide nada; todo quedó congelado antes): separa el efecto del
    # historial largo del de los parámetros, en 2024 y en las temporadas de selección.
    log("Diagnóstico: historial × parámetros…")
    diag_specs = {"Elo": (v1["elo"], params["elo"]), "Dixon-Coles": (v1["dixon_coles"], params["dixon_coles"])}
    kinds = {"Elo": "elo", "Dixon-Coles": "dc"}
    flat = [{"kind": kinds[m], "params": pr} for m, (a, b) in diag_specs.items() for pr in (a, b)]
    d_long = [align(p, ref) for p in run_specs(allm, flat, [TEST_SEASON], workers)]
    d_my = [align(p, ref) for p in run_specs(mysql, flat, [TEST_SEASON], workers)]
    sel_m = allm[allm["season"] < TEST_SEASON].reset_index(drop=True)
    d_sel = run_specs(sel_m, flat, SELECTION_SEASONS, workers)
    ref_s = d_sel[0]
    y_s = y_index(ref_s["result"])
    diagnostic = []
    for j, (m, pv) in enumerate((m, pv) for m in diag_specs for pv in ("v1", "v2")):
        ps = probs(align(d_sel[j], ref_s))
        diagnostic.append({
            "model": m, "params": pv,
            "sel_long": float(losses(ps, y_s).mean()),
            "sel_seasons": {int(s): float(losses(ps[(ref_s["season"] == s).to_numpy()], y_s[(ref_s["season"] == s).to_numpy()]).mean())
                            for s in SELECTION_SEASONS},
            "test_long": float(losses(probs(d_long[j]), y).mean()),
            "test_mysql": float(losses(probs(d_my[j]), y).mean()),
        })
    final = {"params_hash": sel["params_hash"], "model_version": params["model_version"], "n": len(ref),
             "n_pinnacle": int(has.sum()), "table": rows, "vs_current": vs_current, "by_group": by_group,
             "real": real, "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
             "calibration_table": calibration_table(
                 pd.DataFrame(pm, columns=list(PROB_COLS)).assign(result=ref["result"].to_numpy())).to_dict("records"),
             "v1_reproduction_max_diff": _v1_reproduction(p_elo1, p_dc1),
             "diagnostic": diagnostic}
    FINAL_JSON.write_text(json.dumps(final, indent=2, default=_json_default), encoding="utf-8")
    out = []
    for name, p in (("Base", p_base), ("Elo v1", p_elo1), ("Dixon-Coles v1", p_dc1), ("Elo", p_elo), ("Dixon-Coles", p_dc)):
        out.append(p.assign(model=name))
    out.append(ref.assign(p_home=pm[:, 0], p_draw=pm[:, 1], p_away=pm[:, 2], model="Principal")
               .drop(columns=[c for c in ("elo_home", "elo_away") if c in ref]))
    pd.concat(out, ignore_index=True).to_csv(FINAL_PRED, index=False)
    log(f"Escrito {FINAL_JSON} y {FINAL_PRED} ({time.time() - t0:.0f} s)")
    write_report()


def _v1_reproduction(p_elo1, p_dc1):
    """Diferencia máxima contra reports/predictions-2024-v1.csv (run_backtest.py):
    confirma que «modelos actuales» son exactamente los de la versión 1."""
    f = REPORTS / "predictions-2024-v1.csv"
    if not f.exists():
        return None
    old = pd.read_csv(f)
    out = {}
    for name, p in (("Elo", p_elo1), ("Dixon-Coles", p_dc1)):
        o = old[old["model"] == name].set_index("fixture_id").loc[p["fixture_id"]]
        out[name] = float(np.abs(probs(o) - probs(p)).max())
    return out


# ---------------------------------------------------------------------------- reporte
def write_report() -> None:
    from report_mejoras import build_report

    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    final = json.loads(FINAL_JSON.read_text(encoding="utf-8")) if FINAL_JSON.exists() else None
    REPORT_MD.write_text(build_report(sel, final), encoding="utf-8")
    log(f"Reporte: {REPORT_MD}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paso", choices=["seleccion", "final", "reporte"])
    ap.add_argument("--procesos", type=int, default=None, help="procesos en paralelo (por defecto núcleos − 1)")
    args = ap.parse_args()
    if args.paso == "seleccion":
        run_selection(args.procesos)
    elif args.paso == "final":
        run_final(args.procesos)
    else:
        write_report()


if __name__ == "__main__":
    main()
