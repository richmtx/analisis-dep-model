"""Evaluación walk-forward de los tres modelos · VERSIÓN 1 (solo MySQL).

Es el procedimiento original y se conserva para reproducir reports/backtest-2024.md.
La evaluación vigente (historial con MEX.csv, temporadas 2016–2023, modelo
principal) es run_evaluation.py. Este script lee y escribe reports/params-v1.json
y reports/predictions-2024-v1.csv; nunca toca reports/params.json.

1. Temporada 2022: solo historial inicial.
2. Temporada 2023: walk-forward para elegir los parámetros de Elo y Dixon-Coles
   (se guardan en reports/params.json).
3. Temporada 2024 (Apertura 2024 + Clausura 2025): walk-forward con esos
   parámetros fijos. Es la evaluación fuera de muestra que va al reporte.

Uso:  python run_backtest.py [--sin-busqueda]
"""
import argparse
import json
import math
import time

import numpy as np
import pandas as pd

from analisis_model.config import DC_GRID, DEFAULT_PARAMS, ELO_GRID, PARAMS_V1_FILE as PARAMS_FILE
from analisis_model.data import load_matches
from analisis_model.evaluation import (
    calibration_table,
    grid_search,
    paired_difference,
    per_match_losses,
    summary,
    walk_forward,
)
from analisis_model.models import BaseRateModel, DixonColesModel, EloModel

TUNE_SEASON = 2023
TEST_SEASON = 2024
REPORTS = PARAMS_FILE.parent


def md_table(df: pd.DataFrame, floatfmt=".4f") -> str:
    return df.to_markdown(index=False, floatfmt=floatfmt)


def pct(x: float) -> str:
    return f"{x * 100:.1f} %"


def market_baseline(matches: pd.DataFrame, pred: pd.DataFrame, flag: pd.Series) -> np.ndarray:
    """Frecuencia histórica de un evento (p. ej. más de 2.5 goles) usando solo
    partidos de días anteriores a cada predicción."""
    daily = flag.groupby(matches["date"]).agg(["sum", "count"]).sort_index()
    cum = daily.cumsum().shift(1).fillna(0)
    rate = (cum["sum"] + 1) / (cum["count"] + 2)
    return rate.reindex(pred["date"]).to_numpy()


def binary_brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(((p - y) ** 2).mean())


def binary_logloss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(p, 1e-15, 1 - 1e-15)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sin-busqueda", action="store_true", help="no busca parámetros; usa reports/params-v1.json o los de config.py")
    args = ap.parse_args()
    t0 = time.time()
    REPORTS.mkdir(exist_ok=True)

    matches = load_matches()
    print(f"Partidos terminados cargados: {len(matches)}")
    print(matches.groupby("season").size().to_string())

    # ---- 1. elección de parámetros en 2023 ---------------------------------------
    if args.sin_busqueda and PARAMS_FILE.exists():
        params = json.loads(PARAMS_FILE.read_text(encoding="utf-8"))
        elo_grid_res = dc_grid_res = None
    elif args.sin_busqueda:
        params = DEFAULT_PARAMS
        elo_grid_res = dc_grid_res = None
    else:
        n_elo = math.prod(len(v) for v in ELO_GRID.values())
        n_dc = math.prod(len(v) for v in DC_GRID.values())
        print(f"Buscando parámetros en {TUNE_SEASON}: {n_elo} combinaciones de Elo y {n_dc} de Dixon-Coles…")
        elo_grid_res = grid_search(matches, lambda **p: EloModel(**p), ELO_GRID, TUNE_SEASON)
        dc_grid_res = grid_search(matches, lambda **p: DixonColesModel(**p), DC_GRID, TUNE_SEASON)
        params = {
            "elo": {k: float(elo_grid_res.loc[0, k]) for k in ELO_GRID},
            "dixon_coles": {k: float(dc_grid_res.loc[0, k]) for k in DC_GRID},
            "tuned_on_season": TUNE_SEASON,
        }
        PARAMS_FILE.write_text(json.dumps(params, indent=2), encoding="utf-8")
    print("Parámetros:", params)

    # ---- 2. walk-forward en 2024 -------------------------------------------------
    models = {
        "Base": BaseRateModel(),
        "Elo": EloModel(**params["elo"]),
        "Dixon-Coles": DixonColesModel(**params["dixon_coles"]),
    }
    preds = {}
    for name, model in models.items():
        print(f"Walk-forward {TEST_SEASON}: {name}…")
        preds[name] = walk_forward(matches, model, TEST_SEASON)

    all_pred = pd.concat([p.assign(model=n) for n, p in preds.items()], ignore_index=True)
    all_pred.to_csv(REPORTS / f"predictions-{TEST_SEASON}-v1.csv", index=False)

    # ---- 3. reporte ----------------------------------------------------------------
    report = build_report(matches, preds, params, elo_grid_res, dc_grid_res)
    out = REPORTS / f"backtest-{TEST_SEASON}.md"
    out.write_text(report, encoding="utf-8")
    print()
    print(summary_table(preds).to_string(index=False))
    print(f"\nReporte: {out}\nPredicciones: {REPORTS / f'predictions-{TEST_SEASON}-v1.csv'}")
    print(f"Tiempo total: {time.time() - t0:.0f} s")


def summary_table(preds: dict) -> pd.DataFrame:
    base = summary(preds["Base"])
    rows = []
    for name, p in preds.items():
        s = summary(p)
        rows.append(
            {
                "Modelo": name,
                "Partidos": s["n"],
                "Log loss": s["log_loss"],
                "Brier": s["brier"],
                "Acierto (máx. prob.)": s["accuracy"],
                "Log loss vs Base": s["log_loss"] - base["log_loss"],
                "Brier vs Base": s["brier"] - base["brier"],
            }
        )
    return pd.DataFrame(rows)


def build_report(matches, preds, params, elo_grid_res, dc_grid_res) -> str:
    test = matches[matches["season"] == TEST_SEASON]
    first, last = test["date"].min().date(), test["date"].max().date()
    tbl = summary_table(preds)
    tbl_fmt = tbl.copy()
    tbl_fmt["Acierto (máx. prob.)"] = tbl_fmt["Acierto (máx. prob.)"].map(pct)
    s = {n: summary(p) for n, p in preds.items()}
    ranked = sorted(s, key=lambda n: s[n]["log_loss"])
    best, second = ranked[0], ranked[1]

    # diferencias pareadas
    pairs = [("Dixon-Coles", "Elo"), ("Dixon-Coles", "Base"), ("Elo", "Base")]
    pair_rows = []
    for a, b in pairs:
        for metric, label in (("log_loss", "Log loss"), ("brier", "Brier")):
            d = paired_difference(preds[a], preds[b], metric)
            pair_rows.append(
                {
                    "Comparación": f"{a} − {b}",
                    "Métrica": label,
                    "Diferencia media": d["mean"],
                    "IC 95 % inferior": d["low"],
                    "IC 95 % superior": d["high"],
                    "¿Clara?": "sí" if d["high"] < 0 or d["low"] > 0 else "no (el intervalo incluye 0)",
                }
            )
    pair_df = pd.DataFrame(pair_rows)

    # por torneo
    torneo_rows = []
    for name, p in preds.items():
        t = p["round"].str.split(" - ").str[0].str.strip()
        fase = np.where(p["round"].str.contains(r" - \d+$", regex=True), "Fase regular", "Liguilla y repechaje")
        for (tor, fa), g in p.groupby([t, fase]):
            ss = summary(g)
            torneo_rows.append({"Modelo": name, "Torneo": tor, "Fase": fa, "Partidos": ss["n"], "Log loss": ss["log_loss"], "Brier": ss["brier"]})
    torneo = pd.DataFrame(torneo_rows).sort_values(["Torneo", "Fase", "Log loss"], ascending=[True, False, True])

    # mercados extra de Dixon-Coles
    dc = preds["Dixon-Coles"]
    total = dc["home_goals"] + dc["away_goals"]
    y_over = (total > 2.5).to_numpy(float)
    y_btts = ((dc["home_goals"] > 0) & (dc["away_goals"] > 0)).to_numpy(float)
    b_over = market_baseline(matches, dc, (matches["home_goals"] + matches["away_goals"]) > 2.5)
    b_btts = market_baseline(matches, dc, (matches["home_goals"] > 0) & (matches["away_goals"] > 0))
    markets = pd.DataFrame(
        [
            {"Mercado": "Más de 2.5 goles", "Frecuencia real": pct(y_over.mean()), "Prob. media DC": pct(dc["p_over_2_5"].mean()),
             "Brier DC": binary_brier(dc["p_over_2_5"].to_numpy(), y_over), "Brier frecuencia histórica": binary_brier(b_over, y_over),
             "Log loss DC": binary_logloss(dc["p_over_2_5"].to_numpy(), y_over), "Log loss frecuencia histórica": binary_logloss(b_over, y_over)},
            {"Mercado": "Ambos anotan", "Frecuencia real": pct(y_btts.mean()), "Prob. media DC": pct(dc["p_btts"].mean()),
             "Brier DC": binary_brier(dc["p_btts"].to_numpy(), y_btts), "Brier frecuencia histórica": binary_brier(b_btts, y_btts),
             "Log loss DC": binary_logloss(dc["p_btts"].to_numpy(), y_btts), "Log loss frecuencia histórica": binary_logloss(b_btts, y_btts)},
        ]
    )
    xg_mae_home = (dc["xg_home"] - dc["home_goals"]).abs().mean()
    xg_bias_home = (dc["xg_home"] - dc["home_goals"]).mean()
    xg_bias_away = (dc["xg_away"] - dc["away_goals"]).mean()

    real = test["result"].value_counts(normalize=True)
    best_vs_second = paired_difference(preds[best], preds[second], "log_loss")
    ll_gain = s["Base"]["log_loss"] - s[best]["log_loss"]
    br_gain = s["Base"]["brier"] - s[best]["brier"]

    e, d = params["elo"], params["dixon_coles"]
    half_life = (math.log(2) / d["xi"]) if d["xi"] > 0 else float("inf")

    L = []
    L.append(f"# Backtest walk-forward · Liga MX temporada {TEST_SEASON}\n")
    L.append(f"Generado por `run_backtest.py` el {pd.Timestamp.now():%Y-%m-%d %H:%M}.\n")
    L.append("## Resumen\n")
    L.append(
        f"- **Mejor modelo: {best}**, con log loss {s[best]['log_loss']:.4f} y Brier {s[best]['brier']:.4f} "
        f"en {s[best]['n']} partidos de la temporada {TEST_SEASON} (Apertura 2024 y Clausura 2025)."
    )
    L.append(
        f"- Frente al modelo Base mejora el log loss en {ll_gain:.4f} "
        f"({ll_gain / s['Base']['log_loss']:.1%} menos) y el Brier en {br_gain:.4f} ({br_gain / s['Base']['brier']:.1%} menos)."
    )
    sig = "estadísticamente clara" if best_vs_second["high"] < 0 else "pequeña y no concluyente con 340 partidos (el intervalo de 95 % incluye 0)"
    L.append(
        f"- Frente a {second} la ventaja es de {-best_vs_second['mean']:.4f} en log loss por partido, {sig}."
    )
    L.append(
        f"- Resultados reales en {TEST_SEASON}: local {pct(real.get('H', 0))}, empate {pct(real.get('D', 0))}, "
        f"visitante {pct(real.get('A', 0))}."
    )
    if elo_grid_res is not None:
        dc23, elo23 = dc_grid_res.loc[0, "log_loss"], elo_grid_res.loc[0, "log_loss"]
        best23 = "Dixon-Coles" if dc23 < elo23 else "Elo"
        note = (
            "Que el ganador cambie de una temporada a otra confirma que Elo y Dixon-Coles rinden prácticamente igual en 1X2."
            if best23 != best
            else f"{best} también fue el mejor en esa temporada."
        )
        L.append(
            f"- En la temporada {TUNE_SEASON} (usada para elegir parámetros) el log loss fue Dixon-Coles {dc23:.4f} "
            f"y Elo {elo23:.4f}. {note} Dixon-Coles da además goles esperados, más de 2.5 goles, ambos anotan y "
            "marcadores probables."
        )
    L.append("")

    L.append("## Cómo se hizo\n")
    L.append(
        f"- **Datos**: {len(matches)} partidos terminados de Liga MX (estado FT, AET o PEN) de las temporadas 2022–2024, "
        "leídos de MySQL en modo solo lectura. El resultado se toma del marcador del tiempo regular (`fulltime_*`): "
        "un partido decidido en prórroga o penales cuenta con el marcador al minuto 90."
    )
    L.append(
        f"- **Walk-forward**: se recorren los partidos de {TEST_SEASON} en orden ({first} a {last}). Antes de cada día con "
        "partidos, cada modelo se reentrena solo con los partidos de días anteriores y predice los de ese día. Es igual "
        "o más estricto que avanzar jornada por jornada (los partidos de un mismo día nunca se ven entre sí y los "
        "partidos reprogramados se predicen con la información de su fecha real)."
    )
    L.append(
        f"- **Temporadas**: 2022 solo es historial inicial. 2023 se usó para elegir los parámetros de Elo y Dixon-Coles "
        f"(búsqueda en rejilla con el mismo walk-forward, criterio: menor log loss). {TEST_SEASON} se evaluó con esos "
        "parámetros fijos, así que es una prueba fuera de muestra. El historial crece: el primer día de "
        f"{TEST_SEASON} se predice con {preds['Base']['n_history'].min():,} partidos previos y el último con "
        f"{preds['Base']['n_history'].max():,}.\n"
    )

    L.append("## Tabla comparativa\n")
    L.append(md_table(tbl_fmt))
    L.append("")
    L.append(
        "Referencia: un modelo que siempre dice 1/3 a cada resultado tiene log loss 1.0986 y Brier 0.6667. "
        "En ambas métricas **menor es mejor**. Las columnas «vs Base» son la diferencia contra el modelo Base "
        "(negativo = mejor que Base).\n"
    )

    L.append("### ¿Las diferencias son reales o suerte?\n")
    L.append(
        "Diferencia media por partido entre dos modelos sobre los mismos partidos, con intervalo de confianza de 95 % "
        "(media ± 1.96 errores estándar). Negativo = el primer modelo es mejor. Si el intervalo incluye 0, con esta "
        "cantidad de partidos no se puede afirmar que uno sea mejor que el otro.\n"
    )
    L.append(md_table(pair_df))
    L.append("")

    L.append("## Qué significan los números\n")
    L.append(
        "- **Log loss** (pérdida logarítmica): para cada partido se toma la probabilidad que el modelo le dio al "
        "resultado que ocurrió y se calcula −ln(p). Si el modelo dio 50 % al resultado real, suma 0.69; si dio 20 %, "
        "suma 1.61. Castiga fuerte las predicciones muy seguras que fallan. Es el promedio sobre todos los partidos."
    )
    L.append(
        "- **Brier score**: suma de los errores al cuadrado entre las tres probabilidades y lo que pasó (1 para el "
        "resultado real, 0 para los otros dos). Va de 0 (perfecto) a 2 (seguro y equivocado). Castiga menos que el log "
        "loss los errores grandes."
    )
    L.append(
        "- **Acierto**: porcentaje de partidos donde el resultado con mayor probabilidad fue el que ocurrió. Es fácil de "
        "entender pero ignora qué tan seguras eran las probabilidades; por eso no se usa para elegir modelos."
    )
    L.append(
        "- **Escala de las diferencias**: el fútbol tiene mucho azar, así que ningún modelo baja mucho de 1. Las "
        "mejoras se ven pequeñas en números absolutos: pasar del Base a un modelo que conoce el nivel de cada equipo "
        "vale unas pocas centésimas de log loss, y eso ya es una mejora grande. Por eso se reporta también el "
        "intervalo de confianza de cada diferencia.\n"
    )

    L.append("## Calibración\n")
    L.append(
        "Cada partido aporta tres probabilidades (local, empate, visitante). Se agrupan todas en rangos de 10 % y en "
        "cada rango se compara la probabilidad media que dio el modelo con la frecuencia con que ese resultado "
        "ocurrió. Un modelo bien calibrado tiene ambas columnas parecidas: de todas las veces que dijo «40 %», el "
        "resultado debería pasar cerca de 40 % de las veces. Rangos con pocos casos (n chico) son ruidosos: con 30 "
        "casos, una diferencia de ±15 puntos puede ser solo azar.\n"
    )
    for name, p in preds.items():
        cal = calibration_table(p)
        cal = cal[cal["n"] > 0].copy()
        cal["diferencia"] = cal["frecuencia_real"] - cal["prob_media"]
        for c in ("prob_media", "frecuencia_real"):
            cal[c] = cal[c].map(pct)
        cal["diferencia"] = cal["diferencia"].map(lambda x: f"{x * 100:+.1f} pts")
        cal.columns = ["Rango", "n", "Prob. media del modelo", "Frecuencia real", "Real − modelo"]
        L.append(f"### {name}\n")
        L.append(md_table(cal))
        L.append("")
    L.append(
        "Cómo leerla: el modelo Base da casi la misma probabilidad a todos los partidos (las frecuencias históricas), "
        "por eso ocupa muy pocos rangos. Elo y Dixon-Coles reparten sus probabilidades en más rangos porque distinguen "
        "equipos. Si en los rangos altos (50 % o más) la frecuencia real queda por encima de la probabilidad, el modelo "
        "es demasiado prudente con los favoritos; si queda por debajo, es demasiado confiado.\n"
    )

    L.append("## Por torneo y fase\n")
    L.append(md_table(torneo))
    L.append("")
    L.append(
        "La liguilla y el repechaje tienen pocos partidos, así que sus números varían mucho; sirven como referencia, "
        "no para sacar conclusiones.\n"
    )

    L.append("## Otras salidas de Dixon-Coles\n")
    L.append(
        "Además de local/empate/visitante, Dixon-Coles da probabilidades de más de 2.5 goles y de que ambos equipos "
        "anoten. Se comparan con la frecuencia histórica de cada evento (calculada solo con partidos anteriores).\n"
    )
    L.append(md_table(markets))
    L.append("")
    L.append(
        f"Goles esperados: sesgo medio (esperados − reales) de {xg_bias_home:+.2f} para el local y {xg_bias_away:+.2f} "
        f"para el visitante; error absoluto medio del local {xg_mae_home:.2f} goles (alto por naturaleza: los goles "
        "de un partido son muy aleatorios aunque el promedio sea correcto).\n"
    )

    L.append("## Parámetros elegidos\n")
    L.append("### Elo\n")
    L.append(
        f"- **K = {e['k']:g}**: cuántos puntos se mueven tras cada partido (multiplicado por 1.5 si se gana por 2 goles "
        "y por (11 + diferencia)/8 si se gana por 3 o más). Un K alto reacciona rápido a la forma pero es ruidoso."
    )
    L.append(
        f"- **Ventaja de local = {e['home_advantage']:g} puntos**: se suman al local al calcular su resultado esperado. "
        f"Entre equipos iguales, el local tiene una puntuación esperada de {1 / (1 + 10 ** (-e['home_advantage'] / 400)):.0%}. "
        "Este valor solo afecta cuánto se mueven los ratings; la ventaja de local en las probabilidades finales la "
        "aprende el logit ordenado (por eso la búsqueda casi no distingue entre 20 y 100 puntos: cambia el log loss "
        "en menos de 0.001)."
    )
    L.append(
        f"- **Regresión entre temporadas = {e['season_regression']:.0%}**: al iniciar cada temporada los ratings se "
        "acercan esa fracción hacia 1500, porque los planteles cambian."
    )
    L.append(
        "- **Rating inicial 1500** (solo fija la escala). Para convertir la diferencia de ratings en tres "
        "probabilidades se ajusta un logit ordenado con los partidos anteriores: así la tasa de empates sale de los datos.\n"
    )
    L.append("### Dixon-Coles\n")
    hl = "sin decaimiento (todos los partidos pesan igual)" if d["xi"] == 0 else f"vida media de {half_life:.0f} días: un partido de hace {half_life:.0f} días pesa la mitad que uno de ayer"
    L.append(f"- **ξ = {d['xi']:g} por día** ({hl}).")
    L.append(
        f"- **Penalización L2 = {d['ridge']:g}**: encoge las fuerzas de ataque y defensa hacia el promedio para que pocos "
        "partidos no produzcan valores extremos."
    )
    L.append(
        "- La ventaja de local y ρ (corrección de marcadores bajos) se estiman en cada reentrenamiento junto con las "
        "fuerzas de cada equipo.\n"
    )
    if elo_grid_res is not None:
        L.append(f"### Búsqueda en la temporada {TUNE_SEASON} (5 mejores combinaciones)\n")
        L.append(md_table(elo_grid_res.head(5).drop(columns=["n"])))
        L.append("")
        L.append(md_table(dc_grid_res.head(5).drop(columns=["n"])))
        L.append("")
    L.append(
        f"Las predicciones partido por partido están en `reports/predictions-{TEST_SEASON}-v1.csv` (no se versiona).\n"
    )
    return "\n".join(L)


if __name__ == "__main__":
    main()
