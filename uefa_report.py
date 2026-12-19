"""Escribe reports/europa-viabilidad.md a partir de europa-viabilidad.json (run_uefa.py)."""
import math

from analisis_model.europe import LEAGUES
from analisis_model.uefa import COMPETITIONS, PHASES

NAMES = {"ajuste": "(a) Ajuste por liga", "conjunto": "(b) Dixon-Coles conjunto", "elo": "(c) Elo único",
         "naive": "Referencia ingenua", "freq": "Referencia de frecuencia"}
PARAM_ES = {"mode": "ajuste", "xi": "ξ (olvido por día)", "ridge": "ridge", "league_ridge": "ridge de liga",
            "euro_weight": "peso de los partidos europeos", "k_euro": "K en partidos europeos", "k_league": "K de la liga"}
ORDER = ("ajuste", "conjunto", "elo", "naive", "freq")
NEXT = {
    "PASA": ["**Qué sigue:** el modelo supera a la referencia ingenua. Antes de publicarlo, compararlo con el mercado (hacen falta "
             "momios de las copas) y vigilar 2026/27 sin volver a elegir parámetros. El servicio no cambia hasta decidirlo aparte."],
    "REPRUEBA": ["**Qué sigue:** el modelo es peor que suponer que las cinco ligas son igual de fuertes. No se lleva al servicio y no se "
                 "reevalúa con los mismos parámetros. Si se quiere intentar de nuevo, haría falta un enfoque distinto y una prueba "
                 "con partidos que nadie haya visto."],
    "NO CONCLUYE": ["**Qué sigue:** no se lleva al servicio. En {re} se volverá a evaluar sumando a 2025/26 solo los partidos de 2026/27 "
                    "que **no** estén en `reports/europa-vistos.json`, con el mismo enfoque y los mismos parámetros de "
                    "`reports/europa-seleccion.json`, **sin volver a elegir**. Se aplicará la misma regla.",
                    "Los {seen} partidos de 2026/27 que ya vio el piloto de diciembre quedan fuera de esa evaluación. El piloto se quitó "
                    "de `run_uefa.py`: el programa ya no predice ningún partido de 2026/27."],
}


def season(s):
    return f"{s}/{(s + 1) % 100:02d}"


def num(x, d=4):
    return "—" if x is None else f"{x:.{d}f}"


def pct(x, d=0):
    return "—" if x is None else f"{100 * x:.{d}f} %"


def ci(d):
    return f"{d['mean']:+.4f} ({d['low']:+.4f} a {d['high']:+.4f})"


def params(p):
    return ", ".join(f"{PARAM_ES.get(k, k)} = {v.replace('unica', 'única') if isinstance(v, str) else format(v, 'g')}" for k, v in p.items())


def table(head, rows, left=1):
    return ["| " + " | ".join(head) + " |", "|" + "|".join(["---"] * left + ["---:"] * (len(head) - left)) + "|",
            *("| " + " | ".join(map(str, r)) + " |" for r in rows), ""]


def results(ev):
    L = table(["Enfoque", "Log loss", "Brier", "Log loss contra la ingenua (IC 95 %)", "Brier contra la ingenua (IC 95 %)",
               "Log loss contra la frecuencia (IC 95 %)", "Brier contra la frecuencia (IC 95 %)", "¿Calibración sin desviaciones grandes?"],
              [[NAMES[k], num(m["log_loss"]), num(m["brier"]),
                *(ci(m[ref][met]) if ref in m else "—" for ref, met in (("vs_naive", "log_loss"), ("vs_naive", "brier"),
                                                                         ("vs_freq", "log_loss"), ("vs_freq", "brier"))),
                "sí" if m["calibration_ok"] else "no"]
               for k in ORDER if (m := ev["models"].get(k))])
    return L + ["Diferencias negativas = el enfoque es mejor que la referencia. Si el intervalo incluye el 0, la diferencia puede "
                "ser suerte.", ""]


def calibration(ev, kinds):
    rows = []
    for i in range(10):
        cells = [ev["models"][k]["calibration"][i] for k in kinds]
        if any(c["n"] for c in cells):
            rows.append([cells[0]["bin"]] + [v for c in cells for v in (c["n"], pct(c["p_mean"]), pct(c["freq"]))])
    return table(["Rango"] + [h for k in kinds for h in (f"{NAMES[k]}: n", "pronosticado", "real")], rows)


def build_report(r: dict) -> str:
    inv, sel, f, seen = r["inventory"], r["selection"], r["final"], r["seen"]
    rows = inv["rows"]
    k = sel["kind"]
    m, dec = f["models"][k], f["decision"]
    ours = {s: sum(x["ours_done"] for x in rows if x["season"] == s) for s in sorted({x["season"] for x in rows})}
    pending = {s: sum(x["ours"] - x["ours_done"] for x in rows if x["season"] == s) for s in ours}
    euro_odds = r["euro_odds"]
    L = ["# ¿Podemos pronosticar partidos de competiciones europeas?", "",
         f"Estudio del {r['generated_at']}. Champions League, Europa League y Conference League, solo partidos entre equipos de "
         "Premier League, La Liga, Serie A, Bundesliga y Ligue 1. Pronóstico: 1X2 de los 90 minutos. El servicio no cambió.", "",
         "## Decisión", "",
         f"**{dec['decision']}.** Según la regla acordada antes de ver resultados: {dec['reason']}.", "",
         f"- Enfoque elegido con 2023/24 y 2024/25: **{NAMES[k]}** ({params(sel['params'])}), guardado el {sel['created_at']}.",
         f"- Prueba final 2025/26, {f['n']} partidos, corrida una sola vez el {f['created_at']}.",
         f"- Log loss contra la referencia ingenua: **{ci(m['vs_naive']['log_loss'])}**.",
         f"- Log loss contra la referencia de frecuencia: {ci(m['vs_freq']['log_loss'])}.",
         f"- Calibración: {'sin desviaciones grandes' if m['calibration_ok'] else 'con desviaciones grandes'}.",
         ]
    if not dec["beats_freq"]:
        L += ["- **Advertencia:** no le gana con claridad a la referencia de frecuencia. Aunque supere a la ingenua, la ventaja podría "
              "venir solo de pronósticos más cautelosos."]
    L += [""] + [y for x in NEXT[dec["decision"]] for y in (x.format(re="mayo de 2027", seen=seen["n"]), "")]
    L += ["La regla, en log loss del enfoque elegido menos log loss de la referencia ingenua, con intervalo de confianza del 95 % por "
          "bootstrap pareado (10 000 remuestreos de partidos):", "",
          "- **PASA:** intervalo completamente por debajo de 0 y calibración sin desviaciones grandes.",
          "- **REPRUEBA:** intervalo completamente por encima de 0.",
          "- **NO CONCLUYE:** el intervalo cruza el 0. También si queda por debajo de 0 pero con desviaciones grandes de calibración "
          "(ese caso no estaba previsto en la regla; se fijó así antes de correr la prueba).", ""]

    # ------------------------------------------------------------------ datos
    L += ["## Datos", "",
          "Partidos guardados en MySQL. «Nuestros» = los dos equipos juegan esa temporada en una de las cinco ligas.", ""]
    L += table(["Temporada", "Uso", "Nuestros terminados", "Por jugar", "Fase de grupos o de liga", "Eliminatorias", "Entre ligas distintas"],
               [[season(s), {2022: "solo historial", 2023: "selección", 2024: "selección", 2025: "prueba final"}.get(s, "no se evalúa"),
                 ours[s], pending[s],
                 sum(x["ours_done"] for x in rows if x["season"] == s and x["phase"] == "grupos"),
                 sum(x["ours_done"] for x in rows if x["season"] == s and x["phase"] == "eliminatorias"),
                 sum(x["cross_done"] for x in rows if x["season"] == s)] for s in ours], 2)
    L += ["Detalle por torneo y fase:", ""]
    L += table(["Competición", "Temporada", "Fase", "Guardados", "Terminados", "Nuestros (terminados)", "Nuestros por jugar",
                "Con equipo de otra liga"],
               [[COMPETITIONS[x["competition"]], season(x["season"]), x["phase"], x["stored"], x["done"], x["ours_done"],
                 x["ours"] - x["ours_done"], x["with_others"]]
                for x in sorted(rows, key=lambda x: (x["competition"] == 848, x["competition"], x["season"], PHASES.index(x["phase"])))
                if x["phase"] != "previas"], 3)
    L += ["Fase principal (sin previas) guardada contra el tamaño de cada torneo según su formato:", ""]
    L += table(["Competición", *(season(s) for s in (2022, 2023, 2024, 2025))],
               [[COMPETITIONS[c], *(f"{x['main_stored']} de {x['main_expected']}" for x in inv["complete"] if x["competition"] == c)]
                for c in COMPETITIONS])
    L += ["- **De 2022/23 a 2025/26 los tres torneos están completos.** Las previas no tienen partidos entre nuestros equipos.",
          f"- **2026/27:** {ours.get(2026, 0)} partidos nuestros terminados, todos ya vistos por el piloto ({seen['n']}, del {seen['from']} "
          f"al {seen['to']}). No se evalúa ninguno.",
          "- Ningún partido europeo tiene estadísticas; no hacen falta para el 1X2.", ""]

    L += ["### Momios", ""]
    if euro_odds:
        by = {}
        for o in euro_odds:
            by.setdefault(o["league"], []).append(o)
        L += [f"**{len(euro_odds)} partidos europeos ya tienen momio guardado** en `odds_snapshots`. Solo se informa; todavía no se compara.", ""]
        L += table(["Competición", "Partidos con momio", "Capturas"],
                   [[COMPETITIONS[c], len(v), sum(o["snapshots"] for o in v)] for c, v in sorted(by.items())])
    else:
        L += [f"**Ningún partido europeo tiene momio guardado todavía** (revisado el {r['generated_at']}; última captura en "
              f"`odds_snapshots`: {r['odds_last']}). Las capturas y las respuestas crudas de la API de momios solo incluyen las ligas "
              "de siempre. Solo se informa; todavía no se compara.", ""]
    L += table(["Competición en `odds_snapshots`", "Partidos", "Capturas", "Desde", "Hasta"],
               [[o["name"], o["fixtures"], o["snapshots"], o["desde"], o["hasta"]] for o in r["odds"]])

    # ---------------------------------------------------------------- enfoque
    d = sel["detail"]
    L += ["## Enfoque elegido y por qué", "",
          "Se probaron tres enfoques. En todos, la ventaja de local en partidos europeos se estima aparte y la final se trata como "
          "cancha neutral. Cada predicción usa solo partidos de días anteriores.", "",
          "- **(a) Ajuste por liga.** Los ratings de Dixon-Coles de cada liga (los del servicio, calculados antes de cada partido) más una "
          "fuerza por liga estimada con los partidos europeos anteriores.",
          "- **(b) Dixon-Coles conjunto.** Un solo ajuste con las cinco ligas y los partidos europeos.",
          "- **(c) Elo único.** Rating = parte del equipo + parte de su liga.",
          "- **Referencia ingenua.** Igual que (a), pero con todas las ligas igual de fuertes.",
          "- **Referencia de frecuencia.** Proporción histórica de local, empate y visitante en partidos europeos entre nuestros equipos.", "",
          f"Se compararon {sel['n_specs']} combinaciones en los {d['n']} partidos de 2023/24 y 2024/25 (2022/23 solo como historial), con "
          f"evaluación walk-forward por día. Criterio: {sel['criterion']}. Gana el de menor log loss. El piloto de 2026/27 no se usó.", ""]
    L += table(["Enfoque", "Mejores parámetros", "Log loss en la selección"],
               [[("**" + NAMES[kk] + "** (elegido)") if kk == k else NAMES[kk], params(p), num(d["models"][kk]["log_loss"])]
                for kk, p in sel["best_per_kind"].items()], 2)
    L += ["Los tres mejores con las dos referencias, en los mismos partidos de la selección:", "", *results(d)]
    L += [f"La elección quedó en `reports/europa-seleccion.json` el {sel['created_at']}, antes de correr la prueba final, con huella "
          f"`{sel['hash']}`. La prueba final lee los parámetros de ese archivo y se niega a correr si no existe o si la huella no coincide.", ""]

    # ------------------------------------------------------------- resultados
    L += ["## Prueba final 2025/26", "",
          f"{f['n']} partidos, {f['n_cross']} entre ligas distintas, del {f['from']} al {f['to']}. Solo se evaluó el enfoque elegido, contra "
          "las dos referencias. Predicciones partido por partido en `reports/europa-prueba-final.json`.", ""]
    L += results(f)
    L += [f"- **Contra la referencia ingenua:** log loss {ci(m['vs_naive']['log_loss'])}; Brier {ci(m['vs_naive']['brier'])}. "
          f"Solo entre ligas distintas: {ci(m['vs_naive_cross']['log_loss'])}.",
          f"- **Contra la referencia de frecuencia:** log loss {ci(m['vs_freq']['log_loss'])}; Brier {ci(m['vs_freq']['brier'])}.",
          ""]

    cr = f["calibration_rule"]
    L += ["### Calibración", "",
          "Las tres probabilidades de cada partido, agrupadas en rangos de 10 %. Desviación grande = en un rango con al menos "
          f"{cr['min_n']} probabilidades, la frecuencia real se aleja más de {round(100 * cr['max_gap'])} puntos de lo pronosticado y la "
          f"diferencia supera {cr['z']} errores estándar.", ""]
    L += calibration(f, [k, "naive"])
    probs_bad = m.get("calibration_problems", [])
    big = [c for c in m["calibration"] if c["n"] >= cr["min_n"]]
    worst = max(big, key=lambda c: abs(c["gap"])) if big else None
    L += [("Sin desviaciones grandes en el enfoque elegido." if not probs_bad else
           "Desviaciones grandes del enfoque elegido: " + "; ".join(f"{p['bin']} (pronosticado {pct(p['p_mean'])}, real {pct(p['freq'])})"
                                                                    for p in probs_bad) + ".")
          + ("" if worst is None else f" El rango que más se aleja es {worst['bin']}: pronosticado {pct(worst['p_mean'])}, real "
             f"{pct(worst['freq'])} ({worst['n']} probabilidades, {abs(worst['z']):.1f} errores estándar"
             + (", por debajo del umbral de 2.58)." if abs(worst["z"]) <= cr["z"] else ").")), ""]

    # ---------------------------------------------------------------- fuerza
    s = r["strength"]
    L += ["## Fuerza de cada liga", "",
          f"Con los {s['n_cross']} partidos entre ligas distintas de 2022/23 a 2025/26 (hasta el {s['as_of']}) y los mejores parámetros "
          "de cada enfoque. Es una descripción, no una prueba. 0 = promedio de las cinco; las fuerzas multiplican los goles a favor y "
          "dividen los goles en contra (+0.10 ≈ 10 % más goles).", ""]
    L += table(["Liga", "Partidos entre ligas", "(a) Fuerza (IC 95 %)", "(b) Fuerza", "(c) Puntos Elo",
                "Equipo promedio contra uno promedio de las cinco, cancha neutral: gana / empata / pierde"],
               [[LEAGUES[x["league"]]["name"], x["n"], f"{x['s']:+.2f} ({x['low']:+.2f} a {x['high']:+.2f})", f"{x['joint']:+.2f}",
                 f"{x['elo']:+.0f}", f"{pct(x['p_win'])} / {pct(x['p_draw'])} / {pct(x['p_loss'])}"] for x in s["rows"]])
    top, bottom = LEAGUES[s["rows"][0]["league"]]["name"], LEAGUES[s["rows"][-1]["league"]]["name"]
    clear = [LEAGUES[x["league"]]["name"] for x in s["rows"] if x["low"] > 0 or x["high"] < 0]
    L += [f"La más fuerte es **{top}** y la más débil **{bottom}**, según (a). "
          + (f"Se distinguen del promedio con claridad: {', '.join(clear)}. " if clear else "Ninguna se distingue del promedio con claridad. ")
          + "Las demás no se pueden ordenar con estos datos. Las estimaciones están encogidas hacia 0 por prudencia, y solo juegan en Europa "
          "los mejores de cada liga: la cifra describe a esos equipos mejor que a los de media tabla.", "",
          f"Ventaja de local: en liga multiplica los goles del local por {math.exp(s['home_domestic']):.2f}; en partidos europeos, por "
          f"{math.exp(s['home_domestic'] + s['home_delta']):.2f}. La diferencia "
          + ("está dentro del margen de error." if abs(s["home_delta"]) < 1.96 * s["home_delta_se"] else "supera el margen de error."), ""]

    # -------------------------------------------------------------- potencia
    n_test = r["power"]["n"]
    ns = list(r["power"]["rows"][0]["power"])
    L += ["## ¿Alcanzaba la muestra?", "",
          f"Calculado antes de la prueba, con el calendario de 2025/26 ({n_test} partidos) y sin sus resultados: probabilidad de cumplir el "
          "criterio de log loss **en el mejor caso**, con un modelo que conociera la fuerza exacta de cada liga.", ""]
    L += table(["Diferencia típica entre ligas", "Mejora media en log loss", *(f"{n} partidos" for n in ns)],
               [[f"{x['sigma']:.2f} (±{100 * (math.exp(x['sigma']) - 1):.0f} % de goles)", f"{x['gain']:+.4f}",
                 *(pct(x["power"][n]) for n in ns)] for x in r["power"]["rows"]])
    L += ["Con una sola temporada de prueba, NO CONCLUYE era un resultado probable aunque el modelo sirviera. No concluir no demuestra "
          "que el modelo no sirva.", ""]

    # ------------------------------------------------------------ vistos
    L += ["## Partidos de 2026/27 ya vistos", "",
          f"El piloto exploratorio del 2026-12-12 evaluó {seen['n']} partidos de 2026/27 (del {seen['from']} al {seen['to']}) con parámetros "
          "fijados de antemano. No sirvió para elegir nada, pero sus resultados ya se vieron. Sus ids están en `reports/europa-vistos.json` "
          "y no podrán usarse en ninguna evaluación futura. El piloto se quitó de `run_uefa.py`: el programa ya no predice partidos de "
          "2026/27 y ningún modelo recibe partidos europeos posteriores a 2025/26.", "",
          f"Si la decisión es NO CONCLUYE, en {'mayo de 2027'} se volverá a evaluar sumando solo los partidos de 2026/27 que no estén en "
          "`europa-vistos.json`, con el mismo enfoque y los mismos parámetros de `europa-seleccion.json`, sin volver a elegir.", ""]

    # --------------------------------------------------------------- comandos
    L += ["## Cómo volver a correrlo", "", "```powershell",
          ".\\.venv\\Scripts\\python.exe run_uefa.py                 # todo; no repite la selección ni la prueba final ya guardadas",
          ".\\.venv\\Scripts\\python.exe run_uefa.py --seleccion     # recalcula la selección y verifica que coincide con la guardada",
          ".\\.venv\\Scripts\\python.exe run_uefa.py --solo-reporte  # solo reescribe este reporte",
          "```", "",
          "La prueba final no se repite: si `reports/europa-prueba-final.json` existe, el programa se niega, salvo con "
          "`--repetir-prueba-final` (avisa que el primer resultado es el que cuenta).", "",
          f"Esta corrida tardó {r['seconds']} s. Código: `analisis_model/uefa.py`, `run_uefa.py` y `uefa_report.py`. No escribe en MySQL.", ""]
    return "\n".join(L)
