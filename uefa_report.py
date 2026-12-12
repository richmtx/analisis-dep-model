"""Escribe reports/europa-viabilidad.md a partir de europa-viabilidad.json (run_uefa.py)."""
from analisis_model.europe import LEAGUES
from analisis_model.uefa import COMPETITIONS, PHASES

NAMES = {"ajuste": "(a) Ajuste por liga", "conjunto": "(b) Dixon-Coles conjunto", "elo": "(c) Elo único",
         "naive": "Referencia ingenua", "freq": "Referencia frecuencia"}
PARAM_ES = {"mode": "ajuste", "xi": "ξ (olvido por día)", "ridge": "ridge", "league_ridge": "ridge de liga",
            "euro_weight": "peso de los partidos europeos", "k_euro": "K en partidos europeos", "k_league": "K de la liga"}
ORDER = ("ajuste", "conjunto", "elo", "naive", "freq")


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
               "Log loss contra la frecuencia (IC 95 %)", "¿Calibración sin desviaciones grandes?"],
              [[NAMES[k], num(m["log_loss"]), num(m["brier"]),
                ci(m["vs_naive"]["log_loss"]) if "vs_naive" in m else "—", ci(m["vs_naive"]["brier"]) if "vs_naive" in m else "—",
                ci(m["vs_freq"]["log_loss"]) if "vs_freq" in m else "—", "sí" if m["calibration_ok"] else "no"]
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
    inv, blocked = r["inventory"], r["status"] == "sin_datos"
    rows = inv["rows"]
    tot = lambda c, s, key, ph=PHASES: sum(x[key] for x in rows if x["competition"] == c and x["season"] == s and x["phase"] in ph)  # noqa: E731
    n_test = r["power"]["n"]
    pw = {x["sigma"]: x["power"] for x in r["power"]["rows"]}
    n1 = str(n_test)
    L = ["# ¿Podemos pronosticar partidos de competiciones europeas?", "",
         f"Estudio del {r['generated_at']}. Champions League, Europa League y Conference League, solo partidos entre equipos de "
         "Premier League, La Liga, Serie A, Bundesliga y Ligue 1. Pronóstico: 1X2 de los 90 minutos. El servicio no cambió.", "",
         "## Conclusión", ""]
    if blocked:
        m = r["cost"]
        L += ["**Todavía no se puede decir si es viable: faltan los datos para elegir el modelo. Recomendación: no llevarlo al "
              "servicio; completar los datos y volver a correr este estudio.**", "",
              "- **Falta la base del estudio.** De 2023/24 y 2024/25, las temporadas para elegir enfoque y parámetros, hay "
              f"{sum(tot(c, s, 'ours_done') for c in COMPETITIONS for s in (2023, 2024))} partidos europeos entre nuestros equipos; "
              f"de 2022/23, {sum(tot(c, 2022, 'ours_done') for c in COMPETITIONS)}. Completarlo cuesta **{m['total']} peticiones** a API-Football.",
              f"- **La prueba final 2025/26 no se evaluó, a propósito.** Solo se puede usar una vez. Está completa ({n_test} partidos "
              "entre nuestros equipos) y sigue reservada.",
              f"- **Con {n_test} partidos, es probable que la prueba no alcance.** Si las ligas difieren en una magnitud moderada, incluso un "
              f"modelo que conociera la fuerza exacta de cada liga cumpliría el criterio solo entre {pct(pw[0.1][n1])} y {pct(pw[0.2][n1])} "
              "de las veces. No pasar la prueba no significaría que el modelo no sirve.",
              ]
        if "pilot" in r:
            p = r["pilot"]
            mm = p["models"]
            L += [f"- **El piloto apunta en la dirección correcta, pero no prueba nada.** En {p['n']} partidos de 2026/27 los tres enfoques "
                  "tuvieron menor log loss que la referencia ingenua, con intervalos que incluyen el 0 "
                  f"(el mejor, {NAMES[min(('ajuste', 'conjunto', 'elo'), key=lambda k: mm[k]['log_loss'])]}: "
                  f"{ci(mm[min(('ajuste', 'conjunto', 'elo'), key=lambda k: mm[k]['log_loss'])]['vs_naive']['log_loss'])})."
                  if all(mm[k]["vs_naive"]["log_loss"]["mean"] < 0 < mm[k]["vs_naive"]["log_loss"]["high"] for k in ("ajuste", "conjunto", "elo"))
                  else f"- **Piloto:** {p['n']} partidos de 2026/27; ver la tabla. No decide nada."]
    else:
        f, k = r["final"], r["selection"]["frozen"]["kind"]
        v, m = f["verdict"], f["models"][k]
        L += [f"**{'Viable' if v['viable'] else 'No cumple el criterio de viabilidad'}" +
              ("" if v["conclusive_n"] else " (no concluyente: menos de 100 partidos)") + ".**", "",
              f"- Enfoque elegido con 2023/24 y 2024/25: {NAMES[k]}.",
              f"- Prueba final 2025/26 ({f['n']} partidos): log loss contra la ingenua {ci(m['vs_naive']['log_loss'])}. "
              + ("El intervalo queda completamente por debajo de 0." if v["beats_naive"] else "El intervalo no queda completamente por debajo de 0."),
              f"- Calibración: {'sin desviaciones grandes' if v['calibration_ok'] else 'con desviaciones grandes'}."]
        if not v["beats_freq"]:
            L += [f"- **Advertencia:** no le gana con claridad a la referencia de frecuencia ({ci(m['vs_freq']['log_loss'])}). Aunque supere a la "
                  "ingenua, puede ser solo por dar pronósticos más cautelosos."]
        if not v["viable"]:
            L += [f"- Con {n_test} partidos la prueba detecta pocas mejoras reales (ver «¿Alcanza la muestra?»): no cumplir el criterio no "
                  "demuestra que el enfoque no sirva."]
    L += ["- **No hay momios de estas competiciones**, así que no podemos compararnos con el mercado hasta empezar a capturarlos."
          if not any(o["league"] in COMPETITIONS for o in r["odds"]) else "- Hay momios guardados de estas competiciones: ver «Momios».", ""]

    # ------------------------------------------------------------ inventario
    L += ["## Inventario de datos", "",
          "Partidos guardados en MySQL. «Nuestros» = los dos equipos juegan esa temporada en una de las cinco ligas.", ""]
    L += table(["Competición", "Temporada", "Fase", "Guardados", "Terminados", "Nuestros (terminados)", "Nuestros por jugar",
                "Con equipo de otra liga", "Con estadísticas"],
               [[COMPETITIONS[x["competition"]], season(x["season"]), x["phase"], x["stored"], x["done"], x["ours_done"],
                 x["ours"] - x["ours_done"], x["with_others"], x["with_stats"]]
                for x in sorted(rows, key=lambda x: (x["competition"] == 848, x["competition"], x["season"], PHASES.index(x["phase"])))], 3)
    L += ["Temporada por temporada, fase principal (sin previas) contra el tamaño de cada torneo según su formato:", ""]
    L += table(["Competición", *(season(s) for s in (2022, 2023, 2024, 2025))],
               [[COMPETITIONS[c], *(f"{x['main_stored']} de {x['main_expected']}" for x in inv["complete"] if x["competition"] == c)]
                for c in COMPETITIONS])
    same = sum(x["ours_done"] - x["cross_done"] for x in rows if x["season"] == 2025)
    L += [("- **2025/26 está completa para este estudio.** " if inv["test_teams"] == inv["test_teams_ok"]
           else "- **A 2025/26 le faltan partidos de nuestros equipos.** ")
          + f"{inv['test_teams_ok']} de nuestros {inv['test_teams']} equipos en fase de liga tienen todos sus partidos de esa fase (8, o 6 en "
          "Conference). Lo demás que falta en la tabla "
          "son partidos entre dos equipos de otras ligas, porque el backend descarga por equipo y no por torneo.",
          f"- De los {n_test} partidos nuestros de 2025/26, {n_test - same} son entre ligas distintas y {same} entre equipos de la misma liga.",
          "- **Estadísticas:** ninguno de los partidos europeos las tiene. No hacen falta para el 1X2; sí para córners, tiros o tarjetas."
          if not any(x["with_stats"] for x in rows) else "- **Estadísticas:** ver la última columna.", ""]
    L += ["### Qué falta y cuánto cuesta", ""]
    if blocked:
        c = r["cost"]
        L += table(["Qué", "Peticiones", "¿Hace falta?"], [
            ["2022/23 a 2024/25, tres torneos (todas las fases)", f"{c['total']} ({c['leagues']} de `/leagues` + {c['fixtures']} de `/fixtures`)", "**Sí**"],
            ["2025/26, partidos entre equipos de otras ligas", "3 más (15 en total)", "No por ahora"],
            [f"Estadísticas de los {n_test} partidos nuestros de 2025/26", f"{-(-n_test // 20)} (20 partidos por petición)", "No para 1X2"],
            ["Estadísticas de la fase principal 2022/23 a 2024/25", f"unas {-(-sum(x['main_expected'] for x in inv['complete'] if x['season'] < 2025) // 20)}", "No para 1X2"]], 1)
        L += ["Según su código, el backend ya puede descargarlo sin cambios con `POST /api/ingestion/fixtures`, un torneo y una temporada por "
              "llamada (la ruta por lotes rechaza estos torneos porque no están en su catálogo). Las estadísticas sí exigirían cambiar el "
              "backend: hoy solo las pide para las ligas del catálogo. No ejecuté ninguna descarga. Con el backend encendido:", "",
              "```powershell", "foreach ($liga in 2, 3, 848) { foreach ($temporada in 2022, 2023, 2024) {",
              "  Invoke-RestMethod -Method Post -Uri \"http://localhost:3000/api/ingestion/fixtures\" -ContentType \"application/json\" `",
              "    -Body (@{ league = $liga; season = $temporada } | ConvertTo-Json)", "} }", "```", "",
              "Cambia el puerto si tu backend usa otro.", ""]
    else:
        L += ["Nada: las temporadas necesarias están completas.", ""]
    L += ["### Momios", ""]
    L += table(["Competición en `odds_snapshots`", "Partidos", "Capturas", "Desde", "Hasta"],
               [[o["name"], o["fixtures"], o["snapshots"], o["desde"], o["hasta"]] for o in r["odds"]])
    if not any(o["league"] in COMPETITIONS for o in r["odds"]):
        L += ["**No hay ningún momio de Champions, Europa League ni Conference**, ni en `odds_snapshots` ni en las respuestas crudas de la API "
              "de momios: el backend solo pide las seis ligas del catálogo. football-data.co.uk tampoco los tiene. Sin historial, no podremos "
              "compararnos con el mercado hasta empezar a capturarlos.", ""]

    # --------------------------------------------------------------- métodos
    L += ["## Qué se probó", "",
          "- **(a) Ajuste por liga.** Toma los ratings de Dixon-Coles de cada liga, con los parámetros del servicio y calculados antes de cada "
          "partido, y les suma una fuerza por liga estimada con los partidos europeos anteriores; los recientes pesan más. La fuerza sube el "
          "ataque y baja los goles recibidos por igual; otra variante estima ataque y defensa por separado.",
          "- **(b) Dixon-Coles conjunto.** Un solo ajuste con las cinco ligas y los partidos europeos. Aquí un resultado europeo también mueve "
          "el rating del equipo.",
          "- **(c) Elo único.** Rating = parte del equipo + parte de su liga. Los partidos europeos mueven ambas.",
          "- **Referencia ingenua.** Igual que (a), pero con todas las ligas igual de fuertes. También usa la ventaja de local europea, así que "
          "la comparación con (a) mide solo lo que aporta la fuerza por liga. (b) y (c) difieren además en cuánto se fían de los ratings.",
          "- **Referencia de frecuencia.** Proporción histórica de local, empate y visitante en partidos europeos entre nuestros equipos. "
          "Importa tanto como la ingenua: en un ensayo con marcadores inventados al azar, (b) le ganó a la ingenua solo por ser más cauteloso. "
          "Por eso el reporte avisará si el enfoque elegido no supera también a esta.", "",
          "En todos, la ventaja de local en partidos europeos se estima aparte y la final se trata como cancha neutral. Cada predicción usa solo "
          "partidos de días anteriores; `tests/test_uefa.py` lo verifica cambiando los resultados del mismo día y posteriores.", ""]
    if blocked:
        from run_uefa import A_PRIORI, GRIDS
        L += ["**No hay parámetros elegidos**, porque no hay datos para elegirlos. Quedó definido qué se va a comparar, y el centro de cada "
              "rejilla se usó en el piloto, fijado antes de ver resultados:", ""]
        L += table(["Enfoque", "Combinaciones a probar", "Valores del piloto"],
                   [[NAMES[k], __import__("math").prod(len(v) for v in GRIDS[k].values()), params(A_PRIORI[k])] for k in GRIDS], 1)
    else:
        s = r["selection"]
        L += [f"Se compararon {s['n_specs']} combinaciones en {s['detail']['n']} partidos de 2023/24 y 2024/25. La mejor de cada enfoque:", ""]
        L += table(["Enfoque", "Parámetros", "Log loss en la selección"],
                   [[("**" + NAMES[k] + "** (elegido)") if k == s["frozen"]["kind"] else NAMES[k], params(p),
                     num(s["detail"]["models"][k]["log_loss"])] for k, p in s["frozen"]["params"].items()], 2)
        L += results(s["detail"])

    # ------------------------------------------------------------ resultados
    if not blocked:
        f, k = r["final"], r["selection"]["frozen"]["kind"]
        L += ["## Prueba final 2025/26", "", f"{f['n']} partidos, {f['n_cross']} entre ligas distintas, del {f['from']} al {f['to']}. "
              "Evaluada una sola vez con los parámetros congelados. Solo cuenta el enfoque elegido; los demás son informativos.", ""]
        L += results(f)
        L += [f"Solo entre ligas distintas, {NAMES[k]} contra la ingenua: {ci(f['models'][k]['vs_naive_cross']['log_loss'])}.", "",
              "### Calibración", "", *calibration(f, [k, "naive"])]
    elif "pilot" in r:
        p = r["pilot"]
        L += ["## Resultados", "", "### Prueba final 2025/26: no evaluada", "",
              "Evaluarla ahora, con parámetros que nadie eligió, la gastaría: después de ver el resultado ya no serviría como prueba "
              "independiente. El programa no la evalúa hasta que exista una selección hecha con 2023/24 y 2024/25.", "",
              "### Piloto exploratorio en 2026/27", "",
              f"No estaba en el plan. {p['n']} partidos del {p['from']} al {p['to']}, todos entre ligas distintas y con 2025/26 como único "
              "historial europeo. **No es concluyente (menos de 100 partidos) y no cuenta para el criterio.**"
              if p["n"] == p["n_cross"] else f"{p['n']} partidos, {p['n_cross']} entre ligas distintas. **No es concluyente.**", ""]
        L += results(p)
        beats = all(p["models"][k]["vs_freq"]["log_loss"]["high"] < 0 for k in ("ajuste", "conjunto", "elo", "naive"))
        L += [("Todos los modelos, incluida la referencia ingenua, le ganan a la frecuencia con claridad: los ratings de liga ya informan sobre "
               "partidos europeos. Lo que falta demostrar es que la fuerza por liga agregue algo más. " if beats else "")
              + "No uses esta tabla para escoger entre (a), (b) y (c): la diferencia entre ellos es menor que el ruido.", "",
              "Calibración del piloto. Con tan pocos casos por rango solo descarta errores muy grandes:", "", *calibration(p, ["ajuste", "naive"])]

    # -------------------------------------------------------------- potencia
    ns = list(r["power"]["rows"][0]["power"])
    L += ["## ¿Alcanza la muestra?", "",
          f"Se simuló el calendario de 2025/26 ({n_test} partidos, sin mirar sus resultados) con distintas diferencias entre ligas. La tabla da la "
          "probabilidad de cumplir el criterio de log loss **en el mejor caso**, con un modelo que conoce la fuerza exacta de cada liga. Uno real, "
          "que tiene que estimarla, lo logrará menos veces.", ""]
    L += table(["Diferencia típica entre ligas", "Mejora media en log loss", *(f"{n} partidos" for n in ns)],
               [[f"{x['sigma']:.2f} (±{100 * (2.718281828 ** x['sigma'] - 1):.0f} % de goles)", f"{x['gain']:+.4f}",
                 *(pct(x["power"][n]) for n in ns)] for x in r["power"]["rows"]])
    L += [f"Una temporada da unos {n_test} partidos, así que las columnas equivalen a 1, 2, 3 y 5 temporadas de prueba. Cada porcentaje tiene un "
          "error de simulación de hasta ±6 puntos.", ""]

    # ---------------------------------------------------------------- fuerza
    s = r["strength"]
    L += ["## Qué tan fuerte salió cada liga", "",
          f"Con los {s['n_cross']} partidos entre ligas distintas anteriores al {s['as_of']}"
          + (" y los valores del piloto. Es una descripción de los datos, no una prueba. Igual que el piloto, usa los resultados de 2025/26 solo como "
             "historial: no se calculó ningún pronóstico de esa temporada ni se ajustó nada a partir de ellos." if blocked else " y los parámetros elegidos.")
          + " 0 = promedio de las cinco.", ""]
    L += table(["Liga", "Partidos entre ligas", "(a) Fuerza (IC 95 %)", "(b) Fuerza", "(c) Puntos Elo",
                "Equipo promedio contra uno promedio de las cinco, cancha neutral: gana / empata / pierde"],
               [[LEAGUES[x["league"]]["name"], x["n"], f"{x['s']:+.2f} ({x['low']:+.2f} a {x['high']:+.2f})", f"{x['joint']:+.2f}",
                 f"{x['elo']:+.0f}", f"{pct(x['p_win'])} / {pct(x['p_draw'])} / {pct(x['p_loss'])}"] for x in s["rows"]])
    clear = [LEAGUES[x["league"]]["name"] for x in s["rows"] if x["low"] > 0 or x["high"] < 0]
    rest = len(s["rows"]) - len(clear)
    L += [(f"Solo {' y '.join(clear)} se distingue del promedio; las otras {rest} no se pueden ordenar con estos datos."
           if len(clear) == 1 else f"Se distinguen del promedio: {', '.join(clear) or 'ninguna'}.")
          + " Las estimaciones están encogidas hacia 0 por prudencia, así que las diferencias reales pueden ser mayores. Solo juegan en Europa los "
          "mejores de cada liga: la cifra describe a esos equipos mejor que a los de media tabla.", "",
          f"Ventaja de local: en liga multiplica los goles del local por {2.718281828 ** s['home_domestic']:.2f}; en partidos europeos, por "
          f"{2.718281828 ** (s['home_domestic'] + s['home_delta']):.2f}. La diferencia "
          + ("está dentro del margen de error." if abs(s["home_delta"]) < 1.96 * s["home_delta_se"] else "supera el margen de error."), ""]

    # --------------------------------------------------------- recomendación
    L += ["## Recomendación", ""]
    if blocked:
        L += [f"**Seguir con el estudio, no con el producto.** Completar los datos cuesta {r['cost']['total']} peticiones y el estudio ya está "
              "programado; no hay evidencia para publicar pronósticos europeos.", "",
              f"1. **Completar 2022/23 a 2024/25** desde el backend ({r['cost']['total']} peticiones) y volver a correr `python run_uefa.py`. Hará la "
              "selección y, una sola vez, la prueba final.",
              f"2. **Decidir antes de correrlo qué hacer si no concluye.** Con {n_test} partidos es el resultado más probable. Propuesta: mantener "
              "el criterio y sumar 2026/27 completa como segunda temporada de prueba. Los partidos de 2026/27 usados en el piloto ya se "
              "vieron, aunque no sirvieron para elegir nada.",
              "3. **Empezar ya a capturar momios** de los tres torneos en el backend. Cada jornada sin capturar se pierde para la comparación con "
              "el mercado, que es la referencia más exigente. Hay que agregar los torneos al catálogo de momios y el mapa de nombres de "
              "equipos, y verificar qué torneos cubre el proveedor y cuántos créditos cuesta.",
              "4. **No tocar el servicio** hasta tener un resultado que cumpla el criterio.", ""]
    elif all(r["final"]["verdict"][k] for k in ("viable", "conclusive_n", "beats_freq")):
        L += ["**Seguir.** Antes de publicarlo: capturar momios de los tres torneos para compararnos con el mercado y vigilar 2026/27.", ""]
    else:
        L += ["**No llevarlo al servicio por ahora.** Sumar 2026/27 completa como segunda temporada de prueba, con los mismos parámetros "
              "congelados, y capturar momios de los tres torneos.", ""]
    L += ["## Cómo volver a correrlo", "", "```powershell", ".\\.venv\\Scripts\\python.exe run_uefa.py", "```", "",
          f"Esta corrida tardó {r['seconds']} s. El detalle está en `reports/europa-viabilidad.json`; el código, en "
          "`analisis_model/uefa.py` y `run_uefa.py`. No escribe en MySQL.", ""]
    return "\n".join(L)
