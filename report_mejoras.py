"""Arma reports/mejoras.md con reports/seleccion.json y reports/final-2024.json.
Lo llama run_evaluation.py (pasos `final` y `reporte`)."""
import math

import pandas as pd

MODELS_SEL = ("Base", "Elo", "Dixon-Coles", "Principal")


def md(df: pd.DataFrame, floatfmt=".4f") -> str:
    return df.to_markdown(index=False, floatfmt=floatfmt)


def pct(x: float) -> str:
    return f"{x * 100:.1f} %"


def ci(d: dict, f: str = "+.4f") -> str:
    return f"[{d['low']:{f}}, {d['high']:{f}}]"


def verdict(d: dict) -> str:
    if d["high"] < 0:
        return "mejor (IC < 0)"
    if d["low"] > 0:
        return "peor (IC > 0)"
    return "no se distingue"


def season_label(s) -> str:
    return "Total" if s == "total" else f"{s}/{int(s) + 1}"


def main_label(main: dict) -> str:
    if main["model"] == "ensemble":
        w = main["weight_elo"]
        txt = f"ensamble {w:.0%} Elo + {1 - w:.0%} Dixon-Coles"
    else:
        txt = {"elo": "Elo", "dixon_coles": "Dixon-Coles"}[main["model"]]
    return txt + (" con recalibración" if main.get("calibration") else "")


def build_report(sel: dict, final: dict | None) -> str:
    p = sel["params"]
    e, d, main = p["elo"], p["dixon_coles"], p["main"]
    S0, S1 = sel["selection_seasons"][0], sel["selection_seasons"][-1]
    tot = next(r for r in sel["per_season"] if r["season"] == "total")
    L: list[str] = []
    L.append("# Mejoras del modelo · Liga MX\n")
    L.append(f"Generado por `run_evaluation.py`. Selección: {sel['generated']}"
             + (f" · evaluación final de 2024: {final['generated']}." if final else " · evaluación final de 2024: pendiente.")
             + "\n")

    # ------------------------------------------------------------------ resumen
    L.append("## Resumen\n")
    if final:
        v = final["vs_current"]
        worse = v["Elo actual (v1)"]["mean"] > 0 and v["Dixon-Coles actual (v1)"]["mean"] > 0
        if worse:
            L.append("- **Decisión: el servicio se queda con los modelos actuales (versión 1).** El modelo nuevo ganó en "
                     "las temporadas de selección pero perdió contra los actuales en la prueba final de 2024, así que "
                     "no cumple la condición para reemplazarlos. `reports/params.json` sigue siendo el de la versión 1 y "
                     "`model_version` no cambia; lo elegido queda en `reports/params-v2.json`.")
        else:
            L.append("- **Decisión: el modelo nuevo mejora a los actuales en 2024** y puede pasar al servicio copiando "
                     "`reports/params-v2.json` a `reports/params.json`.")
    L.append(f"- **Modelo elegido en selección: {main_label(main)}** (`{p['model_version']}`). Todo se eligió con las temporadas "
             f"{season_label(S0)} a {season_label(S1)}; la temporada 2024/2025 se evaluó una sola vez al final.")
    L.append(f"- En los {tot['n']:,} partidos de selección el modelo principal tiene log loss {tot['ll_Principal']:.4f} "
             f"(Elo {tot['ll_Elo']:.4f}, Dixon-Coles {tot['ll_Dixon-Coles']:.4f}, Base {tot['ll_Base']:.4f}). En los "
             f"{tot['n_pinnacle']:,} con cuota, Pinnacle al cierre tiene {tot['llp_Pinnacle']:.4f}: el modelo queda "
             f"{tot['vs_pin_Principal']['mean']:+.4f} por partido, IC 95 % {ci(tot['vs_pin_Principal'])}.")
    if final:
        t = {r["source"]: r for r in final["table"]}
        pm, pin = t["Principal (nuevo)"], t["Pinnacle"]
        L.append(f"- **Prueba final 2024/2025** ({final['n_pinnacle']} partidos): principal {pm['log_loss']:.4f}, "
                 f"Pinnacle {pin['log_loss']:.4f} → {pm['vs_pinnacle']['mean']:+.4f} por partido, IC 95 % "
                 f"{ci(pm['vs_pinnacle'])} ({verdict(pm['vs_pinnacle'])}).")
        v = final["vs_current"]
        L.append(f"- Contra los modelos actuales en 2024: {v['Elo actual (v1)']['mean']:+.4f} vs Elo v1 "
                 f"(IC {ci(v['Elo actual (v1)'])}) y {v['Dixon-Coles actual (v1)']['mean']:+.4f} vs Dixon-Coles v1 "
                 f"(IC {ci(v['Dixon-Coles actual (v1)'])}). Negativo = el nuevo es mejor.")
    kept = [f"{i['name'].lower()} ({i['model']})" for i in sel["improvements"] if i["kept"]]
    dropped = [f"{i['name'].lower()} ({i['model']})" for i in sel["improvements"] if not i["kept"]]
    L.append(f"- Se quedaron: {', '.join(kept) or 'ninguna mejora de modelo'}"
             f"{'; ensamble' if sel['ensemble']['kept'] else ''}. Se descartaron: {', '.join(dropped) or 'ninguna'}"
             f"{'' if sel['ensemble']['kept'] else '; ensamble'}{'' if sel['calibration']['kept'] else '; recalibración'}.")
    L.append("")

    # ------------------------------------------------------------- cómo se hizo
    L.append("## Reglas de la evaluación\n")
    L.append("- **La temporada 2024/2025 (Apertura 2024 + Clausura 2025) es la prueba final.** El paso `seleccion` "
             "quita esos partidos del historial antes de empezar, así que ningún parámetro, mejora, peso o "
             "recalibración pudo verlos. El paso `final` solo lee `reports/params-v2.json` ya congelado y no elige nada.")
    L.append("- **Rejillas**: la primera búsqueda dejó varios parámetros de Elo en el borde de la rejilla (K = 10, el "
             "mínimo; ventaja de local y K de la ventaja por equipo en el máximo). Se amplió la rejilla y se repitió "
             "toda la selección dos veces, siempre sin 2024. K terminó en 3, otra vez el mínimo, pero ya en una meseta: "
             "K = 3 y K = 4 difieren en 0.000003 de log loss.")
    L.append(f"- **Walk-forward por día** sobre {season_label(S0)}–{season_label(S1)} (8 temporadas): antes de cada día "
             "con partidos, cada modelo se reajusta solo con partidos de días anteriores (fecha local de México; el "
             "mismo día queda fuera) y predice los de ese día. 2012/2013–2015/2016 solo son historial inicial.")
    L.append("- **Criterio**: log loss total de los partidos de selección (todos juntos). Las diferencias entre "
             "modelos se miden partido por partido con un bootstrap pareado de 10,000 remuestreos (IC 95 %).")
    L.append("- **Una mejora se queda solo si baja el log loss de selección** contra el modelo sin ella. La "
             "recalibración se exige fuera de muestra: se ajusta con temporadas anteriores y se mide en la siguiente.\n")

    # ---------------------------------------------------------------------- datos
    L.append("## Historial\n")
    data = pd.DataFrame(sel["data"])
    data["Temporada"] = data["season"].map(season_label)
    data["Fuente"] = data["source"].map({"csv": "MEX.csv", "mysql": "MySQL"})
    data["Uso"] = data["season"].map(lambda s: "selección" if S0 <= s <= S1 else "solo historial")
    L.append(md(data[["Temporada", "Fuente", "partidos", "liguilla", "desde", "hasta", "Uso"]]
                .rename(columns={"partidos": "Partidos", "liguilla": "Liguilla y repechaje", "desde": "Desde", "hasta": "Hasta"})))
    L.append("\n2024/2025 (MySQL, 340 partidos) es la prueba final y no está en esta tabla.\n")
    L.append("- **Sin duplicados**: del CSV solo entran temporadas anteriores a la primera de MySQL (2022) y con fecha "
             "anterior al primer partido de MySQL. Desde 2022/2023 la fuente es MySQL.")
    L.append("- **Equipos históricos**: Chiapas, Monarcas, Veracruz, Lobos BUAP, Dorados de Sinaloa, Leones Negros y "
             "Atlante tienen en `data/team_map.csv` un id propio ≥ 900000 (no existe en MySQL; se valida al cargar). "
             "No se fusionan con los equipos que heredaron su lugar (Monarcas ≠ Mazatlán, Lobos BUAP ≠ Juárez). "
             "También «Atl. San Luis» de 2012/2013, que en el CSV es el San Luis FC desaparecido en 2013, tiene id "
             "histórico propio solo para esa temporada; desde 2019/2020 es el Atlético San Luis de MySQL.")
    L.append("- **Marcador de 90 minutos**: en 2022–2024 el CSV coincide con `fulltime_*` de MySQL salvo en la final "
             "del Clausura 2023, donde el CSV trae la prórroga (2-3; a los 90' fue 2-2). Para el historial anterior se "
             "revisaron las seis finales de 2012–2022 que tuvieron prórroga (C2013, C2014, A2015, A2016, A2019, "
             "A2021): el CSV trae el marcador de los 90' en todas (p. ej. Pumas 3-0 Tigres en A2015, que terminó 4-1 "
             "en prórroga), así que no hubo que corregir nada.")
    L.append("- **Fecha**: la hora del CSV está en hora del Reino Unido; se convierte a la de la Ciudad de México y "
             "su fecha es la del corte. En 2022–2024, donde hay ambas fuentes, esa fecha coincide con la de MySQL en "
             "1,015 de 1,022 partidos; los 7 restantes son errores de ±1 día de la hora del propio CSV. En el "
             "historial del CSV se espera una tasa parecida (≈0.7 %): en esos partidos el corte puede quedar un día "
             "corrido, un ruido mínimo que no afecta 2022 en adelante (ahí la fecha es la de MySQL).")
    L.append("- **Fase**: MySQL la trae en `round`. En el CSV se infiere: cada equipo juega n_equipos − 1 partidos de "
             "fase regular por torneo; los siguientes son liguilla o repechaje. La regla reproduce `round` en los "
             "1,022 partidos de MySQL de 2022–2024 sin un solo error.\n")

    # ----------------------------------------------------------- equipos nuevos
    eg, dg = sel["elo_grid"], sel["dc_grid"]
    L.append("## Cómo arranca un equipo que aparece por primera vez\n")
    L.append("Los equipos de la primera temporada del historial (2012/2013) arrancan en el promedio. Un equipo que "
             "aparece después (ascendido o franquicia nueva: Veracruz 2013, Leones Negros 2014, Dorados 2015, Necaxa "
             "2016, Lobos BUAP 2017, Juárez y Atlético San Luis 2019, Mazatlán 2020) arranca por debajo del promedio y "
             "**no hereda** el rating del equipo cuyo lugar ocupa. Cuánto por debajo se eligió en las temporadas de "
             "selección:\n")
    L.append(f"- **Elo**: arranca con 1500 − {e['newcomer_offset']:g} = {1500 - e['newcomer_offset']:g} puntos. "
             "Después se mueve como cualquier otro equipo (y regresa hacia 1500 al inicio de cada temporada).")
    by = pd.DataFrame(eg["by_newcomer_offset"]).rename(columns={"newcomer_offset": "Puntos por debajo de 1500", "log_loss": "Mejor log loss de selección"})
    L.append("")
    L.append(md(by, floatfmt=".5f"))
    dn = eg["best_without_newcomer_offset"]["delta_vs_paired"]
    L.append(f"\n  Elegido contra arrancar en 1500: {dn['mean']:+.5f} por partido, IC {ci(dn, '+.5f')}.\n")
    L.append(f"- **Dixon-Coles**: su ataque se encoge hacia −{d['newcomer_prior']:g} y su defensa hacia "
             f"+{d['newcomer_prior']:g} (en escala log de goles) en lugar de 0, y ese prior se desvanece linealmente en "
             "sus primeros 34 partidos. Un equipo nuevo sin partidos se predice con esos valores.")
    by = pd.DataFrame(dg["by_newcomer_prior"]).rename(columns={"newcomer_prior": "Prior δ", "log_loss": "Mejor log loss de selección"})
    L.append("")
    L.append(md(by, floatfmt=".5f"))
    dn = dg["best_without_newcomer_prior"]["delta_vs_paired"]
    L.append(f"\n  Elegido contra δ = 0: {dn['mean']:+.5f} por partido, IC {ci(dn, '+.5f')}.\n")
    L.append("El efecto en el log loss total es pequeño porque los equipos nuevos son pocos y solo pesan en sus "
             "primeros partidos.\n")

    # ------------------------------------------------------- parámetros base
    L.append("## Modelos base con el historial largo\n")
    L.append(f"- **Elo**: K = {e['k']:g}, ventaja de local = {e['home_advantage']:g} puntos, regresión entre "
             f"temporadas = {e['season_regression']:.0%}, equipos nuevos −{e['newcomer_offset']:g}.")
    hl = "sin decaimiento" if d["xi"] == 0 else f"vida media {math.log(2) / d['xi']:.0f} días"
    L.append(f"- **Dixon-Coles**: ξ = {d['xi']:g} por día ({hl}), L2 = {d['ridge']:g}, prior de equipos nuevos "
             f"δ = {d['newcomer_prior']:g}.\n")
    L.append("Elo, 5 mejores combinaciones (ventaja de local fija en 20 durante la búsqueda):\n")
    L.append(md(pd.DataFrame(eg["top"]).head(5), floatfmt=".5g"))
    L.append("\nVentaja de local de Elo con lo demás fijo (casi no importa: la ventaja en las probabilidades la "
             "aprende el logit ordenado):\n")
    L.append(md(pd.DataFrame(eg["home_advantage"])[["home_advantage", "log_loss"]], floatfmt=".5f"))
    L.append("\nDixon-Coles, 5 mejores combinaciones:\n")
    L.append(md(pd.DataFrame(dg["top"]).head(5), floatfmt=".5g"))
    L.append("")

    # ----------------------------------------------------------------- mejoras
    L.append("## Mejoras probadas\n")
    L.append("Cada mejora se probó por separado, agregada al modelo base de su familia con los demás parámetros fijos. "
             "Δ = log loss con la mejora − sin ella (negativo = mejora). «Temporadas» = en cuántas de las 8 temporadas "
             "de selección bajó el log loss.\n")
    rows = []
    for i in sel["improvements"]:
        params = ", ".join(f"{k} = {v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else k
                           for k, v in i["params"].items())
        rows.append({"Modelo": i["model"], "Mejora": i["name"], "Parámetros": params, "Sin mejora": i["base_log_loss"],
                     "Con mejora": i["log_loss"], "Δ": i["vs_base"]["mean"], "IC 95 %": ci(i["vs_base"], "+.5f"),
                     "Temporadas": f"{i['vs_base']['seasons_better']}/8", "¿Se queda?": "sí" if i["kept"] else "no"})
    L.append(md(pd.DataFrame(rows), floatfmt=".5f"))
    L.append("")
    for name, c in sel["combinations"].items():
        if c:
            L.append(f"- {name} con ambas mejoras juntas: log loss {c['log_loss']:.5f}; contra la mejor sola "
                     f"{c['vs_best_single']['mean']:+.5f} (IC {ci(c['vs_best_single'], '+.5f')}). "
                     + ("Se quedan las dos." if c["kept"] else "Juntas no mejoran a la mejor sola; se queda solo esa."))
    L.append("")
    L.append("### Ventaja de local por equipo\n")
    L.append("Cada equipo tiene un ajuste h (cuánto mejor rinde de local que de visitante) que se suma a la ventaja "
             "promedio de la liga; en un partido cuenta (h_local + h_visitante) / 2. El encogimiento hacia el promedio "
             "es explícito: en Dixon-Coles con una penalización L2 sobre h (más alta = más cerca de 0); en Elo con un K "
             "chico para h y una regresión de h hacia 0 al inicio de cada temporada.\n")
    for i in sel["improvements"]:
        if i["name"].startswith("Ventaja") and "grid" in i:
            g = pd.DataFrame(i["grid"])
            L.append(f"{i['model']}:\n")
            L.append(md(g[[c for c in g.columns if c.startswith("team_home")] + ["log_loss"]], floatfmt=".5f"))
            L.append(f"\n(Sin la mejora: {i['base_log_loss']:.5f}.)\n")

    L.append("### Fase regular contra liguilla\n")
    L.append("Primero se revisó si los modelos base fallan distinto en liguilla y repechaje: frecuencia real menos "
             "probabilidad media predicha, por fase, en las temporadas de selección (IC por bootstrap):\n")
    for model, rows_ in sel["phase_analysis"].items():
        t = pd.DataFrame([{
            "Fase": r["fase"], "Partidos": r["n"], "Log loss": r["log_loss"],
            **{f"{k.capitalize()}: real − pred.": f"{r[f'dif_{k}'] * 100:+.1f} pts [{r[f'dif_{k}_ic'][0] * 100:+.1f}, {r[f'dif_{k}_ic'][1] * 100:+.1f}]"
               for k in ("local", "empate", "visitante")}} for r in rows_])
        L.append(f"{model}:\n")
        L.append(md(t))
        L.append("")
    L.append("Con ~240 partidos de liguilla los intervalos son anchos. Aun así se probó la mejora: Elo aprende en su "
             "logit ordenado un desplazamiento hacia el local y un cambio en la tasa de empates para liguilla; "
             "Dixon-Coles, otra ventaja de local y otro nivel de goles. La tabla de mejoras muestra el resultado.\n")

    en = sel["ensemble"]
    L.append("### Ensamble Elo + Dixon-Coles\n")
    L.append("p = w · p_Elo + (1 − w) · p_DC para local, empate y visitante, con los Elo y Dixon-Coles finales (con "
             "las mejoras que se quedaron). w se eligió en las temporadas de selección:\n")
    g = pd.DataFrame(en["grid"])
    L.append(md(g[g["weight_elo"].isin([0.0, 0.2, 0.4, 0.5, 0.6, 0.8, 1.0, en["weight_elo"]])].drop_duplicates()
                .rename(columns={"weight_elo": "w (peso de Elo)", "log_loss": "Log loss"}), floatfmt=".5f"))
    L.append(f"\n- Elegido **w = {en['weight_elo']:g}**. Contra el mejor modelo solo "
             f"({'Elo' if en['best_single'] == 'elo' else 'Dixon-Coles'}): {en['vs_best_single']['mean']:+.5f}, "
             f"IC {ci(en['vs_best_single'], '+.5f')}, mejor en {en['vs_best_single']['seasons_better']}/8 temporadas. "
             + ("Se queda." if en["kept"] else "Se descarta."))
    rv = en["rolling_vs_best_single"]
    L.append(f"- Verificación fuera de muestra (el peso de cada temporada se elige solo con las anteriores, "
             f"2017/2018–2023/2024): {rv['mean']:+.5f} contra el mejor modelo solo, IC {ci(rv, '+.5f')}.\n")
    L.append(md(pd.DataFrame(en["rolling"]).assign(season=lambda x: x["season"].map(season_label))
                .rename(columns={"season": "Temporada", "weight_elo": "w elegido con anteriores", "ensemble": "Ensamble",
                                 "elo": "Elo", "dc": "Dixon-Coles"}), floatfmt=".4f"))
    L.append("")

    ca = sel["calibration"]
    L.append("### Recalibración\n")
    L.append("p'_k ∝ exp(a · ln p_k + b_k): a < 1 suaviza, a > 1 hace las probabilidades más extremas, b_k mueve un "
             "resultado. Fuera de muestra: para cada temporada desde 2018/2019 se ajusta con las anteriores (con el "
             "peso del ensamble también elegido solo con las anteriores) y se mide en ella.\n")
    L.append(md(pd.DataFrame(ca["rolling"]).assign(season=lambda x: x["season"].map(season_label))
                .rename(columns={"season": "Temporada", "calibrated": "Recalibrado", "uncalibrated": "Sin recalibrar"}), floatfmt=".4f"))
    vc = ca["vs_uncalibrated"]
    L.append(f"\nRecalibrado − sin recalibrar: {vc['mean']:+.5f}, IC {ci(vc, '+.5f')}, mejor en {vc['seasons_better']}/"
             f"{len(ca['rolling'])} temporadas. " + ("**Se queda.**" if ca["kept"] else
             "**Se descarta**: fuera de muestra no mejora, así que las probabilidades del ensamble ya están bien "
             "calibradas para lo que la recalibración puede corregir.") + "\n")

    # ------------------------------------------------------- por temporada
    L.append("## Resultados por temporada (selección)\n")
    L.append("Log loss del walk-forward en todos los partidos de cada temporada. «Principal» es el modelo elegido "
             "con los parámetros finales; como esos parámetros se eligieron con estas mismas temporadas, estos números "
             "son algo optimistas (la prueba limpia es 2024).\n")
    rows = []
    for r in sel["per_season"]:
        rows.append({"Temporada": season_label(r["season"]), "Partidos": r["n"],
                     **{m: r[f"ll_{m}"] for m in MODELS_SEL}})
    L.append(md(pd.DataFrame(rows)))
    L.append("\n### Contra Pinnacle al cierre\n")
    L.append("Solo partidos con cuota de cierre de Pinnacle (cuotas sin margen: 1/cuota normalizado). Δ = modelo − "
             "Pinnacle por partido (positivo = peor que Pinnacle), IC 95 % por bootstrap pareado.\n")
    rows = []
    for r in sel["per_season"]:
        rows.append({"Temporada": season_label(r["season"]), "Con cuota": r["n_pinnacle"], "Pinnacle": r["llp_Pinnacle"],
                     "Principal": r["llp_Principal"], "Δ Principal": r["vs_pin_Principal"]["mean"],
                     "IC 95 %": ci(r["vs_pin_Principal"]), "Δ Elo": r["vs_pin_Elo"]["mean"],
                     "Δ Dixon-Coles": r["vs_pin_Dixon-Coles"]["mean"], "Δ Base": r["vs_pin_Base"]["mean"]})
    L.append(md(pd.DataFrame(rows)))
    gap = tot["llp_Base"] - tot["llp_Pinnacle"]
    got = tot["llp_Base"] - tot["llp_Principal"]
    L.append(f"\nDel modelo Base a Pinnacle hay {gap:.4f} de log loss en selección; el principal recorre {got:.4f} "
             f"({got / gap:.0%} del camino). Gana a Pinnacle en "
             f"{sum(r['vs_pin_Principal']['mean'] < 0 for r in sel['per_season'] if r['season'] != 'total')} de 8 temporadas.\n")

    # ------------------------------------------------------------- final
    L.append("## Evaluación final · 2024/2025\n")
    if not final:
        L.append("Pendiente: `python run_evaluation.py final`.\n")
    else:
        L.append(f"Una sola corrida con `reports/params-v2.json` congelado (`{final['model_version']}`). Walk-forward por "
                 f"día igual que en selección; {final['n']} partidos, {final['n_pinnacle']} con cuota de Pinnacle. Los "
                 "modelos actuales (v1) son los que usaba el servicio: solo historial de MySQL (desde 2022) y "
                 "`reports/params-v1.json` (elegidos con 2023).\n")
        rows = []
        for r in final["table"]:
            rows.append({"Fuente": r["source"], "Log loss": r["log_loss"], "Brier": r["brier"], "Acierto": pct(r["accuracy"]),
                         "Δ vs Pinnacle": r.get("vs_pinnacle", {}).get("mean", 0.0),
                         "IC 95 %": ci(r["vs_pinnacle"]) if "vs_pinnacle" in r else "—",
                         "% remuestreos que gana a Pinnacle": pct(r["vs_pinnacle"]["p_better"]) if "vs_pinnacle" in r else "—"})
        L.append(md(pd.DataFrame(rows)))
        L.append("\nModelo principal contra los demás en los 340 partidos (Δ = principal − otro; negativo = el principal "
                 "es mejor):\n")
        L.append(md(pd.DataFrame([{"Contra": n, "Δ log loss": v["mean"], "IC 95 %": ci(v), "Lectura": verdict(v)}
                                  for n, v in final["vs_current"].items()])))
        L.append("\nPor torneo y fase (log loss; la liguilla tiene pocos partidos y varía mucho):\n")
        bg = pd.DataFrame(final["by_group"])
        L.append(md(bg))
        L.append("\nCalibración del modelo principal en 2024 (las tres probabilidades de cada partido, en rangos de 10 %):\n")
        cal = pd.DataFrame(final["calibration_table"])
        cal = cal[cal["n"] > 0].copy()
        cal["Real − modelo"] = ((cal["frecuencia_real"] - cal["prob_media"]) * 100).map(lambda x: f"{x:+.1f} pts")
        cal["prob_media"] = cal["prob_media"].map(pct)
        cal["frecuencia_real"] = cal["frecuencia_real"].map(pct)
        L.append(md(cal.rename(columns={"rango": "Rango", "prob_media": "Prob. media", "frecuencia_real": "Frecuencia real"})))
        L.append("")
        if final.get("diagnostic"):
            L.extend(diagnostic_section(sel, final))

    # ---------------------------------------------------------- conclusión
    L.append("## Conclusión\n")
    L.append(conclusion(sel, final))
    L.append("")
    L.append("## Cómo reproducirlo\n")
    L.append("```powershell")
    L.append("python run_evaluation.py seleccion   # 2016–2023: elige todo y escribe reports/params-v2.json (≈30 min)")
    L.append("python run_evaluation.py final       # 2024 una sola vez y este reporte (≈1 min)")
    L.append("python run_evaluation.py reporte     # solo vuelve a escribir este archivo")
    L.append("```\n")
    L.append("Detalle por partido: `reports/predictions-seleccion.csv` y `reports/predictions-2024.csv` (no se versionan). "
             "Números completos: `reports/seleccion.json` y `reports/final-2024.json`.\n")
    return "\n".join(L)


def diagnostic_section(sel: dict, final: dict) -> list[str]:
    e = sel["params"]["elo"]
    xi = sel["params"]["dixon_coles"]["xi"]
    L = ["### Diagnóstico: ¿por qué perdió en 2024?\n",
         "Esta tabla se calculó después de la evaluación final y **no se usó para decidir nada**: solo separa el "
         "efecto del historial largo del de los parámetros. Log loss de Elo y Dixon-Coles solos (sin ensamble), con "
         "los parámetros de cada versión y cada historial:\n"]
    d = {(r["model"], r["params"]): r for r in final["diagnostic"]}
    rows = []
    for m in ("Elo", "Dixon-Coles"):
        a, b = d[(m, "v1")], d[(m, "v2")]
        wins = sum(b["sel_seasons"][k] < a["sel_seasons"][k] for k in a["sel_seasons"])
        for pv, r in (("v1 (elegidos en 2023)", a), ("v2 (elegidos en 2016–2023)", b)):
            rows.append({"Modelo": m, "Parámetros": pv, "Selección, historial largo": r["sel_long"],
                         "2024, historial largo": r["test_long"], "2024, solo MySQL": r["test_mysql"],
                         "Temporadas de selección que gana v2": f"{wins}/8" if r is b else ""})
    L.append(md(pd.DataFrame(rows)))
    L.append("")
    def eff(m):
        par = d[(m, "v2")]["test_mysql"] - d[(m, "v1")]["test_mysql"]
        his = d[(m, "v1")]["test_long"] - d[(m, "v1")]["test_mysql"]
        return par, his

    pe, he = eff("Elo")
    pdc, hdc = eff("Dixon-Coles")
    L.append(f"- **Parámetros**: con el mismo historial (solo MySQL), pasar de los parámetros v1 a los v2 suma "
             f"{pe:+.4f} en Elo y {pdc:+.4f} en Dixon-Coles. Los v2 son más lentos (Elo K = {e['k']:g} sin regresión "
             f"entre temporadas contra K = 15 con 25 %; Dixon-Coles con vida media de {math.log(2) / xi:.0f} días "
             "contra 347): en 2016–2023 eso ayudó, en 2024 convenía reaccionar rápido a la forma reciente.")
    L.append(f"- **Historial largo**: con los parámetros v1, agregar el CSV suma {he:+.4f} en Elo y {hdc:+.4f} en "
             "Dixon-Coles. En Elo casi toda la pérdida viene de los parámetros; en Dixon-Coles los dos efectos pesan "
             "más o menos lo mismo.")
    L.append("- En selección los parámetros v2 sí son mejores que los v1 con el mismo historial, pero por poco y no en "
             "todas las temporadas. Una temporada de 340 partidos basta para que esa ventaja se invierta: la variación "
             "entre temporadas es mayor que las mejoras probadas.\n")
    return L


def conclusion(sel: dict, final: dict | None) -> str:
    tot = next(r for r in sel["per_season"] if r["season"] == "total")
    out = []
    gap = tot["llp_Base"] - tot["llp_Pinnacle"]
    got = tot["llp_Base"] - tot["llp_Principal"]
    out.append(f"- **El modelo no alcanza al mercado.** En las 8 temporadas de selección queda "
               f"{tot['vs_pin_Principal']['mean']:+.4f} por partido detrás de Pinnacle al cierre (IC "
               f"{ci(tot['vs_pin_Principal'])}) y recorre {got / gap:.0%} del camino entre el modelo Base y Pinnacle.")
    if final:
        t = {r["source"]: r for r in final["table"]}
        b, pm, pin = t["Base"], t["Principal (nuevo)"], t["Pinnacle"]
        g24, h24 = b["log_loss"] - pin["log_loss"], b["log_loss"] - pm["log_loss"]
        v = pm["vs_pinnacle"]
        frac = f"{h24 / g24:.0%}" if g24 > 0 else "—"
        out.append(f"- En 2024/2025, la prueba limpia, queda {v['mean']:+.4f} por partido contra Pinnacle (IC {ci(v)}; "
                   f"{verdict(v)}) y recorre {frac} del camino Base → Pinnacle.")
        e1, d1 = final["vs_current"]["Elo actual (v1)"], final["vs_current"]["Dixon-Coles actual (v1)"]
        best_cur = min((e1, "Elo v1"), (d1, "Dixon-Coles v1"), key=lambda x: -x[0]["mean"])
        if e1["low"] > 0 and d1["low"] > 0:
            txt = ("**En la prueba final el modelo nuevo es peor que los dos actuales**, y en ambos casos el intervalo "
                   "queda por encima de 0. Por eso no reemplaza a los actuales en el servicio.")
        elif e1["mean"] > 0 and d1["mean"] > 0:
            txt = "El modelo nuevo queda peor que los actuales en promedio; no los reemplaza en el servicio."
        else:
            txt = "El modelo nuevo mejora a los actuales."
        out.append(f"- Contra los modelos actuales en 2024: {e1['mean']:+.4f} vs Elo v1 ({verdict(e1)}) y "
                   f"{d1['mean']:+.4f} vs Dixon-Coles v1 ({verdict(d1)}). {txt}")
    gains = sorted(
        [(i["vs_base"]["mean"], f"{i['name'].lower()} en {i['model']}") for i in sel["improvements"] if i["kept"]]
        + ([(sel["ensemble"]["vs_best_single"]["mean"], "el ensamble")] if sel["ensemble"]["kept"] else [])
    )
    if gains:
        txt = "; ".join(f"{n} {g:+.5f}" for g, n in gains)
        clear = [i for i in sel["improvements"] if i["kept"] and i["vs_base"]["high"] < 0]
        noise = ("ninguna tiene un intervalo de 95 % completamente por debajo de 0, así que cada una por separado es "
                 "del tamaño del ruido de unas pocas temporadas" if not clear else
                 f"{len(clear)} tiene(n) un intervalo de 95 % completamente por debajo de 0")
        if any(i["kept"] and abs(i["vs_base"]["mean"]) < 1e-4 for i in sel["improvements"]):
            noise += (". El efecto de liguilla se quedó porque la regla es «baja el log loss», pero su ganancia "
                      "(menos de 0.0001) es prácticamente cero: los datos no muestran una diferencia útil entre fases")
        out.append(f"- Ganancia de cada mejora en selección (log loss por partido): {txt}. La más útil fue "
                   f"{gains[0][1]}; {noise}. Sumadas dan unas {sum(g for g, _ in gains):+.4f}, mucho menos que "
                   f"la brecha con el mercado ({tot['vs_pin_Principal']['mean']:+.4f}).")
    if final:
        t = {r["source"]: r for r in final["table"]}
        dn = t["Dixon-Coles nuevo"]["log_loss_all"] - t["Dixon-Coles actual (v1)"]["log_loss_all"]
        en = t["Elo nuevo"]["log_loss_all"] - t["Elo actual (v1)"]["log_loss_all"]
        out.append(f"- En 2024, Elo y Dixon-Coles nuevos (historial largo y parámetros elegidos en 8 temporadas, sin "
                   f"ensamble) quedan {en:+.4f} y {dn:+.4f} frente a su versión actual. El diagnóstico muestra que la "
                   "pérdida viene sobre todo de los parámetros más lentos (en Dixon-Coles también del historial largo); el ensamble no empeora: queda entre Elo y Dixon-Coles nuevos.")
        out.append(f"- **Qué tan cerca quedó del mercado:** en 8 temporadas el modelo cierra {got / gap:.0%} de la "
                   "distancia entre no saber nada (Base) y Pinnacle, pero sigue ~0.01 de log loss por partido detrás; "
                   "en 2024 los modelos actuales quedaron más cerca de Pinnacle que el nuevo.")
    out.append("- La brecha con el mercado es de información, no de ajuste: el cierre de Pinnacle incorpora "
               "alineaciones, lesiones, rotaciones, clima y el dinero de apostadores profesionales; el modelo solo ve "
               "marcadores anteriores. Por eso una diferencia modelo − mercado sigue sin ser una ventaja aprovechable "
               "y en la interfaz conviene presentarla como desacuerdo, no como valor.")
    return "\n".join(out)
