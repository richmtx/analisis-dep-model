# ¿Podemos pronosticar partidos de competiciones europeas?

Estudio del 2026-12-12 17:08. Champions League, Europa League y Conference League, solo partidos entre equipos de Premier League, La Liga, Serie A, Bundesliga y Ligue 1. Pronóstico: 1X2 de los 90 minutos. El servicio no cambió.

## Conclusión

**Todavía no se puede decir si es viable: faltan los datos para elegir el modelo. Recomendación: no llevarlo al servicio; completar los datos y volver a correr este estudio.**

- **Falta la base del estudio.** De 2023/24 y 2024/25, las temporadas para elegir enfoque y parámetros, hay 0 partidos europeos entre nuestros equipos; de 2022/23, 2. Completarlo cuesta **12 peticiones** a API-Football.
- **La prueba final 2025/26 no se evaluó, a propósito.** Solo se puede usar una vez. Está completa (113 partidos entre nuestros equipos) y sigue reservada.
- **Con 113 partidos, es probable que la prueba no alcance.** Si las ligas difieren en una magnitud moderada, incluso un modelo que conociera la fuerza exacta de cada liga cumpliría el criterio solo entre 19 % y 56 % de las veces. No pasar la prueba no significaría que el modelo no sirve.
- **El piloto apunta en la dirección correcta, pero no prueba nada.** En 53 partidos de 2026/27 los tres enfoques tuvieron menor log loss que la referencia ingenua, con intervalos que incluyen el 0 (el mejor, (c) Elo único: -0.0226 (-0.0934 a +0.0460)).
- **No hay momios de estas competiciones**, así que no podemos compararnos con el mercado hasta empezar a capturarlos.

## Inventario de datos

Partidos guardados en MySQL. «Nuestros» = los dos equipos juegan esa temporada en una de las cinco ligas.

| Competición | Temporada | Fase | Guardados | Terminados | Nuestros (terminados) | Nuestros por jugar | Con equipo de otra liga | Con estadísticas |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Champions League | 2022/23 | eliminatorias | 2 | 2 | 2 | 0 | 0 | 0 |
| Champions League | 2025/26 | previas | 2 | 2 | 0 | 0 | 2 | 0 |
| Champions League | 2025/26 | grupos | 125 | 125 | 51 | 0 | 74 | 0 |
| Champions League | 2025/26 | eliminatorias | 43 | 43 | 27 | 0 | 16 | 0 |
| Champions League | 2026/27 | previas | 4 | 4 | 0 | 0 | 4 | 0 |
| Champions League | 2026/27 | grupos | 120 | 89 | 37 | 11 | 72 | 0 |
| Europa League | 2025/26 | grupos | 75 | 75 | 13 | 0 | 62 | 0 |
| Europa League | 2025/26 | eliminatorias | 37 | 37 | 13 | 0 | 24 | 0 |
| Europa League | 2026/27 | grupos | 81 | 59 | 13 | 2 | 66 | 0 |
| Conference League | 2025/26 | previas | 10 | 10 | 0 | 0 | 10 | 0 |
| Conference League | 2025/26 | grupos | 28 | 28 | 2 | 0 | 26 | 0 |
| Conference League | 2025/26 | eliminatorias | 25 | 25 | 7 | 0 | 18 | 0 |
| Conference League | 2026/27 | previas | 10 | 10 | 0 | 0 | 10 | 0 |
| Conference League | 2026/27 | grupos | 27 | 22 | 3 | 0 | 24 | 0 |

Temporada por temporada, fase principal (sin previas) contra el tamaño de cada torneo según su formato:

| Competición | 2022/23 | 2023/24 | 2024/25 | 2025/26 |
|---|---:|---:|---:|---:|
| Champions League | 2 de 125 | 0 de 125 | 0 de 189 | 168 de 189 |
| Europa League | 0 de 141 | 0 de 141 | 0 de 189 | 112 de 189 |
| Conference League | 0 de 141 | 0 de 141 | 0 de 153 | 53 de 153 |

- **2025/26 está completa para este estudio.** 38 de nuestros 38 equipos en fase de liga tienen todos sus partidos de esa fase (8, o 6 en Conference). Lo demás que falta en la tabla son partidos entre dos equipos de otras ligas, porque el backend descarga por equipo y no por torneo.
- De los 113 partidos nuestros de 2025/26, 105 son entre ligas distintas y 8 entre equipos de la misma liga.
- **Estadísticas:** ninguno de los partidos europeos las tiene. No hacen falta para el 1X2; sí para córners, tiros o tarjetas.

### Qué falta y cuánto cuesta

| Qué | Peticiones | ¿Hace falta? |
|---|---:|---:|
| 2022/23 a 2024/25, tres torneos (todas las fases) | 12 (3 de `/leagues` + 9 de `/fixtures`) | **Sí** |
| 2025/26, partidos entre equipos de otras ligas | 3 más (15 en total) | No por ahora |
| Estadísticas de los 113 partidos nuestros de 2025/26 | 6 (20 partidos por petición) | No para 1X2 |
| Estadísticas de la fase principal 2022/23 a 2024/25 | unas 68 | No para 1X2 |

Según su código, el backend ya puede descargarlo sin cambios con `POST /api/ingestion/fixtures`, un torneo y una temporada por llamada (la ruta por lotes rechaza estos torneos porque no están en su catálogo). Las estadísticas sí exigirían cambiar el backend: hoy solo las pide para las ligas del catálogo. No ejecuté ninguna descarga. Con el backend encendido:

```powershell
foreach ($liga in 2, 3, 848) { foreach ($temporada in 2022, 2023, 2024) {
  Invoke-RestMethod -Method Post -Uri "http://localhost:3000/api/ingestion/fixtures" -ContentType "application/json" `
    -Body (@{ league = $liga; season = $temporada } | ConvertTo-Json)
} }
```

Cambia el puerto si tu backend usa otro.

### Momios

| Competición en `odds_snapshots` | Partidos | Capturas | Desde | Hasta |
|---|---:|---:|---:|---:|
| Premier League | 54 | 146 | 2026-11-28 | 2026-12-12 |
| Ligue 1 | 35 | 104 | 2026-11-28 | 2026-12-12 |
| Bundesliga | 35 | 122 | 2026-11-28 | 2026-12-12 |
| Serie A | 39 | 145 | 2026-11-28 | 2026-12-12 |
| La Liga | 41 | 121 | 2026-11-28 | 2026-12-12 |
| Liga MX | 6 | 12 | 2026-11-28 | 2026-12-12 |

**No hay ningún momio de Champions, Europa League ni Conference**, ni en `odds_snapshots` ni en las respuestas crudas de la API de momios: el backend solo pide las seis ligas del catálogo. football-data.co.uk tampoco los tiene. Sin historial, no podremos compararnos con el mercado hasta empezar a capturarlos.

## Qué se probó

- **(a) Ajuste por liga.** Toma los ratings de Dixon-Coles de cada liga, con los parámetros del servicio y calculados antes de cada partido, y les suma una fuerza por liga estimada con los partidos europeos anteriores; los recientes pesan más. La fuerza sube el ataque y baja los goles recibidos por igual; otra variante estima ataque y defensa por separado.
- **(b) Dixon-Coles conjunto.** Un solo ajuste con las cinco ligas y los partidos europeos. Aquí un resultado europeo también mueve el rating del equipo.
- **(c) Elo único.** Rating = parte del equipo + parte de su liga. Los partidos europeos mueven ambas.
- **Referencia ingenua.** Igual que (a), pero con todas las ligas igual de fuertes. También usa la ventaja de local europea, así que la comparación con (a) mide solo lo que aporta la fuerza por liga. (b) y (c) difieren además en cuánto se fían de los ratings.
- **Referencia de frecuencia.** Proporción histórica de local, empate y visitante en partidos europeos entre nuestros equipos. Importa tanto como la ingenua: en un ensayo con marcadores inventados al azar, (b) le ganó a la ingenua solo por ser más cauteloso. Por eso el reporte avisará si el enfoque elegido no supera también a esta.

En todos, la ventaja de local en partidos europeos se estima aparte y la final se trata como cancha neutral. Cada predicción usa solo partidos de días anteriores; `tests/test_uefa.py` lo verifica cambiando los resultados del mismo día y posteriores.

**No hay parámetros elegidos**, porque no hay datos para elegirlos. Quedó definido qué se va a comparar, y el centro de cada rejilla se usó en el piloto, fijado antes de ver resultados:

| Enfoque | Combinaciones a probar | Valores del piloto |
|---|---:|---:|
| (a) Ajuste por liga | 18 | ajuste = única, ξ (olvido por día) = 0.001, ridge = 20 |
| (b) Dixon-Coles conjunto | 24 | ξ (olvido por día) = 0.003, ridge = 5, ridge de liga = 20, peso de los partidos europeos = 1 |
| (c) Elo único | 8 | K en partidos europeos = 20, K de la liga = 10 |

## Resultados

### Prueba final 2025/26: no evaluada

Evaluarla ahora, con parámetros que nadie eligió, la gastaría: después de ver el resultado ya no serviría como prueba independiente. El programa no la evalúa hasta que exista una selección hecha con 2023/24 y 2024/25.

### Piloto exploratorio en 2026/27

No estaba en el plan. 53 partidos del 2026-09-08 al 2026-12-10, todos entre ligas distintas y con 2025/26 como único historial europeo. **No es concluyente (menos de 100 partidos) y no cuenta para el criterio.**

| Enfoque | Log loss | Brier | Log loss contra la ingenua (IC 95 %) | Brier contra la ingenua (IC 95 %) | Log loss contra la frecuencia (IC 95 %) | ¿Calibración sin desviaciones grandes? |
|---|---:|---:|---:|---:|---:|---:|
| (a) Ajuste por liga | 0.9739 | 0.5767 | -0.0127 (-0.0697 a +0.0429) | -0.0109 (-0.0530 a +0.0299) | -0.0989 (-0.1692 a -0.0262) | sí |
| (b) Dixon-Coles conjunto | 0.9749 | 0.5785 | -0.0116 (-0.0714 a +0.0448) | -0.0091 (-0.0538 a +0.0333) | -0.0979 (-0.1710 a -0.0237) | sí |
| (c) Elo único | 0.9640 | 0.5740 | -0.0226 (-0.0934 a +0.0460) | -0.0136 (-0.0644 a +0.0352) | -0.1089 (-0.2024 a -0.0127) | sí |
| Referencia ingenua | 0.9866 | 0.5876 | — | — | -0.0863 (-0.1546 a -0.0103) | sí |
| Referencia frecuencia | 1.0729 | 0.6461 | +0.0863 (+0.0103 a +0.1546) | +0.0584 (+0.0057 a +0.1070) | — | sí |

Diferencias negativas = el enfoque es mejor que la referencia. Si el intervalo incluye el 0, la diferencia puede ser suerte.

Todos los modelos, incluida la referencia ingenua, le ganan a la frecuencia con claridad: los ratings de liga ya informan sobre partidos europeos. Lo que falta demostrar es que la fuerza por liga agregue algo más. No uses esta tabla para escoger entre (a), (b) y (c): la diferencia entre ellos es menor que el ruido.

Calibración del piloto. Con tan pocos casos por rango solo descarta errores muy grandes:

| Rango | (a) Ajuste por liga: n | pronosticado | real | Referencia ingenua: n | pronosticado | real |
|---|---:|---:|---:|---:|---:|---:|
| 0%–10% | 0 | — | — | 2 | 8 % | 0 % |
| 10%–20% | 25 | 17 % | 4 % | 17 | 17 % | 0 % |
| 20%–30% | 64 | 24 % | 28 % | 66 | 24 % | 30 % |
| 30%–40% | 21 | 35 % | 19 % | 26 | 35 % | 35 % |
| 40%–50% | 21 | 45 % | 57 % | 25 | 44 % | 36 % |
| 50%–60% | 15 | 54 % | 60 % | 15 | 56 % | 47 % |
| 60%–70% | 11 | 63 % | 64 % | 7 | 66 % | 100 % |
| 70%–80% | 2 | 73 % | 100 % | 0 | — | — |
| 80%–90% | 0 | — | — | 1 | 84 % | 100 % |

## ¿Alcanza la muestra?

Se simuló el calendario de 2025/26 (113 partidos, sin mirar sus resultados) con distintas diferencias entre ligas. La tabla da la probabilidad de cumplir el criterio de log loss **en el mejor caso**, con un modelo que conoce la fuerza exacta de cada liga. Uno real, que tiene que estimarla, lo logrará menos veces.

| Diferencia típica entre ligas | Mejora media en log loss | 113 partidos | 226 partidos | 339 partidos | 565 partidos |
|---|---:|---:|---:|---:|---:|
| 0.05 (±5 % de goles) | -0.0052 | 9 % | 12 % | 12 % | 21 % |
| 0.10 (±11 % de goles) | -0.0200 | 19 % | 34 % | 44 % | 55 % |
| 0.15 (±16 % de goles) | -0.0436 | 35 % | 55 % | 66 % | 78 % |
| 0.20 (±22 % de goles) | -0.0804 | 56 % | 77 % | 85 % | 91 % |
| 0.30 (±35 % de goles) | -0.1536 | 79 % | 88 % | 95 % | 98 % |

Una temporada da unos 113 partidos, así que las columnas equivalen a 1, 2, 3 y 5 temporadas de prueba. Cada porcentaje tiene un error de simulación de hasta ±6 puntos.

## Qué tan fuerte salió cada liga

Con los 158 partidos entre ligas distintas anteriores al 2026-12-11 y los valores del piloto. Es una descripción de los datos, no una prueba. Igual que el piloto, usa los resultados de 2025/26 solo como historial: no se calculó ningún pronóstico de esa temporada ni se ajustó nada a partir de ellos. 0 = promedio de las cinco.

| Liga | Partidos entre ligas | (a) Fuerza (IC 95 %) | (b) Fuerza | (c) Puntos Elo | Equipo promedio contra uno promedio de las cinco, cancha neutral: gana / empata / pierde |
|---|---:|---:|---:|---:|---:|
| Premier League | 81 | +0.12 (+0.02 a +0.23) | +0.12 | +54 | 45 % / 26 % / 29 % |
| Ligue 1 | 57 | -0.02 (-0.13 a +0.10) | -0.03 | -13 | 36 % / 26 % / 38 % |
| La Liga | 71 | -0.02 (-0.13 a +0.09) | -0.03 | -4 | 36 % / 26 % / 38 % |
| Bundesliga | 59 | -0.03 (-0.14 a +0.08) | -0.05 | -11 | 35 % / 26 % / 39 % |
| Serie A | 48 | -0.06 (-0.19 a +0.07) | -0.01 | -26 | 33 % / 26 % / 41 % |

Solo Premier League se distingue del promedio; las otras 4 no se pueden ordenar con estos datos. Las estimaciones están encogidas hacia 0 por prudencia, así que las diferencias reales pueden ser mayores. Solo juegan en Europa los mejores de cada liga: la cifra describe a esos equipos mejor que a los de media tabla.

Ventaja de local: en liga multiplica los goles del local por 1.24; en partidos europeos, por 1.32. La diferencia está dentro del margen de error.

## Recomendación

**Seguir con el estudio, no con el producto.** Completar los datos cuesta 12 peticiones y el estudio ya está programado; no hay evidencia para publicar pronósticos europeos.

1. **Completar 2022/23 a 2024/25** desde el backend (12 peticiones) y volver a correr `python run_uefa.py`. Hará la selección y, una sola vez, la prueba final.
2. **Decidir antes de correrlo qué hacer si no concluye.** Con 113 partidos es el resultado más probable. Propuesta: mantener el criterio y sumar 2026/27 completa como segunda temporada de prueba. Los partidos de 2026/27 usados en el piloto ya se vieron, aunque no sirvieron para elegir nada.
3. **Empezar ya a capturar momios** de los tres torneos en el backend. Cada jornada sin capturar se pierde para la comparación con el mercado, que es la referencia más exigente. Hay que agregar los torneos al catálogo de momios y el mapa de nombres de equipos, y verificar qué torneos cubre el proveedor y cuántos créditos cuesta.
4. **No tocar el servicio** hasta tener un resultado que cumpla el criterio.

## Cómo volver a correrlo

```powershell
.\.venv\Scripts\python.exe run_uefa.py
```

Esta corrida tardó 40 s. El detalle está en `reports/europa-viabilidad.json`; el código, en `analisis_model/uefa.py` y `run_uefa.py`. No escribe en MySQL.
