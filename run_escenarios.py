"""Validación de la página «Escenarios»: reports/escenarios-validacion.md y .json.

  python run_escenarios.py              # backtest completo (≈2 min)
  python run_escenarios.py --sims 2000  # más rápido y con más ruido (solo para probar)

Backtest del simulador de temporada en las cinco ligas europeas, temporadas
2023/24, 2024/25 y 2025/26 (2023, 2024 y 2025 en MySQL). Desde cada punto de
corte (después de las jornadas 10, 19 y 28) se simula el resto de la temporada
usando SOLO lo que se sabía ese día:
- Dixon-Coles con los parámetros del servicio (reports/params-europe.json),
  ajustado con los partidos de días anteriores al corte (evaluation.fit_as_of,
  la misma regla de siempre), y ratings fijos durante toda la simulación, igual
  que el servicio.
- La tabla del día del corte (los partidos de días anteriores).
Se compara contra cómo terminó la temporada en realidad (tabla calculada con
todos los resultados y los desempates de config/zonas.json).
Serie A: el simulador juega los spareggi de config/zonas.json (título y
descenso con empate en puntos). La tabla real no los incluye: playoff_check
revisa si alguna temporada evaluada terminó con empate en puntos en esas
fronteras (en ese caso, el resultado real lo habría decidido un spareggio).

Eventos: título (1.º), puestos de Champions (los lugares de champions_league
más los de champions_league_qualifying en config/zonas.json: los 4 primeros en
las cinco ligas; en Ligue 1 el 4.º entra por la ronda previa) y descenso directo
(los últimos lugares de la zona relegation: 3 en Premier, La Liga y Serie A,
2 en Bundesliga y Ligue 1).

Referencia simple: puntos finales = puntos actuales + puntos por partido
actuales × partidos que faltan + ruido normal con desviación c × √(partidos
que faltan), la misma para todos. La escala c se elige con la temporada 2022/23
(que no se evalúa), con el menor log loss de los tres eventos; así la
referencia no es un rival de paja.

Métricas: Brier y log loss (probabilidades recortadas a [0.001, 0.999] en los
dos modelos), calibración por rangos de 10 % y pendiente de calibración
(regresión logística de lo que pasó contra el logit de lo predicho: 1 = bien,
< 1 = demasiado confiado, > 1 = poco confiado). Intervalos de confianza de las
diferencias con bootstrap por bloques (liga y temporada), porque los equipos de
una misma tabla no son independientes.
"""
import argparse
import json
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from analisis_model.config import PARAMS_EUROPE_FILE
from analisis_model.data import LOCAL_TZ, load_competition_fixtures
from analisis_model.europe import LEAGUES, REGULAR_ROUND, load_league
from analisis_model.scenarios import (
    N_SIMULATIONS,
    SEED,
    VALIDATION_FILE,
    backtest_point,
    baseline_probs,
    build_setup,
    current_table,
    final_positions,
    load_zones,
)

SEASONS = (2023, 2024, 2025)
TUNE_SEASON = 2022
CUTS = (10, 19, 28)
CLIP = 1e-3
SCALES = tuple(np.round(np.arange(0.5, 4.01, 0.25), 2))
BOOT = 2000
BOOT_SEED = 7
OUT_MD = VALIDATION_FILE.with_suffix(".md")
SEASON_LABEL = {2022: "2022/23", 2023: "2023/24", 2024: "2024/25", 2025: "2025/26"}
EVENTS = {
    "title": "Título",
    "champions": "Puestos de Champions",
    "relegation": "Descenso directo",
}
# Sanciones de puntos que conocemos con seguridad en las temporadas evaluadas
# (la base no las tiene). Solo se usan para revisar que no cambien quién
# ganó el título, quién entró a Champions o quién descendió.
KNOWN_ADJUSTMENTS = {(39, 2023): {"Everton": -8, "Nottingham Forest": -4}}


# ------------------------------------------------------------------ datos
def league_data(lid: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    history = load_league(lid)[0]
    fx = load_competition_fixtures(lid)
    fx = fx[fx["round"].astype(str).str.match(REGULAR_ROUND)].reset_index(drop=True)
    return history, fx


def event_positions(zones: dict, n_teams: int) -> dict:
    """{evento: posiciones (0 = primero)} con la cantidad de lugares de la
    configuración; descenso = los últimos."""
    z = {x["key"]: x["positions"] for x in zones}
    k_ucl = len(z["champions_league"]) + len(z.get("champions_league_qualifying", []))
    k_rel = len(z["relegation"])
    return {"title": [0], "champions": list(range(k_ucl)), "relegation": list(range(n_teams - k_rel, n_teams))}


def event_probs(probs: np.ndarray, ev: dict) -> dict:
    return {k: probs[:, pos].sum(axis=1) for k, pos in ev.items()}


# ------------------------------------------------------------------ métricas
def clip(p):
    return np.clip(np.asarray(p, float), CLIP, 1 - CLIP)


def brier(p, y):
    return (np.asarray(p, float) - y) ** 2


def logloss(p, y):
    p = clip(p)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def calibration(p, y, bins: int = 10) -> list[dict]:
    p, y = np.asarray(p, float), np.asarray(y, float)
    edges = np.linspace(0, 1, bins + 1)
    b = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    out = []
    for i in range(bins):
        m = b == i
        n = int(m.sum())
        out.append({"bin": f"{edges[i]:.0%}–{edges[i + 1]:.0%}", "n": n,
                    "p_mean": float(p[m].mean()) if n else None, "freq": float(y[m].mean()) if n else None})
    return out


def calibration_slope(p, y) -> dict:
    """Regresión logística y ~ a + b·logit(p). b < 1: demasiado confiado."""
    x = np.log(clip(p) / (1 - clip(p)))
    y = np.asarray(y, float)

    def f(t):
        z = t[0] + t[1] * x
        ll = y * z - np.logaddexp(0, z)
        pz = 1 / (1 + np.exp(-z))
        return -ll.sum(), -np.array([(y - pz).sum(), ((y - pz) * x).sum()])

    r = minimize(f, [0.0, 1.0], jac=True, method="L-BFGS-B")
    return {"intercept": float(r.x[0]), "slope": float(r.x[1])}


def block_bootstrap(diff: np.ndarray, blocks: np.ndarray, n_boot: int = BOOT, seed: int = BOOT_SEED) -> dict:
    """Media de diff con IC 95 % remuestreando bloques completos (liga y temporada)."""
    rng = np.random.default_rng(seed)
    ub = np.unique(blocks)
    sums = np.array([diff[blocks == b].sum() for b in ub])
    cnts = np.array([(blocks == b).sum() for b in ub])
    idx = rng.integers(0, len(ub), size=(n_boot, len(ub)))
    means = sums[idx].sum(axis=1) / cnts[idx].sum(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"mean": float(diff.mean()), "low": float(lo), "high": float(hi)}


def confidence_text(slope: float) -> str:
    if slope < 0.85:
        return "demasiado confiado (sus probabilidades son más extremas de lo que justifica lo que pasó)"
    if slope > 1.15:
        return "poco confiado (sus probabilidades son más tímidas de lo que justifica lo que pasó)"
    return "bien calibrado (ni demasiado confiado ni poco confiado)"


# ------------------------------------------------------------------ backtest
def run_points(eu: dict, zones_cfg: dict, n_sims: int) -> tuple[pd.DataFrame, list[dict], dict]:
    rows, points, tune = [], [], []
    for lid in LEAGUES:
        cfg = zones_cfg["leagues"][str(lid)]
        history, fx_all = league_data(lid)
        for season in (TUNE_SEASON, *SEASONS):
            fx = fx_all[fx_all["season"] == season].reset_index(drop=True)
            for r in CUTS:
                t0 = time.perf_counter()
                if season == TUNE_SEASON:
                    # solo la tabla del corte, para elegir la escala de la referencia
                    from analisis_model.scenarios import as_of_cut, cut_date
                    cut = cut_date(fx, r)
                    setup = build_setup(lid, season, as_of_cut(fx, cut), None, cfg["tiebreakers"])
                    tab = {x["db_id"]: x for x in current_table(setup)}
                    pts = np.array([tab[d]["points"] for d in setup.team_db])
                    pl = np.array([tab[d]["played"] for d in setup.team_db])
                    bt = {"cut": cut, "setup": setup, "points": pts, "played": pl, "probs": None}
                else:
                    bt = backtest_point(lid, season, fx, history, eu["dixon_coles"], cfg["tiebreakers"], r,
                                        n_sims=n_sims, seed=SEED, spareggi=cfg.get("spareggi"))
                setup = bt["setup"]
                T = setup.n
                n_matches = len(fx)
                remaining = np.full(T, (n_matches * 2) // T) - bt["played"]
                truth = final_positions(fx, setup)
                ev = event_positions(cfg["zones"], T)
                y = {k: np.isin(truth, pos).astype(float) for k, pos in ev.items()}
                info = {"league": lid, "season": season, "round": r, "cut": bt["cut"], "teams": T,
                        "played_at_cut": int(bt["played"].sum() // 2), "pending": int(remaining.sum() // 2)}
                if season == TUNE_SEASON:
                    tune.append({**info, "points": bt["points"], "played": bt["played"], "remaining": remaining,
                                 "y": y, "ev": ev})
                    continue
                info.update(history_matches=bt["history_matches"],
                            history_last_date=bt["history_last_date"],
                            history_before_cut=bool(bt["history_last_date"] < bt["cut"]),
                            seconds=round(time.perf_counter() - t0, 2))
                points.append({**info, "remaining": remaining, "bt": bt, "y": y, "ev": ev, "truth": truth})
                print(f"  {LEAGUES[lid]['name']} {SEASON_LABEL[season]} J{r}: corte {bt['cut']:%Y-%m-%d}, "
                      f"{info['played_at_cut']} jugados, {info['pending']} por simular ({info['seconds']} s)",
                      flush=True)
    return points, tune


def choose_scale(tune: list[dict], n_sims: int) -> tuple[float, list[dict]]:
    grid = []
    for c in SCALES:
        ll = []
        for t in tune:
            q = event_probs(baseline_probs(t["points"], t["played"], t["remaining"], c, n_sims, SEED), t["ev"])
            ll += [logloss(q[k], t["y"][k]) for k in EVENTS]
        grid.append({"scale": float(c), "logloss": float(np.concatenate(ll).mean())})
    best = min(grid, key=lambda g: g["logloss"])
    return best["scale"], grid


def build_rows(points: list[dict], scale: float, n_sims: int) -> pd.DataFrame:
    rows = []
    for pt in points:
        bt = pt["bt"]
        p = event_probs(bt["probs"], pt["ev"])
        q = event_probs(baseline_probs(bt["points"], bt["played"], pt["remaining"], scale, n_sims, SEED), pt["ev"])
        s = bt["setup"]
        for i in range(s.n):
            for k in EVENTS:
                rows.append({"league": pt["league"], "season": pt["season"], "round": pt["round"],
                             "team": s.names[i], "event": k, "p_sim": float(p[k][i]), "p_ref": float(q[k][i]),
                             "y": float(pt["y"][k][i]), "final_position": int(pt["truth"][i]) + 1,
                             "points_at_cut": int(bt["points"][i])})
    return pd.DataFrame(rows)


def metrics(df: pd.DataFrame) -> dict:
    bs, br = brier(df["p_sim"], df["y"]), brier(df["p_ref"], df["y"])
    ls, lr = logloss(df["p_sim"], df["y"]), logloss(df["p_ref"], df["y"])
    blocks = (df["league"].astype(str) + "-" + df["season"].astype(str)).to_numpy()
    return {
        "n": int(len(df)), "events": int(df["y"].sum()),
        "brier_sim": float(bs.mean()), "brier_ref": float(br.mean()),
        "logloss_sim": float(ls.mean()), "logloss_ref": float(lr.mean()),
        "brier_diff": block_bootstrap((bs - br).to_numpy(), blocks) if len(np.unique(blocks)) > 1 else None,
        "logloss_diff": block_bootstrap((ls - lr).to_numpy(), blocks) if len(np.unique(blocks)) > 1 else None,
    }


def evaluate(df: pd.DataFrame) -> dict:
    out = {"events": {}, "by_cut": {}, "by_league_cut": [], "by_season": {}, "overall": None}
    out["overall"] = metrics(df)
    out["overall_2024_2025"] = metrics(df[df["season"] >= 2024])
    for k, label in EVENTS.items():
        d = df[df["event"] == k]
        m = metrics(d)
        cs, cr = calibration_slope(d["p_sim"], d["y"]), calibration_slope(d["p_ref"], d["y"])
        out["events"][k] = {
            "label": label, **m,
            "calibration_sim": calibration(d["p_sim"], d["y"]),
            "calibration_ref": calibration(d["p_ref"], d["y"]),
            "slope_sim": cs, "slope_ref": cr,
            "confidence_sim": confidence_text(cs["slope"]), "confidence_ref": confidence_text(cr["slope"]),
        }
        out["by_cut"][k] = {str(r): metrics(d[d["round"] == r]) for r in CUTS}
        out["by_season"][k] = {str(s): metrics(d[d["season"] == s]) for s in SEASONS}
        for lid in LEAGUES:
            for r in CUTS:
                x = d[(d["league"] == lid) & (d["round"] == r)]
                m = metrics(x)
                out["by_league_cut"].append({"event": k, "league": lid, "name": LEAGUES[lid]["name"], "round": r,
                                             **{kk: m[kk] for kk in ("n", "events", "brier_sim", "brier_ref",
                                                                     "logloss_sim", "logloss_ref")}})
    out["by_cut_all"] = {str(r): metrics(df[df["round"] == r]) for r in CUTS}
    out["by_league_all"] = {str(l): metrics(df[df["league"] == l]) for l in LEAGUES}
    return out


def sanction_check(points: list[dict], zones_cfg: dict) -> list[dict]:
    """¿Cambian los eventos reales con las sanciones conocidas?"""
    out = []
    for (lid, season), adj in KNOWN_ADJUSTMENTS.items():
        pt = next((p for p in points if p["league"] == lid and p["season"] == season), None)
        if pt is None:
            continue
        s = pt["bt"]["setup"]
        _, fx_all = league_data(lid)
        fx = fx_all[fx_all["season"] == season]
        from analisis_model.scenarios import _accumulate, _h2h_keys, rank_positions
        pl = fx[fx["status"].isin(("FT", "AET", "PEN", "AWD", "WO"))]
        idx = {int(d): i for i, d in enumerate(s.team_db)}
        st, h2h = _accumulate(s.n, pl["home_id"].map(idx).to_numpy(int), pl["away_id"].map(idx).to_numpy(int),
                              pl["home_goals"].to_numpy(int)[None, :], pl["away_goals"].to_numpy(int)[None, :],
                              _h2h_keys(s.criteria))
        a = np.array([adj.get(n, 0) for n in s.names])
        st["points"] = st["points"] + a[None, :]
        pos = rank_positions(st, h2h, s.criteria, np.zeros((1, s.n)))[0]
        ev = pt["ev"]
        same = all(set(np.flatnonzero(np.isin(pos, p))) == set(np.flatnonzero(np.isin(pt["truth"], p)))
                   for p in ev.values())
        out.append({"league": lid, "season": season, "adjustments": adj, "events_unchanged": bool(same)})
    return out


def playoff_check(points: list[dict], zones_cfg: dict) -> list[dict]:
    """Por liga con spareggi y temporada evaluada: ¿la tabla real terminó con
    empate en puntos en alguna frontera de spareggio? Además, en qué proporción
    de simulaciones se jugó cada spareggio (promedio de los cortes)."""
    out = []
    for lid in LEAGUES:
        sps = zones_cfg["leagues"][str(lid)].get("spareggi", [])
        if not sps:
            continue
        for season in SEASONS:
            pts_ = [p for p in points if p["league"] == lid and p["season"] == season]
            if not pts_:
                continue
            pt = pts_[-1]
            s = pt["bt"]["setup"]
            _, fx_all = league_data(lid)
            fx = fx_all[fx_all["season"] == season]
            from analisis_model.scenarios import _accumulate, is_played
            pl = fx[is_played(fx)]
            idx = {int(d): i for i, d in enumerate(s.team_db)}
            st, _ = _accumulate(s.n, pl["home_id"].map(idx).to_numpy(int), pl["away_id"].map(idx).to_numpy(int),
                                pl["home_goals"].to_numpy(int)[None, :], pl["away_goals"].to_numpy(int)[None, :])
            final_pts = st["points"][0]
            at = np.argsort(pt["truth"])
            for sp in sps:
                u = int(sp["positions"][0]) - 1
                a, b = at[u], at[u + 1]
                played = {str(p["round"]): p["bt"].get("playoffs", {}).get(sp["key"], {}).get("played")
                          for p in pts_}
                out.append({"league": lid, "season": season, "spareggio": sp["key"],
                            "teams": [s.names[a], s.names[b]], "points": [int(final_pts[a]), int(final_pts[b])],
                            "real_tie": bool(final_pts[a] == final_pts[b]), "simulated_share_by_cut": played})
    return out


# ------------------------------------------------------------------ reporte
def pct(x, d=1):
    return "—" if x is None else f"{100 * x:.{d}f} %"


def f4(x):
    return "—" if x is None else f"{x:.4f}"


def ci(d):
    return "—" if d is None else f"{d['mean']:+.4f} ({d['low']:+.4f} a {d['high']:+.4f})"


def verdict(ev: dict) -> dict:
    """El simulador «gana» en un evento si su log loss y su Brier medios son
    menores que los de la referencia; «con claridad» si el IC del log loss
    queda completo debajo de 0."""
    out = {}
    for k, m in ev.items():
        better = m["logloss_sim"] < m["logloss_ref"] and m["brier_sim"] < m["brier_ref"]
        clear = better and m["logloss_diff"]["high"] < 0
        worse = m["logloss_diff"]["low"] > 0
        out[k] = {"better": bool(better), "clearly_better": bool(clear), "clearly_worse": bool(worse)}
    return out


def summary_for_ui(res: dict, meta: dict) -> dict:
    ev = res["events"]
    vd = verdict(ev)
    beats = all(v["better"] for v in vd.values())
    texts = []
    for k, m in ev.items():
        d = m["logloss_diff"]
        state = ("mejor que la referencia con claridad" if vd[k]["clearly_better"] else
                 "mejor que la referencia, pero sin claridad estadística" if vd[k]["better"] else
                 "peor que la referencia con claridad" if vd[k]["clearly_worse"] else
                 "sin ventaja clara sobre la referencia")
        texts.append(f"{m['label']}: {state}; {m['confidence_sim']}.")
    return {
        "generated": meta["generated"],
        "seasons": [SEASON_LABEL[s] for s in SEASONS],
        "cuts": [f"después de la jornada {r}" for r in CUTS],
        "simulations": meta["simulations"],
        "beats_reference": beats,
        "verdict": " ".join(texts),
        "reference": ("Proyectar los puntos por partido actuales de cada equipo hasta el final, con la misma "
                      f"variación para todos (desviación {meta['scale']:g} × √partidos que faltan, elegida con "
                      "2022/23)."),
        "fixed_ratings_note": ("En el backtest, igual que en el servicio, los ratings quedan fijos desde el corte "
                               "hasta el final de la temporada."),
        "events": {k: {
            "label": m["label"], "n": m["n"], "events": m["events"],
            "brier": {"simulator": m["brier_sim"], "reference": m["brier_ref"]},
            "logloss": {"simulator": m["logloss_sim"], "reference": m["logloss_ref"],
                        "difference": m["logloss_diff"]},
            "calibration_slope": {"simulator": m["slope_sim"]["slope"], "reference": m["slope_ref"]["slope"]},
            "confidence": m["confidence_sim"],
            "calibration": [{"bin": a["bin"], "n": a["n"], "predicted": a["p_mean"], "observed": a["freq"]}
                            for a in m["calibration_sim"]],
        } for k, m in ev.items()},
        "by_cut": {r: {k: {"brier_simulator": res["by_cut"][k][r]["brier_sim"],
                           "brier_reference": res["by_cut"][k][r]["brier_ref"],
                           "logloss_simulator": res["by_cut"][k][r]["logloss_sim"],
                           "logloss_reference": res["by_cut"][k][r]["logloss_ref"]} for k in EVENTS}
                   for r in map(str, CUTS)},
        "definitions": {
            "brier": ("Error cuadrático medio entre la probabilidad y lo que pasó (1 si pasó, 0 si no). Más bajo es "
                      "mejor; 0 sería adivinar todo con 100 % de seguridad."),
            "logloss": ("Castiga mucho las probabilidades bajas para cosas que sí pasaron (y las altas para cosas que "
                        "no pasaron). Más bajo es mejor."),
            "calibration": ("De todas las veces que el simulador dijo «entre 20 % y 30 %», ¿en cuántas pasó? Si está "
                            "bien calibrado, en alrededor de 25 %."),
            "calibration_slope": ("1 = bien calibrado; menos de 1 = demasiado confiado (probabilidades demasiado "
                                  "extremas); más de 1 = poco confiado."),
        },
    }


def write_md(res: dict, meta: dict, ui: dict, cut_rows: list[dict], sanctions: list[dict], df: pd.DataFrame,
             playoffs: list[dict] = ()) -> str:
    L = []
    w = L.append
    ev = res["events"]
    vd = verdict(ev)
    w("# Validación del simulador de temporada (página «Escenarios»)")
    w("")
    w(f"Generado: {meta['generated']} con `python run_escenarios.py`. {meta['simulations']:,} simulaciones por punto "
      f"de corte, semilla {SEED}.")
    w("")
    w("## Resumen")
    w("")
    w(f"**{'El simulador le gana a la referencia simple en los tres eventos.' if ui['beats_reference'] else 'El simulador NO le gana a la referencia simple en todos los eventos.'}**")
    w("")
    for k, m in ev.items():
        state = ("mejor con claridad" if vd[k]["clearly_better"] else
                 "mejor, pero sin claridad estadística" if vd[k]["better"] else
                 "peor con claridad" if vd[k]["clearly_worse"] else "sin ventaja clara")
        w(f"- **{m['label']}**: log loss {f4(m['logloss_sim'])} contra {f4(m['logloss_ref'])} de la referencia "
          f"(diferencia {ci(m['logloss_diff'])}); Brier {f4(m['brier_sim'])} contra {f4(m['brier_ref'])}. "
          f"Resultado: {state}. Calibración: {m['confidence_sim']} (pendiente {m['slope_sim']['slope']:.2f}).")
    w("")
    w("Diferencias = simulador − referencia por equipo y evento; negativo = el simulador es mejor. Entre paréntesis, "
      "intervalo de confianza del 95 % con bootstrap por bloques de liga y temporada.")
    w("")
    w("## Qué se hizo")
    w("")
    w("- **Ligas y temporadas**: Premier League, La Liga, Serie A, Bundesliga y Ligue 1; temporadas "
      + ", ".join(SEASON_LABEL[s] for s in SEASONS) + ". Solo liga regular.")
    w("- **Puntos de corte**: después de las jornadas " + ", ".join(map(str, CUTS)) + ". El corte es el día siguiente "
      "a aquel en que se completa el número de partidos de esas jornadas (jornadas × equipos / 2), contando los "
      "partidos en el orden en que se jugaron; así un partido aplazado no mueve el corte.")
    w("- **Solo datos anteriores al corte**: Dixon-Coles con los parámetros del servicio "
      "(`reports/params-europe.json`), ajustado con los partidos de días anteriores al corte (la misma regla de "
      "`/predictions`). La tabla de partida es la de ese día. En los 45 puntos de corte, el último partido del "
      f"historial de ajuste es anterior al corte: **{'sí' if meta['all_history_before_cut'] else 'NO'}**.")
    w("- **Ratings fijos**: igual que en el servicio, la fuerza de cada equipo se calcula una vez en el corte y no "
      "cambia durante la simulación del resto de la temporada. Cada partido pendiente se sortea con la matriz de "
      "marcadores de Dixon-Coles que usa `/predictions`.")
    w("- **Lo que pasó en realidad**: tabla final calculada con todos los resultados de la temporada y los mismos "
      "desempates de `config/zonas.json`.")
    w("- **Eventos**: título (1.º); puestos de Champions (los 4 primeros en las cinco ligas, según "
      "`config/zonas.json`; no se cuentan los quintos lugares extra de la UEFA); descenso directo (los 3 últimos en "
      "Premier, La Liga y Serie A; los 2 últimos en Bundesliga y Ligue 1; sin el playoff de descenso).")
    w(f"- **Referencia simple**: puntos finales = puntos actuales + puntos por partido actuales × partidos que faltan, "
      f"más una variación normal igual para todos: desviación {meta['scale']:g} × √(partidos que faltan). La escala "
      f"se eligió con la temporada 2022/23 (que no se evalúa), probando de {SCALES[0]:g} a {SCALES[-1]:g}, para que "
      "la referencia sea lo más fuerte posible con esa forma.")
    w("- **Métricas**: Brier y log loss por equipo y evento (probabilidades recortadas a [0.001, 0.999] en los dos "
      "modelos, porque con 10,000 simulaciones un 0 % solo significa «menos de 1 en 10,000»); calibración por rangos "
      "de 10 %; pendiente de calibración (1 = bien, menos de 1 = demasiado confiado, más de 1 = poco confiado).")
    w("")
    w("## Resultados por evento (todas las ligas, temporadas y cortes)")
    w("")
    w("| Evento | Predicciones | Veces que pasó | Brier simulador | Brier referencia | Log loss simulador | Log loss referencia | Diferencia de log loss (IC 95 %) |")
    w("|---|---:|---:|---:|---:|---:|---:|---|")
    for k, m in ev.items():
        w(f"| {m['label']} | {m['n']} | {m['events']} | {f4(m['brier_sim'])} | {f4(m['brier_ref'])} | "
          f"{f4(m['logloss_sim'])} | {f4(m['logloss_ref'])} | {ci(m['logloss_diff'])} |")
    o, o2 = res["overall"], res["overall_2024_2025"]
    w(f"| **Los tres** | {o['n']} | {o['events']} | {f4(o['brier_sim'])} | {f4(o['brier_ref'])} | "
      f"{f4(o['logloss_sim'])} | {f4(o['logloss_ref'])} | {ci(o['logloss_diff'])} |")
    w(f"| Los tres, solo 2024/25 y 2025/26 | {o2['n']} | {o2['events']} | {f4(o2['brier_sim'])} | "
      f"{f4(o2['brier_ref'])} | {f4(o2['logloss_sim'])} | {f4(o2['logloss_ref'])} | {ci(o2['logloss_diff'])} |")
    w("")
    w("La última fila excluye 2023/24, la temporada con que se eligieron los parámetros de Dixon-Coles "
      "(`tuned_on_season: 2023`); 2024/25 y 2025/26 son prueba limpia.")
    w("")
    w("## Por punto de corte")
    w("")
    w("| Corte | Evento | Brier simulador | Brier referencia | Log loss simulador | Log loss referencia | Diferencia de log loss (IC 95 %) |")
    w("|---|---|---:|---:|---:|---:|---|")
    for r in map(str, CUTS):
        for k in EVENTS:
            m = res["by_cut"][k][r]
            w(f"| Jornada {r} | {EVENTS[k]} | {f4(m['brier_sim'])} | {f4(m['brier_ref'])} | {f4(m['logloss_sim'])} | "
              f"{f4(m['logloss_ref'])} | {ci(m['logloss_diff'])} |")
    w("")
    w("## Por temporada")
    w("")
    w("| Temporada | Evento | Brier simulador | Brier referencia | Log loss simulador | Log loss referencia |")
    w("|---|---|---:|---:|---:|---:|")
    for s in map(str, SEASONS):
        for k in EVENTS:
            m = res["by_season"][k][s]
            w(f"| {SEASON_LABEL[int(s)]} | {EVENTS[k]} | {f4(m['brier_sim'])} | {f4(m['brier_ref'])} | "
              f"{f4(m['logloss_sim'])} | {f4(m['logloss_ref'])} |")
    w("")
    w("## Por liga y punto de corte")
    w("")
    w("Tres temporadas juntas en cada fila (pocas predicciones: tómalo como orientación, no como prueba).")
    w("")
    for k in EVENTS:
        w(f"### {EVENTS[k]}")
        w("")
        w("| Liga | Corte | Predicciones | Veces que pasó | Brier simulador | Brier referencia | Log loss simulador | Log loss referencia | Gana |")
        w("|---|---|---:|---:|---:|---:|---:|---:|---|")
        for x in res["by_league_cut"]:
            if x["event"] != k:
                continue
            win = "simulador" if x["logloss_sim"] < x["logloss_ref"] else "referencia"
            w(f"| {x['name']} | Jornada {x['round']} | {x['n']} | {x['events']} | {f4(x['brier_sim'])} | "
              f"{f4(x['brier_ref'])} | {f4(x['logloss_sim'])} | {f4(x['logloss_ref'])} | {win} |")
        w("")
    w("## Calibración por rangos de 10 %")
    w("")
    w("De todas las veces que el modelo dio una probabilidad en ese rango, ¿qué porcentaje pasó? Si está bien "
      "calibrado, «Promedio predicho» y «Pasó» se parecen. Con pocos casos en un rango, la diferencia puede ser ruido.")
    w("")
    for k, m in ev.items():
        w(f"### {m['label']}")
        w("")
        w(f"Pendiente de calibración: simulador {m['slope_sim']['slope']:.2f} ({m['confidence_sim']}); referencia "
          f"{m['slope_ref']['slope']:.2f} ({m['confidence_ref']}).")
        w("")
        w("| Rango | Casos simulador | Predicho (simulador) | Pasó (simulador) | Casos referencia | Predicho (referencia) | Pasó (referencia) |")
        w("|---|---:|---:|---:|---:|---:|---:|")
        for a, b in zip(m["calibration_sim"], m["calibration_ref"]):
            w(f"| {a['bin']} | {a['n']} | {pct(a['p_mean'])} | {pct(a['freq'])} | {b['n']} | {pct(b['p_mean'])} | "
              f"{pct(b['freq'])} |")
        w("")
    w("## ¿Qué tan confiado resultó?")
    w("")
    for k, m in ev.items():
        hi = [a for a in m["calibration_sim"] if a["n"] >= 10 and a["p_mean"] is not None and a["p_mean"] >= 0.5]
        detail = "; ".join(f"en {a['bin']} dijo {pct(a['p_mean'], 0)} en promedio y pasó {pct(a['freq'], 0)} "
                           f"({a['n']} casos)" for a in hi)
        w(f"- **{m['label']}**: {m['confidence_sim']}. Pendiente {m['slope_sim']['slope']:.2f}."
          + (f" En los rangos altos: {detail}." if detail else ""))
    w("")
    slopes = [m["slope_sim"]["slope"] for m in ev.values()]
    w("La simulación deja fijos los ratings del día del corte. En la realidad, la fuerza de los equipos cambia "
      "(lesiones, fichajes, entrenadores), así que el futuro es más incierto de lo que el simulador supone; eso "
      "podría hacerlo demasiado confiado, más mientras más temporada falta. "
      + ("En estas tres temporadas no se notó: las pendientes de calibración quedaron entre "
         f"{min(slopes):.2f} y {max(slopes):.2f}, cerca de 1." if all(0.85 <= x <= 1.15 for x in slopes) else
         f"En estas tres temporadas sí se notó en algún evento (pendientes de {min(slopes):.2f} a {max(slopes):.2f})."))
    w("")
    w("### Los fallos más grandes")
    w("")
    w("Las predicciones del simulador que más castigó el log loss (algo que pasó con probabilidad baja, o que no "
      "pasó con probabilidad alta):")
    w("")
    w("| Liga | Temporada | Corte | Equipo | Evento | Simulador | Referencia | ¿Pasó? | Lugar final |")
    w("|---|---|---|---|---|---:|---:|---|---:|")
    d = df.assign(ll=logloss(df["p_sim"], df["y"])).sort_values("ll", ascending=False).head(10)
    for r in d.itertuples():
        w(f"| {LEAGUES[r.league]['name']} | {SEASON_LABEL[r.season]} | Jornada {r.round} | {r.team} | "
          f"{EVENTS[r.event]} | {pct(r.p_sim)} | {pct(r.p_ref)} | {'sí' if r.y else 'no'} | {r.final_position} |")
    w("")
    w("## Puntos de corte")
    w("")
    w("| Liga | Temporada | Corte | Fecha de corte | Partidos jugados | Partidos por simular | Historial de ajuste | Último partido del historial |")
    w("|---|---|---|---|---:|---:|---:|---|")
    for c in cut_rows:
        w(f"| {LEAGUES[c['league']]['name']} | {SEASON_LABEL[c['season']]} | Jornada {c['round']} | {c['cut']:%Y-%m-%d} | "
          f"{c['played_at_cut']} | {c['pending']} | {c['history_matches']} | {c['history_last_date']:%Y-%m-%d} |")
    w("")
    w("## Elección de la escala de la referencia (2022/23)")
    w("")
    w("| Escala | Log loss medio (tres eventos) |")
    w("|---:|---:|")
    for g in meta["scale_grid"]:
        mark = " ← elegida" if g["scale"] == meta["scale"] else ""
        w(f"| {g['scale']:g} | {g['logloss']:.4f}{mark} |")
    w("")
    w("## Limitaciones y aproximaciones")
    w("")
    w("- **Sanciones de puntos**: la base no las tiene; la tabla real y la del corte salen de los resultados. Las que "
      "conocemos con seguridad en estas temporadas (Premier League 2023/24: Everton −8, Nottingham Forest −4) "
      + ("no cambian quién fue campeón, quién entró a Champions ni quién descendió."
         if all(s["events_unchanged"] for s in sanctions) else
         "SÍ cambian algún evento; revisar.")
      + " Si hubo otras, no están consideradas. En el servicio, los ajustes de puntos sí se toman de la tabla "
      "guardada por el backend.")
    w("- **Ligue 1 2025/26**: un partido de la jornada 34 (Nantes–Toulouse) tiene estado AWD (resultado "
      "administrativo) y la base lo guarda 0-0; se usa ese marcador en la tabla final real. En el backtest siempre "
      "está entre los partidos por simular.")
    w("- **Desempates**: los de `config/zonas.json`. En la Serie A se simula el partido de desempate (spareggio) "
      "por el título y por el descenso cuando hay empate en puntos; en las demás ligas, los partidos de desempate "
      "que pide el reglamento en algunos casos no se simulan (después del último criterio, sorteo).")
    for c in playoffs:
        sim = ", ".join(f"J{r}: {pct(v)}" for r, v in c["simulated_share_by_cut"].items() if v is not None)
        w(f"  - {LEAGUES[c['league']]['name']} {SEASON_LABEL[c['season']]}, spareggio «{c['spareggio']}»: en la "
          f"realidad {c['teams'][0]} ({c['points'][0]}) y {c['teams'][1]} ({c['points'][1]}) — "
          + ("**empate en puntos: el resultado real lo decidió un spareggio que la tabla calculada no ve**"
             if c["real_tie"] else "sin empate") + f"; se jugó en las simulaciones: {sim}.")
    w("- **Muestra**: 5 ligas × 3 temporadas = 15 tablas por corte. Cada corte tiene 15 campeones reales; las "
      "diferencias entre modelos por liga y corte se basan en muy pocos eventos.")
    w("- **Ruido de simulación**: con 10,000 simulaciones, una probabilidad tiene un error de ±1 punto porcentual "
      "como máximo (95 %), mucho menor que las diferencias entre modelos.")
    w("")
    w("## Cómo volver a correrlo (PowerShell)")
    w("")
    w("```powershell")
    w(".\\.venv\\Scripts\\python.exe run_escenarios.py")
    w(".\\.venv\\Scripts\\python.exe -m pytest tests\\test_scenarios.py")
    w("```")
    w("")
    w("Escribe este reporte y `reports/escenarios-validacion.json` (el resumen que muestra la interfaz por medio de "
      "`/simulation`). El servicio lee el JSON al arrancar: después de volver a correrlo hay que reiniciar "
      "`serve.py`.")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sims", type=int, default=N_SIMULATIONS)
    args = ap.parse_args()
    t0 = time.perf_counter()
    eu = json.loads(PARAMS_EUROPE_FILE.read_text(encoding="utf-8"))
    zones_cfg = load_zones()
    print("Backtest de la simulación de temporada…", flush=True)
    points, tune = run_points(eu, zones_cfg, args.sims)
    scale, grid = choose_scale(tune, args.sims)
    print(f"Escala de la referencia (2022/23): {scale:g}", flush=True)
    df = build_rows(points, scale, args.sims)
    res = evaluate(df)
    sanctions = sanction_check(points, zones_cfg)
    playoffs = playoff_check(points, zones_cfg)
    cut_rows = [{k: p[k] for k in ("league", "season", "round", "cut", "played_at_cut", "pending", "history_matches",
                                   "history_last_date", "history_before_cut")} for p in points]
    meta = {
        "generated": datetime.now(ZoneInfo(LOCAL_TZ)).strftime("%Y-%m-%d %H:%M"),
        "simulations": args.sims, "seed": SEED, "scale": scale, "scale_grid": grid,
        "all_history_before_cut": all(c["history_before_cut"] for c in cut_rows),
    }
    ui = summary_for_ui(res, meta)
    out = {
        "generated": meta["generated"], "seasons": list(SEASONS), "cuts": list(CUTS), "simulations": args.sims,
        "seed": SEED, "reference_scale": scale, "reference_scale_grid": grid, "summary": ui,
        "results": res, "sanction_check": sanctions, "playoff_check": playoffs,
        "cut_points": [{**c, "cut": f"{c['cut']:%Y-%m-%d}", "history_last_date": f"{c['history_last_date']:%Y-%m-%d}"}
                       for c in cut_rows],
    }
    VALIDATION_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    OUT_MD.write_text(write_md(res, meta, ui, cut_rows, sanctions, df, playoffs), encoding="utf-8")
    print(f"Escrito {VALIDATION_FILE.name} y {OUT_MD.name} en {time.perf_counter() - t0:.0f} s", flush=True)
    print(("SÍ" if ui["beats_reference"] else "NO") + " le gana a la referencia en los tres eventos.")
    for k, m in res["events"].items():
        print(f"  {m['label']}: LL {m['logloss_sim']:.4f} vs {m['logloss_ref']:.4f} "
              f"({ci(m['logloss_diff'])}), Brier {m['brier_sim']:.4f} vs {m['brier_ref']:.4f}, "
              f"pendiente {m['slope_sim']['slope']:.2f} / ref {m['slope_ref']['slope']:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
