# Modelos contra el mercado · Liga MX temporada 2024

Generado por `compare_market.py` el 2026-10-27 19:46. Apertura 2024 y Clausura 2025.

## Resumen

- **Partidos emparejados: 340 de 340** (340 en el CSV de football-data, temporada 2024/2025). Sin pareja: 0 del CSV y 0 de MySQL. Goles distintos: 0.
- **Pinnacle al cierre**: log loss 0.9606, Brier 0.5700. **Mercado promedio**: 0.9614 y 0.5703.
- **Mejor modelo propio: Elo**, log loss 0.9752: +0.0147 por partido frente a Pinnacle, IC 95 % [-0.0054, +0.0348].
- **Los tres modelos quedan por debajo del mercado; ninguno lo iguala ni lo supera.** Base y Dixon-Coles son peores con claridad (intervalo completo por encima de 0). Elo también es peor en promedio (+0.0147), y Pinnacle le gana en 92.5 % de los remuestreos; su intervalo toca 0 solo porque 340 partidos no alcanzan para descartar un empate.

## Datos y emparejamiento

- **Fuente de cuotas**: `data/MEX.csv` de football-data.co.uk, temporada `2024/2025` (2024-07-05 a 2025-05-26), que corresponde a la temporada 2024 de MySQL. Incluye fase regular, repechaje y liguilla.
- **Fecha y hora**: `notes.txt` describe `Date` como dd/mm/yy, pero el archivo trae el año con cuatro dígitos (dd/mm/yyyy). `notes.txt` **no dice la zona horaria** de `Time`. Se midió comparando con `kickoff_at` (UTC) de MySQL en los partidos emparejados; diferencia CSV − UTC por mes:

| Mes (UTC)   | CSV − UTC (partidos)                            |
|:------------|:------------------------------------------------|
| 2024-07     | +1 h (33), +0.83 h (1), +0.67 h (1), +0.9 h (1) |
| 2024-08     | +1 h (17)                                       |
| 2024-09     | +1 h (39)                                       |
| 2024-10     | +1 h (29), +0 h (6)                             |
| 2024-11     | +0 h (34)                                       |
| 2024-12     | +0 h (9)                                        |
| 2025-01     | +0 h (35)                                       |
| 2025-02     | +0 h (46)                                       |
| 2025-03     | +0 h (30), +1 h (5), -0.17 h (1)                |
| 2025-04     | +1 h (37), +0 h (1)                             |
| 2025-05     | +1 h (15)                                       |

  Es decir, las horas del CSV están en hora del Reino Unido (UTC+1 en horario de verano británico, UTC+0 en invierno). Por eso la fecha del CSV suele ser el día siguiente a la fecha local de México en los partidos nocturnos, y el emparejamiento usa una tolerancia de ±1 día.
- **Equipos**: `data/team_map.csv` traduce explícitamente los 18 nombres del CSV a `teams.id` de MySQL. El script se detiene si aparece un nombre que no esté en el mapa o si el id y el nombre no coinciden con la tabla `teams`.
- **Regla**: mismo local, mismo visitante y |fecha CSV − fecha local de México| ≤ 1 día; cada partido de MySQL se usa una sola vez. Después se verifica que los goles (tiempo regular) coincidan.
- **Predicciones de los modelos**: `reports/predictions-2024.csv` tal como lo generó `run_backtest.py` (walk-forward con los parámetros de `reports/params.json`). No se reentrenó nada.

### Partidos sin pareja o con goles distintos

Ninguno: todos los partidos del CSV encontraron su pareja en MySQL, con los mismos goles, y todos tienen predicción de los tres modelos.

## Probabilidades del mercado

Cada cuota decimal se invierte (1/cuota) y las tres se dividen entre su suma para que den 1. La suma original menos 1 es el margen de la casa.

| Referencia                     | Columnas            | Margen medio   | Margen mín.–máx.   |
|:-------------------------------|:--------------------|:---------------|:-------------------|
| Pinnacle al cierre             | PSCH, PSCD, PSCA    | 3.5 %          | 2.3 % – 6.0 %      |
| Promedio del mercado al cierre | AvgCH, AvgCD, AvgCA | 6.6 %          | 5.0 % – 8.1 %      |

El promedio del mercado mezcla muchas casas; su margen es más alto y la normalización proporcional reparte ese margen igual entre los tres resultados, lo que deja algo de sesgo hacia los no favoritos.

## Tabla comparativa

Mismos 340 partidos para las cinco fuentes. Menor es mejor en log loss y Brier. «Δ vs Pinnacle» = fuente − Pinnacle (positivo = peor que Pinnacle). El intervalo es un bootstrap pareado de 10,000 remuestreos de partidos (semilla 2024, percentiles 2.5 y 97.5).

| Fuente           |   Partidos |   Log loss |   Brier | Acierto   |   Δ log loss vs Pinnacle | IC 95 % (bootstrap)   |   Δ Brier vs Pinnacle |
|:-----------------|-----------:|-----------:|--------:|:----------|-------------------------:|:----------------------|----------------------:|
| Base             |        340 |     1.0508 |  0.6331 | 48.8 %    |                   0.0902 | [+0.0541, +0.1265]    |                0.0632 |
| Elo              |        340 |     0.9752 |  0.5778 | 53.8 %    |                   0.0147 | [-0.0054, +0.0348]    |                0.0078 |
| Dixon-Coles      |        340 |     0.9820 |  0.5834 | 53.5 %    |                   0.0214 | [+0.0029, +0.0401]    |                0.0134 |
| Pinnacle         |        340 |     0.9606 |  0.5700 | 54.1 %    |                   0.0000 | —                     |                0.0000 |
| Mercado promedio |        340 |     0.9614 |  0.5703 | 54.1 %    |                   0.0008 | [-0.0012, +0.0028]    |                0.0003 |

Referencia: decir 1/3 a todo da log loss 1.0986 y Brier 0.6667.

Diferencia de Brier contra Pinnacle con el mismo bootstrap, y qué tan seguido le gana cada fuente a Pinnacle en log loss entre los remuestreos:

| Fuente           |   Δ Brier vs Pinnacle | IC 95 %            | % de remuestreos donde la fuente gana a Pinnacle (log loss)   |
|:-----------------|----------------------:|:-------------------|:--------------------------------------------------------------|
| Base             |                0.0632 | [+0.0373, +0.0888] | 0.0 %                                                         |
| Elo              |                0.0078 | [-0.0060, +0.0219] | 7.5 %                                                         |
| Dixon-Coles      |                0.0134 | [+0.0006, +0.0263] | 1.1 %                                                         |
| Mercado promedio |                0.0003 | [-0.0010, +0.0016] | 20.9 %                                                        |

## Calibración

Las tres probabilidades de cada partido se agrupan en rangos de 10 %; en cada rango se compara la probabilidad media con la frecuencia real. Rangos con n chico son ruidosos.

### Base

| Rango   |   n | Prob. media   | Frecuencia real   | Real − prob.   |
|:--------|----:|:--------------|:------------------|:---------------|
| 20%–30% | 680 | 27.5 %        | 25.6 %            | -1.9 pts       |
| 40%–50% | 340 | 45.0 %        | 48.8 %            | +3.8 pts       |

### Elo

| Rango   |   n | Prob. media   | Frecuencia real   | Real − prob.   |
|:--------|----:|:--------------|:------------------|:---------------|
| 0%–10%  |  18 | 7.9 %         | 11.1 %            | +3.2 pts       |
| 10%–20% | 145 | 15.6 %        | 15.9 %            | +0.3 pts       |
| 20%–30% | 434 | 25.8 %        | 24.0 %            | -1.9 pts       |
| 30%–40% | 146 | 34.9 %        | 34.2 %            | -0.6 pts       |
| 40%–50% | 104 | 44.7 %        | 47.1 %            | +2.4 pts       |
| 50%–60% |  83 | 54.5 %        | 51.8 %            | -2.7 pts       |
| 60%–70% |  61 | 64.3 %        | 80.3 %            | +16.0 pts      |
| 70%–80% |  24 | 74.5 %        | 70.8 %            | -3.7 pts       |
| 80%–90% |   5 | 81.7 %        | 60.0 %            | -21.7 pts      |

### Dixon-Coles

| Rango   |   n | Prob. media   | Frecuencia real   | Real − prob.   |
|:--------|----:|:--------------|:------------------|:---------------|
| 0%–10%  |   5 | 8.6 %         | 20.0 %            | +11.4 pts      |
| 10%–20% | 107 | 16.3 %        | 12.1 %            | -4.1 pts       |
| 20%–30% | 451 | 25.6 %        | 23.7 %            | -1.9 pts       |
| 30%–40% | 181 | 34.7 %        | 32.0 %            | -2.6 pts       |
| 40%–50% | 128 | 44.7 %        | 48.4 %            | +3.8 pts       |
| 50%–60% |  92 | 54.3 %        | 62.0 %            | +7.7 pts       |
| 60%–70% |  44 | 63.6 %        | 77.3 %            | +13.7 pts      |
| 70%–80% |  12 | 72.8 %        | 66.7 %            | -6.1 pts       |

### Pinnacle

| Rango   |   n | Prob. media   | Frecuencia real   | Real − prob.   |
|:--------|----:|:--------------|:------------------|:---------------|
| 0%–10%  |  18 | 8.6 %         | 0.0 %             | -8.6 pts       |
| 10%–20% | 139 | 16.1 %        | 12.2 %            | -3.9 pts       |
| 20%–30% | 422 | 25.8 %        | 24.2 %            | -1.6 pts       |
| 30%–40% | 167 | 34.6 %        | 35.9 %            | +1.3 pts       |
| 40%–50% | 110 | 45.0 %        | 46.4 %            | +1.3 pts       |
| 50%–60% |  84 | 54.3 %        | 58.3 %            | +4.0 pts       |
| 60%–70% |  55 | 64.9 %        | 72.7 %            | +7.8 pts       |
| 70%–80% |  23 | 73.7 %        | 82.6 %            | +8.9 pts       |
| 80%–90% |   2 | 83.9 %        | 100.0 %           | +16.1 pts      |

### Mercado promedio

| Rango   |   n | Prob. media   | Frecuencia real   | Real − prob.   |
|:--------|----:|:--------------|:------------------|:---------------|
| 0%–10%  |  12 | 8.4 %         | 0.0 %             | -8.4 pts       |
| 10%–20% | 134 | 16.1 %        | 11.9 %            | -4.1 pts       |
| 20%–30% | 430 | 25.7 %        | 23.7 %            | -2.0 pts       |
| 30%–40% | 171 | 34.7 %        | 36.3 %            | +1.6 pts       |
| 40%–50% | 116 | 45.0 %        | 46.6 %            | +1.5 pts       |
| 50%–60% |  80 | 54.4 %        | 58.8 %            | +4.4 pts       |
| 60%–70% |  53 | 64.5 %        | 73.6 %            | +9.1 pts       |
| 70%–80% |  22 | 73.0 %        | 81.8 %            | +8.8 pts       |
| 80%–90% |   2 | 82.6 %        | 100.0 %           | +17.4 pts      |

## Conclusión

- Diferencia de log loss por partido contra Pinnacle: Base +0.0902, Elo +0.0147, Dixon-Coles +0.0214. El mercado promedio queda en +0.0008.
- **Los tres modelos quedan por debajo del mercado; ninguno lo iguala ni lo supera.** Base y Dixon-Coles son peores con claridad (intervalo completo por encima de 0). Elo también es peor en promedio (+0.0147), y Pinnacle le gana en 92.5 % de los remuestreos; su intervalo toca 0 solo porque 340 partidos no alcanzan para descartar un empate.
- Para dimensionarlo: del modelo Base a Pinnacle hay 0.0902 de log loss; Elo recorre 0.0756 de ese camino (84%).
- Es lo esperado: el cierre de Pinnacle incorpora alineaciones, lesiones, rotaciones y el dinero de apostadores profesionales; los modelos solo ven resultados anteriores.

## Qué significa para la etiqueta «+N pts · Gana X»

La interfaz (`analisis-dep/src/app/core/utils/edge.ts`) toma el resultado con mayor diferencia absoluta modelo − mercado, la redondea a puntos enteros y muestra «Similar al mercado» si es menor a 2 pts; desde 4 pts la resalta. Así se habría visto con Pinnacle al cierre como mercado:

| Modelo      | Similar (<2 pts)   | Moderada (2–3 pts)   | Notable (≥4 pts)   |   Mediana |pts| |
|:------------|:-------------------|:---------------------|:-------------------|----------------:|
| Base        | 3.8 %              | 8.2 %                | 87.9 %             |              13 |
| Elo         | 10.3 %             | 21.2 %               | 68.5 %             |               6 |
| Dixon-Coles | 7.1 %              | 22.6 %               | 70.3 %             |               6 |

¿Las diferencias grandes (≥4 pts) anticipaban algo? Para el resultado señalado se compara la probabilidad del modelo, la de Pinnacle y lo que pasó. El ROI es apostar 1 unidad a ese resultado con la cuota de cierre de Pinnacle cuando el modelo está arriba del mercado.

| Modelo      | Etiqueta                          |   n | Prob. modelo   | Prob. Pinnacle   | Frecuencia real   | ROI apostando a Pinnacle   | IC 95 % del ROI    |
|:------------|:----------------------------------|----:|:---------------|:-----------------|:------------------|:---------------------------|:-------------------|
| Base        | Modelo arriba del mercado, ≥4 pts | 129 | 42.3 %         | 30.6 %           | 31.0 %            | -2.1 %                     | [-27.7 %, +24.7 %] |
| Base        | Modelo abajo del mercado, ≥4 pts  | 170 | 40.7 %         | 59.5 %           | 64.7 %            | —                          | —                  |
| Elo         | Modelo arriba del mercado, ≥4 pts | 129 | 55.2 %         | 46.0 %           | 51.9 %            | +9.5 %                     | [-10.4 %, +29.6 %] |
| Elo         | Modelo abajo del mercado, ≥4 pts  | 104 | 44.0 %         | 53.2 %           | 52.9 %            | —                          | —                  |
| Dixon-Coles | Modelo arriba del mercado, ≥4 pts | 111 | 45.9 %         | 37.5 %           | 36.9 %            | -8.1 %                     | [-30.5 %, +16.1 %] |
| Dixon-Coles | Modelo abajo del mercado, ≥4 pts  | 128 | 47.6 %         | 56.7 %           | 60.9 %            | —                          | —                  |

Cómo leerlo y qué cambiar:

- Como el mercado predice mejor que los tres modelos, **una diferencia modelo − mercado no es una ventaja**: en promedio es error del modelo. La etiqueta actual («+6 pts · Gana A», resaltada desde 4 pts) sugiere que el modelo «ve algo» que el mercado no; estos datos no respaldan esa lectura.
- Con estos modelos la etiqueta se resaltaría en la mayoría de los partidos (ver «Notable» arriba), así que el resaltado tampoco separa casos especiales.
- Los ROI de la tabla tienen intervalos muy anchos (más de ±15 puntos con ~100–130 apuestas): un ROI positivo en una temporada, como el de Elo, es compatible con suerte y no compensa que Elo pierda contra Pinnacle en log loss sobre todos los partidos.
- Recomendación de texto: presentarla como **desacuerdo**, no como ventaja. Por ejemplo «Modelo +6 pts sobre el mercado · Gana A» o «El modelo ve a A 6 pts más probable que el mercado», sin colores de oportunidad ni palabras como «valor» o «ventaja».
- Si la etiqueta se mantiene, conviene usar Pinnacle al cierre (o lo más cercano al cierre) como mercado de referencia, quitar el margen igual que aquí y revisar si el umbral de 4 pts sigue teniendo sentido: con estos modelos una diferencia de 4 pts aparece con frecuencia, como muestra la tabla de niveles.
- Para afirmar que una diferencia es aprovechable haría falta un modelo con log loss igual o menor que Pinnacle sobre varias temporadas, o al menos un ROI positivo y estable en las señales, no solo en una.

El detalle partido por partido (cuotas convertidas y probabilidades de los cinco) está en `reports/market-2024-matches.csv` (no se versiona).
