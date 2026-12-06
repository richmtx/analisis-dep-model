"""Datos de la página «Desempeño del modelo»: reports/desempeno.json.

  python run_desempeno.py              # usa las predicciones ya hechas; regenera solo las que faltan
  python run_desempeno.py --regenerar  # vuelve a hacer las predicciones que no están en otros reportes

No elige parámetros ni crea modelos: usa los parámetros que ya usa el servicio
(reports/params.json en Liga MX, reports/params-europe.json en Europa) y el
mismo walk-forward por día (evaluation.walk_forward: cada partido se predice
solo con partidos de días anteriores).

Predicciones 1X2 por partido:
- Guardadas por otros scripts (se leen tal cual):
  Liga MX 2024 (reports/predictions-2024-v1.csv, run_backtest.py),
  Europa 2023 (reports/europe-predictions-seleccion.csv, run_europe.py seleccion)
  y Europa 2024 (reports/europe-predictions-2024.csv, run_europe.py final).
- Regeneradas aquí con el código existente y los mismos parámetros:
  Liga MX 2023 y 2025, Europa 2025. Se guardan en
  reports/desempeno-predicciones.csv (no se versiona) y se reutilizan.
Antes de escribir el JSON se comparan las métricas de las predicciones
guardadas con los reportes actuales (sección `verificacion`).

«El modelo» es Dixon-Coles: es la probabilidad 1X2 que muestra la interfaz
(dixon_coles de /predictions). Elo va aparte, solo como referencia.

Mercado: Pinnacle al cierre sin margen. Liga MX: data/MEX.csv; Europa:
data/europe/<2324|2425|2526>/. Los partidos sin cuotas de cierre de Pinnacle no
entran a la comparación con el mercado (sí a las métricas del modelo en todos
los partidos). Se excluyen, como siempre, la promoción y los desempates de las
ligas europeas; Liga MX usa todos sus partidos (liguilla incluida).

Mercados nuevos (córners, tiros a puerta, tarjetas, primer tiempo): se copian
de reports/mercados-final-2025.json (run_mercados.py); no se vuelven a evaluar.
"""
import argparse
import json
import math
import sys
import time
import warnings
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from analisis_model.config import PARAMS_EUROPE_FILE, PARAMS_FILE, PARAMS_V1_FILE, europe_model_version, model_version
from analisis_model.data import LIGA_MX_API_ID, LOCAL_TZ, load_matches, load_teams
from analisis_model.europe import (
    LEAGUES,
    SEASON_DIRS,
    load_europe_team_table,
    load_league,
    load_league_odds,
    map_league_teams,
    pair_with_mysql,
    team_map_for,
)
from analisis_model.evaluation import calibration_table
from analisis_model.extra_markets import MARKETS
from analisis_model.market import MarketIndex, load_odds, load_team_map
from analisis_model.parallel import run_league_tasks, run_specs
from run_evaluation import BOOT, SEED, bootstrap, brier, losses, y_index

# Los CSV de 2025/26 traen muchas columnas de casas de apuestas; pandas avisa
# de un DataFrame fragmentado al agregar columnas. No afecta el resultado.
warnings.filterwarnings("ignore", category=pd.errors.PerformanceWarning)

REPORTS = PARAMS_FILE.parent
OUT_JSON = REPORTS / "desempeno.json"
PRED_CSV = REPORTS / "desempeno-predicciones.csv"
LMX_SAVED = REPORTS / "predictions-2024-v1.csv"
EU_SAVED = {2023: REPORTS / "europe-predictions-seleccion.csv", 2024: REPORTS / "europe-predictions-2024.csv"}
EU_FINAL_JSON = REPORTS / "europe-final-2024.json"
EU_SEL_JSON = REPORTS / "europe-seleccion.json"
MERCADOS_JSON = REPORTS / "mercados-final-2025.json"

SEASONS = (2023, 2024, 2025)
FINAL_SEASON = 2025
EU_HISTORY_SEASON = 2022  # igual que run_europe.py
EU_SEASON_DIRS = {**SEASON_DIRS, 2025: "2526"}
LEAGUE_IDS = (LIGA_MX_API_ID, *LEAGUES)
LEAGUE_NAMES = {LIGA_MX_API_ID: "Liga MX", **{k: v["name"] for k, v in LEAGUES.items()}}

# Grupos de desacuerdo: mayor diferencia, en puntos porcentuales, entre modelo
# y mercado en local, empate o visitante. [desde, hasta).
DISAGREEMENT_GROUPS = (
    ("menos_de_5", "Menos de 5 puntos", 0.0, 5.0),
    ("5_a_10", "De 5 a 10 puntos", 5.0, 10.0),
    ("10_a_15", "De 10 a 15 puntos", 10.0, 15.0),
    ("mas_de_15", "Más de 15 puntos", 15.0, None),
)

# Valores de los reportes actuales que deben reproducirse (Liga MX no tiene JSON).
LMX_REPORTED = {
    # reports/market-2024.md (340 partidos con Pinnacle; compare_market.py)
    (2024, "dc_market_set"): {"n": 340, "log_loss": 0.9820, "brier": 0.5834},
    (2024, "pin"): {"n": 340, "log_loss": 0.9606, "brier": 0.5700},
    # reports/backtest-2024.md: «En la temporada 2023 (usada para elegir parámetros) el log loss fue
    # Dixon-Coles 1.0206 y Elo 1.0273»
    (2023, "dc_all"): {"log_loss": 1.0206},
    (2023, "elo_all"): {"log_loss": 1.0273},
}

P_COLS = {"dc": ("dc_home", "dc_draw", "dc_away"), "elo": ("elo_home", "elo_draw", "elo_away"),
          "pin": ("pin_home", "pin_draw", "pin_away")}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ============================================================ predicciones
def lmx_params() -> dict:
    p = json.loads(PARAMS_FILE.read_text(encoding="utf-8"))
    v1 = json.loads(PARAMS_V1_FILE.read_text(encoding="utf-8"))
    if p != v1:
        sys.exit("reports/params.json ya no es la versión 1: las predicciones guardadas de 2024 no son del servicio.")
    return p


def lmx_predictions(workers: int | None) -> pd.DataFrame:
    """Liga MX con los parámetros del servicio (versión 1, historial solo
    MySQL, igual que run_backtest.py). 2024 de reports/predictions-2024-v1.csv;
    2023 y 2025 regeneradas."""
    params = lmx_params()
    matches = load_matches()
    specs = [{"kind": "dc", "params": params["dixon_coles"]}, {"kind": "elo", "params": params["elo"]}]
    regen = [s for s in SEASONS if s != 2024]
    log(f"Liga MX: walk-forward de {regen} con {model_version(params)}")
    dc, elo = run_specs(matches, specs, regen, workers)
    new = _merge_models(dc, elo).assign(origen="regenerada")

    saved = pd.read_csv(LMX_SAVED, parse_dates=["date"])
    s_dc = saved[saved["model"] == "Dixon-Coles"].assign(season=2024)
    s_elo = saved[saved["model"] == "Elo"].assign(season=2024)
    old = _merge_models(s_dc, s_elo).assign(origen="guardada: predictions-2024-v1.csv")
    mysql_2024 = set(matches.loc[matches["season"] == 2024, "fixture_id"])
    if set(old["fixture_id"]) != mysql_2024:
        log(f"AVISO: predictions-2024-v1.csv tiene {len(old)} partidos y MySQL {len(mysql_2024)} en 2024.")

    out = pd.concat([old, new], ignore_index=True)
    names = matches.set_index("fixture_id")[["home_name", "away_name"]]
    out = out.join(names, on="fixture_id")
    out["league"] = LIGA_MX_API_ID

    # Pinnacle al cierre con la misma búsqueda del servicio (local, visitante, ±1 día)
    index = MarketIndex(load_odds(), load_team_map(db_teams=load_teams()))
    pin = np.full((len(out), 3), np.nan)
    for j, r in enumerate(out[["home_id", "away_id", "date"]].itertuples(index=False)):
        m = index.lookup(r.home_id, r.away_id, r.date)
        if m is not None:
            pin[j] = (m["home"], m["draw"], m["away"])
    out[list(P_COLS["pin"])] = pin
    return out


def _merge_models(dc: pd.DataFrame, elo: pd.DataFrame) -> pd.DataFrame:
    keep = ["fixture_id", "season", "date", "round", "home_id", "away_id", "home_goals", "away_goals", "result"]
    a = dc[keep + ["p_home", "p_draw", "p_away"]].rename(
        columns={"p_home": "dc_home", "p_draw": "dc_draw", "p_away": "dc_away"})
    b = elo[["fixture_id", "p_home", "p_draw", "p_away"]].rename(
        columns={"p_home": "elo_home", "p_draw": "elo_draw", "p_away": "elo_away"})
    out = a.merge(b, on="fixture_id", how="left", validate="one_to_one")
    out["date"] = pd.to_datetime(out["date"])
    return out


def europe_predictions(workers: int | None) -> pd.DataFrame:
    """Cinco ligas con reports/params-europe.json, solo liga regular. 2023 y
    2024 de los CSV de run_europe.py; 2025 regenerada."""
    params = json.loads(PARAMS_EUROPE_FILE.read_text(encoding="utf-8"))
    table = load_europe_team_table(db_teams=load_teams())
    matches, paired = {}, []
    for lid in LEAGUES:
        reg, _ = load_league(lid)
        reg = reg[reg["season"] >= EU_HISTORY_SEASON].reset_index(drop=True)
        matches[lid] = reg
        odds = map_league_teams(load_league_odds(lid, SEASONS, season_dirs=EU_SEASON_DIRS), team_map_for(table, lid), lid)
        paired.append(pair_with_mysql(odds, reg[reg["season"].isin(SEASONS)]).assign(league=lid))
    paired = pd.concat(paired, ignore_index=True)

    specs = {"dc": {"kind": "dc", "params": params["dixon_coles"]}, "elo": {"kind": "elo", "params": params["elo"]}}
    tasks = [((k, lid), lid, s, FINAL_SEASON) for k, s in specs.items() for lid in LEAGUES]
    log(f"Europa: walk-forward de {FINAL_SEASON} ({len(tasks)} tareas)")
    res = run_league_tasks(matches, tasks, workers)
    dc = pd.concat([res[("dc", l)] for l in LEAGUES], ignore_index=True)
    elo = pd.concat([res[("elo", l)] for l in LEAGUES], ignore_index=True)
    new = _merge_models(dc, elo).merge(dc[["fixture_id", "league"]], on="fixture_id").assign(origen="regenerada")

    parts = []
    for season, path in EU_SAVED.items():
        w = pd.read_csv(path, parse_dates=["date"])
        assert (w["season"] == season).all()
        part = pd.DataFrame({
            "fixture_id": w["fixture_id"], "league": w["league"], "season": w["season"], "date": w["date"],
            "round": w["round"], "home_id": w["home_id"], "away_id": w["away_id"], "home_goals": w["home_goals"],
            "away_goals": w["away_goals"], "result": w["result"],
            **{c: w[f"Dixon-Coles|p_{o}"] for c, o in zip(P_COLS["dc"], ("home", "draw", "away"))},
            **{c: w[f"Elo|p_{o}"] for c, o in zip(P_COLS["elo"], ("home", "draw", "away"))},
            "saved_pin_home": w["pin_home"],
        }).assign(origen=f"guardada: {path.name}")
        parts.append(part)
    out = pd.concat([*parts, new], ignore_index=True)

    pk = paired.set_index("fixture_id")
    for c in (*P_COLS["pin"], "home_name", "away_name"):
        out[c] = pk[c].reindex(out["fixture_id"]).to_numpy()
    # las cuotas de los CSV guardados deben ser las mismas que se emparejan ahora
    chk = out["saved_pin_home"].notna()
    gap = (out.loc[chk, "pin_home"] - out.loc[chk, "saved_pin_home"]).abs().max()
    if not gap < 1e-9:
        sys.exit(f"Las cuotas de Pinnacle emparejadas no coinciden con las guardadas (diferencia {gap}).")
    return out.drop(columns="saved_pin_home")


def build_predictions(workers: int | None) -> pd.DataFrame:
    lmx = lmx_predictions(workers)
    eu = europe_predictions(workers)
    cols = ["league", "season", "fixture_id", "date", "round", "home_id", "away_id", "home_name", "away_name",
            "home_goals", "away_goals", "result", *P_COLS["dc"], *P_COLS["elo"], *P_COLS["pin"], "origen"]
    return pd.concat([lmx[cols], eu[cols]], ignore_index=True)


def excluded_by_round() -> dict:
    """Partidos de promoción o desempate de cada liga europea por temporada
    (Liga MX no excluye ninguno: usa liguilla y repechaje)."""
    out = {LIGA_MX_API_ID: {s: 0 for s in SEASONS}}
    for lid in LEAGUES:
        _, excl = load_league(lid)
        out[lid] = {s: int((excl["season"] == s).sum()) for s in SEASONS}
    return out


# ================================================================ métricas
def _f(x):
    if x is None:
        return None
    x = float(x)
    return None if math.isnan(x) else x


def probs(df: pd.DataFrame, src: str) -> np.ndarray:
    return df[list(P_COLS[src])].to_numpy(float)


def metrics(p: np.ndarray, y: np.ndarray) -> dict:
    if not len(y):
        return {"partidos": 0, "log_loss": None, "brier": None, "acierto": None}
    return {"partidos": int(len(y)), "log_loss": float(losses(p, y).mean()), "brier": float(brier(p, y).mean()),
            "acierto": float((p.argmax(axis=1) == y).mean())}


def ci(d: np.ndarray) -> dict | None:
    if len(d) < 2:
        return None
    b = bootstrap(d)
    return {"media": b["mean"], "desde": b["low"], "hasta": b["high"], "prob_modelo_mejor": b["p_better"]}


def calibration(df: pd.DataFrame, src: str) -> list[dict]:
    if not len(df):
        return []
    t = calibration_table(pd.DataFrame(probs(df, src), columns=["p_home", "p_draw", "p_away"])
                          .assign(result=df["result"].to_numpy()))
    return [{"rango": f"{10 * i}–{10 * (i + 1)} %", "desde": i / 10, "hasta": (i + 1) / 10, "casos": int(r["n"]),
             "prob_media": _f(r["prob_media"]), "frecuencia_real": _f(r["frecuencia_real"])}
            for i, r in t.iterrows()]


def season_role(season: int) -> tuple[str, str]:
    if season == FINAL_SEASON:
        return "prueba_final", ("Prueba final: temporada que no se usó para elegir nada; cada partido se predijo "
                                "solo con partidos de días anteriores.")
    if season == 2023:
        return "seleccion", ("Temporada con la que se eligieron los parámetros: sus números son algo optimistas "
                             "(dentro de muestra).")
    return "prueba", "Evaluada con los parámetros ya fijos (fuera de muestra)."


def block_1x2(g: pd.DataFrame, excluded_round: int) -> dict:
    """Métricas 1X2 de un grupo de partidos (una liga y temporada, o todas)."""
    y_all = y_index(g["result"])
    has_mkt = g[list(P_COLS["pin"])].notna().all(axis=1).to_numpy()
    c = g[has_mkt]
    y = y_index(c["result"])
    pm, pk = probs(c, "dc"), probs(c, "pin")
    return {
        "partidos": int(len(g)),
        "partidos_con_mercado": int(has_mkt.sum()),
        "excluidos": {"promocion_o_desempate": int(excluded_round), "sin_momios_de_cierre": int((~has_mkt).sum())},
        "modelo": metrics(pm, y),
        "mercado": metrics(pk, y),
        "diferencia": {
            "log_loss": ci(losses(pm, y) - losses(pk, y)) if len(y) else None,
            "brier": ci(brier(pm, y) - brier(pk, y)) if len(y) else None,
        },
        "modelo_todos_los_partidos": metrics(probs(g, "dc"), y_all),
        "elo": metrics(probs(c, "elo"), y),
        "calibracion": {"modelo": calibration(c, "dc"), "mercado": calibration(c, "pin")},
    }


def section_1x2(pred: pd.DataFrame, excl: dict, versions: dict) -> dict:
    ligas = {}
    for lid in LEAGUE_IDS:
        L = pred[pred["league"] == lid]
        temporadas = []
        for s in SEASONS:
            g = L[L["season"] == s]
            role, text = season_role(s)
            temporadas.append({"temporada": s, "rol": role, "prueba_final": s == FINAL_SEASON, "rol_texto": text,
                               "origen_predicciones": sorted(g["origen"].unique().tolist()),
                               **block_1x2(g, excl[lid][s])})
        ligas[str(lid)] = {"liga": LEAGUE_NAMES[lid], "api_football_id": lid, "model_version": versions[lid],
                           "temporadas": temporadas}
    total = []
    for s in SEASONS:
        g = pred[pred["season"] == s]
        role, text = season_role(s)
        total.append({"temporada": s, "rol": role, "prueba_final": s == FINAL_SEASON, "rol_texto": text,
                      **block_1x2(g, sum(excl[l][s] for l in LEAGUE_IDS))})
    return {
        "modelo": "Dixon-Coles (la probabilidad 1X2 que muestra la interfaz)",
        "mercado": "Pinnacle al cierre, sin margen",
        "ligas": ligas,
        "todas_las_ligas": {"liga": "Todas", "temporadas": total},
    }


def max_gap_points(g: pd.DataFrame) -> np.ndarray:
    # redondeo: 0.50 − 0.45 da 4.9999… puntos en binario y debe caer en «de 5 a 10»
    return np.round(100 * np.abs(probs(g, "dc") - probs(g, "pin")).max(axis=1), 9)


def disagreement_block(g: pd.DataFrame) -> dict:
    """Partidos con mercado de `g` repartidos por el tamaño del desacuerdo."""
    g = g[g[list(P_COLS["pin"])].notna().all(axis=1)]
    y = y_index(g["result"])
    pm, pk = probs(g, "dc"), probs(g, "pin")
    gap = max_gap_points(g)
    fav_m, fav_k = pm.argmax(axis=1), pk.argmax(axis=1)

    def stats(mask: np.ndarray) -> dict:
        n = int(mask.sum())
        diff = mask & (fav_m != fav_k)
        nd = int(diff.sum())
        return {
            "partidos": n,
            "acierto_modelo": float((fav_m[mask] == y[mask]).mean()) if n else None,
            "acierto_mercado": float((fav_k[mask] == y[mask]).mean()) if n else None,
            "log_loss_modelo": float(losses(pm[mask], y[mask]).mean()) if n else None,
            "log_loss_mercado": float(losses(pk[mask], y[mask]).mean()) if n else None,
            "favorito_distinto": {
                "partidos": nd,
                "tuvo_razon_modelo": int((fav_m[diff] == y[diff]).sum()),
                "tuvo_razon_mercado": int((fav_k[diff] == y[diff]).sum()),
                "ninguno": int(((fav_m[diff] != y[diff]) & (fav_k[diff] != y[diff])).sum()),
            },
        }

    grupos = []
    for gid, label, lo, hi in DISAGREEMENT_GROUPS:
        mask = (gap >= lo) & ((gap < hi) if hi is not None else True)
        grupos.append({"id": gid, "etiqueta": label, "desde": lo, "hasta": hi, **stats(np.asarray(mask))})
    todos = stats(np.ones(len(g), dtype=bool))
    return {"partidos": int(len(g)), "grupos": grupos, "favorito_distinto": todos["favorito_distinto"],
            "desacuerdo_medio_puntos": float(gap.mean()) if len(g) else None}


def section_disagreement(pred: pd.DataFrame) -> dict:
    periods = {"2023-2025": list(SEASONS), str(FINAL_SEASON): [FINAL_SEASON]}
    out = {}
    for key, seasons in periods.items():
        p = pred[pred["season"].isin(seasons)]
        out[key] = {
            "temporadas": seasons,
            "ligas": {str(l): {"liga": LEAGUE_NAMES[l], **disagreement_block(p[p["league"] == l])} for l in LEAGUE_IDS},
            "total": {"liga": "Todas", **disagreement_block(p)},
        }
    return {
        "medida": ("Mayor diferencia, en puntos porcentuales, entre la probabilidad del modelo y la del mercado en "
                   "cualquiera de los tres resultados (local, empate, visitante)."),
        "grupos": [{"id": gid, "etiqueta": label, "desde": lo, "hasta": hi} for gid, label, lo, hi in DISAGREEMENT_GROUPS],
        "nota": ("Solo partidos con momios de cierre de Pinnacle. «Favorito distinto»: el resultado más probable "
                 "del modelo no es el del mercado; se cuenta cuántas veces acertó cada uno (y cuántas ninguno, "
                 "cuando el resultado fue el tercero)."),
        "periodos": out,
    }


# ======================================================== mercados nuevos
def line_label(line: str) -> str:
    if line in ("home", "draw", "away"):
        return {"home": "Local", "draw": "Empate", "away": "Visitante"}[line]
    side = ""
    if line.startswith(("home_", "away_")):
        side, line = ("Local: " if line.startswith("home_") else "Visitante: "), line.split("_", 1)[1]
    _, a, b = line.split("_")
    return f"{side}más de {a}.{b}"


def _diff(d: dict | None) -> dict | None:
    return None if d is None else {"media": d["mean"], "desde": d["low"], "hasta": d["high"]}


def _cal(rows: list[dict]) -> list[dict]:
    return [{"rango": r["bin"].replace("%", "") + " %", "casos": r["n"], "prob_media": r["p_mean"],
             "frecuencia_real": r["freq"]} for r in rows]


def section_markets() -> dict:
    if not MERCADOS_JSON.exists():
        sys.exit("Falta reports/mercados-final-2025.json: corre python run_mercados.py todo.")
    final = json.loads(MERCADOS_JSON.read_text(encoding="utf-8"))
    mercados = []
    for market, info in MARKETS.items():
        ligas = {}
        for lid, L in final["leagues"].items():
            m = L["markets"][market]
            ligas[lid] = {
                "liga": L["name"],
                "aprobado": bool(m["approved"]),
                "motivos": m["reasons"],
                "model_version": m["choice"]["model_version"],
                "partidos": m["n"],
                "log_loss": {"modelo": m["ll_model"], "referencia": m["ll_ref"], "diferencia": _diff(m["ll_diff"])},
                # run_mercados.py no calcula intervalo para el Brier
                "brier": {"modelo": m["brier_model"], "referencia": m["brier_ref"],
                          "diferencia": {"media": m["brier_model"] - m["brier_ref"], "desde": None, "hasta": None}},
                "distribucion": None if m["dist"] is None else {
                    "log_loss_modelo": m["dist"]["ll_model"], "log_loss_referencia": m["dist"]["ll_ref"],
                    "diferencia": _diff(m["dist"]["diff"])},
                "lineas": [{
                    "linea": ln["line"], "etiqueta": line_label(ln["line"]), "frecuencia_real": ln["freq"],
                    "prob_media_modelo": ln["p_model"], "prob_media_referencia": ln["p_ref"],
                    "log_loss_modelo": ln["ll_model"], "log_loss_referencia": ln["ll_ref"],
                    "diferencia_log_loss": _diff(ln["diff"]),
                    "brier_modelo": ln["brier_model"], "brier_referencia": ln["brier_ref"]} for ln in m["lines"]],
                "calibracion": {"modelo": _cal(m["calibration"]), "referencia": _cal(m["calibration_ref"])},
            }
        mercados.append({"id": market, "nombre": info["label"], "ligas": ligas})
    n_ok = sum(l["aprobado"] for m in mercados for l in m["ligas"].values())
    return {
        "fuente": "reports/mercados-final-2025.json (run_mercados.py); no se volvió a evaluar",
        "temporada": final["test_season"],
        "remuestreos_bootstrap": final["boot"],
        "referencia": "Frecuencia histórica de la liga con los partidos anteriores al día del partido.",
        "aprobados": n_ok,
        "combinaciones": sum(len(m["ligas"]) for m in mercados),
        "nota_brier": "La evaluación de mercados no calculó intervalo para el Brier; solo se da la diferencia.",
        "mercados": mercados,
    }


# ============================================================ verificación
def verify(pred: pd.DataFrame) -> list[dict]:
    """Compara las métricas de las predicciones guardadas (y de Liga MX 2023)
    con los reportes actuales."""
    rows = []

    def add(fuente, lid, season, metrica, reportado, calculado, tol):
        d = None if reportado is None or calculado is None else calculado - reportado
        rows.append({"fuente": fuente, "liga": LEAGUE_NAMES.get(lid, lid), "temporada": season, "metrica": metrica,
                     "reporte": reportado, "calculado": calculado, "diferencia": d,
                     "coincide": d is not None and abs(d) <= tol})

    L = pred[pred["league"] == LIGA_MX_API_ID]
    g24 = L[L["season"] == 2024]
    c24 = g24[g24[list(P_COLS["pin"])].notna().all(axis=1)]
    y = y_index(c24["result"])
    src = "reports/market-2024.md"
    add(src, LIGA_MX_API_ID, 2024, "partidos con Pinnacle", 340, len(c24), 0)
    add(src, LIGA_MX_API_ID, 2024, "log loss Dixon-Coles", 0.9820, float(losses(probs(c24, "dc"), y).mean()), 5e-5)
    add(src, LIGA_MX_API_ID, 2024, "Brier Dixon-Coles", 0.5834, float(brier(probs(c24, "dc"), y).mean()), 5e-5)
    add(src, LIGA_MX_API_ID, 2024, "log loss Pinnacle", 0.9606, float(losses(probs(c24, "pin"), y).mean()), 5e-5)
    add(src, LIGA_MX_API_ID, 2024, "Brier Pinnacle", 0.5700, float(brier(probs(c24, "pin"), y).mean()), 5e-5)
    g23 = L[L["season"] == 2023]
    y23 = y_index(g23["result"])
    src = "reports/backtest-2024.md (temporada 2023, regenerada)"
    add(src, LIGA_MX_API_ID, 2023, "log loss Dixon-Coles", 1.0206, float(losses(probs(g23, "dc"), y23).mean()), 5e-5)
    add(src, LIGA_MX_API_ID, 2023, "log loss Elo", 1.0273, float(losses(probs(g23, "elo"), y23).mean()), 5e-5)

    for season, path in ((2024, EU_FINAL_JSON), (2023, EU_SEL_JSON)):
        comp = json.loads(path.read_text(encoding="utf-8"))["comparison"]
        for lid in LEAGUES:
            r = comp[str(lid)]
            g = pred[(pred["league"] == lid) & (pred["season"] == season)]
            yy = y_index(g["result"])
            pm, pk = probs(g, "dc"), probs(g, "pin")
            add(path.name, lid, season, "partidos", r["n"], len(g), 0)
            add(path.name, lid, season, "log loss Dixon-Coles", r["sources"]["Dixon-Coles"]["log_loss"],
                float(losses(pm, yy).mean()), 1e-9)
            add(path.name, lid, season, "log loss Pinnacle", r["sources"]["Pinnacle"]["log_loss"],
                float(losses(pk, yy).mean()), 1e-9)
            add(path.name, lid, season, "Brier Dixon-Coles", r["sources"]["Dixon-Coles"]["brier"],
                float(brier(pm, yy).mean()), 1e-9)
            vs = r["vs"]["Dixon-Coles|Pinnacle"]["log_loss"]
            b = bootstrap(losses(pm, yy) - losses(pk, yy))
            add(path.name, lid, season, "IC 95 % diferencia log loss (desde)", vs["low"], b["low"], 1e-9)
            add(path.name, lid, season, "IC 95 % diferencia log loss (hasta)", vs["high"], b["high"], 1e-9)
    return rows


# ============================================================== definiciones
DEFINITIONS = {
    "log_loss": {
        "titulo": "Log loss",
        "texto": ("Mide qué tan buena fue la probabilidad que se le dio a lo que de verdad pasó. Si el modelo dijo "
                  "60 % y ganó el local, el castigo es pequeño; si dijo 10 % y pasó, el castigo es grande. Se "
                  "promedia por partido. Más bajo es mejor. Decir 1/3 a cada resultado da 1.099; el mercado suele "
                  "quedar alrededor de 0.96."),
    },
    "brier": {
        "titulo": "Brier",
        "texto": ("Error cuadrático de las probabilidades: suma, en los tres resultados, la diferencia al cuadrado "
                  "entre lo que se predijo y lo que pasó (1 si pasó, 0 si no). Va de 0 (perfecto) a 2. Más bajo es "
                  "mejor. Castiga menos que el log loss los errores muy confiados."),
    },
    "acierto": {
        "titulo": "Acierto del lado más probable",
        "texto": ("Porcentaje de partidos en los que el resultado con mayor probabilidad (local, empate o "
                  "visitante) fue el que ocurrió. Es fácil de entender, pero no premia dar probabilidades honestas: "
                  "por eso la medida principal es el log loss."),
    },
    "calibracion": {
        "titulo": "Calibración",
        "texto": ("Se juntan todas las probabilidades en rangos de 10 % (por ejemplo, todas las veces que se dijo "
                  "entre 60 % y 70 %) y se compara la probabilidad media con lo que de verdad pasó. Un modelo bien "
                  "calibrado que dice 65 % acierta cerca del 65 % de esas veces. Los rangos con pocos casos varían "
                  "mucho por azar."),
    },
    "intervalo_de_confianza": {
        "titulo": "Intervalo de confianza (95 %)",
        "texto": ("Rango donde probablemente está la diferencia real entre el modelo y el mercado. Se calcula con "
                  "un bootstrap pareado: se vuelven a sortear los mismos partidos miles de veces y se ve cuánto "
                  "cambia la diferencia. Si todo el intervalo está arriba de 0, el mercado es mejor con claridad; si "
                  "está debajo de 0, el modelo es mejor; si cruza el 0, no hay partidos suficientes para separarlos."),
    },
    "desacuerdo": {
        "titulo": "Desacuerdo con el mercado",
        "texto": ("Para cada partido se compara la probabilidad del modelo con la del mercado en local, empate y "
                  "visitante, y se toma la mayor diferencia en puntos. Ejemplo: modelo 55 / 25 / 20 y mercado "
                  "48 / 27 / 25 dan un desacuerdo de 7 puntos (por el local). Los partidos se agrupan en menos de 5, "
                  "de 5 a 10, de 10 a 15 y más de 15 puntos."),
    },
    "mercado": {
        "titulo": "Mercado",
        "texto": ("Probabilidades implícitas en los momios de Pinnacle al cierre (justo antes del partido), sin el "
                  "margen de la casa. Es la referencia más difícil de superar: resume lo que sabe todo el mercado "
                  "de apuestas."),
    },
    "walk_forward": {
        "titulo": "Predicción sin ver el futuro",
        "texto": ("Cada partido se predijo con un modelo ajustado solo con partidos de días anteriores, igual que "
                  "el servicio en vivo. Los parámetros se eligieron con 2023 y no se cambiaron después."),
    },
    "referencia_historica": {
        "titulo": "Referencia histórica (mercados nuevos)",
        "texto": ("En córners, tiros a puerta, tarjetas y primer tiempo no hay momios para comparar. La referencia "
                  "es la frecuencia histórica de la liga con los partidos anteriores: por ejemplo, si antes hubo más "
                  "de 9.5 córners en el 52 % de los partidos, la referencia dice 52 % para todos. Un mercado se "
                  "aprueba solo si el modelo la supera con claridad."),
    },
}


# ==================================================================== main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--regenerar", action="store_true",
                    help=f"vuelve a hacer las predicciones que no están guardadas en otros reportes ({PRED_CSV.name})")
    ap.add_argument("--procesos", type=int, default=None, help="procesos en paralelo (por defecto núcleos − 1)")
    a = ap.parse_args()
    t0 = time.time()

    if a.regenerar or not PRED_CSV.exists():
        pred = build_predictions(a.procesos)
        pred.to_csv(PRED_CSV, index=False)
        log(f"Escrito {PRED_CSV.name} ({len(pred)} partidos)")
    else:
        pred = pd.read_csv(PRED_CSV, parse_dates=["date"])
        log(f"Predicciones de {PRED_CSV.name} ({len(pred)} partidos); --regenerar para volver a hacerlas")
    pred = pred[pred["season"].isin(SEASONS)].reset_index(drop=True)
    excl = excluded_by_round()

    lmx_v = model_version(lmx_params())
    eu_params = json.loads(PARAMS_EUROPE_FILE.read_text(encoding="utf-8"))
    versions = {LIGA_MX_API_ID: lmx_v, **{lid: europe_model_version(lid, eu_params) for lid in LEAGUES}}

    checks = verify(pred)
    bad = [c for c in checks if not c["coincide"]]
    for c in checks:
        if not c["coincide"]:
            log(f"NO COINCIDE: {c['fuente']} · {c['liga']} {c['temporada']} · {c['metrica']}: "
                f"reporte {c['reporte']} vs calculado {c['calculado']}")
    log(f"Verificación: {len(checks) - len(bad)} de {len(checks)} valores coinciden con los reportes actuales")

    payload = {
        "schema_version": 1,
        "generado": datetime.now(ZoneInfo(LOCAL_TZ)).isoformat(timespec="seconds"),
        "temporadas": list(SEASONS),
        "prueba_final": FINAL_SEASON,
        "notas_temporadas": ("Temporada = año de inicio: en Europa 2025 es 2025/26; en Liga MX 2025 es Apertura 2025 "
                             "y Clausura 2026. 2023 eligió los parámetros; 2025 es la prueba final."),
        "ligas": [{"api_football_id": l, "liga": LEAGUE_NAMES[l], "model_version": versions[l]} for l in LEAGUE_IDS],
        "uno_x_dos": section_1x2(pred, excl, versions),
        "desacuerdo": section_disagreement(pred),
        "mercados_nuevos": section_markets(),
        "definiciones": DEFINITIONS,
        "avisos": [
            ("Pinnacle dejó de publicar momios de cierre en football-data.co.uk a media temporada 2025: Liga MX "
             "tiene cierre hasta octubre de 2025 y las ligas europeas hasta mediados de enero de 2026. La comparación "
             "con el mercado de 2025 usa solo esos partidos; las métricas del modelo en todos los partidos van en "
             "«modelo_todos_los_partidos»."),
            "2023 es la temporada con la que se eligieron los parámetros: sus números son algo optimistas.",
            ("En Liga MX se usan todos los partidos (liguilla y repechaje incluidos); en las ligas europeas se "
             "excluyen la promoción y los desempates, igual que en el servicio."),
        ],
        "metodo": {
            "bootstrap": {"remuestreos": BOOT, "semilla": SEED, "tipo": "pareado por partido, percentiles 2.5 y 97.5"},
            "diferencia": "modelo − mercado por partido (negativo = el modelo es mejor)",
            "calibracion": "las tres probabilidades de cada partido, en rangos de 10 %",
        },
        "verificacion": {"coinciden": len(checks) - len(bad), "total": len(checks), "detalle": checks},
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    log(f"Escrito {OUT_JSON} en {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
