"""Estudio de viabilidad: partidos de Champions, Europa League y Conference entre
equipos de las cinco ligas europeas. No toca el servicio ni escribe en MySQL.

  python run_uefa.py                          # todo: inventario, selección (si falta), prueba final (si falta), reporte
  python run_uefa.py --seleccion              # solo la selección; si ya existe, la recalcula y verifica que coincida
  python run_uefa.py --prueba-final           # solo la prueba final (exige reports/europa-seleccion.json)
  python run_uefa.py --repetir-prueba-final   # vuelve a correr la prueba final aunque ya exista (con aviso)
  python run_uefa.py --solo-reporte           # solo vuelve a escribir el reporte

Protocolo (acordado antes de ver resultados):
- 2022/23 solo historial; 2023/24 y 2024/25 eligen enfoque y parámetros (menor
  log loss de todos sus partidos juntos, walk-forward por día). La elección se
  guarda en reports/europa-seleccion.json ANTES de la prueba final.
- 2025/26 es la prueba final, una sola vez: lee los parámetros de
  europa-seleccion.json (sin ese archivo se niega a correr) y guarda todo en
  reports/europa-prueba-final.json. Si ese archivo existe no se repite, salvo
  con --repetir-prueba-final.
- 2026/27 no se evalúa. Los 53 partidos que vio el piloto de diciembre de 2026
  quedan en reports/europa-vistos.json y no podrán usarse en una evaluación
  futura. Ningún modelo recibe partidos europeos posteriores a 2025/26.

Escribe además reports/europa-viabilidad.json y reports/europa-viabilidad.md.
"""
import argparse
import itertools
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from sqlalchemy import text

from analisis_model.config import PARAMS_EUROPE_FILE
from analisis_model.db import get_engine
from analisis_model.europe import LEAGUES
from analisis_model.extra_markets import CAL_MAX_GAP, CAL_MIN_N, CAL_Z, calibration, calibration_problems
from analisis_model.uefa import (
    COMPETITIONS, JointDixonColes, LeagueAdjust, add_result, elo_path, league_ratings, load_uefa, offsets,
    ours_finished, probs_1x2, walk_forward,
)
from run_evaluation import BOOT, _json_default, bootstrap, brier, losses, params_hash, probs, y_index

REPORTS = PARAMS_EUROPE_FILE.parent
OUT_JSON = REPORTS / "europa-viabilidad.json"
OUT_MD = REPORTS / "europa-viabilidad.md"
SELECTION_FILE = REPORTS / "europa-seleccion.json"
FINAL_FILE = REPORTS / "europa-prueba-final.json"
SEEN_FILE = REPORTS / "europa-vistos.json"

HISTORY_SEASON, SELECTION_SEASONS, TEST_SEASON = 2022, (2023, 2024), 2025
NEEDED = (HISTORY_SEASON, *SELECTION_SEASONS)
# El piloto exploratorio (ya hecho, 2026-12-12) vio los partidos de 2026/27 hasta
# esta fecha. Solo sirve para listarlos en europa-vistos.json: no se evalúan.
PILOT_SEASON, PILOT_UNTIL, PILOT_N = 2026, "2026-12-12", 53
REEVALUATION = "mayo de 2027"
MIN_TEST = 100

# Partidos de la fase principal (sin previas) según el formato de cada torneo:
# 32 equipos en grupos hasta 2023/24, fase de liga de 36 desde 2024/25.
EXPECTED_MAIN = {(c, s): (189 if c != 848 else 153) if s >= 2024 else (125 if c == 2 else 141)
                 for c in COMPETITIONS for s in (2022, 2023, 2024, 2025)}

GRIDS = {
    "ajuste": {"mode": ["unica", "separada"], "xi": [0.0, 0.001, 0.002], "ridge": [5.0, 20.0, 60.0]},
    "conjunto": {"xi": [0.002, 0.003], "ridge": [5.0, 10.0], "league_ridge": [5.0, 20.0, 60.0], "euro_weight": [1.0, 2.0]},
    "elo": {"k_euro": [20.0, 40.0], "k_league": [0.0, 5.0, 10.0, 20.0]},
}
# Valores que usó el piloto (el centro de cada rejilla). Ya no deciden nada; las pruebas los usan.
A_PRIORI = {
    "ajuste": {"mode": "unica", "xi": 0.001, "ridge": 20.0},
    "conjunto": {"xi": 0.003, "ridge": 5.0, "league_ridge": 20.0, "euro_weight": 1.0},
    "elo": {"k_euro": 20.0, "k_league": 10.0},
}
REFS = [{"kind": "naive"}, {"kind": "freq"}]
PROBS = ["p_home", "p_draw", "p_away"]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def label(season: int) -> str:
    return f"{season}/{(season + 1) % 100:02d}"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, obj) -> None:
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=_json_default), encoding="utf-8")


# --------------------------------------------------------------- inventario
def db_extras() -> dict:
    """Ids de partidos con estadísticas, momios guardados por competición y
    cuántos partidos europeos ya tienen momio."""
    comps = ", ".join(map(str, COMPETITIONS))
    with get_engine().connect() as c:
        stats = {int(r[0]) for r in c.execute(text("SELECT DISTINCT fixture_id FROM fixture_team_stats"))}
        odds = [dict(r._mapping) for r in c.execute(text("""
            SELECT c.api_football_id AS league, c.name, COUNT(DISTINCT o.fixture_id) AS fixtures, COUNT(*) AS snapshots,
                   DATE_FORMAT(MIN(o.captured_at), '%Y-%m-%d') AS desde, DATE_FORMAT(MAX(o.captured_at), '%Y-%m-%d') AS hasta
            FROM odds_snapshots o JOIN fixtures f ON f.id = o.fixture_id JOIN competitions c ON c.id = f.competition_id
            GROUP BY c.api_football_id, c.name ORDER BY c.api_football_id"""))]
        euro_odds = [dict(r._mapping) for r in c.execute(text(f"""
            SELECT f.id AS fixture_id, c.api_football_id AS league, COUNT(*) AS snapshots
            FROM odds_snapshots o JOIN fixtures f ON f.id = o.fixture_id JOIN competitions c ON c.id = f.competition_id
            WHERE c.api_football_id IN ({comps}) GROUP BY f.id, c.api_football_id"""))]
        raw = [r[0] for r in c.execute(text("SELECT DISTINCT endpoint FROM api_raw_responses WHERE endpoint LIKE '%odds%'"))]
        last = c.execute(text("SELECT DATE_FORMAT(MAX(captured_at), '%Y-%m-%d %H:%i') FROM odds_snapshots")).scalar()
    return {"stats": stats, "odds": odds, "euro_odds": euro_odds, "odds_endpoints": sorted(raw), "odds_last": last}


def inventory(eu: pd.DataFrame, stats: set) -> dict:
    e = eu.assign(ours=eu["home_league"].notna() & eu["away_league"].notna(), done=eu["fixture_id"].isin(add_result(eu)["fixture_id"]),
                  stats=eu["fixture_id"].isin(stats))
    e["cross"] = e["ours"] & (e["home_league"] != e["away_league"])
    rows = []
    for (c, s, ph), g in e.groupby(["competition_api_id", "season", "phase"]):
        rows.append({"competition": int(c), "season": int(s), "phase": ph, "stored": len(g), "done": int(g["done"].sum()),
                     "ours": int(g["ours"].sum()), "ours_done": int((g["ours"] & g["done"]).sum()),
                     "cross_done": int((g["cross"] & g["done"]).sum()),
                     "with_others": int((~g["ours"]).sum()), "with_stats": int(g["stats"].sum())})
    main = e[(e["phase"] != "previas") & e["done"]].groupby(["competition_api_id", "season"]).size()
    complete = [{"competition": c, "season": s, "main_expected": n, "main_stored": int(main.get((c, s), 0))}
                for (c, s), n in sorted(EXPECTED_MAIN.items())]
    # ¿Están todos los partidos de fase de liga de nuestros equipos en 2025/26?
    t = e[(e["season"] == TEST_SEASON) & (e["phase"] == "grupos")]
    sides = pd.concat([t[["competition_api_id", f"{x}_id", f"{x}_league"]].set_axis(["c", "team", "lg"], axis=1) for x in ("home", "away")])
    per = sides.dropna().groupby(["c", "team"]).size().reset_index(name="n")
    per["need"] = np.where(per["c"] == 848, 6, 8)
    return {"rows": rows, "complete": complete,
            "test_teams": len(per), "test_teams_ok": int((per["n"] == per["need"]).sum())}


def missing_seasons(inv: dict, seasons) -> list[dict]:
    """Torneos-temporada a los que les falta más del 5 % de la fase principal."""
    return [r for r in inv["complete"] if r["season"] in seasons and r["main_stored"] < 0.95 * r["main_expected"]]


def request_cost(missing: list[dict]) -> dict:
    """Peticiones de la ingesta del backend: GET /leagues una vez por torneo
    (caché de 24 h) y GET /fixtures una vez por torneo y temporada."""
    lg = len({m["competition"] for m in missing})
    return {"leagues": lg, "fixtures": len(missing), "total": lg + len(missing)}


def model_data(dom, eu, dc_params) -> pd.DataFrame:
    """Partidos europeos terminados entre nuestros equipos HASTA 2025/26, con los
    ratings de liga previos a cada uno. 2026/27 no entra a ningún modelo."""
    done = ours_finished(eu)
    done = done[done["season"] <= TEST_SEASON].reset_index(drop=True)
    euro = pd.concat([done, league_ratings(dom, done, dc_params)], axis=1).dropna(subset=["n_league"]).reset_index(drop=True)
    euro["neutral"] = euro["neutral"].astype(bool)
    return euro


def upto(df: pd.DataFrame, season: int) -> pd.DataFrame:
    return df[df["season"] <= season].reset_index(drop=True)


# ------------------------------------------------------------ partidos vistos
def seen_matches(eu: pd.DataFrame) -> pd.DataFrame:
    """Los partidos de 2026/27 que usó el piloto: terminados, entre nuestros
    equipos y hasta PILOT_UNTIL. Solo se listan; no se predicen."""
    done = ours_finished(eu)
    return done[(done["season"] == PILOT_SEASON) & (done["date"] <= pd.Timestamp(PILOT_UNTIL))].reset_index(drop=True)


def _int(x):
    return None if x is None or pd.isna(x) else int(x)


def record_seen(eu: pd.DataFrame, pilot: dict | None) -> dict:
    """Escribe europa-vistos.json la primera vez; después solo verifica que la
    lista no cambió (nunca la reescribe)."""
    s = seen_matches(eu)
    ids = sorted(int(x) for x in s["fixture_id"])
    if SEEN_FILE.exists():
        prev = read_json(SEEN_FILE)
        if sorted(prev["fixture_ids"]) != ids:
            raise SystemExit(f"ALTO: los partidos del piloto en MySQL ya no coinciden con {SEEN_FILE.name} "
                             f"({len(ids)} contra {len(prev['fixture_ids'])}). Revisa antes de seguir.")
        return prev
    if len(ids) != PILOT_N:
        raise SystemExit(f"ALTO: esperaba {PILOT_N} partidos del piloto 2026/27 y hay {len(ids)}. Revisa antes de seguir.")
    out = {"created_at": time.strftime("%Y-%m-%d %H:%M:%S"), "season": label(PILOT_SEASON), "until": PILOT_UNTIL,
           "n": len(ids), "from": str(s["date"].min().date()), "to": str(s["date"].max().date()),
           "rule": ("Partidos de 2026/27 que ya vio el piloto exploratorio de diciembre de 2026. No pueden usarse en ninguna "
                    f"evaluación futura. Si la prueba final 2025/26 no concluye, en {REEVALUATION} se evaluarán solo los partidos de "
                    "2026/27 que NO estén en esta lista, con el mismo enfoque y los mismos parámetros de europa-seleccion.json, "
                    "sin volver a elegir."),
           "fixture_ids": ids,
           "id_note": "fixture_ids = fixtures.id de MySQL (no el id de API-Football, que va en cada partido)",
           "matches": [{"fixture_id": int(r.fixture_id), "api_fixture_id": _int(getattr(r, "api_fixture_id", None)), "date": str(r.date.date()), "home": r.home_name, "away": r.away_name}
                       for r in s.itertuples()],
           "pilot": pilot}
    write_json(SEEN_FILE, out)
    log(f"{SEEN_FILE.name}: {len(ids)} partidos de 2026/27 marcados como vistos.")
    return out


# --------------------------------------------------------------- evaluación
_DATA = None


def _init(dom, euro):
    global _DATA
    _DATA = (dom, euro)


def _task(a):
    return walk_forward(a[0], *_DATA, a[1])


def run_all(dom, euro, specs: list[dict], seasons, workers: int) -> list[pd.DataFrame]:
    tasks = [(s, y) for s in specs for y in seasons]
    if workers == 1:
        _init(dom, euro)
        res = list(map(_task, tasks))
    else:
        with ProcessPoolExecutor(workers, initializer=_init, initargs=(dom, euro)) as ex:
            res = list(ex.map(_task, tasks))
    k = len(seasons)
    return [pd.concat(res[i * k : (i + 1) * k], ignore_index=True) for i in range(len(specs))]


def metrics(pred: pd.DataFrame) -> dict:
    p, y = probs(pred), y_index(pred["result"])
    cal = calibration(p, np.eye(3)[y])
    return {"n": len(y), "log_loss": float(losses(p, y).mean()), "brier": float(brier(p, y).mean()),
            "calibration": cal, "calibration_problems": calibration_problems(cal), "calibration_ok": not calibration_problems(cal)}


def compare(a: pd.DataFrame, b: pd.DataFrame) -> dict:
    """Diferencia pareada partido por partido (a − b) con IC 95 % por bootstrap."""
    if not (a["fixture_id"].to_numpy() == b["fixture_id"].to_numpy()).all():
        raise RuntimeError("Las predicciones no están alineadas.")
    y = y_index(a["result"])
    return {"log_loss": bootstrap(losses(probs(a), y) - losses(probs(b), y)),
            "brier": bootstrap(brier(probs(a), y) - brier(probs(b), y))}


def evaluate(dom, euro, specs: list[dict], seasons, workers) -> tuple[dict, list[pd.DataFrame]]:
    """Cada enfoque de `specs` y las dos referencias en los mismos partidos."""
    preds = run_all(dom, euro, specs + REFS, seasons, workers)
    naive, freq = preds[-2:]
    cross = (naive["home_league"] != naive["away_league"]).to_numpy()
    out = {"n": len(naive), "n_cross": int(cross.sum()), "from": str(naive["date"].min().date()),
           "to": str(naive["date"].max().date()), "models": {}}
    for s, p in zip(specs + REFS, preds):
        m = {**metrics(p), "params": s.get("params", {})}
        if s["kind"] != "naive":
            m["vs_naive"] = compare(p, naive)
            m["vs_naive_cross"] = compare(p[cross], naive[cross])
        if s["kind"] != "freq":
            m["vs_freq"] = compare(p, freq)
        out["models"][s["kind"]] = m
    return out, preds


def grid(kind: str) -> list[dict]:
    g = GRIDS[kind]
    return [{"kind": kind, "params": dict(zip(g, v))} for v in itertools.product(*g.values())]


def select(dom, euro, workers) -> dict:
    """Elige con 2023/24 y 2024/25. Rechaza datos de 2025/26 o posteriores."""
    if euro["season"].max() > SELECTION_SEASONS[-1] or dom["season"].max() > SELECTION_SEASONS[-1]:
        raise RuntimeError("La selección recibió partidos posteriores a 2024/25.")
    specs = [s for k in GRIDS for s in grid(k)]
    preds = run_all(dom, euro, specs, SELECTION_SEASONS, workers)
    table = [{**s, "log_loss": metrics(p)["log_loss"], "brier": metrics(p)["brier"]} for s, p in zip(specs, preds)]
    best = {k: min((r for r in table if r["kind"] == k), key=lambda r: r["log_loss"]) for k in GRIDS}
    chosen = min(best.values(), key=lambda r: r["log_loss"])
    detail, _ = evaluate(dom, euro, [{"kind": k, "params": best[k]["params"]} for k in GRIDS], SELECTION_SEASONS, workers)
    frozen = {"kind": chosen["kind"], "params": chosen["params"]}
    return {"kind": chosen["kind"], "params": chosen["params"], "hash": params_hash(frozen),
            "best_per_kind": {k: best[k]["params"] for k in GRIDS},
            "criterion": "menor log loss de todos los partidos de 2023/24 y 2024/25 juntos, walk-forward por día",
            "history_season": label(HISTORY_SEASON), "selection_seasons": [label(s) for s in SELECTION_SEASONS],
            "n_specs": len(specs), "table": table, "detail": detail}


def same_choice(a: dict, b: dict) -> bool:
    return a["kind"] == b["kind"] and a["params"] == b["params"]


def run_selection(dom, euro, workers) -> dict:
    """Escribe europa-seleccion.json si no existe. Si existe, recalcula y
    verifica que da lo mismo; nunca la reemplaza."""
    log(f"Selección con {', '.join(label(s) for s in SELECTION_SEASONS)} ({sum(len(grid(k)) for k in GRIDS)} combinaciones)…")
    sel = select(upto(dom, SELECTION_SEASONS[-1]), upto(euro, SELECTION_SEASONS[-1]), workers)
    if SELECTION_FILE.exists():
        old = read_json(SELECTION_FILE)
        if not same_choice(old, sel):
            raise SystemExit(f"ALTO: la selección recalculada ({sel['kind']} {sel['params']}) no coincide con la guardada "
                             f"({old['kind']} {old['params']}). No se reemplaza {SELECTION_FILE.name}.")
        log(f"La selección recalculada coincide con la guardada el {old['created_at']}: {old['kind']} {old['params']}.")
        return old
    sel = {"created_at": time.strftime("%Y-%m-%d %H:%M:%S"), **sel}
    write_json(SELECTION_FILE, sel)
    log(f"Elegido: {sel['kind']} {sel['params']}. Guardado en {SELECTION_FILE.name} a las {sel['created_at']}.")
    return sel


def load_selection() -> dict:
    if not SELECTION_FILE.exists():
        raise SystemExit(f"No existe {SELECTION_FILE.relative_to(REPORTS.parent)}: la prueba final no corre sin una selección "
                         "hecha antes. Corre primero: python run_uefa.py --seleccion")
    sel = read_json(SELECTION_FILE)
    if params_hash({"kind": sel["kind"], "params": sel["params"]}) != sel["hash"]:
        raise SystemExit(f"ALTO: los parámetros de {SELECTION_FILE.name} cambiaron después de la selección (no coincide el hash).")
    return sel


def decision(chosen: dict) -> dict:
    """Regla acordada antes de ver resultados, en log loss contra la ingenua:
    PASA si el IC 95 % queda completamente por debajo de 0 y la calibración no
    tiene desviaciones grandes; REPRUEBA si queda completamente por encima de 0;
    NO CONCLUYE si cruza el 0. (Por debajo de 0 pero con desviaciones grandes de
    calibración no es PASA: se marca NO CONCLUYE, con ese motivo.)"""
    d = chosen["vs_naive"]["log_loss"]
    if d["high"] < 0 and chosen["calibration_ok"]:
        out, why = "PASA", "el intervalo queda completamente por debajo de 0 y la calibración no tiene desviaciones grandes"
    elif d["low"] > 0:
        out, why = "REPRUEBA", "el intervalo queda completamente por encima de 0"
    elif d["high"] < 0:
        out, why = "NO CONCLUYE", "el intervalo queda por debajo de 0, pero la calibración tiene desviaciones grandes"
    else:
        out, why = "NO CONCLUYE", "el intervalo cruza el 0"
    return {"decision": out, "reason": why, "ci": d, "calibration_ok": chosen["calibration_ok"],
            # informativos, no son parte de la regla
            "beats_freq": bool(chosen["vs_freq"]["log_loss"]["high"] < 0), "conclusive_n": chosen["n"] >= MIN_TEST}


def final_test(dom, euro, sel: dict, workers) -> dict:
    """La prueba final: SOLO el enfoque elegido, con los parámetros leídos de
    europa-seleccion.json, contra las dos referencias, en 2025/26."""
    if euro["season"].max() > TEST_SEASON or dom["season"].max() > TEST_SEASON:
        raise RuntimeError("La prueba final recibió partidos posteriores a 2025/26.")
    spec = {"kind": sel["kind"], "params": sel["params"]}
    ev, preds = evaluate(dom, euro, [spec], [TEST_SEASON], workers)
    chosen, naive, freq = preds
    keep = ["fixture_id", "date", "round", "phase", "neutral", "home_name", "away_name", "home_league", "away_league",
            "home_goals", "away_goals", "result"]
    rows = chosen[keep].copy()
    rows["date"] = rows["date"].dt.strftime("%Y-%m-%d")
    for name, p in (("modelo", chosen), ("ingenua", naive), ("frecuencia", freq)):
        for c in PROBS:
            rows[f"{name}_{c}"] = p[c].to_numpy()
    return {"created_at": time.strftime("%Y-%m-%d %H:%M:%S"), "season": label(TEST_SEASON),
            "selection": {"created_at": sel["created_at"], "kind": sel["kind"], "params": sel["params"], "hash": sel["hash"]},
            "rule": decision.__doc__.strip(), "bootstrap": BOOT,
            "calibration_rule": {"min_n": CAL_MIN_N, "max_gap": CAL_MAX_GAP, "z": CAL_Z},
            **ev, "decision": decision(ev["models"][sel["kind"]]), "predictions": rows.to_dict("records")}


def run_final(dom, euro, workers, repeat: bool) -> dict:
    sel = load_selection()  # antes que nada: sin selección no hay prueba
    if FINAL_FILE.exists():
        if not repeat:
            raise SystemExit(f"La prueba final ya se corrió ({FINAL_FILE.relative_to(REPORTS.parent)}). Solo se hace una vez. "
                             "Para repetirla a propósito: python run_uefa.py --repetir-prueba-final")
        log("AVISO: se repite la prueba final. Repetirla no la vuelve más válida: el primer resultado es el que cuenta "
            f"({read_json(FINAL_FILE)['created_at']}).")
    log(f"Prueba final {label(TEST_SEASON)} con {sel['kind']} {sel['params']} (elegido el {sel['created_at']})…")
    res = final_test(upto(dom, TEST_SEASON), upto(euro, TEST_SEASON), sel, workers)
    if repeat and FINAL_FILE.exists():
        res["repeated_from"] = read_json(FINAL_FILE)["created_at"]
    write_json(FINAL_FILE, res)
    d = res["decision"]
    log(f"Decisión: {d['decision']} ({d['reason']}). Guardado en {FINAL_FILE.name}.")
    return res


# ------------------------------------------------------------- descripciones
def power(euro: pd.DataFrame, sigmas=(0.05, 0.10, 0.15, 0.20, 0.30), mult=(1, 2, 3, 5), draws=300, seed=2025) -> dict:
    """¿Cuántos partidos harían falta para ganarle a la ingenua? Toma el
    calendario de la prueba final y los ratings de liga previos (NO sus
    resultados), sortea fuerzas por liga s ~ N(0, σ), simula los partidos y mide
    cuántas veces un modelo que conociera s EXACTA cumpliría el criterio. Es el
    mejor caso posible: el modelo real tiene que estimar s."""
    e = euro[euro["season"] == TEST_SEASON]
    o1, o2 = offsets(e)
    rho, ids = e["rho"].to_numpy(), list(LEAGUES)
    hi, ai = (e[c].map({lg: i for i, lg in enumerate(ids)}).to_numpy() for c in ("home_league", "away_league"))
    Q = np.array([probs_1x2(*v) for v in zip(np.exp(o1), np.exp(o2), rho)])
    rng, rows = np.random.default_rng(seed), []
    for sd in sigmas:
        wins, gains = {m: [] for m in mult}, []
        for _ in range(draws):
            s = rng.normal(0, sd, len(ids))
            g = s[hi] - s[ai]
            P = np.array([probs_1x2(*v) for v in zip(np.exp(o1 + g), np.exp(o2 - g), rho)])
            D = np.log(Q) - np.log(P)  # log loss modelo − ingenua según el resultado
            gains.append((P * D).sum(axis=1).mean())
            for m in mult:
                y = (rng.random((m, len(e), 1)) > P.cumsum(axis=1)[None, :, :2]).sum(axis=2)
                d = D[np.arange(len(e))[None, :], y].ravel()
                wins[m].append(d.mean() + 1.96 * d.std(ddof=1) / np.sqrt(d.size) < 0)
        rows.append({"sigma": sd, "gain": float(np.mean(gains)), "power": {str(m * len(e)): float(np.mean(w)) for m, w in wins.items()}})
    return {"n": len(e), "rows": rows}


def league_strength(dom, euro, params: dict, as_of) -> dict:
    h, d = euro[euro["date"] < as_of], dom[dom["date"] < as_of]
    a = LeagueAdjust(**{**params["ajuste"], "mode": "unica"}).fit(d, h, as_of)
    b = JointDixonColes(**params["conjunto"]).fit(d, h, as_of)
    *_, L = elo_path(d, h, **params["elo"])
    sa = a.strengths()
    sb = b.strengths().set_index("league")["s"]
    lm = np.mean(list(L.values()))
    cross = h[h["home_league"] != h["away_league"]]
    base = float(h["home"].iloc[-50:].mean())
    rows = []
    for r in sa.itertuples():
        mu = float(h["mu"].iloc[-50:].mean() + a.theta[0] + base / 2)
        p = probs_1x2(np.exp(mu + r.s), np.exp(mu - r.s), float(h["rho"].iloc[-50:].mean()))
        rows.append({"league": int(r.league), "n": int(((cross["home_league"] == r.league) | (cross["away_league"] == r.league)).sum()),
                     "s": r.s, "low": r.s - 1.96 * r.se, "high": r.s + 1.96 * r.se, "joint": float(sb[r.league]),
                     "elo": float(L[r.league] - lm), "p_win": p[0], "p_draw": p[1], "p_loss": p[2]})
    return {"as_of": str(pd.Timestamp(as_of).date()), "n": a.n, "n_cross": len(cross), "home_domestic": base,
            "home_delta": float(a.theta[1]), "home_delta_se": float(np.sqrt(a.cov[1, 1])), "rows": sorted(rows, key=lambda r: -r["s"])}


def summary(sel: dict | None, final: dict | None) -> tuple[dict | None, dict | None]:
    """Lo que el reporte necesita de los dos archivos, sin las tablas grandes."""
    s = None if sel is None else {k: v for k, v in sel.items() if k != "table"}
    f = None if final is None else {k: v for k, v in final.items() if k != "predictions"}
    return s, f


# ------------------------------------------------------------------ proceso
def study(dom, eu, extras: dict, dc_params: dict, workers: int, seleccion: bool = False, prueba_final: bool = False,
          repetir: bool = False, prev_pilot: dict | None = None) -> dict | None:
    """Inventario → partidos vistos → selección (si falta) → prueba final (si
    falta) → descripciones. Devuelve lo que va a europa-viabilidad.json, o None
    si solo se pidió la selección."""
    t0 = time.time()
    if (prueba_final or repetir) and not SELECTION_FILE.exists():
        load_selection()  # se niega y explica antes de calcular nada
    inv = inventory(eu, extras["stats"])
    missing = missing_seasons(inv, NEEDED)
    seen = record_seen(eu, prev_pilot)
    if missing:
        raise SystemExit(f"ALTO: faltan partidos europeos para la selección: {missing}. Completa los datos desde el backend.")
    log("Ratings de liga antes de cada partido europeo (hasta 2025/26)…")
    euro = model_data(dom, eu, dc_params)
    dom = upto(dom, TEST_SEASON)

    if seleccion or not SELECTION_FILE.exists():
        run_selection(dom, euro, workers)
    if seleccion:
        return None
    sel = load_selection()  # la prueba final lee los parámetros del archivo, no de memoria
    if prueba_final or repetir or not FINAL_FILE.exists():
        final = run_final(dom, euro, workers, repetir)
    else:
        final = read_json(FINAL_FILE)
        log(f"La prueba final ya existe ({FINAL_FILE.name}, {final['created_at']}): no se repite.")

    log("Fuerza de cada liga y cálculo de potencia…")
    s_sum, f_sum = summary(sel, final)
    return {"generated_at": time.strftime("%Y-%m-%d %H:%M"), "inventory": inv, "odds": extras["odds"],
            "euro_odds": extras["euro_odds"], "odds_endpoints": extras["odds_endpoints"], "odds_last": extras["odds_last"],
            "missing": missing, "power": power(euro), "selection": s_sum, "final": f_sum,
            "seen": {k: v for k, v in seen.items() if k not in ("matches", "fixture_ids")},
            "strength": league_strength(dom, euro, sel["best_per_kind"], euro["date"].max() + pd.Timedelta(days=1)),
            "status": "evaluado", "seconds": round(time.time() - t0)}


def main() -> None:
    from uefa_report import build_report

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seleccion", action="store_true", help="solo la selección (o su verificación si ya existe)")
    ap.add_argument("--prueba-final", action="store_true", help="solo la prueba final; exige europa-seleccion.json")
    ap.add_argument("--repetir-prueba-final", action="store_true", help="repite la prueba final aunque ya exista")
    ap.add_argument("--solo-reporte", action="store_true")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()
    t0 = time.time()
    if not a.solo_reporte:
        if (a.prueba_final or a.repetir_prueba_final) and not SELECTION_FILE.exists():
            load_selection()
        if a.prueba_final and not a.repetir_prueba_final and FINAL_FILE.exists():
            raise SystemExit(f"La prueba final ya se corrió ({FINAL_FILE.relative_to(REPORTS.parent)}). Solo se hace una vez. "
                             "Para repetirla a propósito: python run_uefa.py --repetir-prueba-final")
        prev = read_json(OUT_JSON) if OUT_JSON.exists() else {}
        pilot = prev.get("pilot") or (read_json(SEEN_FILE).get("pilot") if SEEN_FILE.exists() else None)
        log("Leyendo MySQL (solo lectura)…")
        dom, eu = load_uefa()
        dc = json.loads(PARAMS_EUROPE_FILE.read_text(encoding="utf-8"))["dixon_coles"]
        res = study(dom, eu, db_extras(), dc, a.workers, a.seleccion, a.prueba_final, a.repetir_prueba_final, pilot)
        if res is None:
            log(f"Listo en {time.time() - t0:.0f} s.")
            return
        res["seconds"] = round(time.time() - t0)
        write_json(OUT_JSON, res)
    if not OUT_JSON.exists():
        raise SystemExit("No hay resultados guardados; corre python run_uefa.py")
    OUT_MD.write_text(build_report(read_json(OUT_JSON)), encoding="utf-8")
    log(f"{OUT_MD.relative_to(REPORTS.parent)} listo en {time.time() - t0:.0f} s.")


if __name__ == "__main__":
    main()
