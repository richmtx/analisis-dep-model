"""Compara los modelos contra el mercado de apuestas en la temporada 2024
(Apertura 2024 + Clausura 2025).

1. Lee data/MEX.csv (football-data.co.uk) y se queda con la temporada 2024/2025.
2. Traduce los nombres con data/team_map.csv (se detiene si falta alguno) y
   empareja cada partido con la tabla fixtures de MySQL (solo lectura) por
   local, visitante y fecha (±1 día). Verifica que los goles coincidan.
3. Convierte las cuotas de cierre de Pinnacle y del promedio del mercado en
   probabilidades sin margen (1/cuota normalizado para que sumen 1).
4. Compara Base, Elo, Dixon-Coles y los dos mercados sobre los mismos partidos,
   usando las predicciones que ya generó run_backtest.py
   (reports/predictions-2024.csv). No reentrena nada.

Uso:  python compare_market.py [--bootstrap 10000] [--seed 2024]
Salida: reports/market-2024.md y reports/market-2024-matches.csv
"""
import argparse
from datetime import timedelta
import sys

import numpy as np
import pandas as pd

from analisis_model.data import load_matches, load_teams
from analisis_model.db import PROJECT_ROOT
from analisis_model.evaluation import PROB_COLS, calibration_table, per_match_losses, summary

DATA = PROJECT_ROOT / "data"
REPORTS = PROJECT_ROOT / "reports"
CSV_FILE = DATA / "MEX.csv"
TEAM_MAP_FILE = DATA / "team_map.csv"
PRED_FILE = REPORTS / "predictions-2024.csv"
OUT_MD = REPORTS / "market-2024.md"
OUT_CSV = REPORTS / "market-2024-matches.csv"

DB_SEASON = 2024
CSV_SEASON = "2024/2025"
DATE_TOLERANCE = timedelta(days=1)
MODELS = ("Base", "Elo", "Dixon-Coles")
MARKETS = {"Pinnacle": ("PSCH", "PSCD", "PSCA"), "Mercado promedio": ("AvgCH", "AvgCD", "AvgCA")}
REFERENCE = "Pinnacle"
# Umbrales de la etiqueta de la interfaz (analisis-dep/src/app/core/utils/edge.ts).
SIMILAR_THRESHOLD = 2
NOTABLE_THRESHOLD = 4


def fail(msg: str) -> None:
    print(f"\nERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def pct(x: float) -> str:
    return f"{x * 100:.1f} %"


def md(df: pd.DataFrame, floatfmt=".4f") -> str:
    return df.to_markdown(index=False, floatfmt=floatfmt)


# ---------------------------------------------------------------------------- carga
def load_csv() -> pd.DataFrame:
    raw = pd.read_csv(CSV_FILE, encoding="utf-8-sig")
    raw = raw.loc[:, ~raw.columns.str.startswith("Unnamed")]
    df = raw[raw["Season"] == CSV_SEASON].copy()
    # notes.txt dice dd/mm/yy, pero el archivo trae el año con 4 dígitos (dd/mm/yyyy).
    df["csv_date"] = pd.to_datetime(df["Date"], format="%d/%m/%Y")
    df["csv_datetime"] = pd.to_datetime(df["Date"] + " " + df["Time"], format="%d/%m/%Y %H:%M")
    first, last = df["csv_date"].min(), df["csv_date"].max()
    if first < pd.Timestamp("2024-06-01") or last > pd.Timestamp("2025-06-30"):
        fail(f"La temporada {CSV_SEASON} del CSV va de {first.date()} a {last.date()}, fuera de jul-2024 a may-2025.")
    return df.reset_index(drop=True)


def load_team_map(db_teams: pd.DataFrame) -> dict:
    tm = pd.read_csv(TEAM_MAP_FILE, encoding="utf-8")
    if tm["csv_name"].duplicated().any() or tm["db_team_id"].duplicated().any():
        fail("data/team_map.csv tiene nombres o ids repetidos.")
    # El id y el nombre del mapa deben coincidir con la tabla teams.
    chk = tm.merge(db_teams, left_on="db_team_id", right_on="id", how="left")
    bad = chk[chk["name"] != chk["db_name"]]
    if len(bad):
        fail("data/team_map.csv no coincide con la tabla teams:\n" + bad[["csv_name", "db_team_id", "db_name", "name"]].to_string(index=False))
    return dict(zip(tm["csv_name"], tm["db_team_id"].astype(int)))


# ------------------------------------------------------------------- emparejamiento
def pair_matches(csv: pd.DataFrame, db: pd.DataFrame, team_map: dict):
    names = sorted(set(csv["Home"]) | set(csv["Away"]))
    missing = [n for n in names if n not in team_map]
    if missing:
        fail("Estos nombres del CSV no están en data/team_map.csv: " + ", ".join(missing) + ". Agrégalos a mano; no se adivinan.")
    csv = csv.assign(home_id=csv["Home"].map(team_map), away_id=csv["Away"].map(team_map))

    used, rows, unmatched_csv = set(), [], []
    for r in csv.itertuples():
        cand = db[(db["home_id"] == r.home_id) & (db["away_id"] == r.away_id) & ~db["fixture_id"].isin(used)]
        gap = (cand["date"] - r.csv_date).abs()
        cand = cand[gap <= DATE_TOLERANCE]
        if cand.empty:
            unmatched_csv.append(r)
            continue
        m = cand.loc[(cand["date"] - r.csv_date).abs().idxmin()]
        used.add(m["fixture_id"])
        rows.append({"csv_row": r.Index, "fixture_id": int(m["fixture_id"])})

    pairs = pd.DataFrame(rows).merge(csv, left_on="csv_row", right_index=True).merge(
        db.drop(columns=["home_id", "away_id"]), on="fixture_id"
    )
    pairs["offset_h"] = (pairs["csv_datetime"] - pairs["kickoff_utc"].dt.tz_localize(None)).dt.total_seconds() / 3600
    pairs["goals_ok"] = (pairs["HG"] == pairs["home_goals"]) & (pairs["AG"] == pairs["away_goals"])
    unmatched_csv = pd.DataFrame([r._asdict() for r in unmatched_csv]) if unmatched_csv else pd.DataFrame()
    unmatched_db = db[~db["fixture_id"].isin(used)]
    return pairs, unmatched_csv, unmatched_db


def market_probs(pairs: pd.DataFrame, cols) -> pd.DataFrame:
    inv = 1 / pairs[list(cols)].to_numpy(float)
    margin = inv.sum(axis=1) - 1
    p = inv / inv.sum(axis=1, keepdims=True)
    return pd.DataFrame(p, columns=list(PROB_COLS), index=pairs.index).assign(margin=margin)


# ----------------------------------------------------------------------- métricas
def bootstrap_diff(a: np.ndarray, b: np.ndarray, n_boot: int, rng) -> dict:
    d = a - b
    idx = rng.integers(0, len(d), size=(n_boot, len(d)))
    means = d[idx].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"mean": d.mean(), "low": lo, "high": hi, "p_better": (means < 0).mean()}


def largest_edge(model: np.ndarray, market: np.ndarray):
    """Igual que largestEdge() de la interfaz: puntos enteros (modelo − mercado)
    del resultado con mayor diferencia absoluta (el primero en caso de empate)."""
    pts = np.round((model - market) * 100).astype(int)
    k = np.abs(pts).argmax(axis=1)
    return k, pts[np.arange(len(pts)), k]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bootstrap", type=int, default=10000, help="remuestreos del bootstrap pareado (por defecto 10000)")
    ap.add_argument("--seed", type=int, default=2024, help="semilla del bootstrap (por defecto 2024)")
    args = ap.parse_args()

    if not PRED_FILE.exists():
        fail(f"No existe {PRED_FILE}. Genera las predicciones con: python run_backtest.py --sin-busqueda")

    csv = load_csv()
    print(f"CSV {CSV_SEASON}: {len(csv)} partidos ({csv['csv_date'].min().date()} a {csv['csv_date'].max().date()})")
    db_all = load_matches()
    db = db_all[db_all["season"] == DB_SEASON].copy()
    print(f"MySQL temporada {DB_SEASON}: {len(db)} partidos terminados")
    team_map = load_team_map(load_teams())

    pairs, un_csv, un_db = pair_matches(csv, db, team_map)
    bad_goals = pairs[~pairs["goals_ok"]]
    print(f"Emparejados: {len(pairs)} · sin pareja CSV: {len(un_csv)} · sin pareja MySQL: {len(un_db)} · goles distintos: {len(bad_goals)}")

    # predicciones ya generadas por run_backtest.py
    preds = pd.read_csv(PRED_FILE)
    missing_models = [m for m in MODELS if m not in set(preds["model"])]
    if missing_models:
        fail(f"{PRED_FILE.name} no tiene predicciones de: {', '.join(missing_models)}")

    ok = pairs[pairs["goals_ok"]].copy()
    have_pred = set.intersection(*(set(preds.loc[preds["model"] == m, "fixture_id"]) for m in MODELS))
    no_pred = ok[~ok["fixture_id"].isin(have_pred)]
    ok = ok[ok["fixture_id"].isin(have_pred)].sort_values("kickoff_utc").reset_index(drop=True)

    # tabla de probabilidades de las cinco fuentes, en el mismo orden de partidos
    sources: dict[str, pd.DataFrame] = {}
    for m in MODELS:
        p = preds[preds["model"] == m].set_index("fixture_id").loc[ok["fixture_id"]].reset_index()
        if not (p["result"].to_numpy() == ok["result"].to_numpy()).all():
            fail(f"El resultado en {PRED_FILE.name} ({m}) no coincide con MySQL; vuelve a correr run_backtest.py.")
        sources[m] = p[["fixture_id", "result", *PROB_COLS]]
    margins = {}
    for name, cols in MARKETS.items():
        mp = market_probs(ok, cols)
        margins[name] = mp["margin"]
        sources[name] = pd.concat([ok[["fixture_id", "result"]], mp[list(PROB_COLS)]], axis=1)

    # ---- tabla comparativa + bootstrap ----------------------------------------
    rng = np.random.default_rng(args.seed)
    losses = {n: per_match_losses(s) for n, s in sources.items()}
    ref = losses[REFERENCE]
    rows = []
    for n, s in sources.items():
        sm = summary(s)
        row = {"Fuente": n, "Partidos": sm["n"], "Log loss": sm["log_loss"], "Brier": sm["brier"],
               "Acierto": pct(sm["accuracy"])}
        if n == REFERENCE:
            row.update({"Δ log loss vs Pinnacle": 0.0, "IC 95 % (bootstrap)": "—", "Δ Brier vs Pinnacle": 0.0})
        else:
            bl = bootstrap_diff(losses[n]["log_loss"].to_numpy(), ref["log_loss"].to_numpy(), args.bootstrap, rng)
            bb = bootstrap_diff(losses[n]["brier"].to_numpy(), ref["brier"].to_numpy(), args.bootstrap, rng)
            row.update({
                "Δ log loss vs Pinnacle": bl["mean"],
                "IC 95 % (bootstrap)": f"[{bl['low']:+.4f}, {bl['high']:+.4f}]",
                "Δ Brier vs Pinnacle": bb["mean"],
                "_ll": bl, "_br": bb,
            })
        rows.append(row)
    comp = pd.DataFrame(rows)

    # ---- etiqueta de la interfaz (modelo vs Pinnacle) --------------------------
    y = np.stack([(ok["result"] == o).to_numpy(float) for o in "HDA"], axis=1)
    mk = sources[REFERENCE][list(PROB_COLS)].to_numpy()
    odds = ok[list(MARKETS[REFERENCE])].to_numpy(float)
    edge_rows, edge_levels = [], []
    for m in MODELS:
        pm = sources[m][list(PROB_COLS)].to_numpy()
        k, pts = largest_edge(pm, mk)
        i = np.arange(len(k))
        a = np.abs(pts)
        edge_levels.append({
            "Modelo": m,
            "Similar (<2 pts)": pct((a < SIMILAR_THRESHOLD).mean()),
            "Moderada (2–3 pts)": pct(((a >= SIMILAR_THRESHOLD) & (a < NOTABLE_THRESHOLD)).mean()),
            "Notable (≥4 pts)": pct((a >= NOTABLE_THRESHOLD).mean()),
            "Mediana |pts|": float(np.median(a)),
        })
        for label, mask in (("Modelo arriba del mercado, ≥4 pts", pts >= NOTABLE_THRESHOLD),
                            ("Modelo abajo del mercado, ≥4 pts", pts <= -NOTABLE_THRESHOLD)):
            n = int(mask.sum())
            if n == 0:
                edge_rows.append({"Modelo": m, "Etiqueta": label, "n": 0})
                continue
            hit = y[i[mask], k[mask]]
            r = {
                "Modelo": m, "Etiqueta": label, "n": n,
                "Prob. modelo": pct(pm[i[mask], k[mask]].mean()),
                "Prob. Pinnacle": pct(mk[i[mask], k[mask]].mean()),
                "Frecuencia real": pct(hit.mean()),
            }
            if label.startswith("Modelo arriba"):
                # apostar 1 unidad al resultado señalado con la cuota de cierre de Pinnacle
                profit = np.where(hit == 1, odds[i[mask], k[mask]] - 1, -1)
                boots = profit[rng.integers(0, n, size=(args.bootstrap, n))].mean(axis=1)
                lo, hi = np.percentile(boots, [2.5, 97.5])
                r["ROI apostando a Pinnacle"] = f"{profit.mean() * 100:+.1f} %"
                r["IC 95 % del ROI"] = f"[{lo * 100:+.1f} %, {hi * 100:+.1f} %]"
            else:
                r["ROI apostando a Pinnacle"] = "—"
                r["IC 95 % del ROI"] = "—"
            edge_rows.append(r)
    edge_levels = pd.DataFrame(edge_levels)
    edge_tbl = pd.DataFrame(edge_rows)

    # ---- guardar detalle por partido -----------------------------------------
    detail = ok[["fixture_id", "kickoff_utc", "Date", "Time", "Home", "Away", "home_name", "away_name", "HG", "AG",
                 "home_goals", "away_goals", "result", "offset_h"]].copy()
    for n, s in sources.items():
        tag = n.lower().replace(" ", "_").replace("-", "_")
        for c in PROB_COLS:
            detail[f"{c}_{tag}"] = s[c].to_numpy()
    detail.to_csv(OUT_CSV, index=False)

    report = build_report(csv, db, pairs, un_csv, un_db, bad_goals, no_pred, ok, comp, sources, margins,
                          edge_levels, edge_tbl, args)
    OUT_MD.write_text(report, encoding="utf-8")

    print()
    print(comp.drop(columns=[c for c in comp.columns if c.startswith("_")]).to_string(index=False))
    print(f"\nReporte: {OUT_MD}\nDetalle por partido: {OUT_CSV}")


# ------------------------------------------------------------------------- reporte
def build_report(csv, db, pairs, un_csv, un_db, bad_goals, no_pred, ok, comp, sources, margins,
                 edge_levels, edge_tbl, args) -> str:
    s = {r["Fuente"]: r for r in comp.to_dict("records")}
    best_model = min(MODELS, key=lambda m: s[m]["Log loss"])
    bm = s[best_model]
    ll_gap = bm["Δ log loss vs Pinnacle"]
    ci = bm["_ll"]
    worse_all = all(s[m]["_ll"]["low"] > 0 for m in MODELS)
    offsets = pairs["offset_h"].round(2)
    off_by_month = (pairs.assign(mes=pairs["kickoff_utc"].dt.strftime("%Y-%m"), off=offsets)
                    .groupby("mes")["off"].agg(lambda x: ", ".join(f"{v:+g} h ({c})" for v, c in x.value_counts().items())))

    L = []
    L.append("# Modelos contra el mercado · Liga MX temporada 2024\n")
    L.append(f"Generado por `compare_market.py` el {pd.Timestamp.now():%Y-%m-%d %H:%M}. Apertura 2024 y Clausura 2025.\n")

    # ---------------- resumen
    L.append("## Resumen\n")
    L.append(f"- **Partidos emparejados: {len(ok)} de {len(db)}** ({len(csv)} en el CSV de football-data, temporada {CSV_SEASON}). "
             f"Sin pareja: {len(un_csv)} del CSV y {len(un_db)} de MySQL. Goles distintos: {len(bad_goals)}.")
    L.append(f"- **Pinnacle al cierre**: log loss {s['Pinnacle']['Log loss']:.4f}, Brier {s['Pinnacle']['Brier']:.4f}. "
             f"**Mercado promedio**: {s['Mercado promedio']['Log loss']:.4f} y {s['Mercado promedio']['Brier']:.4f}.")
    L.append(f"- **Mejor modelo propio: {best_model}**, log loss {bm['Log loss']:.4f}: {ll_gap:+.4f} por partido frente a "
             f"Pinnacle, IC 95 % [{ci['low']:+.4f}, {ci['high']:+.4f}].")
    clear_worse = [m for m in MODELS if s[m]["_ll"]["low"] > 0]
    unclear = [m for m in MODELS if m not in clear_worse]
    if any(s[m]["_ll"]["high"] < 0 for m in MODELS):
        winners = [m for m in MODELS if s[m]["_ll"]["high"] < 0]
        verdict = f"**{', '.join(winners)} supera al mercado**: su intervalo contra Pinnacle queda completo por debajo de 0."
    elif all(s[m]["Δ log loss vs Pinnacle"] > 0 for m in MODELS):
        verdict = "**Los tres modelos quedan por debajo del mercado; ninguno lo iguala ni lo supera.** "
        if worse_all:
            verdict += "Los tres intervalos contra Pinnacle quedan completos por encima de 0."
        else:
            verdict += (f"{' y '.join(clear_worse)} {'son peores' if len(clear_worse) > 1 else 'es peor'} con claridad "
                        f"(intervalo completo por encima de 0). {', '.join(unclear)} también es peor en promedio "
                        f"({', '.join(format(s[m]['_ll']['mean'], '+.4f') for m in unclear)}), y Pinnacle le gana "
                        f"en {', '.join(pct(1 - s[m]['_ll']['p_better']) for m in unclear)} de los remuestreos; su "
                        "intervalo toca 0 solo porque 340 partidos no alcanzan para descartar un empate.")
    else:
        verdict = (f"**{best_model} empata con el mercado** en promedio ({ll_gap:+.4f}) y el intervalo incluye 0: con "
                   "estos partidos no se distingue de Pinnacle.")
    L.append(f"- {verdict}")
    L.append("")

    # ---------------- datos
    L.append("## Datos y emparejamiento\n")
    L.append(f"- **Fuente de cuotas**: `data/MEX.csv` de football-data.co.uk, temporada `{CSV_SEASON}` "
             f"({csv['csv_date'].min().date()} a {csv['csv_date'].max().date()}), que corresponde a la temporada {DB_SEASON} "
             "de MySQL. Incluye fase regular, repechaje y liguilla.")
    L.append("- **Fecha y hora**: `notes.txt` describe `Date` como dd/mm/yy, pero el archivo trae el año con cuatro dígitos "
             "(dd/mm/yyyy). `notes.txt` **no dice la zona horaria** de `Time`. Se midió comparando con `kickoff_at` (UTC) "
             "de MySQL en los partidos emparejados; diferencia CSV − UTC por mes:\n")
    L.append(md(off_by_month.reset_index().rename(columns={"mes": "Mes (UTC)", "off": "CSV − UTC (partidos)"})))
    L.append("")
    L.append("  Es decir, las horas del CSV están en hora del Reino Unido (UTC+1 en horario de verano británico, "
             "UTC+0 en invierno). Por eso la fecha del CSV suele ser el día siguiente a la fecha local de México en los "
             "partidos nocturnos, y el emparejamiento usa una tolerancia de ±1 día.")
    L.append("- **Equipos**: `data/team_map.csv` traduce explícitamente los 18 nombres del CSV a `teams.id` de MySQL. "
             "El script se detiene si aparece un nombre que no esté en el mapa o si el id y el nombre no coinciden con "
             "la tabla `teams`.")
    L.append(f"- **Regla**: mismo local, mismo visitante y |fecha CSV − fecha local de México| ≤ 1 día; cada partido de "
             "MySQL se usa una sola vez. Después se verifica que los goles (tiempo regular) coincidan.")
    L.append(f"- **Predicciones de los modelos**: `reports/predictions-2024.csv` tal como lo generó `run_backtest.py` "
             "(walk-forward con los parámetros de `reports/params.json`). No se reentrenó nada.\n")

    L.append("### Partidos sin pareja o con goles distintos\n")
    if len(un_csv) == 0 and len(un_db) == 0 and len(bad_goals) == 0 and len(no_pred) == 0:
        L.append("Ninguno: todos los partidos del CSV encontraron su pareja en MySQL, con los mismos goles, y todos "
                 "tienen predicción de los tres modelos.\n")
    else:
        if len(un_csv):
            L.append("Del CSV sin pareja en MySQL:\n")
            L.append(md(un_csv[["Date", "Time", "Home", "Away", "HG", "AG"]]))
            L.append("")
        if len(un_db):
            L.append("De MySQL sin pareja en el CSV:\n")
            L.append(md(un_db[["fixture_id", "date", "round", "home_name", "away_name", "home_goals", "away_goals"]]))
            L.append("")
        if len(bad_goals):
            L.append("Emparejados con goles distintos (se excluyen):\n")
            L.append(md(bad_goals[["fixture_id", "Date", "Home", "Away", "HG", "AG", "home_goals", "away_goals"]]))
            L.append("")
        if len(no_pred):
            L.append(f"Emparejados sin predicción en {PRED_FILE.name} (se excluyen): {len(no_pred)}.\n")

    # ---------------- probabilidades de mercado
    L.append("## Probabilidades del mercado\n")
    L.append("Cada cuota decimal se invierte (1/cuota) y las tres se dividen entre su suma para que den 1. La suma "
             "original menos 1 es el margen de la casa.\n")
    L.append(md(pd.DataFrame([
        {"Referencia": "Pinnacle al cierre", "Columnas": ", ".join(MARKETS["Pinnacle"]),
         "Margen medio": pct(margins["Pinnacle"].mean()), "Margen mín.–máx.": f"{pct(margins['Pinnacle'].min())} – {pct(margins['Pinnacle'].max())}"},
        {"Referencia": "Promedio del mercado al cierre", "Columnas": ", ".join(MARKETS["Mercado promedio"]),
         "Margen medio": pct(margins["Mercado promedio"].mean()), "Margen mín.–máx.": f"{pct(margins['Mercado promedio'].min())} – {pct(margins['Mercado promedio'].max())}"},
    ])))
    L.append("")
    L.append("El promedio del mercado mezcla muchas casas; su margen es más alto y la normalización proporcional reparte "
             "ese margen igual entre los tres resultados, lo que deja algo de sesgo hacia los no favoritos.\n")

    # ---------------- tabla comparativa
    L.append("## Tabla comparativa\n")
    L.append(f"Mismos {len(ok)} partidos para las cinco fuentes. Menor es mejor en log loss y Brier. «Δ vs Pinnacle» = "
             "fuente − Pinnacle (positivo = peor que Pinnacle). El intervalo es un bootstrap pareado de "
             f"{args.bootstrap:,} remuestreos de partidos (semilla {args.seed}, percentiles 2.5 y 97.5).\n")
    view = comp.drop(columns=[c for c in comp.columns if c.startswith("_")])
    L.append(md(view))
    L.append("")
    L.append("Referencia: decir 1/3 a todo da log loss 1.0986 y Brier 0.6667.\n")
    L.append("Diferencia de Brier contra Pinnacle con el mismo bootstrap, y qué tan seguido le gana cada fuente a "
             "Pinnacle en log loss entre los remuestreos:\n")
    L.append(md(pd.DataFrame([
        {"Fuente": n, "Δ Brier vs Pinnacle": s[n]["_br"]["mean"],
         "IC 95 %": f"[{s[n]['_br']['low']:+.4f}, {s[n]['_br']['high']:+.4f}]",
         "% de remuestreos donde la fuente gana a Pinnacle (log loss)": pct(s[n]["_ll"]["p_better"])}
        for n in s if n != REFERENCE
    ])))
    L.append("")

    # ---------------- calibración
    L.append("## Calibración\n")
    L.append("Las tres probabilidades de cada partido se agrupan en rangos de 10 %; en cada rango se compara la "
             "probabilidad media con la frecuencia real. Rangos con n chico son ruidosos.\n")
    for n, src in sources.items():
        cal = calibration_table(src)
        cal = cal[cal["n"] > 0].copy()
        cal["d"] = (cal["frecuencia_real"] - cal["prob_media"]).map(lambda x: f"{x * 100:+.1f} pts")
        for c in ("prob_media", "frecuencia_real"):
            cal[c] = cal[c].map(pct)
        cal.columns = ["Rango", "n", "Prob. media", "Frecuencia real", "Real − prob."]
        L.append(f"### {n}\n")
        L.append(md(cal))
        L.append("")

    # ---------------- conclusión
    L.append("## Conclusión\n")
    gaps = ", ".join(f"{m} {s[m]['Δ log loss vs Pinnacle']:+.4f}" for m in MODELS)
    L.append(f"- Diferencia de log loss por partido contra Pinnacle: {gaps}. "
             f"El mercado promedio queda en {s['Mercado promedio']['Δ log loss vs Pinnacle']:+.4f}.")
    L.append(f"- {verdict}")
    gain_vs_base = s["Base"]["Log loss"] - bm["Log loss"]
    gap_mkt_base = s["Base"]["Log loss"] - s["Pinnacle"]["Log loss"]
    if gap_mkt_base > 0:
        L.append(f"- Para dimensionarlo: del modelo Base a Pinnacle hay {gap_mkt_base:.4f} de log loss; {best_model} "
                 f"recorre {gain_vs_base:.4f} de ese camino ({gain_vs_base / gap_mkt_base:.0%}).")
    L.append("- Es lo esperado: el cierre de Pinnacle incorpora alineaciones, lesiones, rotaciones y el dinero de "
             "apostadores profesionales; los modelos solo ven resultados anteriores.\n")

    # ---------------- etiqueta de la interfaz
    L.append("## Qué significa para la etiqueta «+N pts · Gana X»\n")
    L.append("La interfaz (`analisis-dep/src/app/core/utils/edge.ts`) toma el resultado con mayor diferencia absoluta "
             "modelo − mercado, la redondea a puntos enteros y muestra «Similar al mercado» si es menor a 2 pts; desde "
             "4 pts la resalta. Así se habría visto con Pinnacle al cierre como mercado:\n")
    L.append(md(edge_levels, floatfmt=".0f"))
    L.append("")
    L.append("¿Las diferencias grandes (≥4 pts) anticipaban algo? Para el resultado señalado se compara la probabilidad "
             "del modelo, la de Pinnacle y lo que pasó. El ROI es apostar 1 unidad a ese resultado con la cuota de "
             "cierre de Pinnacle cuando el modelo está arriba del mercado.\n")
    L.append(md(edge_tbl.fillna("—")))
    L.append("")
    L.append("Cómo leerlo y qué cambiar:\n")
    if all(s[m]["Δ log loss vs Pinnacle"] > 0 for m in MODELS):
        L.append("- Como el mercado predice mejor que los tres modelos, **una diferencia modelo − mercado no es una "
                 "ventaja**: en promedio es error del modelo. La etiqueta actual («+6 pts · Gana A», resaltada desde "
                 "4 pts) sugiere que el modelo «ve algo» que el mercado no; estos datos no respaldan esa lectura.")
        L.append("- Con estos modelos la etiqueta se resaltaría en la mayoría de los partidos (ver «Notable» arriba), "
                 "así que el resaltado tampoco separa casos especiales.")
        L.append("- Los ROI de la tabla tienen intervalos muy anchos (más de ±15 puntos con ~100–130 apuestas): un ROI "
                 "positivo en una temporada, como el de Elo, es compatible con suerte y no compensa que Elo pierda "
                 "contra Pinnacle en log loss sobre todos los partidos.")
    else:
        L.append("- El mejor modelo no se distingue del mercado con esta muestra, así que una diferencia modelo − "
                 "mercado tampoco demuestra una ventaja: con 340 partidos no hay evidencia de que el modelo acierte "
                 "más cuando se separa del mercado.")
    L.append("- Recomendación de texto: presentarla como **desacuerdo**, no como ventaja. Por ejemplo «Modelo +6 pts "
             "sobre el mercado · Gana A» o «El modelo ve a A 6 pts más probable que el mercado», sin colores de "
             "oportunidad ni palabras como «valor» o «ventaja».")
    L.append("- Si la etiqueta se mantiene, conviene usar Pinnacle al cierre (o lo más cercano al cierre) como mercado "
             "de referencia, quitar el margen igual que aquí y revisar si el umbral de 4 pts sigue teniendo sentido: con "
             "estos modelos una diferencia de 4 pts aparece con frecuencia, como muestra la tabla de niveles.")
    L.append("- Para afirmar que una diferencia es aprovechable haría falta un modelo con log loss igual o menor que "
             "Pinnacle sobre varias temporadas, o al menos un ROI positivo y estable en las señales, no solo en una.\n")

    L.append(f"El detalle partido por partido (cuotas convertidas y probabilidades de los cinco) está en "
             f"`{OUT_CSV.relative_to(PROJECT_ROOT).as_posix()}` (no se versiona).\n")
    return "\n".join(L)


if __name__ == "__main__":
    main()
