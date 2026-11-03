# Ligas europeas: evaluación 2024/25

Premier League, La Liga, Serie A, Bundesliga y Ligue 1. Cada liga se modela por separado (sus equipos nunca influyen en otra liga) con los **mismos parámetros** para las cinco. Liga MX no cambió (mismos parámetros, `model_version` y predicciones).

- **2022/23**: solo historial inicial.
- **2023/24**: selección de parámetros (log loss de los partidos de las cinco ligas juntos).
- **2024/25**: prueba final, evaluada una sola vez con los parámetros congelados en `reports/params-europe.json`.
- Walk-forward por día: cada predicción usa solo partidos de días anteriores (fecha local de México; los partidos europeos caen el mismo día en Europa y en México).
- Mercado: cuotas de cierre de football-data.co.uk sin margen (1/cuota normalizado). Las de Pinnacle de 2024/25 son confiables (la temporada terminó antes de julio de 2025).

## Partidos usados y excluidos

Se excluyen los partidos con ronda distinta de `Regular Season - N`: no entran al entrenamiento ni a la evaluación.

| Liga | 2022/23 (historial) | 2023/24 (selección) | 2024/25 (prueba) | Excluidos |
|---|---:|---:|---:|---:|
| Premier League | 380 | 380 | 380 | 0 |
| La Liga | 380 | 380 | 380 | 0 |
| Serie A | 380 | 380 | 380 | 1 |
| Bundesliga | 306 | 306 | 306 | 6 |
| Ligue 1 | 380 | 306 | 306 | 4 |
| **Total** | 1826 | 1752 | 1752 | 11 |

Partidos excluidos:

| Liga | Temporada | Ronda | Fecha | Partido |
|---|---|---|---|---|
| Serie A | 2022/23 | Relegation Decider | 2023-06-11 | Spezia 1-3 Hellas Verona |
| Bundesliga | 2022/23 | Relegation Round | 2023-06-01 | VfB Stuttgart 3-0 Hamburger SV |
| Bundesliga | 2022/23 | Relegation Round | 2023-06-05 | Hamburger SV 1-3 VfB Stuttgart |
| Bundesliga | 2023/24 | Relegation Round | 2024-05-23 | VfL Bochum 0-3 Fortuna Dusseldorf |
| Bundesliga | 2023/24 | Relegation Round | 2024-05-27 | Fortuna Dusseldorf 0-3 VfL Bochum |
| Bundesliga | 2024/25 | Relegation Round | 2025-05-22 | 1. FC Heidenheim 2-2 SV Elversberg |
| Bundesliga | 2024/25 | Relegation Round | 2025-05-26 | SV Elversberg 1-2 1. FC Heidenheim |
| Ligue 1 | 2023/24 | Relegation Round | 2024-05-30 | Saint Etienne 2-1 Metz |
| Ligue 1 | 2023/24 | Relegation Round | 2024-06-02 | Metz 2-1 Saint Etienne |
| Ligue 1 | 2024/25 | Relegation Round | 2025-05-21 | Metz 1-1 Reims |
| Ligue 1 | 2024/25 | Relegation Round | 2025-05-29 | Reims 1-1 Metz |

Emparejamiento con los CSV: los 5330 partidos de liga regular de MySQL tienen exactamente un renglón en el CSV de su liga y temporada (por local y visitante) y viceversa; los nombres pasan por `data/europe/team_map.csv` (119 equipos). Zona horaria: `Time` es hora del Reino Unido, igual que en MEX.csv. Pasada a UTC coincide exactamente con `kickoff_at` de MySQL en 5307 partidos, a ±1 h en 5325 (máximo 4.75 h, horarios corregidos en alguna de las dos fuentes), y la fecha local es la misma en 5330.

## Parámetros elegidos (2023/24)

Rejilla pequeña: 240 configuraciones de Elo y 96 de Dixon-Coles, cada una en las cinco ligas.

- **Elo**: K = 20, ventaja de local = 30 puntos, regresión entre temporadas = 0, ascendidos arrancan 100 puntos debajo del promedio.
- **Dixon-Coles**: ξ = 0.003 (vida media 231 días), ridge = 5, ascendidos δ = 0.4.
- `model_version` por liga: `eu39-elo-k20-ha30-r0-n100_dc-xi0.003-l5-n0.4_t2023`, `eu140-elo-k20-ha30-r0-n100_dc-xi0.003-l5-n0.4_t2023`, `eu135-elo-k20-ha30-r0-n100_dc-xi0.003-l5-n0.4_t2023`, `eu78-elo-k20-ha30-r0-n100_dc-xi0.003-l5-n0.4_t2023`, `eu61-elo-k20-ha30-r0-n100_dc-xi0.003-l5-n0.4_t2023`

### Equipos ascendidos

Un equipo sin historial en la liga (no jugó 2022/23 en ella) no hereda nada del equipo que bajó:

- **Elo** arranca en 1500 − *offset*. 1500 es el promedio de la liga (las actualizaciones suman cero y la regresión entre temporadas va hacia 1500), así que el *offset* es cuánto peor que el promedio se espera al ascendido.
- **Dixon-Coles** encoge su ataque hacia −δ y su defensa hacia +δ en lugar de 0 (el promedio). El efecto se desvanece linealmente en sus primeros 34 partidos; δ = 0.4 equivale a ≈ 33 % menos goles anotados y ≈ 49 % más recibidos que un equipo promedio (antes de ver sus partidos; el ridge deja que los datos lo muevan).
- Un equipo que vuelve (jugó 2022/23, bajó y regresó, p. ej. Southampton o Leicester) no es ascendido para el modelo: conserva su último rating, regresado hacia el promedio cada temporada.

Ambos valores se eligieron con 2023/24 (con los demás parámetros fijos en lo elegido). Log loss de 2023/24 en todos los partidos y solo en partidos con un ascendido en su primera temporada:

| Elo: offset | todos | con ascendido | | Dixon-Coles: δ | todos | con ascendido |
|---:|---:|---:|---|---:|---:|---:|
| 0 | 0.9866 | 0.9546 | | 0 | 0.9826 | 0.9537 |
| 50 | 0.9826 | 0.9397 | | 0.1 | 0.9813 | 0.9485 |
| 100 | 0.9813 | 0.9360 | | 0.2 | 0.9803 | 0.9448 |
| 150 | 0.9823 | 0.9412 | | 0.3 | 0.9798 | 0.9427 |
| 200 | 0.9852 | 0.9527 | | 0.4 | 0.9797 | 0.9422 |
|  | |  | | 0.5 | 0.9799 | 0.9431 |

(456 partidos de 2023/24 con un ascendido en su primera temporada.)

## Resultados 2024/25 (prueba final)

Log loss y Brier: menor es mejor. Acierto: el resultado más probable fue el real.

### Log loss

| Liga | n | Base | Elo | Dixon-Coles | Pinnacle | Promedio |
|---|---:|---:|---:|---:|---:|---:|
| Premier League | 380 | 1.0843 | 0.9957 | 0.9783 | 0.9664 | 0.9667 |
| La Liga | 380 | 1.0717 | 0.9749 | 0.9753 | 0.9463 | 0.9462 |
| Serie A | 380 | 1.0907 | 0.9754 | 0.9774 | 0.9513 | 0.9523 |
| Bundesliga | 306 | 1.0942 | 1.0278 | 1.0216 | 0.9870 | 0.9860 |
| Ligue 1 | 306 | 1.0521 | 0.9756 | 0.9781 | 0.9550 | 0.9556 |
| **Total** | 1752 | 1.0791 | 0.9889 | 0.9850 | 0.9604 | 0.9606 |

### Brier

| Liga | n | Base | Elo | Dixon-Coles | Pinnacle | Promedio |
|---|---:|---:|---:|---:|---:|---:|
| Premier League | 380 | 0.6581 | 0.5957 | 0.5843 | 0.5751 | 0.5752 |
| La Liga | 380 | 0.6481 | 0.5794 | 0.5792 | 0.5593 | 0.5594 |
| Serie A | 380 | 0.6613 | 0.5838 | 0.5847 | 0.5669 | 0.5672 |
| Bundesliga | 306 | 0.6647 | 0.6162 | 0.6101 | 0.5896 | 0.5890 |
| Ligue 1 | 306 | 0.6362 | 0.5780 | 0.5800 | 0.5643 | 0.5647 |
| **Total** | 1752 | 0.6539 | 0.5901 | 0.5870 | 0.5705 | 0.5706 |

### Acierto

| Liga | n | Base | Elo | Dixon-Coles | Pinnacle | Promedio |
|---|---:|---:|---:|---:|---:|---:|
| Premier League | 380 | 40.8 % | 51.8 % | 52.6 % | 55.3 % | 55.5 % |
| La Liga | 380 | 44.5 % | 54.2 % | 52.1 % | 56.1 % | 55.5 % |
| Serie A | 380 | 39.7 % | 52.9 % | 53.2 % | 53.9 % | 54.2 % |
| Bundesliga | 306 | 38.6 % | 50.3 % | 50.0 % | 52.6 % | 52.9 % |
| Ligue 1 | 306 | 46.7 % | 54.2 % | 55.9 % | 55.6 % | 55.2 % |
| **Total** | 1752 | 42.0 % | 52.7 % | 52.7 % | 54.7 % | 54.7 % |

Margen medio de las cuotas de cierre: Premier League Pinnacle 3.0 % / promedio 4.2 %, La Liga Pinnacle 3.0 % / promedio 4.6 %, Serie A Pinnacle 3.0 % / promedio 4.7 %, Bundesliga Pinnacle 3.0 % / promedio 4.6 %, Ligue 1 Pinnacle 3.0 % / promedio 4.8 %, Total Pinnacle 3.0 % / promedio 4.6 %.

### Diferencia contra el mercado (log loss)

Modelo − mercado por partido (positivo = el modelo es peor), con IC 95 % por bootstrap pareado de 10,000 remuestreos de partidos (semilla 2024).

**Contra Pinnacle al cierre**

| Liga | Base | Elo | Dixon-Coles |
|---|---:|---:|---:|
| Premier League | +0.1179 [+0.0772, +0.1581] | +0.0293 [+0.0105, +0.0487] | +0.0119 [-0.0052, +0.0288] |
| La Liga | +0.1254 [+0.0840, +0.1651] | +0.0286 [+0.0099, +0.0471] | +0.0290 [+0.0136, +0.0442] |
| Serie A | +0.1394 [+0.1018, +0.1766] | +0.0241 [+0.0034, +0.0454] | +0.0260 [+0.0070, +0.0459] |
| Bundesliga | +0.1072 [+0.0618, +0.1507] | +0.0409 [+0.0184, +0.0628] | +0.0346 [+0.0138, +0.0558] |
| Ligue 1 | +0.0971 [+0.0504, +0.1420] | +0.0206 [-0.0005, +0.0417] | +0.0231 [+0.0010, +0.0459] |
| **Total** | +0.1187 [+0.1003, +0.1374] | +0.0285 [+0.0192, +0.0378] | +0.0246 [+0.0160, +0.0332] |

**Contra el promedio del mercado al cierre**

| Liga | Base | Elo | Dixon-Coles |
|---|---:|---:|---:|
| Premier League | +0.1176 [+0.0776, +0.1572] | +0.0290 [+0.0103, +0.0486] | +0.0116 [-0.0050, +0.0282] |
| La Liga | +0.1255 [+0.0856, +0.1642] | +0.0287 [+0.0099, +0.0474] | +0.0291 [+0.0146, +0.0436] |
| Serie A | +0.1384 [+0.1018, +0.1748] | +0.0231 [+0.0023, +0.0445] | +0.0251 [+0.0065, +0.0443] |
| Bundesliga | +0.1082 [+0.0643, +0.1510] | +0.0419 [+0.0194, +0.0640] | +0.0356 [+0.0151, +0.0566] |
| Ligue 1 | +0.0965 [+0.0506, +0.1403] | +0.0200 [-0.0003, +0.0409] | +0.0225 [+0.0013, +0.0444] |
| **Total** | +0.1185 [+0.1005, +0.1369] | +0.0283 [+0.0191, +0.0376] | +0.0244 [+0.0161, +0.0328] |

Brier, modelo − Pinnacle (mismo bootstrap):

| Liga | Elo | Dixon-Coles |
|---|---:|---:|
| Premier League | +0.0206 [+0.0082, +0.0335] | +0.0092 [-0.0027, +0.0210] |
| La Liga | +0.0201 [+0.0078, +0.0324] | +0.0199 [+0.0096, +0.0305] |
| Serie A | +0.0169 [+0.0032, +0.0307] | +0.0178 [+0.0047, +0.0310] |
| Bundesliga | +0.0266 [+0.0115, +0.0411] | +0.0204 [+0.0068, +0.0342] |
| Ligue 1 | +0.0137 [-0.0003, +0.0279] | +0.0157 [+0.0011, +0.0305] |
| **Total** | +0.0195 [+0.0133, +0.0256] | +0.0165 [+0.0107, +0.0223] |

Log loss de 2024/25 según haya un ascendido en su primera temporada:

| Partidos | n | Base | Elo | Dixon-Coles | Pinnacle | Promedio |
|---|---:|---:|---:|---:|---:|---:|
| Con ascendido | 284 | 1.0910 | 1.0073 | 1.0070 | 0.9669 | 0.9682 |
| Sin ascendido | 1468 | 1.0768 | 0.9853 | 0.9807 | 0.9591 | 0.9591 |

## Calibración (2024/25, cinco ligas juntas)

Todas las probabilidades (local, empate y visitante de cada partido) agrupadas en rangos de 10 %: probabilidad media contra frecuencia real. Bien calibrado = columnas parecidas.

| Rango | Elo: n / prob. / real | Dixon-Coles: n / prob. / real | Pinnacle: n / prob. / real |
|---|---:|---:|---:|
| 0%–10% | 299 / 7.1 % / 8.0 % | 163 / 7.3 % / 8.6 % | 194 / 7.6 % / 6.2 % |
| 10%–20% | 935 / 15.5 % / 19.0 % | 752 / 15.9 % / 14.5 % | 866 / 15.8 % / 14.8 % |
| 20%–30% | 1718 / 25.3 % / 26.0 % | 1941 / 25.2 % / 25.7 % | 1822 / 25.6 % / 25.0 % |
| 30%–40% | 801 / 33.8 % / 33.5 % | 909 / 34.0 % / 33.1 % | 898 / 33.8 % / 33.9 % |
| 40%–50% | 490 / 45.0 % / 45.7 % | 614 / 44.7 % / 47.1 % | 544 / 44.6 % / 46.3 % |
| 50%–60% | 384 / 54.7 % / 52.9 % | 416 / 54.6 % / 52.9 % | 434 / 54.7 % / 55.8 % |
| 60%–70% | 320 / 64.8 % / 58.1 % | 281 / 64.7 % / 63.3 % | 252 / 64.8 % / 62.7 % |
| 70%–80% | 194 / 74.5 % / 67.0 % | 134 / 74.4 % / 76.9 % | 182 / 74.0 % / 79.7 % |
| 80%–90% | 107 / 84.3 % / 81.3 % | 41 / 83.5 % / 85.4 % | 63 / 83.7 % / 87.3 % |
| 90%–100% | 8 / 92.8 % / 75.0 % | 5 / 92.0 % / 80.0 % | 1 / 92.7 % / 100.0 % |

Promedio de las probabilidades contra la frecuencia real, por liga (local / empate / visitante):

| Liga | Real | Elo | Dixon-Coles | Pinnacle |
|---|---|---|---|---|
| Premier League | 40.8 / 24.5 / 34.7 | 45.8 / 21.3 / 32.8 | 43.1 / 22.7 / 34.1 | 44.9 / 23.3 / 31.9 |
| La Liga | 44.5 / 25.5 / 30.0 | 46.3 / 25.4 / 28.3 | 44.8 / 25.0 / 30.2 | 44.7 / 26.5 / 28.8 |
| Serie A | 39.7 / 28.4 / 31.8 | 41.7 / 26.7 / 31.5 | 40.9 / 26.6 / 32.5 | 42.2 / 26.7 / 31.2 |
| Bundesliga | 38.6 / 25.5 / 35.9 | 45.9 / 23.3 / 30.8 | 44.2 / 24.5 / 31.4 | 45.5 / 23.5 / 31.0 |
| Ligue 1 | 46.7 / 20.3 / 33.0 | 42.6 / 23.4 / 34.0 | 41.7 / 25.0 / 33.3 | 44.0 / 24.6 / 31.4 |

## Conclusión

- **Ningún modelo le gana a Pinnacle.** En las cinco ligas juntas el mejor modelo (Dixon-Coles) queda +0.0246 de log loss arriba de Pinnacle al cierre (IC 95 % [+0.0160, +0.0332]).
- Contra el promedio del mercado la distancia es +0.0244 (IC [+0.0161, +0.0328]). Sin margen, el promedio y Pinnacle quedan prácticamente iguales (promedio − Pinnacle = +0.0002 en total), así que la conclusión no depende de cuál se use.
- **Más cerca del mercado: Premier League** (Dixon-Coles, +0.0119 contra Pinnacle, IC [-0.0052, +0.0288]). **Más lejos: Bundesliga** (Dixon-Coles, +0.0346, IC [+0.0138, +0.0558]). Orden de cerca a lejos: Premier League (+0.0119), Ligue 1 (+0.0206), Serie A (+0.0241), La Liga (+0.0286), Bundesliga (+0.0346).
- En 2 liga(s) el intervalo contra Pinnacle incluye 0: con ~300–380 partidos no se puede distinguir al modelo del mercado ahí, pero tampoco hay evidencia de que sea mejor.
- Elo y Dixon-Coles le ganan al modelo base en todas las ligas (total: Base 1.0791, Elo 0.9889, Dixon-Coles 0.9850).
- Elo − Dixon-Coles en total: +0.0039 de log loss; Premier League: Dixon-Coles, La Liga: Elo, Serie A: Elo, Bundesliga: Dixon-Coles, Ligue 1: Elo es el mejor de los dos por liga.
- Calibración: en el rango medio (20 %–60 %) los tres van parejos con la frecuencia real. En las probabilidades de 60 % o más, probabilidad media − frecuencia real: Elo +6.4 puntos (629 probabilidades), Dixon-Coles +0.1 puntos (461 probabilidades), Pinnacle -1.5 puntos (498 probabilidades). Positivo = el modelo se sobreconfía en sus favoritos.
- La diferencia con el mercado es esperable: los modelos solo ven marcadores de ~1–2 temporadas de la misma liga, sin lesiones, alineaciones, fichajes ni competencias europeas; el cierre de Pinnacle incorpora todo eso. Sirven como referencia independiente, no para apostar contra el mercado.

## Cómo reproducir

```powershell
.\.venv\Scripts\Activate.ps1
python run_europe.py seleccion   # 2023/24
python run_europe.py final       # 2024/25, una sola vez
```

Tiempo: selección 11.7 min, prueba final 0.5 min.
