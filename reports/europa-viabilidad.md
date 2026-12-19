# ¿Podemos pronosticar partidos de competiciones europeas?

Estudio del 2026-12-18 18:55. Champions League, Europa League y Conference League, solo partidos entre equipos de Premier League, La Liga, Serie A, Bundesliga y Ligue 1. Pronóstico: 1X2 de los 90 minutos. El servicio no cambió.

## Decisión

**NO CONCLUYE.** Según la regla acordada antes de ver resultados: el intervalo cruza el 0.

- Enfoque elegido con 2023/24 y 2024/25: **(a) Ajuste por liga** (ajuste = separada, ξ (olvido por día) = 0.002, ridge = 20), guardado el 2026-12-18 18:53:32.
- Prueba final 2025/26, 113 partidos, corrida una sola vez el 2026-12-18 18:55:43.
- Log loss contra la referencia ingenua: **-0.0287 (-0.0648 a +0.0079)**.
- Log loss contra la referencia de frecuencia: -0.0610 (-0.1100 a -0.0129).
- Calibración: sin desviaciones grandes.

**Qué sigue:** no se lleva al servicio. En mayo de 2027 se volverá a evaluar sumando a 2025/26 solo los partidos de 2026/27 que **no** estén en `reports/europa-vistos.json`, con el mismo enfoque y los mismos parámetros de `reports/europa-seleccion.json`, **sin volver a elegir**. Se aplicará la misma regla.

Los 53 partidos de 2026/27 que ya vio el piloto de diciembre quedan fuera de esa evaluación. El piloto se quitó de `run_uefa.py`: el programa ya no predice ningún partido de 2026/27.

La regla, en log loss del enfoque elegido menos log loss de la referencia ingenua, con intervalo de confianza del 95 % por bootstrap pareado (10 000 remuestreos de partidos):

- **PASA:** intervalo completamente por debajo de 0 y calibración sin desviaciones grandes.
- **REPRUEBA:** intervalo completamente por encima de 0.
- **NO CONCLUYE:** el intervalo cruza el 0. También si queda por debajo de 0 pero con desviaciones grandes de calibración (ese caso no estaba previsto en la regla; se fijó así antes de correr la prueba).

## Datos

Partidos guardados en MySQL. «Nuestros» = los dos equipos juegan esa temporada en una de las cinco ligas.

| Temporada | Uso | Nuestros terminados | Por jugar | Fase de grupos o de liga | Eliminatorias | Entre ligas distintas |
|---|---|---:|---:|---:|---:|---:|
| 2022/23 | solo historial | 79 | 0 | 36 | 43 | 75 |
| 2023/24 | selección | 86 | 0 | 40 | 46 | 84 |
| 2024/25 | selección | 100 | 0 | 61 | 39 | 93 |
| 2025/26 | prueba final | 113 | 0 | 66 | 47 | 105 |
| 2026/27 | no se evalúa | 53 | 13 | 53 | 0 | 53 |

Detalle por torneo y fase:

| Competición | Temporada | Fase | Guardados | Terminados | Nuestros (terminados) | Nuestros por jugar | Con equipo de otra liga |
|---|---|---|---:|---:|---:|---:|---:|
| Champions League | 2022/23 | grupos | 96 | 96 | 28 | 0 | 68 |
| Champions League | 2022/23 | eliminatorias | 29 | 29 | 23 | 0 | 6 |
| Champions League | 2023/24 | grupos | 96 | 96 | 32 | 0 | 64 |
| Champions League | 2023/24 | eliminatorias | 29 | 29 | 23 | 0 | 6 |
| Champions League | 2024/25 | grupos | 144 | 144 | 51 | 0 | 93 |
| Champions League | 2024/25 | eliminatorias | 45 | 45 | 25 | 0 | 20 |
| Champions League | 2025/26 | grupos | 144 | 144 | 51 | 0 | 93 |
| Champions League | 2025/26 | eliminatorias | 45 | 45 | 27 | 0 | 18 |
| Champions League | 2026/27 | grupos | 144 | 108 | 37 | 11 | 96 |
| Europa League | 2022/23 | grupos | 96 | 96 | 6 | 0 | 90 |
| Europa League | 2022/23 | eliminatorias | 45 | 45 | 19 | 0 | 26 |
| Europa League | 2023/24 | grupos | 96 | 96 | 8 | 0 | 88 |
| Europa League | 2023/24 | eliminatorias | 45 | 45 | 21 | 0 | 24 |
| Europa League | 2024/25 | grupos | 144 | 144 | 9 | 0 | 135 |
| Europa League | 2024/25 | eliminatorias | 45 | 45 | 11 | 0 | 34 |
| Europa League | 2025/26 | grupos | 144 | 144 | 13 | 0 | 131 |
| Europa League | 2025/26 | eliminatorias | 45 | 45 | 13 | 0 | 32 |
| Europa League | 2026/27 | grupos | 144 | 108 | 13 | 2 | 129 |
| Conference League | 2022/23 | grupos | 96 | 96 | 2 | 0 | 94 |
| Conference League | 2022/23 | eliminatorias | 45 | 45 | 1 | 0 | 44 |
| Conference League | 2023/24 | grupos | 96 | 96 | 0 | 0 | 96 |
| Conference League | 2023/24 | eliminatorias | 45 | 45 | 2 | 0 | 43 |
| Conference League | 2024/25 | grupos | 108 | 108 | 1 | 0 | 107 |
| Conference League | 2024/25 | eliminatorias | 45 | 45 | 3 | 0 | 42 |
| Conference League | 2025/26 | grupos | 108 | 108 | 2 | 0 | 106 |
| Conference League | 2025/26 | eliminatorias | 45 | 45 | 7 | 0 | 38 |
| Conference League | 2026/27 | grupos | 108 | 108 | 3 | 0 | 105 |

Fase principal (sin previas) guardada contra el tamaño de cada torneo según su formato:

| Competición | 2022/23 | 2023/24 | 2024/25 | 2025/26 |
|---|---:|---:|---:|---:|
| Champions League | 125 de 125 | 125 de 125 | 189 de 189 | 189 de 189 |
| Europa League | 141 de 141 | 141 de 141 | 189 de 189 | 189 de 189 |
| Conference League | 141 de 141 | 141 de 141 | 153 de 153 | 153 de 153 |

- **De 2022/23 a 2025/26 los tres torneos están completos.** Las previas no tienen partidos entre nuestros equipos.
- **2026/27:** 53 partidos nuestros terminados, todos ya vistos por el piloto (53, del 2026-09-08 al 2026-12-10). No se evalúa ninguno.
- Ningún partido europeo tiene estadísticas; no hacen falta para el 1X2.

### Momios

**Ningún partido europeo tiene momio guardado todavía** (revisado el 2026-12-18 18:55; última captura en `odds_snapshots`: 2026-12-19 00:33). Las capturas y las respuestas crudas de la API de momios solo incluyen las ligas de siempre. Solo se informa; todavía no se compara.

| Competición en `odds_snapshots` | Partidos | Capturas | Desde | Hasta |
|---|---:|---:|---:|---:|
| Premier League | 59 | 166 | 2026-11-28 | 2026-12-19 |
| Ligue 1 | 35 | 113 | 2026-11-28 | 2026-12-19 |
| Bundesliga | 44 | 139 | 2026-11-28 | 2026-12-19 |
| Serie A | 49 | 163 | 2026-11-28 | 2026-12-19 |
| La Liga | 51 | 141 | 2026-11-28 | 2026-12-19 |
| Liga MX | 6 | 12 | 2026-11-28 | 2026-12-12 |

## Enfoque elegido y por qué

Se probaron tres enfoques. En todos, la ventaja de local en partidos europeos se estima aparte y la final se trata como cancha neutral. Cada predicción usa solo partidos de días anteriores.

- **(a) Ajuste por liga.** Los ratings de Dixon-Coles de cada liga (los del servicio, calculados antes de cada partido) más una fuerza por liga estimada con los partidos europeos anteriores.
- **(b) Dixon-Coles conjunto.** Un solo ajuste con las cinco ligas y los partidos europeos.
- **(c) Elo único.** Rating = parte del equipo + parte de su liga.
- **Referencia ingenua.** Igual que (a), pero con todas las ligas igual de fuertes.
- **Referencia de frecuencia.** Proporción histórica de local, empate y visitante en partidos europeos entre nuestros equipos.

Se compararon 50 combinaciones en los 186 partidos de 2023/24 y 2024/25 (2022/23 solo como historial), con evaluación walk-forward por día. Criterio: menor log loss de todos los partidos de 2023/24 y 2024/25 juntos, walk-forward por día. Gana el de menor log loss. El piloto de 2026/27 no se usó.

| Enfoque | Mejores parámetros | Log loss en la selección |
|---|---|---:|
| **(a) Ajuste por liga** (elegido) | ajuste = separada, ξ (olvido por día) = 0.002, ridge = 20 | 0.9890 |
| (b) Dixon-Coles conjunto | ξ (olvido por día) = 0.003, ridge = 5, ridge de liga = 60, peso de los partidos europeos = 1 | 0.9903 |
| (c) Elo único | K en partidos europeos = 20, K de la liga = 5 | 0.9909 |

Los tres mejores con las dos referencias, en los mismos partidos de la selección:

| Enfoque | Log loss | Brier | Log loss contra la ingenua (IC 95 %) | Brier contra la ingenua (IC 95 %) | Log loss contra la frecuencia (IC 95 %) | Brier contra la frecuencia (IC 95 %) | ¿Calibración sin desviaciones grandes? |
|---|---:|---:|---:|---:|---:|---:|---:|
| (a) Ajuste por liga | 0.9890 | 0.5896 | -0.0102 (-0.0319 a +0.0112) | -0.0074 (-0.0227 a +0.0076) | -0.0483 (-0.0897 a -0.0074) | -0.0342 (-0.0640 a -0.0048) | sí |
| (b) Dixon-Coles conjunto | 0.9903 | 0.5898 | -0.0089 (-0.0316 a +0.0136) | -0.0072 (-0.0231 a +0.0085) | -0.0470 (-0.0891 a -0.0048) | -0.0341 (-0.0645 a -0.0039) | sí |
| (c) Elo único | 0.9909 | 0.5888 | -0.0083 (-0.0378 a +0.0214) | -0.0082 (-0.0278 a +0.0115) | -0.0464 (-0.0986 a +0.0049) | -0.0351 (-0.0711 a +0.0004) | sí |
| Referencia ingenua | 0.9992 | 0.5970 | — | — | -0.0381 (-0.0757 a -0.0011) | -0.0269 (-0.0538 a -0.0006) | sí |
| Referencia de frecuencia | 1.0372 | 0.6239 | +0.0381 (+0.0011 a +0.0757) | +0.0269 (+0.0006 a +0.0538) | — | — | sí |

Diferencias negativas = el enfoque es mejor que la referencia. Si el intervalo incluye el 0, la diferencia puede ser suerte.

La elección quedó en `reports/europa-seleccion.json` el 2026-12-18 18:53:32, antes de correr la prueba final, con huella `197051c8e5e9`. La prueba final lee los parámetros de ese archivo y se niega a correr si no existe o si la huella no coincide.

## Prueba final 2025/26

113 partidos, 105 entre ligas distintas, del 2025-09-16 al 2026-05-30. Solo se evaluó el enfoque elegido, contra las dos referencias. Predicciones partido por partido en `reports/europa-prueba-final.json`.

| Enfoque | Log loss | Brier | Log loss contra la ingenua (IC 95 %) | Brier contra la ingenua (IC 95 %) | Log loss contra la frecuencia (IC 95 %) | Brier contra la frecuencia (IC 95 %) | ¿Calibración sin desviaciones grandes? |
|---|---:|---:|---:|---:|---:|---:|---:|
| (a) Ajuste por liga | 0.9639 | 0.5707 | -0.0287 (-0.0648 a +0.0079) | -0.0221 (-0.0481 a +0.0045) | -0.0610 (-0.1100 a -0.0129) | -0.0464 (-0.0813 a -0.0124) | sí |
| Referencia ingenua | 0.9926 | 0.5928 | — | — | -0.0323 (-0.0797 a +0.0137) | -0.0244 (-0.0582 a +0.0085) | sí |
| Referencia de frecuencia | 1.0249 | 0.6171 | +0.0323 (-0.0137 a +0.0797) | +0.0244 (-0.0085 a +0.0582) | — | — | sí |

Diferencias negativas = el enfoque es mejor que la referencia. Si el intervalo incluye el 0, la diferencia puede ser suerte.

- **Contra la referencia ingenua:** log loss -0.0287 (-0.0648 a +0.0079); Brier -0.0221 (-0.0481 a +0.0045). Solo entre ligas distintas: -0.0312 (-0.0709 a +0.0085).
- **Contra la referencia de frecuencia:** log loss -0.0610 (-0.1100 a -0.0129); Brier -0.0464 (-0.0813 a -0.0124).

### Calibración

Las tres probabilidades de cada partido, agrupadas en rangos de 10 %. Desviación grande = en un rango con al menos 50 probabilidades, la frecuencia real se aleja más de 5 puntos de lo pronosticado y la diferencia supera 2.58 errores estándar.

| Rango | (a) Ajuste por liga: n | pronosticado | real | Referencia ingenua: n | pronosticado | real |
|---|---:|---:|---:|---:|---:|---:|
| 0%–10% | 0 | — | — | 2 | 9 % | 0 % |
| 10%–20% | 38 | 17 % | 21 % | 37 | 17 % | 24 % |
| 20%–30% | 145 | 25 % | 17 % | 143 | 25 % | 20 % |
| 30%–40% | 58 | 35 % | 36 % | 64 | 35 % | 33 % |
| 40%–50% | 45 | 44 % | 56 % | 46 | 44 % | 63 % |
| 50%–60% | 36 | 54 % | 61 % | 29 | 54 % | 41 % |
| 60%–70% | 13 | 64 % | 77 % | 13 | 64 % | 69 % |
| 70%–80% | 4 | 73 % | 75 % | 5 | 75 % | 80 % |

Sin desviaciones grandes en el enfoque elegido. El rango que más se aleja es 20%–30%: pronosticado 25 %, real 17 % (145 probabilidades, 2.3 errores estándar, por debajo del umbral de 2.58).

## Fuerza de cada liga

Con los 357 partidos entre ligas distintas de 2022/23 a 2025/26 (hasta el 2026-05-31) y los mejores parámetros de cada enfoque. Es una descripción, no una prueba. 0 = promedio de las cinco; las fuerzas multiplican los goles a favor y dividen los goles en contra (+0.10 ≈ 10 % más goles).

| Liga | Partidos entre ligas | (a) Fuerza (IC 95 %) | (b) Fuerza | (c) Puntos Elo | Equipo promedio contra uno promedio de las cinco, cancha neutral: gana / empata / pierde |
|---|---:|---:|---:|---:|---:|
| Premier League | 167 | +0.17 (+0.07 a +0.27) | +0.15 | +77 | 47 % / 27 % / 27 % |
| Ligue 1 | 120 | -0.02 (-0.14 a +0.10) | -0.02 | -27 | 35 % / 28 % / 37 % |
| La Liga | 152 | -0.03 (-0.14 a +0.07) | -0.01 | -22 | 34 % / 28 % / 38 % |
| Bundesliga | 147 | -0.04 (-0.15 a +0.07) | -0.04 | -17 | 34 % / 28 % / 38 % |
| Serie A | 128 | -0.07 (-0.20 a +0.05) | -0.09 | -12 | 32 % / 28 % / 41 % |

La más fuerte es **Premier League** y la más débil **Serie A**, según (a). Se distinguen del promedio con claridad: Premier League. Las demás no se pueden ordenar con estos datos. Las estimaciones están encogidas hacia 0 por prudencia, y solo juegan en Europa los mejores de cada liga: la cifra describe a esos equipos mejor que a los de media tabla.

Ventaja de local: en liga multiplica los goles del local por 1.21; en partidos europeos, por 1.36. La diferencia está dentro del margen de error.

## ¿Alcanzaba la muestra?

Calculado antes de la prueba, con el calendario de 2025/26 (113 partidos) y sin sus resultados: probabilidad de cumplir el criterio de log loss **en el mejor caso**, con un modelo que conociera la fuerza exacta de cada liga.

| Diferencia típica entre ligas | Mejora media en log loss | 113 partidos | 226 partidos | 339 partidos | 565 partidos |
|---|---:|---:|---:|---:|---:|
| 0.05 (±5 % de goles) | -0.0052 | 9 % | 12 % | 12 % | 21 % |
| 0.10 (±11 % de goles) | -0.0200 | 19 % | 34 % | 44 % | 55 % |
| 0.15 (±16 % de goles) | -0.0436 | 35 % | 55 % | 66 % | 78 % |
| 0.20 (±22 % de goles) | -0.0804 | 56 % | 77 % | 85 % | 91 % |
| 0.30 (±35 % de goles) | -0.1536 | 79 % | 88 % | 95 % | 98 % |

Con una sola temporada de prueba, NO CONCLUYE era un resultado probable aunque el modelo sirviera. No concluir no demuestra que el modelo no sirva.

## Partidos de 2026/27 ya vistos

El piloto exploratorio del 2026-12-12 evaluó 53 partidos de 2026/27 (del 2026-09-08 al 2026-12-10) con parámetros fijados de antemano. No sirvió para elegir nada, pero sus resultados ya se vieron. Sus ids están en `reports/europa-vistos.json` y no podrán usarse en ninguna evaluación futura. El piloto se quitó de `run_uefa.py`: el programa ya no predice partidos de 2026/27 y ningún modelo recibe partidos europeos posteriores a 2025/26.

Si la decisión es NO CONCLUYE, en mayo de 2027 se volverá a evaluar sumando solo los partidos de 2026/27 que no estén en `europa-vistos.json`, con el mismo enfoque y los mismos parámetros de `europa-seleccion.json`, sin volver a elegir.

## Cómo volver a correrlo

```powershell
.\.venv\Scripts\python.exe run_uefa.py                 # todo; no repite la selección ni la prueba final ya guardadas
.\.venv\Scripts\python.exe run_uefa.py --seleccion     # recalcula la selección y verifica que coincide con la guardada
.\.venv\Scripts\python.exe run_uefa.py --solo-reporte  # solo reescribe este reporte
```

La prueba final no se repite: si `reports/europa-prueba-final.json` existe, el programa se niega, salvo con `--repetir-prueba-final` (avisa que el primer resultado es el que cuenta).

Esta corrida tardó 46 s. Código: `analisis_model/uefa.py`, `run_uefa.py` y `uefa_report.py`. No escribe en MySQL.
