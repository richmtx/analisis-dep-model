# Validación del simulador de temporada (página «Escenarios»)

Generado: 2026-12-18 19:27 con `python run_escenarios.py`. 10,000 simulaciones por punto de corte, semilla 20261210.

## Resumen

**El simulador le gana a la referencia simple en los tres eventos.**

- **Título**: log loss 0.0465 contra 0.0539 de la referencia (diferencia -0.0074 (-0.0268 a +0.0154)); Brier 0.0145 contra 0.0156. Resultado: mejor, pero sin claridad estadística. Calibración: poco confiado (sus probabilidades son más tímidas de lo que justifica lo que pasó) (pendiente 1.15).
- **Puestos de Champions**: log loss 0.1501 contra 0.1591 de la referencia (diferencia -0.0089 (-0.0272 a +0.0086)); Brier 0.0479 contra 0.0496. Resultado: mejor, pero sin claridad estadística. Calibración: bien calibrado (ni demasiado confiado ni poco confiado) (pendiente 0.97).
- **Descenso directo**: log loss 0.1541 contra 0.1811 de la referencia (diferencia -0.0270 (-0.0422 a -0.0100)); Brier 0.0463 contra 0.0555. Resultado: mejor con claridad. Calibración: bien calibrado (ni demasiado confiado ni poco confiado) (pendiente 0.97).

Diferencias = simulador − referencia por equipo y evento; negativo = el simulador es mejor. Entre paréntesis, intervalo de confianza del 95 % con bootstrap por bloques de liga y temporada.

## Qué se hizo

- **Ligas y temporadas**: Premier League, La Liga, Serie A, Bundesliga y Ligue 1; temporadas 2023/24, 2024/25, 2025/26. Solo liga regular.
- **Puntos de corte**: después de las jornadas 10, 19, 28. El corte es el día siguiente a aquel en que se completa el número de partidos de esas jornadas (jornadas × equipos / 2), contando los partidos en el orden en que se jugaron; así un partido aplazado no mueve el corte.
- **Solo datos anteriores al corte**: Dixon-Coles con los parámetros del servicio (`reports/params-europe.json`), ajustado con los partidos de días anteriores al corte (la misma regla de `/predictions`). La tabla de partida es la de ese día. En los 45 puntos de corte, el último partido del historial de ajuste es anterior al corte: **sí**.
- **Ratings fijos**: igual que en el servicio, la fuerza de cada equipo se calcula una vez en el corte y no cambia durante la simulación del resto de la temporada. Cada partido pendiente se sortea con la matriz de marcadores de Dixon-Coles que usa `/predictions`.
- **Lo que pasó en realidad**: tabla final calculada con todos los resultados de la temporada y los mismos desempates de `config/zonas.json`.
- **Eventos**: título (1.º); puestos de Champions (los 4 primeros en las cinco ligas, según `config/zonas.json`; no se cuentan los quintos lugares extra de la UEFA); descenso directo (los 3 últimos en Premier, La Liga y Serie A; los 2 últimos en Bundesliga y Ligue 1; sin el playoff de descenso).
- **Referencia simple**: puntos finales = puntos actuales + puntos por partido actuales × partidos que faltan, más una variación normal igual para todos: desviación 2 × √(partidos que faltan). La escala se eligió con la temporada 2022/23 (que no se evalúa), probando de 0.5 a 4, para que la referencia sea lo más fuerte posible con esa forma.
- **Métricas**: Brier y log loss por equipo y evento (probabilidades recortadas a [0.001, 0.999] en los dos modelos, porque con 10,000 simulaciones un 0 % solo significa «menos de 1 en 10,000»); calibración por rangos de 10 %; pendiente de calibración (1 = bien, menos de 1 = demasiado confiado, más de 1 = poco confiado).

## Resultados por evento (todas las ligas, temporadas y cortes)

| Evento | Predicciones | Veces que pasó | Brier simulador | Brier referencia | Log loss simulador | Log loss referencia | Diferencia de log loss (IC 95 %) |
|---|---:|---:|---:|---:|---:|---:|---|
| Título | 864 | 45 | 0.0145 | 0.0156 | 0.0465 | 0.0539 | -0.0074 (-0.0268 a +0.0154) |
| Puestos de Champions | 864 | 180 | 0.0479 | 0.0496 | 0.1501 | 0.1591 | -0.0089 (-0.0272 a +0.0086) |
| Descenso directo | 864 | 117 | 0.0463 | 0.0555 | 0.1541 | 0.1811 | -0.0270 (-0.0422 a -0.0100) |
| **Los tres** | 2592 | 342 | 0.0363 | 0.0402 | 0.1169 | 0.1314 | -0.0144 (-0.0249 a -0.0028) |
| Los tres, solo 2024/25 y 2025/26 | 1728 | 228 | 0.0368 | 0.0415 | 0.1198 | 0.1360 | -0.0162 (-0.0294 a -0.0015) |

La última fila excluye 2023/24, la temporada con que se eligieron los parámetros de Dixon-Coles (`tuned_on_season: 2023`); 2024/25 y 2025/26 son prueba limpia.

## Por punto de corte

| Corte | Evento | Brier simulador | Brier referencia | Log loss simulador | Log loss referencia | Diferencia de log loss (IC 95 %) |
|---|---|---:|---:|---:|---:|---|
| Jornada 10 | Título | 0.0218 | 0.0214 | 0.0688 | 0.0718 | -0.0029 (-0.0446 a +0.0419) |
| Jornada 10 | Puestos de Champions | 0.0636 | 0.0629 | 0.1948 | 0.1978 | -0.0030 (-0.0304 a +0.0250) |
| Jornada 10 | Descenso directo | 0.0611 | 0.0744 | 0.2039 | 0.2412 | -0.0373 (-0.0667 a -0.0069) |
| Jornada 19 | Título | 0.0143 | 0.0172 | 0.0471 | 0.0597 | -0.0126 (-0.0295 a +0.0104) |
| Jornada 19 | Puestos de Champions | 0.0454 | 0.0495 | 0.1436 | 0.1589 | -0.0153 (-0.0359 a +0.0060) |
| Jornada 19 | Descenso directo | 0.0490 | 0.0590 | 0.1628 | 0.1892 | -0.0264 (-0.0406 a -0.0100) |
| Jornada 28 | Título | 0.0073 | 0.0081 | 0.0237 | 0.0303 | -0.0066 (-0.0136 a +0.0007) |
| Jornada 28 | Puestos de Champions | 0.0348 | 0.0365 | 0.1119 | 0.1204 | -0.0085 (-0.0251 a +0.0081) |
| Jornada 28 | Descenso directo | 0.0289 | 0.0330 | 0.0957 | 0.1130 | -0.0173 (-0.0307 a -0.0005) |

## Por temporada

| Temporada | Evento | Brier simulador | Brier referencia | Log loss simulador | Log loss referencia |
|---|---|---:|---:|---:|---:|
| 2023/24 | Título | 0.0161 | 0.0192 | 0.0518 | 0.0622 |
| 2023/24 | Puestos de Champions | 0.0404 | 0.0393 | 0.1253 | 0.1301 |
| 2023/24 | Descenso directo | 0.0491 | 0.0543 | 0.1563 | 0.1739 |
| 2024/25 | Título | 0.0213 | 0.0119 | 0.0625 | 0.0435 |
| 2024/25 | Puestos de Champions | 0.0399 | 0.0533 | 0.1313 | 0.1727 |
| 2024/25 | Descenso directo | 0.0405 | 0.0528 | 0.1323 | 0.1688 |
| 2025/26 | Título | 0.0060 | 0.0156 | 0.0253 | 0.0560 |
| 2025/26 | Puestos de Champions | 0.0636 | 0.0562 | 0.1938 | 0.1743 |
| 2025/26 | Descenso directo | 0.0494 | 0.0594 | 0.1737 | 0.2007 |

## Por liga y punto de corte

Tres temporadas juntas en cada fila (pocas predicciones: tómalo como orientación, no como prueba).

### Título

| Liga | Corte | Predicciones | Veces que pasó | Brier simulador | Brier referencia | Log loss simulador | Log loss referencia | Gana |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Premier League | Jornada 10 | 60 | 3 | 0.0179 | 0.0196 | 0.0600 | 0.0656 | simulador |
| Premier League | Jornada 19 | 60 | 3 | 0.0123 | 0.0175 | 0.0450 | 0.0606 | simulador |
| Premier League | Jornada 28 | 60 | 3 | 0.0169 | 0.0170 | 0.0513 | 0.0531 | simulador |
| La Liga | Jornada 10 | 60 | 3 | 0.0296 | 0.0399 | 0.0846 | 0.1195 | simulador |
| La Liga | Jornada 19 | 60 | 3 | 0.0212 | 0.0327 | 0.0671 | 0.1036 | simulador |
| La Liga | Jornada 28 | 60 | 3 | 0.0023 | 0.0087 | 0.0160 | 0.0370 | simulador |
| Serie A | Jornada 10 | 60 | 3 | 0.0296 | 0.0195 | 0.0954 | 0.0691 | referencia |
| Serie A | Jornada 19 | 60 | 3 | 0.0258 | 0.0202 | 0.0800 | 0.0661 | referencia |
| Serie A | Jornada 28 | 60 | 3 | 0.0157 | 0.0119 | 0.0427 | 0.0392 | referencia |
| Bundesliga | Jornada 10 | 54 | 3 | 0.0291 | 0.0048 | 0.0845 | 0.0273 | referencia |
| Bundesliga | Jornada 19 | 54 | 3 | 0.0101 | 0.0066 | 0.0311 | 0.0302 | referencia |
| Bundesliga | Jornada 28 | 54 | 3 | 0.0001 | 0.0009 | 0.0025 | 0.0090 | simulador |
| Ligue 1 | Jornada 10 | 54 | 3 | 0.0016 | 0.0214 | 0.0160 | 0.0730 | simulador |
| Ligue 1 | Jornada 19 | 54 | 3 | 0.0004 | 0.0070 | 0.0065 | 0.0321 | simulador |
| Ligue 1 | Jornada 28 | 54 | 3 | 0.0000 | 0.0009 | 0.0016 | 0.0090 | simulador |

### Puestos de Champions

| Liga | Corte | Predicciones | Veces que pasó | Brier simulador | Brier referencia | Log loss simulador | Log loss referencia | Gana |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Premier League | Jornada 10 | 60 | 12 | 0.0682 | 0.0788 | 0.2123 | 0.2505 | simulador |
| Premier League | Jornada 19 | 60 | 12 | 0.0381 | 0.0481 | 0.1322 | 0.1577 | simulador |
| Premier League | Jornada 28 | 60 | 12 | 0.0342 | 0.0344 | 0.1026 | 0.1132 | simulador |
| La Liga | Jornada 10 | 60 | 12 | 0.0146 | 0.0236 | 0.0600 | 0.0889 | simulador |
| La Liga | Jornada 19 | 60 | 12 | 0.0060 | 0.0136 | 0.0306 | 0.0585 | simulador |
| La Liga | Jornada 28 | 60 | 12 | 0.0041 | 0.0070 | 0.0194 | 0.0339 | simulador |
| Serie A | Jornada 10 | 60 | 12 | 0.0646 | 0.0522 | 0.2001 | 0.1675 | referencia |
| Serie A | Jornada 19 | 60 | 12 | 0.0525 | 0.0586 | 0.1584 | 0.1769 | simulador |
| Serie A | Jornada 28 | 60 | 12 | 0.0501 | 0.0549 | 0.1681 | 0.1761 | simulador |
| Bundesliga | Jornada 10 | 54 | 12 | 0.0813 | 0.0672 | 0.2356 | 0.2036 | referencia |
| Bundesliga | Jornada 19 | 54 | 12 | 0.0650 | 0.0619 | 0.1940 | 0.2016 | simulador |
| Bundesliga | Jornada 28 | 54 | 12 | 0.0378 | 0.0417 | 0.1273 | 0.1384 | simulador |
| Ligue 1 | Jornada 10 | 54 | 12 | 0.0941 | 0.0965 | 0.2785 | 0.2884 | simulador |
| Ligue 1 | Jornada 19 | 54 | 12 | 0.0701 | 0.0683 | 0.2152 | 0.2092 | referencia |
| Ligue 1 | Jornada 28 | 54 | 12 | 0.0496 | 0.0457 | 0.1471 | 0.1447 | referencia |

### Descenso directo

| Liga | Corte | Predicciones | Veces que pasó | Brier simulador | Brier referencia | Log loss simulador | Log loss referencia | Gana |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Premier League | Jornada 10 | 60 | 9 | 0.0386 | 0.0624 | 0.1198 | 0.1930 | simulador |
| Premier League | Jornada 19 | 60 | 9 | 0.0092 | 0.0198 | 0.0468 | 0.0810 | simulador |
| Premier League | Jornada 28 | 60 | 9 | 0.0030 | 0.0141 | 0.0204 | 0.0594 | simulador |
| La Liga | Jornada 10 | 60 | 9 | 0.0477 | 0.0677 | 0.1612 | 0.2099 | simulador |
| La Liga | Jornada 19 | 60 | 9 | 0.0786 | 0.0913 | 0.2452 | 0.2854 | simulador |
| La Liga | Jornada 28 | 60 | 9 | 0.0561 | 0.0583 | 0.1889 | 0.1922 | simulador |
| Serie A | Jornada 10 | 60 | 9 | 0.1299 | 0.1260 | 0.4366 | 0.4338 | referencia |
| Serie A | Jornada 19 | 60 | 9 | 0.0927 | 0.0910 | 0.3032 | 0.2850 | referencia |
| Serie A | Jornada 28 | 60 | 9 | 0.0288 | 0.0335 | 0.1004 | 0.1194 | simulador |
| Bundesliga | Jornada 10 | 54 | 6 | 0.0269 | 0.0451 | 0.0987 | 0.1428 | simulador |
| Bundesliga | Jornada 19 | 54 | 6 | 0.0136 | 0.0323 | 0.0628 | 0.1129 | simulador |
| Bundesliga | Jornada 28 | 54 | 6 | 0.0306 | 0.0319 | 0.0904 | 0.1014 | simulador |
| Ligue 1 | Jornada 10 | 54 | 6 | 0.0589 | 0.0675 | 0.1912 | 0.2139 | simulador |
| Ligue 1 | Jornada 19 | 54 | 6 | 0.0473 | 0.0577 | 0.1441 | 0.1724 | simulador |
| Ligue 1 | Jornada 28 | 54 | 6 | 0.0256 | 0.0264 | 0.0758 | 0.0891 | simulador |

## Calibración por rangos de 10 %

De todas las veces que el modelo dio una probabilidad en ese rango, ¿qué porcentaje pasó? Si está bien calibrado, «Promedio predicho» y «Pasó» se parecen. Con pocos casos en un rango, la diferencia puede ser ruido.

### Título

Pendiente de calibración: simulador 1.15 (poco confiado (sus probabilidades son más tímidas de lo que justifica lo que pasó)); referencia 1.56 (poco confiado (sus probabilidades son más tímidas de lo que justifica lo que pasó)).

| Rango | Casos simulador | Predicho (simulador) | Pasó (simulador) | Casos referencia | Predicho (referencia) | Pasó (referencia) |
|---|---:|---:|---:|---:|---:|---:|
| 0%–10% | 785 | 0.3 % | 0.1 % | 768 | 0.4 % | 0.3 % |
| 10%–20% | 21 | 14.6 % | 14.3 % | 28 | 15.1 % | 10.7 % |
| 20%–30% | 7 | 25.6 % | 42.9 % | 12 | 24.4 % | 16.7 % |
| 30%–40% | 6 | 35.5 % | 33.3 % | 16 | 35.2 % | 25.0 % |
| 40%–50% | 3 | 44.1 % | 66.7 % | 5 | 45.5 % | 20.0 % |
| 50%–60% | 6 | 55.8 % | 50.0 % | 5 | 55.8 % | 80.0 % |
| 60%–70% | 3 | 61.4 % | 33.3 % | 7 | 64.3 % | 100.0 % |
| 70%–80% | 6 | 75.7 % | 66.7 % | 5 | 75.1 % | 100.0 % |
| 80%–90% | 10 | 83.5 % | 90.0 % | 11 | 85.3 % | 90.9 % |
| 90%–100% | 17 | 97.7 % | 100.0 % | 7 | 96.5 % | 100.0 % |

### Puestos de Champions

Pendiente de calibración: simulador 0.97 (bien calibrado (ni demasiado confiado ni poco confiado)); referencia 1.17 (poco confiado (sus probabilidades son más tímidas de lo que justifica lo que pasó)).

| Rango | Casos simulador | Predicho (simulador) | Pasó (simulador) | Casos referencia | Predicho (referencia) | Pasó (referencia) |
|---|---:|---:|---:|---:|---:|---:|
| 0%–10% | 591 | 0.8 % | 0.8 % | 570 | 1.1 % | 0.5 % |
| 10%–20% | 30 | 14.0 % | 13.3 % | 43 | 14.6 % | 11.6 % |
| 20%–30% | 31 | 23.9 % | 19.4 % | 34 | 25.2 % | 32.4 % |
| 30%–40% | 22 | 35.3 % | 40.9 % | 26 | 35.0 % | 26.9 % |
| 40%–50% | 18 | 45.4 % | 44.4 % | 25 | 44.6 % | 44.0 % |
| 50%–60% | 20 | 55.0 % | 65.0 % | 22 | 54.0 % | 54.5 % |
| 60%–70% | 18 | 64.5 % | 72.2 % | 18 | 64.5 % | 77.8 % |
| 70%–80% | 18 | 75.0 % | 77.8 % | 22 | 75.5 % | 86.4 % |
| 80%–90% | 18 | 85.3 % | 72.2 % | 21 | 84.5 % | 85.7 % |
| 90%–100% | 98 | 98.5 % | 96.9 % | 83 | 97.6 % | 96.4 % |

### Descenso directo

Pendiente de calibración: simulador 0.97 (bien calibrado (ni demasiado confiado ni poco confiado)); referencia 1.03 (bien calibrado (ni demasiado confiado ni poco confiado)).

| Rango | Casos simulador | Predicho (simulador) | Pasó (simulador) | Casos referencia | Predicho (referencia) | Pasó (referencia) |
|---|---:|---:|---:|---:|---:|---:|
| 0%–10% | 643 | 0.9 % | 1.6 % | 614 | 1.1 % | 1.6 % |
| 10%–20% | 48 | 14.9 % | 16.7 % | 64 | 15.1 % | 9.4 % |
| 20%–30% | 33 | 24.4 % | 12.1 % | 45 | 25.3 % | 20.0 % |
| 30%–40% | 24 | 34.4 % | 12.5 % | 21 | 34.6 % | 23.8 % |
| 40%–50% | 14 | 45.1 % | 64.3 % | 25 | 45.0 % | 52.0 % |
| 50%–60% | 16 | 54.3 % | 50.0 % | 18 | 54.6 % | 72.2 % |
| 60%–70% | 13 | 63.5 % | 69.2 % | 25 | 64.1 % | 64.0 % |
| 70%–80% | 18 | 75.8 % | 83.3 % | 18 | 74.6 % | 72.2 % |
| 80%–90% | 17 | 84.2 % | 76.5 % | 12 | 86.9 % | 83.3 % |
| 90%–100% | 38 | 96.9 % | 100.0 % | 22 | 96.1 % | 100.0 % |

## ¿Qué tan confiado resultó?

- **Título**: poco confiado (sus probabilidades son más tímidas de lo que justifica lo que pasó). Pendiente 1.15. En los rangos altos: en 80%–90% dijo 83 % en promedio y pasó 90 % (10 casos); en 90%–100% dijo 98 % en promedio y pasó 100 % (17 casos).
- **Puestos de Champions**: bien calibrado (ni demasiado confiado ni poco confiado). Pendiente 0.97. En los rangos altos: en 50%–60% dijo 55 % en promedio y pasó 65 % (20 casos); en 60%–70% dijo 65 % en promedio y pasó 72 % (18 casos); en 70%–80% dijo 75 % en promedio y pasó 78 % (18 casos); en 80%–90% dijo 85 % en promedio y pasó 72 % (18 casos); en 90%–100% dijo 99 % en promedio y pasó 97 % (98 casos).
- **Descenso directo**: bien calibrado (ni demasiado confiado ni poco confiado). Pendiente 0.97. En los rangos altos: en 50%–60% dijo 54 % en promedio y pasó 50 % (16 casos); en 60%–70% dijo 63 % en promedio y pasó 69 % (13 casos); en 70%–80% dijo 76 % en promedio y pasó 83 % (18 casos); en 80%–90% dijo 84 % en promedio y pasó 76 % (17 casos); en 90%–100% dijo 97 % en promedio y pasó 100 % (38 casos).

La simulación deja fijos los ratings del día del corte. En la realidad, la fuerza de los equipos cambia (lesiones, fichajes, entrenadores), así que el futuro es más incierto de lo que el simulador supone; eso podría hacerlo demasiado confiado, más mientras más temporada falta. En estas tres temporadas sí se notó en algún evento (pendientes de 0.97 a 1.15).

### Los fallos más grandes

Las predicciones del simulador que más castigó el log loss (algo que pasó con probabilidad baja, o que no pasó con probabilidad alta):

| Liga | Temporada | Corte | Equipo | Evento | Simulador | Referencia | ¿Pasó? | Lugar final |
|---|---|---|---|---|---:|---:|---|---:|
| Serie A | 2025/26 | Jornada 10 | Cremonese | Descenso directo | 0.7 % | 0.3 % | sí | 18 |
| Serie A | 2025/26 | Jornada 28 | AC Milan | Puestos de Champions | 98.2 % | 95.9 % | no | 5 |
| La Liga | 2025/26 | Jornada 28 | Girona | Descenso directo | 1.9 % | 3.4 % | sí | 19 |
| Serie A | 2025/26 | Jornada 19 | Cremonese | Descenso directo | 2.0 % | 4.6 % | sí | 18 |
| Serie A | 2023/24 | Jornada 10 | Sassuolo | Descenso directo | 3.6 % | 6.8 % | sí | 19 |
| Premier League | 2025/26 | Jornada 19 | Manchester United | Puestos de Champions | 5.1 % | 16.5 % | sí | 3 |
| La Liga | 2025/26 | Jornada 19 | Girona | Descenso directo | 5.1 % | 4.5 % | sí | 19 |
| Bundesliga | 2024/25 | Jornada 19 | Borussia Dortmund | Puestos de Champions | 5.3 % | 3.6 % | sí | 4 |
| Ligue 1 | 2025/26 | Jornada 19 | Marseille | Puestos de Champions | 93.9 % | 78.6 % | no | 5 |
| Serie A | 2024/25 | Jornada 10 | Empoli | Descenso directo | 6.3 % | 7.9 % | sí | 18 |

## Puntos de corte

| Liga | Temporada | Corte | Fecha de corte | Partidos jugados | Partidos por simular | Historial de ajuste | Último partido del historial |
|---|---|---|---|---:|---:|---:|---|
| Premier League | 2023/24 | Jornada 10 | 2023-10-30 | 100 | 280 | 480 | 2023-10-29 |
| Premier League | 2023/24 | Jornada 19 | 2023-12-31 | 194 | 186 | 574 | 2023-12-30 |
| Premier League | 2023/24 | Jornada 28 | 2024-03-17 | 282 | 98 | 662 | 2024-03-16 |
| Premier League | 2024/25 | Jornada 10 | 2024-11-05 | 100 | 280 | 860 | 2024-11-04 |
| Premier League | 2024/25 | Jornada 19 | 2025-01-05 | 196 | 184 | 956 | 2025-01-04 |
| Premier League | 2024/25 | Jornada 28 | 2025-03-10 | 280 | 100 | 1040 | 2025-03-09 |
| Premier League | 2025/26 | Jornada 10 | 2025-11-04 | 100 | 280 | 1240 | 2025-11-03 |
| Premier League | 2025/26 | Jornada 19 | 2026-01-02 | 190 | 190 | 1330 | 2026-01-01 |
| Premier League | 2025/26 | Jornada 28 | 2026-03-02 | 281 | 99 | 1421 | 2026-03-01 |
| La Liga | 2023/24 | Jornada 10 | 2023-10-28 | 100 | 280 | 480 | 2023-10-27 |
| La Liga | 2023/24 | Jornada 19 | 2024-01-05 | 190 | 190 | 570 | 2024-01-04 |
| La Liga | 2023/24 | Jornada 28 | 2024-03-16 | 280 | 100 | 660 | 2024-03-15 |
| La Liga | 2024/25 | Jornada 10 | 2024-10-22 | 100 | 280 | 860 | 2024-10-21 |
| La Liga | 2024/25 | Jornada 19 | 2025-01-14 | 190 | 190 | 950 | 2025-01-13 |
| La Liga | 2024/25 | Jornada 28 | 2025-03-30 | 283 | 97 | 1043 | 2025-03-29 |
| La Liga | 2025/26 | Jornada 10 | 2025-10-28 | 100 | 280 | 1240 | 2025-10-27 |
| La Liga | 2025/26 | Jornada 19 | 2026-01-17 | 190 | 190 | 1330 | 2026-01-16 |
| La Liga | 2025/26 | Jornada 28 | 2026-03-17 | 280 | 100 | 1420 | 2026-03-16 |
| Serie A | 2023/24 | Jornada 10 | 2023-10-31 | 100 | 280 | 480 | 2023-10-30 |
| Serie A | 2023/24 | Jornada 19 | 2024-01-08 | 190 | 190 | 570 | 2024-01-07 |
| Serie A | 2023/24 | Jornada 28 | 2024-03-12 | 280 | 100 | 660 | 2024-03-11 |
| Serie A | 2024/25 | Jornada 10 | 2024-11-03 | 102 | 278 | 862 | 2024-11-02 |
| Serie A | 2024/25 | Jornada 19 | 2025-01-12 | 190 | 190 | 950 | 2025-01-11 |
| Serie A | 2024/25 | Jornada 28 | 2025-03-11 | 280 | 100 | 1040 | 2025-03-10 |
| Serie A | 2025/26 | Jornada 10 | 2025-11-04 | 100 | 280 | 1240 | 2025-11-03 |
| Serie A | 2025/26 | Jornada 19 | 2026-01-11 | 190 | 190 | 1330 | 2026-01-10 |
| Serie A | 2025/26 | Jornada 28 | 2026-03-10 | 280 | 100 | 1420 | 2026-03-09 |
| Bundesliga | 2023/24 | Jornada 10 | 2023-11-06 | 90 | 216 | 396 | 2023-11-05 |
| Bundesliga | 2023/24 | Jornada 19 | 2024-02-03 | 171 | 135 | 477 | 2024-02-02 |
| Bundesliga | 2023/24 | Jornada 28 | 2024-04-08 | 252 | 54 | 558 | 2024-04-07 |
| Bundesliga | 2024/25 | Jornada 10 | 2024-11-11 | 90 | 216 | 702 | 2024-11-10 |
| Bundesliga | 2024/25 | Jornada 19 | 2025-01-27 | 171 | 135 | 783 | 2025-01-26 |
| Bundesliga | 2024/25 | Jornada 28 | 2025-04-07 | 252 | 54 | 864 | 2025-04-06 |
| Bundesliga | 2025/26 | Jornada 10 | 2025-11-10 | 90 | 216 | 1008 | 2025-11-09 |
| Bundesliga | 2025/26 | Jornada 19 | 2026-01-31 | 171 | 135 | 1089 | 2026-01-30 |
| Bundesliga | 2025/26 | Jornada 28 | 2026-04-06 | 252 | 54 | 1170 | 2026-04-05 |
| Ligue 1 | 2023/24 | Jornada 10 | 2023-11-05 | 91 | 215 | 471 | 2023-11-04 |
| Ligue 1 | 2023/24 | Jornada 19 | 2024-01-29 | 171 | 135 | 551 | 2024-01-28 |
| Ligue 1 | 2023/24 | Jornada 28 | 2024-04-08 | 252 | 54 | 632 | 2024-04-07 |
| Ligue 1 | 2024/25 | Jornada 10 | 2024-11-04 | 90 | 216 | 776 | 2024-11-03 |
| Ligue 1 | 2024/25 | Jornada 19 | 2025-01-27 | 171 | 135 | 857 | 2025-01-26 |
| Ligue 1 | 2024/25 | Jornada 28 | 2025-04-07 | 252 | 54 | 938 | 2025-04-06 |
| Ligue 1 | 2025/26 | Jornada 10 | 2025-10-30 | 90 | 216 | 1082 | 2025-10-29 |
| Ligue 1 | 2025/26 | Jornada 19 | 2026-01-26 | 171 | 135 | 1163 | 2026-01-25 |
| Ligue 1 | 2025/26 | Jornada 28 | 2026-04-11 | 253 | 53 | 1245 | 2026-04-10 |

## Elección de la escala de la referencia (2022/23)

| Escala | Log loss medio (tres eventos) |
|---:|---:|
| 0.5 | 0.2860 |
| 0.75 | 0.2321 |
| 1 | 0.1933 |
| 1.25 | 0.1717 |
| 1.5 | 0.1597 |
| 1.75 | 0.1541 |
| 2 | 0.1524 ← elegida |
| 2.25 | 0.1526 |
| 2.5 | 0.1541 |
| 2.75 | 0.1565 |
| 3 | 0.1594 |
| 3.25 | 0.1627 |
| 3.5 | 0.1663 |
| 3.75 | 0.1699 |
| 4 | 0.1736 |

## Limitaciones y aproximaciones

- **Sanciones de puntos**: la base no las tiene; la tabla real y la del corte salen de los resultados. Las que conocemos con seguridad en estas temporadas (Premier League 2023/24: Everton −8, Nottingham Forest −4) no cambian quién fue campeón, quién entró a Champions ni quién descendió. Si hubo otras, no están consideradas. En el servicio, los ajustes de puntos sí se toman de la tabla guardada por el backend.
- **Ligue 1 2025/26**: un partido de la jornada 34 (Nantes–Toulouse) tiene estado AWD (resultado administrativo) y la base lo guarda 0-0; se usa ese marcador en la tabla final real. En el backtest siempre está entre los partidos por simular.
- **Desempates**: los de `config/zonas.json`. En la Serie A se simula el partido de desempate (spareggio) por el título y por el descenso cuando hay empate en puntos; en las demás ligas, los partidos de desempate que pide el reglamento en algunos casos no se simulan (después del último criterio, sorteo).
  - Serie A 2023/24, spareggio «title»: en la realidad Inter (94) y AC Milan (75) — sin empate; se jugó en las simulaciones: J10: 6.7 %, J19: 3.6 %, J28: 0.0 %.
  - Serie A 2023/24, spareggio «relegation»: en la realidad Empoli (36) y Frosinone (35) — sin empate; se jugó en las simulaciones: J10: 13.9 %, J19: 15.9 %, J28: 22.6 %.
  - Serie A 2024/25, spareggio «title»: en la realidad Napoli (82) y Inter (81) — sin empate; se jugó en las simulaciones: J10: 5.3 %, J19: 4.2 %, J28: 9.4 %.
  - Serie A 2024/25, spareggio «relegation»: en la realidad Lecce (34) y Empoli (31) — sin empate; se jugó en las simulaciones: J10: 18.6 %, J19: 20.4 %, J28: 19.8 %.
  - Serie A 2025/26, spareggio «title»: en la realidad Inter (87) y Napoli (76) — sin empate; se jugó en las simulaciones: J10: 7.1 %, J19: 4.0 %, J28: 1.8 %.
  - Serie A 2025/26, spareggio «relegation»: en la realidad Lecce (38) y Cremonese (34) — sin empate; se jugó en las simulaciones: J10: 17.0 %, J19: 16.0 %, J28: 11.9 %.
- **Muestra**: 5 ligas × 3 temporadas = 15 tablas por corte. Cada corte tiene 15 campeones reales; las diferencias entre modelos por liga y corte se basan en muy pocos eventos.
- **Ruido de simulación**: con 10,000 simulaciones, una probabilidad tiene un error de ±1 punto porcentual como máximo (95 %), mucho menor que las diferencias entre modelos.

## Cómo volver a correrlo (PowerShell)

```powershell
.\.venv\Scripts\python.exe run_escenarios.py
.\.venv\Scripts\python.exe -m pytest tests\test_scenarios.py
```

Escribe este reporte y `reports/escenarios-validacion.json` (el resumen que muestra la interfaz por medio de `/simulation`). El servicio lee el JSON al arrancar: después de volver a correrlo hay que reiniciar `serve.py`.
