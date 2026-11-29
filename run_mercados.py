"""Mercados adicionales (córners, tiros a puerta, tarjetas y primer tiempo) en
seis ligas: Liga MX, Premier League, La Liga, Serie A, Bundesliga y Ligue 1.

  python run_mercados.py todo        # selección + prueba final + reporte (un solo comando)
  python run_mercados.py seleccion   # elige parámetros con 2023 y 2024; 2025 ni se carga
  python run_mercados.py final       # evalúa 2025 una sola vez con los parámetros congelados
  python run_mercados.py reporte     # solo vuelve a escribir reports/mercados-2025.md

Reglas:
- Cada liga por separado (su propio historial, sus propios parámetros).
- Solo partidos terminados; en las ligas europeas solo liga regular (sin
  promoción ni desempate), en Liga MX todos, igual que el modelo actual. Los
  mercados de estadísticas solo usan partidos con estadísticas completas.
- 2022 es solo historial inicial. 2023 y 2024 eligen los parámetros de cada
  mercado y liga (menor log loss del mercado en las dos temporadas juntas).
  2025 es la prueba final: se evalúa una vez con los parámetros congelados en
  reports/params-mercados.json.
- Walk-forward por día: cada predicción usa solo partidos de días anteriores.
- Referencia: frecuencia histórica de la liga con los partidos anteriores.
- Aprobación (extra_markets.approval): IC 95 % del log loss contra la referencia
  completamente debajo de 0, la distribución también, ninguna línea peor y
  calibración sin desviaciones grandes. Por mercado y por liga.

Escribe reports/params-mercados.json, reports/mercados-seleccion.json,
reports/mercados-final-2025.json, reports/mercados-predicciones-2025.csv,
reports/mercados-aprobados.json (lo que lee el servicio) y
reports/mercados-2025.md.
"""
import argparse
import hashlib
import itertools
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from analisis_model.config import PARAMS_EUROPE_FILE, PARAMS_FILE
from analisis_model.data import LIGA_MX_API_ID
from analisis_model.extra_data import EXTRA_LEAGUES, load_extra_matches
from analisis_model.extra_markets import (
    APPROVED_FILE,
    BOOT,
    CAL_MAX_GAP,
    CAL_MIN_N,
    CAL_Z,
    MARKETS,
    TUNED_ON,
    approval,
    build_engine,
    evaluate_market,
    market_model_version,
    market_view,
    reference_view,
    walk_forward_extra,
)

REPORTS = PARAMS_FILE.parent
PARAMS_JSON = REPORTS / "params-mercados.json"
SEL_JSON = REPORTS / "mercados-seleccion.json"
FINAL_JSON = REPORTS / "mercados-final-2025.json"
FINAL_PRED = REPORTS / "mercados-predicciones-2025.csv"
REPORT_MD = REPORTS / "mercados-2025.md"

HISTORY_SEASON = 2022
SELECTION_SEASONS = TUNED_ON  # (2023, 2024)
TEST_SEASON = 2025

# Una primera corrida con rejillas más chicas eligió varias veces el borde
# (encogimiento 100, ξ 0.005 en tarjetas, ξ 0.008, árbitro 100); se ampliaron
# antes de evaluar 2025 para que el óptimo quede dentro.
COUNT_GRID = {"xi": [0.0, 0.001, 0.002, 0.004, 0.008, 0.012], "ridge": [5.0, 10.0, 20.0, 50.0, 100.0, 200.0, 500.0]}
CARDS_GRID = {"xi": [0.0, 0.002, 0.005, 0.008], "ridge": [10.0, 20.0, 50.0, 100.0, 200.0, 500.0]}
CARDS_REF_GRID = {**CARDS_GRID, "ref_ridge": [20.0, 100.0, 300.0, 1000.0]}
HT_GRID = {"xi": [0.001, 0.002, 0.003, 0.005], "ridge": [2.0, 5.0, 10.0, 20.0, 50.0]}

# grupo de configuraciones que puede usar cada mercado
MARKET_GROUP = {
    "corners_total": "corners", "corners_team": "corners",
    "shots_on_target_total": "sot", "shots_on_target_team": "sot",
    "cards_total": "cards", "cards_total_referee": "cards_ref",
    "first_half_result": "ht", "first_half_goals": "ht",
}
FAMILIES = ("poisson", "negbin")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _json_default(o):
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, pd.Timestamp):
        return o.strftime("%Y-%m-%d")
    raise TypeError(type(o))


def write_json(path, obj) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=_json_default), encoding="utf-8")


def params_hash(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]


# ------------------------------------------------------------------- datos
def dc_params_for(lid: int) -> dict:
    """Parámetros del Dixon-Coles que usa hoy el servicio en esa liga."""
    path = PARAMS_FILE if lid == LIGA_MX_API_ID else PARAMS_EUROPE_FILE
    p = json.loads(path.read_text(encoding="utf-8"))["dixon_coles"]
    keep = ("xi", "ridge", "newcomer_prior", "team_home_ridge", "use_phase")
    return {k: v for k, v in p.items() if k in keep}


def load_data(max_season: int) -> dict:
    """{liga: {"matches", "summary"}} con temporadas 2022..max_season."""
    out = {}
    for lid in EXTRA_LEAGUES:
        m, excluded = load_extra_matches(lid)
        m = m[(m["season"] >= HISTORY_SEASON) & (m["season"] <= max_season)].reset_index(drop=True)
        excluded = excluded[(excluded["season"] >= HISTORY_SEASON) & (excluded["season"] <= max_season)]
        summ = {}
        for s, g in m.groupby("season"):
            summ[int(s)] = {"partidos": len(g), "con_estadisticas": int(g["has_stats"].sum()),
                            "sin_estadisticas": int((~g["has_stats"]).sum()), "con_medio_tiempo": int(g["has_ht"].sum()),
                            "con_arbitro": int(g["referee"].notna().sum()),
                            "liguilla": int(g["playoff"].sum()) if lid == LIGA_MX_API_ID else 0,
                            "excluidos_por_ronda": int((excluded["season"] == s).sum())}
        out[lid] = {"matches": m, "summary": summ}
        log(f"{EXTRA_LEAGUES[lid]}: {len(m)} partidos, {int(m['has_stats'].sum())} con estadísticas, "
            f"{len(excluded)} excluidos por ronda")
    return out


# ------------------------------------------------------------------ rejillas
def grid(g: dict, base: dict) -> list[dict]:
    return [{**base, **dict(zip(g, vals))} for vals in itertools.product(*g.values())]


def group_specs(lid: int) -> dict[str, list[dict]]:
    return {
        "corners": grid(COUNT_GRID, {"kind": "count", "stat": "corners"}),
        "sot": grid(COUNT_GRID, {"kind": "count", "stat": "sot"}),
        "cards": grid(CARDS_GRID, {"kind": "count", "stat": "cards"}),
        "cards_ref": grid(CARDS_REF_GRID, {"kind": "count", "stat": "cards"}),
        "ht": grid(HT_GRID, {"kind": "ht_dc"}) + [{"kind": "ft_scaled", "dc": dc_params_for(lid)}],
    }


def spec_key(spec: dict) -> str:
    return json.dumps(spec, sort_keys=True)


# --------------------------------------------------------------- paralelo
_DATA: dict | None = None


def _init(data: dict) -> None:
    global _DATA
    _DATA = data


def _task(args):
    key, lid, spec, season = args
    return key, walk_forward_extra(_DATA[lid], build_engine(spec), season)


def run_tasks(matches_by_league: dict, tasks: list[tuple], workers: int | None) -> dict:
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    t0 = time.time()
    out = {}
    # las tareas más largas (temporadas con más historial) primero
    tasks = sorted(tasks, key=lambda t: -t[3])
    if workers == 1:
        _init(matches_by_league)
        it = map(_task, tasks)
        for i, (k, df) in enumerate(it, 1):
            out[k] = df
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(matches_by_league,)) as ex:
            for i, (k, df) in enumerate(ex.map(_task, tasks, chunksize=2), 1):
                out[k] = df
                if i % 200 == 0:
                    log(f"  {i}/{len(tasks)} tareas ({time.time() - t0:.0f} s)")
    log(f"  {len(tasks)} tareas en {time.time() - t0:.0f} s con {workers} procesos")
    return out


# ---------------------------------------------------------------- selección
def candidates(market: str, specs: list[dict]) -> list[tuple[dict, str | None]]:
    if MARKETS[market]["kind"] in ("total", "team"):
        return [(s, f) for s in specs for f in FAMILIES]
    return [(s, None) for s in specs]


def brief(m: dict) -> dict:
    """Métricas principales de evaluate_market (sin tablas)."""
    return {k: m[k] for k in ("n", "ll_model", "ll_ref", "ll_diff", "brier_model", "brier_ref", "dist")} | {
        "expected_mean": m.get("expected_mean")}


def run_selection(workers: int | None) -> None:
    t0 = time.time()
    data = load_data(max(SELECTION_SEASONS))
    assert all(d["matches"]["season"].max() <= max(SELECTION_SEASONS) for d in data.values())
    matches = {lid: d["matches"] for lid, d in data.items()}
    specs = {lid: group_specs(lid) for lid in EXTRA_LEAGUES}
    tasks = [((lid, g, i, s), lid, spec, s)
             for lid in EXTRA_LEAGUES for g, lst in specs[lid].items() for i, spec in enumerate(lst)
             for s in SELECTION_SEASONS]
    log(f"Selección 2023 y 2024: {len(tasks)} tareas (walk-forward por día)")
    res = run_tasks(matches, tasks, workers)

    params, sel = {}, {"leagues": {}}
    for lid in EXTRA_LEAGUES:
        params[str(lid)] = {}
        sel["leagues"][str(lid)] = {"name": EXTRA_LEAGUES[lid], "data": data[lid]["summary"], "markets": {}}
        for market, group in MARKET_GROUP.items():
            lst = specs[lid][group]
            preds = [pd.concat([res[(lid, group, i, s)] for s in SELECTION_SEASONS], ignore_index=True)
                     for i in range(len(lst))]
            ref = reference_view(market, matches[lid], preds[0])
            rows = []
            for i, spec in enumerate(lst):
                for fam in (FAMILIES if MARKETS[market]["kind"] in ("total", "team") else (None,)):
                    v = market_view(market, preds[i], fam)
                    rows.append({"i": i, "spec": spec, "family": fam, "ll": float(v["match_ll"].mean()),
                                 "dist_ll": None if v["dist_ll"] is None else float(v["dist_ll"].mean()),
                                 "by_season": {int(s): float(v["match_ll"][(preds[i]["season"] == s).to_numpy()].mean())
                                               for s in SELECTION_SEASONS}})
            rows.sort(key=lambda r: r["ll"])
            best = rows[0]
            choice = {"spec": best["spec"], "family": best["family"]}
            version = market_model_version(market, lid, choice)
            params[str(lid)][market] = {**choice, "model_version": version}
            m_eval = evaluate_market(market, market_view(market, preds[best["i"]], best["family"]), ref, n_boot=500)
            info = {
                "choice": choice, "model_version": version,
                "ref_ll": float(ref["match_ll"].mean()),
                "ranking": [{k: r[k] for k in ("spec", "family", "ll", "dist_ll", "by_season")} for r in rows[:8]],
                "n_candidates": len(rows),
                "selection_metrics": brief(m_eval),
            }
            if MARKETS[market]["kind"] in ("total", "team"):
                for fam in FAMILIES:
                    b = min((r for r in rows if r["family"] == fam), key=lambda r: r["ll"])
                    info[f"best_{fam}"] = {"spec": b["spec"], "ll": b["ll"], "dist_ll": b["dist_ll"]}
                p = preds[best["i"]]
                info["dispersion"] = {
                    "phi_team": float(p["phi_team"].mean()), "phi_total": float(p["phi_total"].mean()),
                    "size_team": float(p["size_team"].median()), "size_total": float(p["size_total"].median()),
                }
            if MARKETS[market]["kind"] in ("ht_result", "ht_goals"):
                info["best_by_method"] = {
                    kind: min(({"spec": r["spec"], "ll": r["ll"]} for r in rows if r["spec"]["kind"] == kind),
                              key=lambda r: r["ll"])
                    for kind in ("ht_dc", "ft_scaled")
                }
            sel["leagues"][str(lid)]["markets"][market] = info
            log(f"{EXTRA_LEAGUES[lid]} · {market}: {version} (log loss {best['ll']:.4f} vs referencia "
                f"{info['ref_ll']:.4f})")
    payload = {"tuned_on_seasons": list(SELECTION_SEASONS), "history_from": HISTORY_SEASON, "leagues": params}
    h = params_hash(payload)
    payload["params_hash"] = h
    write_json(PARAMS_JSON, payload)
    sel.update({"params_hash": h, "grids": {"count": COUNT_GRID, "cards": CARDS_GRID, "cards_ref": CARDS_REF_GRID,
                                            "ht_dc": HT_GRID}, "seconds": time.time() - t0})
    write_json(SEL_JSON, sel)
    log(f"Selección lista en {time.time() - t0:.0f} s. Escrito {PARAMS_JSON.name} y {SEL_JSON.name}.")


# -------------------------------------------------------------------- final
def load_frozen() -> dict:
    if not (PARAMS_JSON.exists() and SEL_JSON.exists()):
        sys.exit("Primero corre: python run_mercados.py seleccion")
    params = json.loads(PARAMS_JSON.read_text(encoding="utf-8"))
    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    body = {k: v for k, v in params.items() if k != "params_hash"}
    if params_hash(body) != params.get("params_hash") or params["params_hash"] != sel["params_hash"]:
        sys.exit("reports/params-mercados.json no es el que escribió `seleccion` (cambió a mano).")
    return params


def run_final(workers: int | None, repeat: bool) -> None:
    t0 = time.time()
    params = load_frozen()
    h = params["params_hash"]
    if FINAL_JSON.exists():
        prev = json.loads(FINAL_JSON.read_text(encoding="utf-8"))
        if prev.get("params_hash") == h and not repeat:
            log("2025 ya se evaluó con estos parámetros; no se repite (usa --repetir para recalcular, da lo mismo).")
            return
        if prev.get("params_hash") != h:
            log("AVISO: 2025 ya se evaluó con otros parámetros; esta ya no es una prueba limpia.")
    data = load_data(TEST_SEASON)
    matches = {lid: d["matches"] for lid, d in data.items()}
    tasks, keys = [], {}
    for lid in EXTRA_LEAGUES:
        for market, choice in params["leagues"][str(lid)].items():
            k = (lid, spec_key(choice["spec"]))
            keys[(lid, market)] = k
            if k not in {t[0] for t in tasks}:
                tasks.append((k, lid, choice["spec"], TEST_SEASON))
    log(f"Prueba final 2025 (una sola vez): {len(tasks)} tareas")
    res = run_tasks(matches, tasks, workers)

    final = {"params_hash": h, "test_season": TEST_SEASON, "boot": BOOT, "leagues": {}}
    approved = {"test_season": TEST_SEASON, "tuned_on_seasons": list(SELECTION_SEASONS), "params_hash": h,
                "leagues": {}}
    pred_rows = []
    for lid in EXTRA_LEAGUES:
        lf = final["leagues"][str(lid)] = {"name": EXTRA_LEAGUES[lid], "data": data[lid]["summary"], "markets": {}}
        la = approved["leagues"][str(lid)] = {"name": EXTRA_LEAGUES[lid], "markets": {}}
        for market, choice in params["leagues"][str(lid)].items():
            pred = res[keys[(lid, market)]]
            assert (pred["season"] == TEST_SEASON).all()
            assert (pd.to_datetime(pred["last_history_date"]) < pd.to_datetime(pred["date"])).all()
            mv = market_view(market, pred, choice["family"])
            rv = reference_view(market, matches[lid], pred)
            m = evaluate_market(market, mv, rv)
            dec = approval(market, m)
            lf["markets"][market] = {**m, **dec, "choice": choice}
            la["markets"][market] = {"approved": dec["approved"], "reasons": dec["reasons"],
                                     "model_version": choice["model_version"], "spec": choice["spec"],
                                     "family": choice["family"]}
            for j, lab in enumerate(mv["labels"]):
                pred_rows.append(pd.DataFrame({
                    "league": lid, "market": market, "line": lab, "fixture_id": pred["fixture_id"],
                    "date": pred["date"], "p_model": mv["p"][:, j], "p_ref": rv["p"][:, j], "y": mv["y"][:, j]}))
            log(f"{EXTRA_LEAGUES[lid]} · {market}: {'APROBADO' if dec['approved'] else 'no aprobado'} "
                f"(dif. log loss {m['ll_diff']['mean']:+.4f}, IC {m['ll_diff']['low']:+.4f} a {m['ll_diff']['high']:+.4f})")
    pd.concat(pred_rows, ignore_index=True).to_csv(FINAL_PRED, index=False)
    final["seconds"] = time.time() - t0
    write_json(FINAL_JSON, final)
    write_json(APPROVED_FILE, approved)
    log(f"Prueba final lista en {time.time() - t0:.0f} s. Escrito {FINAL_JSON.name} y {APPROVED_FILE.name}.")


# ------------------------------------------------------------------- reporte
def pct(x) -> str:
    return "—" if x is None else f"{100 * x:.1f} %"


def num(x, d=4) -> str:
    return "—" if x is None else f"{x:.{d}f}"


def ci(d: dict, digits=4) -> str:
    return f"{d['mean']:+.{digits}f} ({d['low']:+.{digits}f} a {d['high']:+.{digits}f})"


def spec_text(choice: dict) -> str:
    s, fam = choice["spec"], choice.get("family")
    if s["kind"] == "count":
        t = f"{'binomial negativa' if fam == 'negbin' else 'Poisson'}, ξ = {s['xi']:g}, encogimiento = {s['ridge']:g}"
        if s.get("ref_ridge") is not None:
            t += f", árbitro = {s['ref_ridge']:g}"
        return t
    if s["kind"] == "ht_dc":
        return f"Dixon-Coles con marcadores al descanso (ξ = {s['xi']:g}, encogimiento = {s['ridge']:g})"
    return "Dixon-Coles actual × fracción de goles en el primer tiempo"


MARKET_TEXT = {
    "corners_total": "Total de córners del partido. Líneas 7.5 a 12.5.",
    "corners_team": "Córners de cada equipo (local y visitante). Líneas 3.5 a 6.5 para cada uno.",
    "shots_on_target_total": "Total de tiros a puerta del partido. Líneas 6.5 a 10.5.",
    "shots_on_target_team": "Tiros a puerta de cada equipo. Líneas 2.5 a 5.5 para cada uno.",
    "cards_total": "Tarjetas del partido (amarillas + rojas), sin usar el árbitro. Es lo que el servicio puede "
                   "dar casi siempre: hoy el árbitro no está cargado antes del partido. Líneas 2.5 a 6.5.",
    "cards_total_referee": "Las mismas tarjetas, pero con el efecto del árbitro designado. El servicio solo la "
                           "usaría cuando el partido ya tenga árbitro en la base. Líneas 2.5 a 6.5.",
    "first_half_result": "Resultado al descanso: local, empate o visitante.",
    "first_half_goals": "Goles del primer tiempo: más o menos de 0.5 y 1.5.",
}
TRIED = {
    "corners": "Modelo por equipo: tendencia a generar y a conceder córners, ventaja de local, decaimiento "
               "exponencial ξ (vida media ln 2 / ξ días) y encogimiento L2 hacia el promedio de la liga. "
               f"Rejilla: ξ ∈ {COUNT_GRID['xi']}, encogimiento ∈ {COUNT_GRID['ridge']}, y para cada una Poisson y "
               "binomial negativa (42 × 2 = 84 candidatos por liga).",
    "sot": "El mismo modelo con tiros a puerta. Misma rejilla (84 candidatos por liga).",
    "cards": "Modelo por equipo: tendencia de cada equipo a recibir tarjetas y del rival a provocarlas, ventaja de "
             f"local, ξ y encogimiento. Rejilla sin árbitro: ξ ∈ {CARDS_GRID['xi']}, encogimiento ∈ "
             f"{CARDS_GRID['ridge']}, Poisson y binomial negativa (48 candidatos). Con árbitro se agrega el efecto "
             f"de cada árbitro con su propio encogimiento ∈ {CARDS_REF_GRID['ref_ridge']} (192 candidatos).",
    "ht": "Dos caminos: (a) Dixon-Coles ajustado con los marcadores al medio tiempo, rejilla ξ ∈ "
          f"{HT_GRID['xi']} × encogimiento ∈ {HT_GRID['ridge']}; (b) el Dixon-Coles actual del servicio (marcador "
          "final) con sus goles esperados multiplicados por la fracción histórica de goles que la liga anota en el "
          "primer tiempo (Poisson independientes). Se quedó el de menor log loss en 2023–2024 en cada liga.",
}


def grid_edges(sel: dict) -> list[tuple[str, str, str]]:
    """Elecciones en el valor más alto de su rejilla (ξ, encogimiento o árbitro)."""
    out = []
    for l, L in sel["leagues"].items():
        for market, info in L["markets"].items():
            s = info["choice"]["spec"]
            if s["kind"] == "count":
                g = CARDS_REF_GRID if s.get("ref_ridge") is not None else (CARDS_GRID if s["stat"] == "cards" else COUNT_GRID)
            elif s["kind"] == "ht_dc":
                g = HT_GRID
            else:
                continue
            hits = []
            if s["xi"] == max(g["xi"]):
                hits.append(f"ξ = {s['xi']:g} (máximo probado)")
            if s["ridge"] == max(g["ridge"]):
                hits.append(f"encogimiento = {s['ridge']:g} (máximo probado)")
            if s.get("ref_ridge") is not None and s["ref_ridge"] == max(g["ref_ridge"]):
                hits.append(f"encogimiento del árbitro = {s['ref_ridge']:g} (máximo probado)")
            if hits:
                out.append((l, market, ", ".join(hits)))
    return out


def build_report(sel: dict, final: dict) -> str:
    L = []
    leagues = list(final["leagues"])
    names = {l: final["leagues"][l]["name"] for l in leagues}
    L.append("# Mercados adicionales: prueba final 2025\n")
    L.append("Córners, tiros a puerta, tarjetas y primer tiempo en Liga MX, Premier League, La Liga, Serie A, "
             "Bundesliga y Ligue 1. Cada liga se modeló por separado. Los parámetros se eligieron con 2023 y 2024 "
             "y la temporada 2025 se evaluó una sola vez, con esos parámetros congelados. Solo los mercados "
             "aprobados aparecen en el servicio (`extra_markets` de `POST /predictions`).\n")
    L.append("Se genera con `python run_mercados.py todo`.\n")

    L.append("## Resumen: mercados aprobados por liga\n")
    L.append("| Mercado | " + " | ".join(names[l] for l in leagues) + " |")
    L.append("|---|" + "---|" * len(leagues))
    for market in MARKETS:
        cells = []
        for l in leagues:
            m = final["leagues"][l]["markets"][market]
            cells.append("✅ sí" if m["approved"] else "❌ no")
        L.append(f"| {MARKETS[market]['label']} | " + " | ".join(cells) + " |")
    L.append("")
    tot = sum(m["approved"] for l in leagues for m in final["leagues"][l]["markets"].values())
    L.append(f"Aprobados: {tot} de {len(leagues) * len(MARKETS)} combinaciones de mercado y liga.\n")

    L.append("## Cómo leer los números\n")
    L.append("- **Log loss**: castigo por cada predicción; más bajo es mejor. Si un modelo da 80 % a algo que no pasa, "
             "el castigo es grande. Es la medida principal porque premia probabilidades honestas, no solo acertar.")
    L.append("- **Brier**: error cuadrático de la probabilidad (0 = perfecto). Más bajo es mejor.")
    L.append("- **Referencia**: la frecuencia histórica de la liga con los partidos anteriores al día del partido. "
             "Por ejemplo, si en los partidos anteriores de la Premier hubo más de 9.5 córners el 52 % de las veces, "
             "la referencia dice 52 % para todos los partidos. Un modelo solo sirve si conoce a los equipos mejor "
             "que ese promedio.")
    L.append("- **Diferencia (IC 95 %)**: log loss del modelo − log loss de la referencia, por partido. Negativo = el "
             "modelo es mejor. El intervalo sale de un bootstrap pareado: se remuestrean los partidos "
             f"{BOOT} veces y se ve entre qué valores queda la diferencia. Si el intervalo entero está debajo de 0, la "
             "mejora no es suerte.")
    L.append("- **Log loss del mercado**: el promedio, por partido, del log loss de todas sus líneas (más/menos de "
             "cada línea). En el resultado al descanso es el log loss de local/empate/visitante.")
    L.append("- **Distribución**: el log loss de la probabilidad que el modelo dio al conteo exacto que ocurrió "
             "(por ejemplo, exactamente 10 córners). Mide la distribución completa que devuelve el servicio.")
    L.append("- **Calibración**: todas las probabilidades se agrupan en rangos de 10 % y se compara la probabilidad "
             "media con lo que pasó. Si el modelo dice 70 % en un grupo de partidos, debería pasar cerca del 70 %.")
    L.append("")
    L.append("## Regla de aprobación\n")
    L.append("Un mercado se aprueba en una liga solo si en la prueba final 2025 cumple todo esto:\n")
    L.append("1. El log loss del mercado es mejor que la referencia con el IC 95 % completamente debajo de 0.")
    L.append("2. Si el mercado devuelve una distribución (conteos y goles del primer tiempo), su log loss también "
             "mejora con IC debajo de 0.")
    L.append("3. Ninguna línea es significativamente peor que la referencia (IC completamente arriba de 0).")
    L.append(f"4. Calibración sin desviaciones grandes: en ningún rango con al menos {CAL_MIN_N} probabilidades la "
             f"frecuencia real se aleja más de {100 * CAL_MAX_GAP:.0f} puntos de la probabilidad media con una "
             f"diferencia mayor a {CAL_Z} errores estándar.")
    L.append("")
    L.append("Las tarjetas se evalúan dos veces. **Sin árbitro** es lo que el servicio puede dar hoy, porque la base "
             "casi nunca tiene el árbitro antes del partido (0 de 260 partidos por jugar en la Premier). **Con "
             "árbitro** mide cuánto ayudaría conocerlo. El servicio solo la usa cuando el partido ya tiene árbitro "
             "y esa variante quedó aprobada.\n")

    L.append("## Datos\n")
    L.append("Partidos terminados por temporada. En las ligas europeas solo la liga regular: la promoción y los "
             "desempates no se usan ni para entrenar ni para evaluar. En Liga MX se usan todos los partidos, igual "
             "que el modelo actual, liguilla incluida. Los partidos sin estadísticas completas no se usan en los "
             "mercados de córners, tiros a puerta ni tarjetas.\n")
    L.append("| Liga | Temporada | Partidos | Con estadísticas | Sin estadísticas | Con árbitro | Excluidos por ronda | Liguilla |")
    L.append("|---|---|---|---|---|---|---|---|")
    for l in leagues:
        for s, d in final["leagues"][l]["data"].items():
            L.append(f"| {names[l]} | {s} | {d['partidos']} | {d['con_estadisticas']} | {d['sin_estadisticas']} | "
                     f"{d['con_arbitro']} | {d['excluidos_por_ronda']} | {d['liguilla']} |")
    L.append("")
    L.append("2022 es solo historial inicial. 2023 y 2024 eligen los parámetros. 2025 es la prueba final. Cada "
             "predicción usa solo partidos de días anteriores, y el modelo se reajusta antes de cada día con "
             "partidos.\n")
    L.append("Nota de transparencia: una primera selección con rejillas más chicas eligió varias veces el valor "
             "máximo probado (encogimiento 100, ξ 0.005 en tarjetas, encogimiento del árbitro 100). Las rejillas se "
             "ampliaron y la selección se repitió **antes** de mirar 2025; la temporada 2025 se evaluó una sola "
             "vez, con la selección ampliada.\n")
    edges = grid_edges(sel)
    if edges:
        L.append("Aun con las rejillas ampliadas, estas elecciones quedaron en el borde. No se volvió a ampliar "
                 "porque 2025 ya se había evaluado; ampliar ahora sería elegir mirando la prueba final.\n")
        for l, market, what in edges:
            m = final["leagues"][l]["markets"][market]
            L.append(f"- {names[l]} · {MARKETS[market]['label']}: {what} "
                     f"({'aprobado' if m['approved'] else 'no aprobado'}).")
        L.append("")
        L.append("Un encogimiento del árbitro de 1000 significa que el efecto del árbitro queda prácticamente en "
                 "cero: en esas ligas conocer al árbitro casi no cambia la predicción. Un encogimiento de 500 en un "
                 "total deja a todos los equipos casi en el promedio de la liga.\n")

    for market in MARKETS:
        group = MARKET_GROUP[market]
        L.append(f"## {MARKETS[market]['label']}\n")
        L.append(MARKET_TEXT[market] + "\n")
        L.append("**Qué se probó.** " + TRIED["cards" if group == "cards_ref" else group] + "\n")
        if MARKETS[market]["kind"] in ("total", "team"):
            L.append("**Sobredispersión (2023–2024).** φ es la varianza de los residuos entre la media: con "
                     "Poisson debería ser cerca de 1, y si es mayor hay sobredispersión. La familia se eligió por log "
                     "loss en 2023–2024.\n")
            L.append("| Liga | φ por equipo | φ total | Mejor Poisson | Mejor binomial negativa | Elegida |")
            L.append("|---|---|---|---|---|---|")
            for l in leagues:
                info = sel["leagues"][l]["markets"][market]
                d = info["dispersion"]
                L.append(f"| {names[l]} | {d['phi_team']:.2f} | {d['phi_total']:.2f} | "
                         f"{info['best_poisson']['ll']:.4f} | {info['best_negbin']['ll']:.4f} | "
                         f"{'binomial negativa' if info['choice']['family'] == 'negbin' else 'Poisson'} |")
            L.append("")
        if group == "ht":
            L.append("**Comparación de los dos caminos (log loss 2023–2024).**\n")
            L.append("| Liga | Dixon-Coles al descanso | Dixon-Coles actual × fracción | Elegido |")
            L.append("|---|---|---|---|")
            for l in leagues:
                info = sel["leagues"][l]["markets"][market]
                b = info["best_by_method"]
                L.append(f"| {names[l]} | {b['ht_dc']['ll']:.4f} | {b['ft_scaled']['ll']:.4f} | "
                         f"{'Dixon-Coles al descanso' if info['choice']['spec']['kind'] == 'ht_dc' else 'actual × fracción'} |")
            L.append("")
        L.append("**Parámetros elegidos y resultado en 2025.**\n")
        L.append("| Liga | Parámetros (2023–2024) | Partidos | Log loss modelo | Log loss referencia | "
                 "Diferencia (IC 95 %) | Brier modelo / ref. | Distribución: diferencia (IC 95 %) | Aprobado |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for l in leagues:
            m = final["leagues"][l]["markets"][market]
            dist = ci(m["dist"]["diff"]) if m["dist"] else "—"
            L.append(f"| {names[l]} | {spec_text(m['choice'])} | {m['n']} | {m['ll_model']:.4f} | {m['ll_ref']:.4f} | "
                     f"{ci(m['ll_diff'])} | {m['brier_model']:.4f} / {m['brier_ref']:.4f} | {dist} | "
                     f"{'sí' if m['approved'] else 'no'} |")
        L.append("")
        why = []
        for l in leagues:
            m = final["leagues"][l]["markets"][market]
            if m["approved"]:
                why.append(f"- **{names[l]}**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor "
                           "y la calibración no tiene desviaciones grandes.")
            else:
                why.append(f"- **{names[l]}**: no aprobado: " + "; ".join(m["reasons"]) + ".")
        L.append("**Por qué.**\n")
        L.extend(why)
        L.append("")
        L.append("<details><summary>Resultados por línea (2025)</summary>\n")
        L.append("| Liga | Línea | Frecuencia real | Prob. media modelo | Log loss modelo | Log loss ref. | "
                 "Diferencia (IC 95 %) | Brier modelo / ref. |")
        L.append("|---|---|---|---|---|---|---|---|")
        for l in leagues:
            for ln in final["leagues"][l]["markets"][market]["lines"]:
                L.append(f"| {names[l]} | {ln['line']} | {pct(ln['freq'])} | {pct(ln['p_model'])} | {ln['ll_model']:.4f} | "
                         f"{ln['ll_ref']:.4f} | {ci(ln['diff'])} | {ln['brier_model']:.4f} / {ln['brier_ref']:.4f} |")
        L.append("\n</details>\n")
        L.append("<details><summary>Calibración (2025, rangos de 10 %)</summary>\n")
        L.append("| Liga | Rango | n | Prob. media | Frecuencia real |")
        L.append("|---|---|---|---|---|")
        for l in leagues:
            for r in final["leagues"][l]["markets"][market]["calibration"]:
                if r["n"]:
                    L.append(f"| {names[l]} | {r['bin']} | {r['n']} | {pct(r['p_mean'])} | {pct(r['freq'])} |")
        L.append("\n</details>\n")

    L.append("## Qué significa para la interfaz\n")
    L.append("- Solo se muestran los mercados con ✅ en la tabla de resumen, cada uno en su liga. El servicio los "
             "devuelve en `extra_markets` con sus líneas, su valor esperado, su distribución y su propio "
             "`model_version`.")
    L.append("- Un ❌ no significa que el modelo sea inútil. Significa que en 2025 no superó con claridad a la "
             "frecuencia histórica de la liga, o que alguna de sus probabilidades se alejó de lo que pasó. Mostrarlo "
             "sería presentar como pronóstico algo que no demostró serlo.")
    L.append("- El modelo de cada mercado se reajusta cada día con los partidos anteriores. Los parámetros (ξ, "
             "encogimiento, familia) quedan fijos hasta que se vuelva a correr la selección.")
    return "\n".join(L) + "\n"


def write_report() -> None:
    if not (SEL_JSON.exists() and FINAL_JSON.exists()):
        sys.exit("Faltan mercados-seleccion.json o mercados-final-2025.json.")
    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    final = json.loads(FINAL_JSON.read_text(encoding="utf-8"))
    REPORT_MD.write_text(build_report(sel, final), encoding="utf-8")
    log(f"Escrito {REPORT_MD}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paso", choices=["todo", "seleccion", "final", "reporte"])
    ap.add_argument("--procesos", type=int, default=None, help="procesos en paralelo (por defecto núcleos − 1)")
    ap.add_argument("--repetir", action="store_true", help="final: recalcular aunque ya se haya evaluado")
    a = ap.parse_args()
    t0 = time.time()
    if a.paso in ("todo", "seleccion"):
        run_selection(a.procesos)
    if a.paso in ("todo", "final"):
        run_final(a.procesos, a.repetir)
    if a.paso in ("todo", "final", "reporte"):
        write_report()
    log(f"Total: {(time.time() - t0) / 60:.1f} min")


if __name__ == "__main__":
    main()
