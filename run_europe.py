"""Evaluación de las cinco ligas europeas (Premier League, La Liga, Serie A,
Bundesliga y Ligue 1). Liga MX no se toca.

  python run_europe.py seleccion   # elige parámetros con 2023/24; 2024/25 ni se carga
  python run_europe.py final       # evalúa 2024/25 una sola vez y escribe reports/europe-2024.md
  python run_europe.py reporte     # solo vuelve a escribir reports/europe-2024.md

Reglas:
- Cada liga se modela por separado (su propio historial, sus propios modelos).
- Solo liga regular: los partidos con ronda distinta de "Regular Season - N"
  (promoción y desempate) no entran ni al entrenamiento ni a la evaluación.
- 2022/23 solo es historial inicial. 2023/24 elige los parámetros: los mismos
  para las cinco ligas, con el log loss de todos los partidos juntos. 2024/25 es
  la prueba final y se evalúa una vez con los parámetros congelados en
  reports/params-europe.json.
- Walk-forward por día: cada predicción usa solo partidos de días anteriores
  (evaluation.walk_forward / fit_as_of, la misma regla del servicio).
- Equipos ascendidos (sin historial en esa liga): Elo arranca en
  1500 − newcomer_offset (1500 es el promedio de la liga) y Dixon-Coles encoge
  su ataque hacia −δ y su defensa hacia +δ (newcomer_prior) durante sus
  primeros 34 partidos. Ambos valores se eligen en la rejilla de 2023/24.
- Mercado: Pinnacle al cierre y promedio del mercado al cierre, sin margen
  (1/cuota normalizado), con bootstrap pareado por partido.

Escribe reports/params-europe.json, reports/europe-seleccion.json,
reports/europe-final-2024.json, reports/europe-predictions-*.csv y
reports/europe-2024.md.
"""
import argparse
import itertools
import json
import sys
import time

import numpy as np
import pandas as pd

from analisis_model.config import PARAMS_EUROPE_FILE, europe_model_version
from analisis_model.data import load_teams
from analisis_model.europe import (
    LEAGUES,
    UnmappedTeamError,
    league_name,
    load_europe_team_table,
    load_league,
    load_league_odds,
    map_league_teams,
    pair_with_mysql,
    team_map_for,
    timezone_check,
)
from analisis_model.evaluation import PROB_COLS, calibration_table
from analisis_model.parallel import run_league_tasks
from run_evaluation import _json_default, bootstrap, brier, losses, params_hash, y_index

REPORTS = PARAMS_EUROPE_FILE.parent
SEL_JSON = REPORTS / "europe-seleccion.json"
SEL_PRED = REPORTS / "europe-predictions-seleccion.csv"
FINAL_JSON = REPORTS / "europe-final-2024.json"
FINAL_PRED = REPORTS / "europe-predictions-2024.csv"
REPORT_MD = REPORTS / "europe-2024.md"

HISTORY_SEASON = 2022
SELECTION_SEASON = 2023
TEST_SEASON = 2024

# Rejilla pequeña: 240 configuraciones de Elo y 96 de Dixon-Coles, × 5 ligas.
ELO_GRID = {
    "k": [10.0, 15.0, 20.0, 30.0],
    "home_advantage": [30.0, 60.0, 90.0],
    "season_regression": [0.0, 0.15, 0.3, 0.5],
    "newcomer_offset": [0.0, 50.0, 100.0, 150.0, 200.0],
}
DC_GRID = {
    "xi": [0.001, 0.002, 0.003, 0.005],
    "ridge": [2.0, 5.0, 10.0, 20.0],
    "newcomer_prior": [0.0, 0.1, 0.2, 0.3, 0.4, 0.5],
}
MODELS = ("Base", "Elo", "Dixon-Coles")
MARKETS = ("Pinnacle", "Promedio")
MARKET_PREFIX = {"Pinnacle": "pin", "Promedio": "avg"}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ------------------------------------------------------------------- datos
def load_data(seasons: tuple[int, ...]) -> dict:
    """Partidos de liga regular, excluidos y cuotas emparejadas de cada liga,
    solo de `seasons`. Se detiene si falta un equipo en el mapa o si algún
    partido no se puede emparejar con el CSV."""
    table = load_europe_team_table(db_teams=load_teams())
    out = {}
    for lid in LEAGUES:
        reg, excl = load_league(lid)
        reg = reg[reg["season"].isin(seasons)].reset_index(drop=True)
        excl = excl[excl["season"].isin(seasons)].reset_index(drop=True)
        try:
            odds = map_league_teams(load_league_odds(lid, seasons), team_map_for(table, lid), lid)
        except UnmappedTeamError as e:
            sys.exit(f"ALTO: {e}. Agrégalos a data/europe/team_map.csv (no se adivina).")
        unmapped_db = sorted((set(reg["home_id"]) | set(reg["away_id"])) - set(
            table.loc[table["league_api_id"] == lid, "db_team_id"]))
        unmapped_db = sorted(set(reg.loc[reg["home_id"].isin(unmapped_db), "home_name"])
                             | set(reg.loc[reg["away_id"].isin(unmapped_db), "away_name"]))
        if unmapped_db:
            sys.exit(f"ALTO: {league_name(lid)}: equipos de MySQL sin renglón en data/europe/team_map.csv: "
                     + ", ".join(unmapped_db))
        paired = pair_with_mysql(odds, reg)
        key = ["season", "home_id", "away_id"]
        orphans = len(odds.merge(reg[key], on=key, how="left", indicator=True).query("_merge == 'left_only'"))
        no_csv = int(paired["PSCH"].isna().sum())
        if orphans or no_csv:
            sys.exit(f"ALTO: {league_name(lid)}: {no_csv} partidos de MySQL sin renglón en el CSV y "
                     f"{orphans} renglones del CSV sin partido en MySQL.")
        out[lid] = {"matches": reg, "excluded": excl, "paired": paired, "tz": timezone_check(odds, reg)}
    return out


def excluded_summary(data: dict) -> dict:
    rows = {}
    for lid, d in data.items():
        e = d["excluded"]
        rows[str(lid)] = {
            "league": league_name(lid),
            "n": int(len(e)),
            "by_season": {int(s): int(n) for s, n in e.groupby("season").size().items()},
            "matches": [
                {"season": int(r.season), "round": r.round, "date": r.date.strftime("%Y-%m-%d"),
                 "home": r.home_name, "away": r.away_name, "score": f"{r.home_goals}-{r.away_goals}"}
                for r in e.itertuples()
            ],
        }
    return rows


def used_summary(data: dict, seasons) -> dict:
    return {str(lid): {int(s): int((d["matches"]["season"] == s).sum()) for s in seasons} for lid, d in data.items()}


def debut_season(matches: pd.DataFrame) -> dict:
    """Primera temporada de cada equipo en el historial de la liga."""
    long = pd.concat([matches[["home_id", "season"]].rename(columns={"home_id": "team"}),
                      matches[["away_id", "season"]].rename(columns={"away_id": "team"})])
    return long.groupby("team")["season"].min().to_dict()


def with_newcomer_flag(pred: pd.DataFrame, data: dict) -> pd.DataFrame:
    """newcomer = juega un ascendido (equipo sin historial en la liga: no jugó
    2022/23) en su primera temporada en ella."""
    flag = pd.Series(False, index=pred.index)
    for lid, g in pred.groupby("league", sort=False):
        debut = debut_season(data[lid]["matches"])
        flag[g.index] = [
            any(debut.get(t, HISTORY_SEASON) == s > HISTORY_SEASON for t in (h, a))
            for h, a, s in zip(g["home_id"], g["away_id"], g["season"])
        ]
    return pred.assign(newcomer=flag.astype(bool))


# ---------------------------------------------------------------- métricas
def metrics(p: np.ndarray, y: np.ndarray) -> dict:
    return {
        "n": int(len(y)),
        "log_loss": float(losses(p, y).mean()),
        "brier": float(brier(p, y).mean()),
        "accuracy": float((p.argmax(axis=1) == y).mean()),
    }


def source_probs(pred: pd.DataFrame, source: str) -> np.ndarray:
    if source in MARKETS:
        pre = MARKET_PREFIX[source]
        return pred[[f"{pre}_home", f"{pre}_draw", f"{pre}_away"]].to_numpy(float)
    return pred[[f"{source}|{c}" for c in PROB_COLS]].to_numpy(float)


def wide(preds: dict[str, pd.DataFrame], paired: pd.DataFrame) -> pd.DataFrame:
    """Una fila por partido con las probabilidades de cada modelo y del mercado."""
    base = preds[MODELS[0]][["fixture_id", "league", "season", "date", "round", "home_id", "away_id",
                             "home_goals", "away_goals", "result", "n_history"]]
    out = base.copy()
    for name, p in preds.items():
        p = p.set_index("fixture_id").loc[out["fixture_id"]]
        for c in PROB_COLS:
            out[f"{name}|{c}"] = p[c].to_numpy()
    mk = paired.set_index("fixture_id").loc[out["fixture_id"]]
    for c in ["pin_home", "pin_draw", "pin_away", "pin_margin", "avg_home", "avg_draw", "avg_away", "avg_margin",
              "PSCH", "PSCD", "PSCA", "AvgCH", "AvgCD", "AvgCA"]:
        out[c] = mk[c].to_numpy()
    out["home_name"] = mk["home_name"].to_numpy()
    out["away_name"] = mk["away_name"].to_numpy()
    return out


def comparison(w: pd.DataFrame, leagues) -> dict:
    """Métricas por liga y total, y diferencias pareadas contra el mercado."""
    out = {}
    groups = [(str(lid), w[w["league"] == lid]) for lid in leagues] + [("total", w)]
    for key, g in groups:
        y = y_index(g["result"])
        r = {"n": int(len(g)), "sources": {}, "vs": {}}
        for s in (*MODELS, *MARKETS):
            r["sources"][s] = metrics(source_probs(g, s), y)
        for m in MODELS:
            for mk in MARKETS:
                pm, pk = source_probs(g, m), source_probs(g, mk)
                ll = bootstrap(losses(pm, y) - losses(pk, y))
                br = bootstrap(brier(pm, y) - brier(pk, y))
                r["vs"][f"{m}|{mk}"] = {"log_loss": ll, "brier": br}
        r["margin"] = {"Pinnacle": float(g["pin_margin"].mean()), "Promedio": float(g["avg_margin"].mean())}
        out[key] = r
    return out


def calibration(w: pd.DataFrame, leagues) -> dict:
    cal = {}
    for s in (*MODELS, *MARKETS):
        df = pd.DataFrame(source_probs(w, s), columns=list(PROB_COLS)).assign(result=w["result"].to_numpy())
        cal[s] = calibration_table(df).to_dict(orient="records")
    per_league = {}
    for lid in leagues:
        g = w[w["league"] == lid]
        y = y_index(g["result"])
        o = np.eye(3)[y]
        per_league[str(lid)] = {
            "real": o.mean(axis=0).tolist(),
            **{s: source_probs(g, s).mean(axis=0).tolist() for s in (*MODELS, *MARKETS)},
        }
    return {"bins": cal, "per_league": per_league}


def newcomer_metrics(w: pd.DataFrame) -> dict:
    out = {}
    for flag, name in ((True, "con_ascendido"), (False, "sin_ascendido")):
        g = w[w["newcomer"] == flag]
        y = y_index(g["result"])
        out[name] = {"n": int(len(g)), **{s: float(losses(source_probs(g, s), y).mean()) for s in (*MODELS, *MARKETS)}}
    return out


# ------------------------------------------------------------------ selección
def grid(kind: str, g: dict) -> list[dict]:
    return [{"kind": kind, "params": dict(zip(g, vals))} for vals in itertools.product(*g.values())]


def pooled_ll(preds: list[pd.DataFrame]) -> tuple[float, dict]:
    allp = pd.concat(preds, ignore_index=True)
    l = losses(allp[list(PROB_COLS)].to_numpy(float), y_index(allp["result"]))
    per = {str(lid): float(l[(allp["league"] == lid).to_numpy()].mean()) for lid in LEAGUES}
    return float(l.mean()), per


def run_selection(workers: int | None) -> None:
    t0 = time.time()
    data = load_data((HISTORY_SEASON, SELECTION_SEASON))  # 2024/25 ni se carga
    for d in data.values():
        assert d["matches"]["season"].max() < TEST_SEASON
    matches = {lid: d["matches"] for lid, d in data.items()}
    log("Partidos de liga regular (2022/23 + 2023/24): "
        + ", ".join(f"{league_name(l)} {len(m)}" for l, m in matches.items()))
    specs = [{"kind": "base"}] + grid("elo", ELO_GRID) + grid("dc", DC_GRID)
    tasks = [((i, lid), lid, s, SELECTION_SEASON) for i, s in enumerate(specs) for lid in LEAGUES]
    log(f"Walk-forward de {len(specs)} configuraciones × {len(LEAGUES)} ligas en 2023/24 ({len(tasks)} tareas)")
    t1 = time.time()
    res = run_league_tasks(matches, tasks, workers)
    log(f"  listo en {time.time() - t1:.0f} s")

    rows = []
    for i, s in enumerate(specs):
        ll, per = pooled_ll([res[(i, lid)] for lid in LEAGUES])
        rows.append({"i": i, "kind": s["kind"], **s.get("params", {}), "log_loss": ll, "per_league": per})
    table = pd.DataFrame(rows)
    best = {k: table[table["kind"] == k].sort_values("log_loss").iloc[0] for k in ("elo", "dc")}
    elo = {k: float(best["elo"][k]) for k in ELO_GRID}
    dc = {k: float(best["dc"][k]) for k in DC_GRID}
    log(f"Elo elegido: {elo} (log loss {best['elo']['log_loss']:.4f})")
    log(f"Dixon-Coles elegido: {dc} (log loss {best['dc']['log_loss']:.4f})")

    # Arranque de los ascendidos: el mismo modelo con cada valor de la rejilla,
    # medido en todos los partidos y solo en los de equipos ascendidos.
    def sweep(kind, grid_def, chosen, field):
        out = []
        for v in grid_def[field]:
            target = {**chosen, field: v}
            i = int(table[(table["kind"] == kind) & np.logical_and.reduce(
                [np.isclose(table[k], target[k]) for k in grid_def])]["i"].iloc[0])
            w = with_newcomer_flag(pd.concat([res[(i, lid)] for lid in LEAGUES], ignore_index=True), data)
            y = y_index(w["result"])
            l = losses(w[list(PROB_COLS)].to_numpy(float), y)
            out.append({"value": v, "all": float(l.mean()), "newcomer": float(l[w["newcomer"].to_numpy()].mean()),
                        "n_newcomer": int(w["newcomer"].sum())})
        return out

    newcomer_sel = {"elo": sweep("elo", ELO_GRID, elo, "newcomer_offset"),
                    "dc": sweep("dc", DC_GRID, dc, "newcomer_prior")}

    params = {
        "elo": elo,
        "dixon_coles": dc,
        "tuned_on_season": SELECTION_SEASON,
        "history_first_season": HISTORY_SEASON,
        "leagues": {str(l): league_name(l) for l in LEAGUES},
        "selection": "mismos parámetros para las cinco ligas; menor log loss de todos los partidos de 2023/24 juntos",
    }
    params["model_versions"] = {str(l): europe_model_version(l, params) for l in LEAGUES}
    PARAMS_EUROPE_FILE.write_text(json.dumps(params, indent=2, ensure_ascii=False), encoding="utf-8")

    # Predicciones de 2023/24 con lo elegido (y comparación informativa con el mercado).
    i_elo, i_dc = int(best["elo"]["i"]), int(best["dc"]["i"])
    sel_preds = {"Base": pd.concat([res[(0, l)] for l in LEAGUES], ignore_index=True),
                 "Elo": pd.concat([res[(i_elo, l)] for l in LEAGUES], ignore_index=True),
                 "Dixon-Coles": pd.concat([res[(i_dc, l)] for l in LEAGUES], ignore_index=True)}
    paired = pd.concat([d["paired"] for d in data.values()], ignore_index=True)
    w = with_newcomer_flag(wide(sel_preds, paired), data)
    w.to_csv(SEL_PRED, index=False)

    def top(kind, n=8):
        t = table[table["kind"] == kind].sort_values("log_loss").head(n)
        cols = list(ELO_GRID if kind == "elo" else DC_GRID) + ["log_loss"]
        return t[cols].to_dict(orient="records")

    sel = {
        "params_hash": params_hash(params),
        "seasons": {"history": HISTORY_SEASON, "selection": SELECTION_SEASON},
        "grids": {"elo": ELO_GRID, "dc": DC_GRID},
        "n_configs": {"elo": int((table["kind"] == "elo").sum()), "dc": int((table["kind"] == "dc").sum())},
        "top": {"elo": top("elo"), "dc": top("dc")},
        "best_per_league": {
            kind: {str(l): float(table[table["kind"] == kind]["per_league"].map(lambda d: d[str(l)]).min())
                   for l in LEAGUES} for kind in ("elo", "dc")},
        "newcomer": newcomer_sel,
        "used": used_summary(data, (HISTORY_SEASON, SELECTION_SEASON)),
        "excluded": excluded_summary(data),
        "timezone": {str(l): d["tz"] for l, d in data.items()},
        "comparison": comparison(w, LEAGUES),
        "newcomer_metrics": newcomer_metrics(w),
        "seconds": time.time() - t0,
    }
    SEL_JSON.write_text(json.dumps(sel, indent=2, ensure_ascii=False, default=_json_default), encoding="utf-8")
    log(f"Escrito {PARAMS_EUROPE_FILE.name} y {SEL_JSON.name} en {time.time() - t0:.0f} s. "
        "Siguiente: python run_europe.py final")


# -------------------------------------------------------------------- final
def run_final(workers: int | None, repeat: bool) -> None:
    t0 = time.time()
    if not (PARAMS_EUROPE_FILE.exists() and SEL_JSON.exists()):
        sys.exit("Primero corre: python run_europe.py seleccion")
    params = json.loads(PARAMS_EUROPE_FILE.read_text(encoding="utf-8"))
    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    h = params_hash(params)
    if h != sel["params_hash"]:
        sys.exit("reports/params-europe.json no es el que escribió `seleccion` (cambió a mano).")
    if FINAL_JSON.exists():
        prev = json.loads(FINAL_JSON.read_text(encoding="utf-8"))
        if prev.get("params_hash") == h and not repeat:
            sys.exit("2024/25 ya se evaluó con estos parámetros. Para volver a escribir el reporte: "
                     "python run_europe.py reporte (o --repetir para recalcular, da lo mismo).")
        if prev.get("params_hash") != h:
            log("AVISO: 2024/25 ya se evaluó con otros parámetros; esta ya no es una prueba limpia.")
    data = load_data((HISTORY_SEASON, SELECTION_SEASON, TEST_SEASON))
    matches = {lid: d["matches"] for lid, d in data.items()}
    specs = {"Base": {"kind": "base"}, "Elo": {"kind": "elo", "params": params["elo"]},
             "Dixon-Coles": {"kind": "dc", "params": params["dixon_coles"]}}
    tasks = [((name, lid), lid, s, TEST_SEASON) for name, s in specs.items() for lid in LEAGUES]
    log(f"Prueba final 2024/25 (una sola vez): {len(tasks)} tareas")
    res = run_league_tasks(matches, tasks, workers)
    preds = {name: pd.concat([res[(name, l)] for l in LEAGUES], ignore_index=True) for name in specs}
    paired = pd.concat([d["paired"] for d in data.values()], ignore_index=True)
    w = with_newcomer_flag(wide(preds, paired), data)
    assert (w["season"] == TEST_SEASON).all()
    w.to_csv(FINAL_PRED, index=False)
    final = {
        "params_hash": h,
        "params": params,
        "used": used_summary(data, (HISTORY_SEASON, SELECTION_SEASON, TEST_SEASON)),
        "excluded": excluded_summary(data),
        "timezone": {str(l): d["tz"] for l, d in data.items()},
        "comparison": comparison(w, LEAGUES),
        "calibration": calibration(w, LEAGUES),
        "newcomer_metrics": newcomer_metrics(w),
        "seconds": time.time() - t0,
    }
    FINAL_JSON.write_text(json.dumps(final, indent=2, ensure_ascii=False, default=_json_default), encoding="utf-8")
    log(f"Prueba final lista en {time.time() - t0:.0f} s")
    write_report()


# ------------------------------------------------------------------- reporte
def pct(x: float) -> str:
    return f"{100 * x:.1f} %"


def build_report(sel: dict, final: dict) -> str:
    p = final["params"]
    comp = final["comparison"]
    keys = [str(l) for l in LEAGUES]
    name = {**{str(l): league_name(l) for l in LEAGUES}, "total": "**Total**"}
    L = []
    L.append("# Ligas europeas: evaluación 2024/25\n")
    L.append("Premier League, La Liga, Serie A, Bundesliga y Ligue 1. Cada liga se modela por separado (sus "
             "equipos nunca influyen en otra liga) con los **mismos parámetros** para las cinco. "
             "Liga MX no cambió (mismos parámetros, `model_version` y predicciones).\n")
    L.append("- **2022/23**: solo historial inicial.\n"
             "- **2023/24**: selección de parámetros (log loss de los partidos de las cinco ligas juntos).\n"
             "- **2024/25**: prueba final, evaluada una sola vez con los parámetros congelados en "
             "`reports/params-europe.json`.\n"
             "- Walk-forward por día: cada predicción usa solo partidos de días anteriores (fecha local de México; "
             "los partidos europeos caen el mismo día en Europa y en México).\n"
             "- Mercado: cuotas de cierre de football-data.co.uk sin margen (1/cuota normalizado). Las de Pinnacle "
             "de 2024/25 son confiables (la temporada terminó antes de julio de 2025).\n")

    # partidos
    L.append("## Partidos usados y excluidos\n")
    L.append("Se excluyen los partidos con ronda distinta de `Regular Season - N`: no entran al entrenamiento ni a la "
             "evaluación.\n")
    L.append("| Liga | 2022/23 (historial) | 2023/24 (selección) | 2024/25 (prueba) | Excluidos |")
    L.append("|---|---:|---:|---:|---:|")
    tot = [0, 0, 0, 0]
    for k in keys:
        u = {int(s): n for s, n in final["used"][k].items()}
        e = final["excluded"][k]["n"]
        L.append(f"| {name[k]} | {u[2022]} | {u[2023]} | {u[2024]} | {e} |")
        for j, v in enumerate((u[2022], u[2023], u[2024], e)):
            tot[j] += v
    L.append(f"| **Total** | {tot[0]} | {tot[1]} | {tot[2]} | {tot[3]} |\n")
    L.append("Partidos excluidos:\n")
    L.append("| Liga | Temporada | Ronda | Fecha | Partido |")
    L.append("|---|---|---|---|---|")
    for k in keys:
        for m in final["excluded"][k]["matches"]:
            L.append(f"| {name[k]} | {m['season']}/{str(m['season'] + 1)[2:]} | {m['round']} | {m['date']} | "
                     f"{m['home']} {m['score']} {m['away']} |")
    L.append("")
    tz = final["timezone"]
    n_tz = sum(t["n"] for t in tz.values())
    L.append(f"Emparejamiento con los CSV: los {n_tz} partidos de liga regular de MySQL tienen exactamente un renglón "
             "en el CSV de su liga y temporada (por local y visitante) y viceversa; los nombres pasan por "
             "`data/europe/team_map.csv` (119 equipos). Zona horaria: `Time` es hora del Reino Unido, igual que en "
             f"MEX.csv. Pasada a UTC coincide exactamente con `kickoff_at` de MySQL en "
             f"{sum(t['exact'] for t in tz.values())} partidos, a ±1 h en {sum(t['within_1h'] for t in tz.values())} "
             f"(máximo {max(t['max_abs_hours'] for t in tz.values()):.2f} h, horarios corregidos en alguna de las dos "
             f"fuentes), y la fecha local es la misma en {sum(t['same_local_date'] for t in tz.values())}.\n")

    # parámetros
    e, d = p["elo"], p["dixon_coles"]
    L.append("## Parámetros elegidos (2023/24)\n")
    L.append(f"Rejilla pequeña: {sel['n_configs']['elo']} configuraciones de Elo y {sel['n_configs']['dc']} de "
             "Dixon-Coles, cada una en las cinco ligas.\n")
    L.append(f"- **Elo**: K = {e['k']:g}, ventaja de local = {e['home_advantage']:g} puntos, regresión entre "
             f"temporadas = {e['season_regression']:g}, ascendidos arrancan {e['newcomer_offset']:g} puntos debajo "
             "del promedio.")
    L.append(f"- **Dixon-Coles**: ξ = {d['xi']:g} (vida media {np.log(2) / d['xi']:.0f} días), ridge = "
             f"{d['ridge']:g}, ascendidos δ = {d['newcomer_prior']:g}.")
    L.append("- `model_version` por liga: " + ", ".join(f"`{v}`" for v in p["model_versions"].values()) + "\n")

    L.append("### Equipos ascendidos\n")
    L.append("Un equipo sin historial en la liga (no jugó 2022/23 en ella) no hereda nada del equipo que bajó:\n")
    L.append("- **Elo** arranca en 1500 − *offset*. 1500 es el promedio de la liga (las actualizaciones suman cero y "
             "la regresión entre temporadas va hacia 1500), así que el *offset* es cuánto peor que el promedio "
             "se espera al ascendido.")
    L.append("- **Dixon-Coles** encoge su ataque hacia −δ y su defensa hacia +δ en lugar de 0 (el promedio). El "
             f"efecto se desvanece linealmente en sus primeros 34 partidos; δ = {d['newcomer_prior']:g} equivale a "
             f"≈ {100 * (1 - np.exp(-d['newcomer_prior'])):.0f} % menos goles anotados y "
             f"≈ {100 * (np.exp(d['newcomer_prior']) - 1):.0f} % más recibidos que un equipo promedio (antes de "
             "ver sus partidos; el ridge deja que los datos lo muevan).")
    L.append("- Un equipo que vuelve (jugó 2022/23, bajó y regresó, p. ej. Southampton o Leicester) no es "
             "ascendido para el modelo: conserva su último rating, regresado hacia el promedio cada temporada.\n")
    L.append("Ambos valores se eligieron con 2023/24 (con los demás parámetros fijos en lo elegido). Log loss de "
             "2023/24 en todos los partidos y solo en partidos con un ascendido en su primera temporada:\n")
    L.append("| Elo: offset | todos | con ascendido | | Dixon-Coles: δ | todos | con ascendido |")
    L.append("|---:|---:|---:|---|---:|---:|---:|")
    for a, b in itertools.zip_longest(sel["newcomer"]["elo"], sel["newcomer"]["dc"]):
        left = f"{a['value']:g} | {a['all']:.4f} | {a['newcomer']:.4f}" if a else " | | "
        right = f"{b['value']:g} | {b['all']:.4f} | {b['newcomer']:.4f}" if b else " | | "
        L.append(f"| {left} | | {right} |")
    n_nc = sel["newcomer"]["elo"][0]["n_newcomer"]
    L.append(f"\n({n_nc} partidos de 2023/24 con un ascendido en su primera temporada.)\n")

    # resultados
    L.append("## Resultados 2024/25 (prueba final)\n")
    L.append("Log loss y Brier: menor es mejor. Acierto: el resultado más probable fue el real.\n")
    srcs = (*MODELS, *MARKETS)
    for metric, label, fmt in (("log_loss", "Log loss", "{:.4f}"), ("brier", "Brier", "{:.4f}"),
                               ("accuracy", "Acierto", None)):
        L.append(f"### {label}\n")
        L.append("| Liga | n | " + " | ".join(srcs) + " |")
        L.append("|---|---:|" + "---:|" * len(srcs))
        for k in (*keys, "total"):
            vals = [comp[k]["sources"][s][metric] for s in srcs]
            txt = [pct(v) if fmt is None else fmt.format(v) for v in vals]
            L.append(f"| {name[k]} | {comp[k]['n']} | " + " | ".join(txt) + " |")
        L.append("")
    L.append("Margen medio de las cuotas de cierre: " + ", ".join(
        f"{name[k].strip('*')} Pinnacle {pct(comp[k]['margin']['Pinnacle'])} / promedio "
        f"{pct(comp[k]['margin']['Promedio'])}" for k in (*keys, "total")) + ".\n")

    L.append("### Diferencia contra el mercado (log loss)\n")
    L.append("Modelo − mercado por partido (positivo = el modelo es peor), con IC 95 % por bootstrap pareado de "
             "10,000 remuestreos de partidos (semilla 2024).\n")
    for mk in MARKETS:
        L.append(f"**Contra {'Pinnacle al cierre' if mk == 'Pinnacle' else 'el promedio del mercado al cierre'}**\n")
        L.append("| Liga | Base | Elo | Dixon-Coles |")
        L.append("|---|---:|---:|---:|")
        for k in (*keys, "total"):
            cells = []
            for m in MODELS:
                b = comp[k]["vs"][f"{m}|{mk}"]["log_loss"]
                cells.append(f"{b['mean']:+.4f} [{b['low']:+.4f}, {b['high']:+.4f}]")
            L.append(f"| {name[k]} | " + " | ".join(cells) + " |")
        L.append("")
    L.append("Brier, modelo − Pinnacle (mismo bootstrap):\n")
    L.append("| Liga | Elo | Dixon-Coles |")
    L.append("|---|---:|---:|")
    for k in (*keys, "total"):
        cells = []
        for m in ("Elo", "Dixon-Coles"):
            b = comp[k]["vs"][f"{m}|Pinnacle"]["brier"]
            cells.append(f"{b['mean']:+.4f} [{b['low']:+.4f}, {b['high']:+.4f}]")
        L.append(f"| {name[k]} | " + " | ".join(cells) + " |")
    L.append("")

    nm = final["newcomer_metrics"]
    L.append("Log loss de 2024/25 según haya un ascendido en su primera temporada:\n")
    L.append("| Partidos | n | " + " | ".join(srcs) + " |")
    L.append("|---|---:|" + "---:|" * len(srcs))
    for key, lab in (("con_ascendido", "Con ascendido"), ("sin_ascendido", "Sin ascendido")):
        L.append(f"| {lab} | {nm[key]['n']} | " + " | ".join(f"{nm[key][s]:.4f}" for s in srcs) + " |")
    L.append("")

    # calibración
    cal = final["calibration"]
    L.append("## Calibración (2024/25, cinco ligas juntas)\n")
    L.append("Todas las probabilidades (local, empate y visitante de cada partido) agrupadas en rangos de 10 %: "
             "probabilidad media contra frecuencia real. Bien calibrado = columnas parecidas.\n")
    L.append("| Rango | " + " | ".join(f"{s}: n / prob. / real" for s in ("Elo", "Dixon-Coles", "Pinnacle")) + " |")
    L.append("|---|" + "---:|" * 3)
    for j in range(10):
        cells = []
        for s in ("Elo", "Dixon-Coles", "Pinnacle"):
            r = cal["bins"][s][j]
            cells.append("—" if not r["n"] else f"{r['n']} / {pct(r['prob_media'])} / {pct(r['frecuencia_real'])}")
        L.append(f"| {cal['bins']['Elo'][j]['rango']} | " + " | ".join(cells) + " |")
    L.append("")
    L.append("Promedio de las probabilidades contra la frecuencia real, por liga (local / empate / visitante):\n")
    L.append("| Liga | Real | Elo | Dixon-Coles | Pinnacle |")
    L.append("|---|---|---|---|---|")
    for k in keys:
        c = cal["per_league"][k]
        cells = [" / ".join(f"{100 * v:.1f}" for v in c[s]) for s in ("real", "Elo", "Dixon-Coles", "Pinnacle")]
        L.append(f"| {name[k]} | " + " | ".join(cells) + " |")
    L.append("")

    # conclusión
    L.append("## Conclusión\n")
    L.extend(conclusion(final, keys, name))
    L.append("\n## Cómo reproducir\n")
    L.append("```powershell\n.\\.venv\\Scripts\\Activate.ps1\npython run_europe.py seleccion   # 2023/24\n"
             "python run_europe.py final       # 2024/25, una sola vez\n```\n")
    L.append(f"Tiempo: selección {sel['seconds'] / 60:.1f} min, prueba final {final['seconds'] / 60:.1f} min.\n")
    return "\n".join(L)


def conclusion(final: dict, keys: list[str], name: dict) -> list[str]:
    comp = final["comparison"]
    out = []
    best = {k: min(("Elo", "Dixon-Coles"), key=lambda m: comp[k]["sources"][m]["log_loss"]) for k in (*keys, "total")}
    gap = {k: comp[k]["vs"][f"{best[k]}|Pinnacle"]["log_loss"] for k in (*keys, "total")}
    t = gap["total"]
    beat_base = all(comp[k]["sources"][best[k]]["log_loss"] < comp[k]["sources"]["Base"]["log_loss"] for k in keys)
    out.append(f"- **Ningún modelo le gana a Pinnacle.** En las cinco ligas juntas el mejor modelo ({best['total']}) "
               f"queda {t['mean']:+.4f} de log loss arriba de Pinnacle al cierre (IC 95 % [{t['low']:+.4f}, "
               f"{t['high']:+.4f}])." if t["low"] > 0 else
               f"- En las cinco ligas juntas el mejor modelo ({best['total']}) queda {t['mean']:+.4f} de log loss "
               f"contra Pinnacle (IC 95 % [{t['low']:+.4f}, {t['high']:+.4f}]).")
    tp = comp["total"]["vs"][f"{best['total']}|Promedio"]["log_loss"]
    pin_avg = comp["total"]["sources"]["Promedio"]["log_loss"] - comp["total"]["sources"]["Pinnacle"]["log_loss"]
    out.append(f"- Contra el promedio del mercado la distancia es {tp['mean']:+.4f} (IC [{tp['low']:+.4f}, "
               f"{tp['high']:+.4f}]). Sin margen, el promedio y Pinnacle quedan prácticamente iguales "
               f"(promedio − Pinnacle = {pin_avg:+.4f} en total), así que la conclusión no depende de cuál se use.")
    order = sorted(keys, key=lambda k: gap[k]["mean"])
    near, far = order[0], order[-1]
    out.append(f"- **Más cerca del mercado: {name[near]}** ({best[near]}, {gap[near]['mean']:+.4f} contra Pinnacle, "
               f"IC [{gap[near]['low']:+.4f}, {gap[near]['high']:+.4f}]). **Más lejos: {name[far]}** ({best[far]}, "
               f"{gap[far]['mean']:+.4f}, IC [{gap[far]['low']:+.4f}, {gap[far]['high']:+.4f}]). Orden de cerca a "
               "lejos: " + ", ".join(f"{name[k]} ({gap[k]['mean']:+.4f})" for k in order) + ".")
    overlap = sum(gap[k]["low"] <= 0 for k in keys)
    if overlap:
        out.append(f"- En {overlap} liga(s) el intervalo contra Pinnacle incluye 0: con ~300–380 partidos no se "
                   "puede distinguir al modelo del mercado ahí, pero tampoco hay evidencia de que sea mejor.")
    out.append(f"- {'Elo y Dixon-Coles le ganan al modelo base en todas las ligas' if beat_base else 'El mejor modelo no le gana al base en todas las ligas'}"
               f" (total: Base {comp['total']['sources']['Base']['log_loss']:.4f}, Elo "
               f"{comp['total']['sources']['Elo']['log_loss']:.4f}, Dixon-Coles "
               f"{comp['total']['sources']['Dixon-Coles']['log_loss']:.4f}).")
    eld = comp["total"]["sources"]["Elo"]["log_loss"] - comp["total"]["sources"]["Dixon-Coles"]["log_loss"]
    out.append(f"- Elo − Dixon-Coles en total: {eld:+.4f} de log loss; "
               + ", ".join(f"{name[k]}: {best[k]}" for k in keys) + " es el mejor de los dos por liga.")
    cal = final["calibration"]["bins"]

    def high_gap(s):  # probabilidad media − frecuencia real en los rangos de 60 % o más
        rows = [r for r in cal[s][6:] if r["n"]]
        n = sum(r["n"] for r in rows)
        return sum(r["n"] * (r["prob_media"] - r["frecuencia_real"]) for r in rows) / n, n

    parts = []
    for s in ("Elo", "Dixon-Coles", "Pinnacle"):
        g, n = high_gap(s)
        parts.append(f"{s} {100 * g:+.1f} puntos ({n} probabilidades)")
    out.append("- Calibración: en el rango medio (20 %–60 %) los tres van parejos con la frecuencia real. En las "
               "probabilidades de 60 % o más, probabilidad media − frecuencia real: " + ", ".join(parts)
               + ". Positivo = el modelo se sobreconfía en sus favoritos.")
    out.append("- La diferencia con el mercado es esperable: los modelos solo ven marcadores de ~1–2 temporadas de "
               "la misma liga, sin lesiones, alineaciones, fichajes ni competencias europeas; el cierre de Pinnacle "
               "incorpora todo eso. Sirven como referencia independiente, no para apostar contra el mercado.")
    return out


def write_report() -> None:
    if not (SEL_JSON.exists() and FINAL_JSON.exists()):
        sys.exit("Faltan reports/europe-seleccion.json o reports/europe-final-2024.json.")
    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    final = json.loads(FINAL_JSON.read_text(encoding="utf-8"))
    REPORT_MD.write_text(build_report(sel, final), encoding="utf-8")
    log(f"Reporte: {REPORT_MD}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paso", choices=["seleccion", "final", "reporte"])
    ap.add_argument("--procesos", type=int, default=None, help="procesos en paralelo (por defecto núcleos − 1)")
    ap.add_argument("--repetir", action="store_true", help="final: recalcular aunque ya se haya evaluado")
    args = ap.parse_args()
    if args.paso == "seleccion":
        run_selection(args.procesos)
    elif args.paso == "final":
        run_final(args.procesos, args.repetir)
    else:
        write_report()


if __name__ == "__main__":
    main()
