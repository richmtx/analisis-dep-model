"""Estudio de viabilidad: partidos de Champions, Europa League y Conference entre
equipos de las cinco ligas europeas. No toca el servicio ni escribe en MySQL.

  python run_uefa.py                  # todo lo que los datos permitan + reports/europa-viabilidad.md
  python run_uefa.py --solo-reporte   # solo vuelve a escribir el reporte
  python run_uefa.py --repetir-final  # recalcula la prueba final con los MISMOS parámetros congelados

Protocolo:
- 2022/23 historial; 2023/24 y 2024/25 eligen enfoque y parámetros (menor log
  loss de todos sus partidos juntos); 2025/26 es la prueba final, una sola vez.
- Candado: si a 2022/23–2024/25 les faltan partidos europeos no hay selección, y
  sin selección la prueba final NO se evalúa (gastarla con parámetros no elegidos
  la invalidaría). Entonces solo se hace el inventario, el cálculo de potencia
  (que no usa resultados de 2025/26) y un piloto exploratorio en 2026/27 con
  parámetros fijados de antemano (A_PRIORI), que no decide nada.
- Al completar los datos desde el backend, el mismo comando hace selección y
  prueba final.

Escribe reports/europa-viabilidad.json y reports/europa-viabilidad.md.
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
from analisis_model.extra_markets import calibration, calibration_problems
from analisis_model.uefa import (
    COMPETITIONS, PHASES, JointDixonColes, LeagueAdjust, add_result, elo_path, league_ratings, load_uefa, offsets,
    ours_finished, probs_1x2, walk_forward,
)
from run_evaluation import _json_default, bootstrap, brier, losses, params_hash, probs, y_index

REPORTS = PARAMS_EUROPE_FILE.parent
OUT_JSON = REPORTS / "europa-viabilidad.json"
OUT_MD = REPORTS / "europa-viabilidad.md"

HISTORY_SEASON, SELECTION_SEASONS, TEST_SEASON = 2022, (2023, 2024), 2025
NEEDED = (HISTORY_SEASON, *SELECTION_SEASONS)
PILOT_SEASON, PILOT_UNTIL = 2026, "2026-12-12"  # fecha fija: el piloto da siempre lo mismo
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
# Fijados antes de ver cualquier resultado: el centro de cada rejilla.
A_PRIORI = {
    "ajuste": {"mode": "unica", "xi": 0.001, "ridge": 20.0},
    "conjunto": {"xi": 0.003, "ridge": 5.0, "league_ridge": 20.0, "euro_weight": 1.0},
    "elo": {"k_euro": 20.0, "k_league": 10.0},
}
REFS = [{"kind": "naive"}, {"kind": "freq"}]
NAMES = {"ajuste": "(a) Ajuste por liga", "conjunto": "(b) Dixon-Coles conjunto", "elo": "(c) Elo único",
         "naive": "Ref. ingenua", "freq": "Ref. frecuencia"}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def label(season: int) -> str:
    return f"{season}/{(season + 1) % 100:02d}"


# --------------------------------------------------------------- inventario
def db_extras() -> dict:
    """Ids de partidos con estadísticas y momios guardados por competición."""
    with get_engine().connect() as c:
        stats = {int(r[0]) for r in c.execute(text("SELECT DISTINCT fixture_id FROM fixture_team_stats"))}
        odds = [dict(r._mapping) for r in c.execute(text("""
            SELECT c.api_football_id AS league, c.name, COUNT(DISTINCT o.fixture_id) AS fixtures, COUNT(*) AS snapshots,
                   DATE_FORMAT(MIN(o.captured_at), '%Y-%m-%d') AS desde, DATE_FORMAT(MAX(o.captured_at), '%Y-%m-%d') AS hasta
            FROM odds_snapshots o JOIN fixtures f ON f.id = o.fixture_id JOIN competitions c ON c.id = f.competition_id
            GROUP BY c.api_football_id, c.name ORDER BY c.api_football_id"""))]
        raw = [r[0] for r in c.execute(text("SELECT DISTINCT endpoint FROM api_raw_responses WHERE endpoint LIKE '%odds%'"))]
    return {"stats": stats, "odds": odds, "odds_endpoints": sorted(raw)}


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
    # 2025/26 solo tiene partidos con al menos un equipo nuestro: ¿están todos los suyos?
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
            "calibration": cal, "calibration_ok": not calibration_problems(cal)}


def compare(a: pd.DataFrame, b: pd.DataFrame) -> dict:
    if not (a["fixture_id"].to_numpy() == b["fixture_id"].to_numpy()).all():
        raise RuntimeError("Las predicciones no están alineadas.")
    y = y_index(a["result"])
    return {"log_loss": bootstrap(losses(probs(a), y) - losses(probs(b), y)),
            "brier": bootstrap(brier(probs(a), y) - brier(probs(b), y))}


def evaluate(dom, euro, specs: list[dict], seasons, workers) -> dict:
    """Cada enfoque de `specs` y las dos referencias en los mismos partidos."""
    preds = run_all(dom, euro, specs + REFS, seasons, workers)
    naive, freq = preds[-2:]
    cross = (naive["home_league"] != naive["away_league"]).to_numpy()
    out = {"n": len(naive), "n_cross": int(cross.sum()), "from": naive["date"].min(), "to": naive["date"].max(),
           "models": {}}
    for s, p in zip(specs + REFS, preds):
        m = {**metrics(p), "params": s.get("params", {})}
        if s["kind"] != "naive":
            m["vs_naive"] = compare(p, naive)
            m["vs_naive_cross"] = compare(p[cross], naive[cross])
        if s["kind"] != "freq":
            m["vs_freq"] = compare(p, freq)
        out["models"][s["kind"]] = m
    return out


def grid(kind: str) -> list[dict]:
    g = GRIDS[kind]
    return [{"kind": kind, "params": dict(zip(g, v))} for v in itertools.product(*g.values())]


def select(dom, euro, workers) -> dict:
    """Solo recibe partidos hasta 2024/25 (ver main): 2025/26 ni se carga."""
    specs = [s for k in GRIDS for s in grid(k)]
    preds = run_all(dom, euro, specs, SELECTION_SEASONS, workers)
    table = [{**s, "log_loss": metrics(p)["log_loss"], "brier": metrics(p)["brier"]} for s, p in zip(specs, preds)]
    best = {k: min((r for r in table if r["kind"] == k), key=lambda r: r["log_loss"]) for k in GRIDS}
    chosen = min(best.values(), key=lambda r: r["log_loss"])
    frozen = {"kind": chosen["kind"], "params": {k: best[k]["params"] for k in GRIDS}}
    detail = evaluate(dom, euro, [{"kind": k, "params": best[k]["params"]} for k in GRIDS], SELECTION_SEASONS, workers)
    return {"frozen": frozen, "hash": params_hash(frozen), "n_specs": len(specs), "table": table, "detail": detail}


def verdict(final: dict, kind: str) -> dict:
    m = final["models"][kind]
    beats = m["vs_naive"]["log_loss"]["high"] < 0
    return {"viable": bool(beats and m["calibration_ok"]), "beats_naive": bool(beats),
            # no es parte del criterio: avisa si la ventaja puede venir solo de ser más cauteloso que la ingenua
            "beats_freq": bool(m["vs_freq"]["log_loss"]["high"] < 0),
            "calibration_ok": m["calibration_ok"], "conclusive_n": final["n"] >= MIN_TEST}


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
    return {"as_of": as_of, "n": a.n, "n_cross": len(cross), "home_domestic": base, "home_delta": float(a.theta[1]),
            "home_delta_se": float(np.sqrt(a.cov[1, 1])), "rows": sorted(rows, key=lambda r: -r["s"])}


# ------------------------------------------------------------------ proceso
def study(dom, eu, extras: dict, dc_params: dict, workers: int, prev: dict | None = None, repeat: bool = False) -> dict:
    prev = prev or {}
    inv = inventory(eu, extras["stats"])
    out = {"generated_at": time.strftime("%Y-%m-%d %H:%M"), "inventory": inv, "odds": extras["odds"],
           "odds_endpoints": extras["odds_endpoints"], "missing": missing_seasons(inv, NEEDED)}
    out["cost"] = request_cost(out["missing"])
    log("Ratings de liga antes de cada partido europeo…")
    done = ours_finished(eu)
    euro = pd.concat([done, league_ratings(dom, done, dc_params)], axis=1).dropna(subset=["n_league"]).reset_index(drop=True)
    euro["neutral"] = euro["neutral"].astype(bool)
    log("Cálculo de potencia (sin resultados de 2025/26)…")
    out["power"] = power(euro)
    upto = lambda df, s: df[df["season"] <= s].reset_index(drop=True)  # noqa: E731
    if out["missing"]:
        out["status"] = "sin_datos"
        log(f"Piloto exploratorio {label(PILOT_SEASON)}…")
        end = pd.Timestamp(PILOT_UNTIL)
        d, e = dom[dom["date"] <= end].reset_index(drop=True), euro[euro["date"] <= end].reset_index(drop=True)
        if (e["season"] == PILOT_SEASON).any():
            out["pilot"] = evaluate(d, e, [{"kind": k, "params": v} for k, v in A_PRIORI.items()], [PILOT_SEASON], workers)
        params, d_s, e_s = A_PRIORI, d, e
    else:
        if prev.get("selection"):
            out["selection"] = prev["selection"]
            log("Selección ya hecha: se usan los parámetros congelados.")
        else:
            log("Selección con 2023/24 y 2024/25…")
            out["selection"] = select(upto(dom, SELECTION_SEASONS[-1]), upto(euro, SELECTION_SEASONS[-1]), workers)
        sel = out["selection"]
        if params_hash(sel["frozen"]) != sel["hash"]:
            raise SystemExit("ALTO: los parámetros congelados cambiaron después de la selección.")
        params = sel["frozen"]["params"]
        d_s, e_s = upto(dom, TEST_SEASON), upto(euro, TEST_SEASON)
        if prev.get("final") and not repeat:
            out["final"] = prev["final"]
            log("Prueba final ya evaluada: no se repite.")
        else:
            log("Prueba final 2025/26…")
            out["final"] = evaluate(d_s, e_s, [{"kind": k, "params": v} for k, v in params.items()], [TEST_SEASON], workers)
            out["final"]["verdict"] = verdict(out["final"], sel["frozen"]["kind"])
        out["status"] = "evaluado"
    out["strength"] = league_strength(d_s, e_s, params, e_s["date"].max() + pd.Timedelta(days=1))
    return out


def main() -> None:
    from uefa_report import build_report

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solo-reporte", action="store_true")
    ap.add_argument("--repetir-final", action="store_true")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()
    t0 = time.time()
    prev = json.loads(OUT_JSON.read_text(encoding="utf-8")) if OUT_JSON.exists() else None
    if not a.solo_reporte:
        log("Leyendo MySQL (solo lectura)…")
        dom, eu = load_uefa()
        dc = json.loads(PARAMS_EUROPE_FILE.read_text(encoding="utf-8"))["dixon_coles"]
        res = study(dom, eu, db_extras(), dc, a.workers, prev, a.repetir_final)
        res["seconds"] = round(time.time() - t0)
        OUT_JSON.write_text(json.dumps(res, indent=1, ensure_ascii=False, default=_json_default), encoding="utf-8")
    if not OUT_JSON.exists():
        raise SystemExit("No hay resultados guardados; corre python run_uefa.py")
    res = json.loads(OUT_JSON.read_text(encoding="utf-8"))
    OUT_MD.write_text(build_report(res), encoding="utf-8")
    log(f"{OUT_MD.relative_to(REPORTS.parent)} listo ({res['status']}) en {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
