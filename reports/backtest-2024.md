# Backtest walk-forward · Liga MX temporada 2024

Generado por `run_backtest.py` el 2026-10-25 22:11.

## Resumen

- **Mejor modelo: Elo**, con log loss 0.9752 y Brier 0.5778 en 340 partidos de la temporada 2024 (Apertura 2024 y Clausura 2025).
- Frente al modelo Base mejora el log loss en 0.0756 (7.2% menos) y el Brier en 0.0554 (8.7% menos).
- Frente a Dixon-Coles la ventaja es de 0.0068 en log loss por partido, pequeña y no concluyente con 340 partidos (el intervalo de 95 % incluye 0).
- Resultados reales en 2024: local 48.8 %, empate 23.8 %, visitante 27.4 %.
- En la temporada 2023 (usada para elegir parámetros) el log loss fue Dixon-Coles 1.0206 y Elo 1.0273. Que el ganador cambie de una temporada a otra confirma que Elo y Dixon-Coles rinden prácticamente igual en 1X2. Dixon-Coles da además goles esperados, más de 2.5 goles, ambos anotan y marcadores probables.

## Cómo se hizo

- **Datos**: 1022 partidos terminados de Liga MX (estado FT, AET o PEN) de las temporadas 2022–2024, leídos de MySQL en modo solo lectura. El resultado se toma del marcador del tiempo regular (`fulltime_*`): un partido decidido en prórroga o penales cuenta con el marcador al minuto 90.
- **Walk-forward**: se recorren los partidos de 2024 en orden (2024-07-05 a 2025-05-25). Antes de cada día con partidos, cada modelo se reentrena solo con los partidos de días anteriores y predice los de ese día. Es igual o más estricto que avanzar jornada por jornada (los partidos de un mismo día nunca se ven entre sí y los partidos reprogramados se predicen con la información de su fecha real).
- **Temporadas**: 2022 solo es historial inicial. 2023 se usó para elegir los parámetros de Elo y Dixon-Coles (búsqueda en rejilla con el mismo walk-forward, criterio: menor log loss). 2024 se evaluó con esos parámetros fijos, así que es una prueba fuera de muestra. El historial crece: el primer día de 2024 se predice con 682 partidos previos y el último con 1,021.

## Tabla comparativa

| Modelo      |   Partidos |   Log loss |   Brier | Acierto (máx. prob.)   |   Log loss vs Base |   Brier vs Base |
|:------------|-----------:|-----------:|--------:|:-----------------------|-------------------:|----------------:|
| Base        |        340 |     1.0508 |  0.6331 | 48.8 %                 |             0.0000 |          0.0000 |
| Elo         |        340 |     0.9752 |  0.5778 | 53.8 %                 |            -0.0756 |         -0.0554 |
| Dixon-Coles |        340 |     0.9820 |  0.5834 | 53.5 %                 |            -0.0688 |         -0.0497 |

Referencia: un modelo que siempre dice 1/3 a cada resultado tiene log loss 1.0986 y Brier 0.6667. En ambas métricas **menor es mejor**. Las columnas «vs Base» son la diferencia contra el modelo Base (negativo = mejor que Base).

### ¿Las diferencias son reales o suerte?

Diferencia media por partido entre dos modelos sobre los mismos partidos, con intervalo de confianza de 95 % (media ± 1.96 errores estándar). Negativo = el primer modelo es mejor. Si el intervalo incluye 0, con esta cantidad de partidos no se puede afirmar que uno sea mejor que el otro.

| Comparación        | Métrica   |   Diferencia media |   IC 95 % inferior |   IC 95 % superior | ¿Clara?                     |
|:-------------------|:----------|-------------------:|-------------------:|-------------------:|:----------------------------|
| Dixon-Coles − Elo  | Log loss  |             0.0068 |            -0.0054 |             0.0189 | no (el intervalo incluye 0) |
| Dixon-Coles − Elo  | Brier     |             0.0056 |            -0.0026 |             0.0138 | no (el intervalo incluye 0) |
| Dixon-Coles − Base | Log loss  |            -0.0688 |            -0.1006 |            -0.0370 | sí                          |
| Dixon-Coles − Base | Brier     |            -0.0497 |            -0.0720 |            -0.0275 | sí                          |
| Elo − Base         | Log loss  |            -0.0756 |            -0.1151 |            -0.0360 | sí                          |
| Elo − Base         | Brier     |            -0.0554 |            -0.0828 |            -0.0280 | sí                          |

## Qué significan los números

- **Log loss** (pérdida logarítmica): para cada partido se toma la probabilidad que el modelo le dio al resultado que ocurrió y se calcula −ln(p). Si el modelo dio 50 % al resultado real, suma 0.69; si dio 20 %, suma 1.61. Castiga fuerte las predicciones muy seguras que fallan. Es el promedio sobre todos los partidos.
- **Brier score**: suma de los errores al cuadrado entre las tres probabilidades y lo que pasó (1 para el resultado real, 0 para los otros dos). Va de 0 (perfecto) a 2 (seguro y equivocado). Castiga menos que el log loss los errores grandes.
- **Acierto**: porcentaje de partidos donde el resultado con mayor probabilidad fue el que ocurrió. Es fácil de entender pero ignora qué tan seguras eran las probabilidades; por eso no se usa para elegir modelos.
- **Escala de las diferencias**: el fútbol tiene mucho azar, así que ningún modelo baja mucho de 1. Las mejoras se ven pequeñas en números absolutos: pasar del Base a un modelo que conoce el nivel de cada equipo vale unas pocas centésimas de log loss, y eso ya es una mejora grande. Por eso se reporta también el intervalo de confianza de cada diferencia.

## Calibración

Cada partido aporta tres probabilidades (local, empate, visitante). Se agrupan todas en rangos de 10 % y en cada rango se compara la probabilidad media que dio el modelo con la frecuencia con que ese resultado ocurrió. Un modelo bien calibrado tiene ambas columnas parecidas: de todas las veces que dijo «40 %», el resultado debería pasar cerca de 40 % de las veces. Rangos con pocos casos (n chico) son ruidosos: con 30 casos, una diferencia de ±15 puntos puede ser solo azar.

### Base

| Rango   |   n | Prob. media del modelo   | Frecuencia real   | Real − modelo   |
|:--------|----:|:-------------------------|:------------------|:----------------|
| 20%–30% | 680 | 27.5 %                   | 25.6 %            | -1.9 pts        |
| 40%–50% | 340 | 45.0 %                   | 48.8 %            | +3.8 pts        |

### Elo

| Rango   |   n | Prob. media del modelo   | Frecuencia real   | Real − modelo   |
|:--------|----:|:-------------------------|:------------------|:----------------|
| 0%–10%  |  18 | 7.9 %                    | 11.1 %            | +3.2 pts        |
| 10%–20% | 145 | 15.6 %                   | 15.9 %            | +0.3 pts        |
| 20%–30% | 434 | 25.8 %                   | 24.0 %            | -1.9 pts        |
| 30%–40% | 146 | 34.9 %                   | 34.2 %            | -0.6 pts        |
| 40%–50% | 104 | 44.7 %                   | 47.1 %            | +2.4 pts        |
| 50%–60% |  83 | 54.5 %                   | 51.8 %            | -2.7 pts        |
| 60%–70% |  61 | 64.3 %                   | 80.3 %            | +16.0 pts       |
| 70%–80% |  24 | 74.5 %                   | 70.8 %            | -3.7 pts        |
| 80%–90% |   5 | 81.7 %                   | 60.0 %            | -21.7 pts       |

### Dixon-Coles

| Rango   |   n | Prob. media del modelo   | Frecuencia real   | Real − modelo   |
|:--------|----:|:-------------------------|:------------------|:----------------|
| 0%–10%  |   5 | 8.6 %                    | 20.0 %            | +11.4 pts       |
| 10%–20% | 107 | 16.3 %                   | 12.1 %            | -4.1 pts        |
| 20%–30% | 451 | 25.6 %                   | 23.7 %            | -1.9 pts        |
| 30%–40% | 181 | 34.7 %                   | 32.0 %            | -2.6 pts        |
| 40%–50% | 128 | 44.7 %                   | 48.4 %            | +3.8 pts        |
| 50%–60% |  92 | 54.3 %                   | 62.0 %            | +7.7 pts        |
| 60%–70% |  44 | 63.6 %                   | 77.3 %            | +13.7 pts       |
| 70%–80% |  12 | 72.8 %                   | 66.7 %            | -6.1 pts        |

Cómo leerla: el modelo Base da casi la misma probabilidad a todos los partidos (las frecuencias históricas), por eso ocupa muy pocos rangos. Elo y Dixon-Coles reparten sus probabilidades en más rangos porque distinguen equipos. Si en los rangos altos (50 % o más) la frecuencia real queda por encima de la probabilidad, el modelo es demasiado prudente con los favoritos; si queda por debajo, es demasiado confiado.

## Por torneo y fase

| Modelo      | Torneo   | Fase                 |   Partidos |   Log loss |   Brier |
|:------------|:---------|:---------------------|-----------:|-----------:|--------:|
| Base        | Apertura | Liguilla y repechaje |         17 |     1.0316 |  0.6194 |
| Dixon-Coles | Apertura | Liguilla y repechaje |         17 |     1.0470 |  0.6296 |
| Elo         | Apertura | Liguilla y repechaje |         17 |     1.0676 |  0.6421 |
| Elo         | Apertura | Fase regular         |        153 |     0.9751 |  0.5773 |
| Dixon-Coles | Apertura | Fase regular         |        153 |     0.9894 |  0.5868 |
| Base        | Apertura | Fase regular         |        153 |     1.0550 |  0.6360 |
| Elo         | Clausura | Liguilla y repechaje |         17 |     0.9802 |  0.5827 |
| Dixon-Coles | Clausura | Liguilla y repechaje |         17 |     1.0099 |  0.6045 |
| Base        | Clausura | Liguilla y repechaje |         17 |     1.0403 |  0.6237 |
| Dixon-Coles | Clausura | Fase regular         |        153 |     0.9643 |  0.5725 |
| Elo         | Clausura | Fase regular         |        153 |     0.9646 |  0.5706 |
| Base        | Clausura | Fase regular         |        153 |     1.0499 |  0.6329 |

La liguilla y el repechaje tienen pocos partidos, así que sus números varían mucho; sirven como referencia, no para sacar conclusiones.

## Otras salidas de Dixon-Coles

Además de local/empate/visitante, Dixon-Coles da probabilidades de más de 2.5 goles y de que ambos equipos anoten. Se comparan con la frecuencia histórica de cada evento (calculada solo con partidos anteriores).

| Mercado          | Frecuencia real   | Prob. media DC   |   Brier DC |   Brier frecuencia histórica |   Log loss DC |   Log loss frecuencia histórica |
|:-----------------|:------------------|:-----------------|-----------:|-----------------------------:|--------------:|--------------------------------:|
| Más de 2.5 goles | 54.7 %            | 52.7 %           |     0.2424 |                       0.2481 |        0.6777 |                          0.6893 |
| Ambos anotan     | 54.7 %            | 54.5 %           |     0.2456 |                       0.2486 |        0.6843 |                          0.6904 |

Goles esperados: sesgo medio (esperados − reales) de -0.00 para el local y +0.06 para el visitante; error absoluto medio del local 0.93 goles (alto por naturaleza: los goles de un partido son muy aleatorios aunque el promedio sea correcto).

## Parámetros elegidos

### Elo

- **K = 15**: cuántos puntos se mueven tras cada partido (multiplicado por 1.5 si se gana por 2 goles y por (11 + diferencia)/8 si se gana por 3 o más). Un K alto reacciona rápido a la forma pero es ruidoso.
- **Ventaja de local = 20 puntos**: se suman al local al calcular su resultado esperado. Entre equipos iguales, el local tiene una puntuación esperada de 53%. Este valor solo afecta cuánto se mueven los ratings; la ventaja de local en las probabilidades finales la aprende el logit ordenado (por eso la búsqueda casi no distingue entre 20 y 100 puntos: cambia el log loss en menos de 0.001).
- **Regresión entre temporadas = 25%**: al iniciar cada temporada los ratings se acercan esa fracción hacia 1500, porque los planteles cambian.
- **Rating inicial 1500** (solo fija la escala). Para convertir la diferencia de ratings en tres probabilidades se ajusta un logit ordenado con los partidos anteriores: así la tasa de empates sale de los datos.

### Dixon-Coles

- **ξ = 0.002 por día** (vida media de 347 días: un partido de hace 347 días pesa la mitad que uno de ayer).
- **Penalización L2 = 10**: encoge las fuerzas de ataque y defensa hacia el promedio para que pocos partidos no produzcan valores extremos.
- La ventaja de local y ρ (corrección de marcadores bajos) se estiman en cada reentrenamiento junto con las fuerzas de cada equipo.

### Búsqueda en la temporada 2023 (5 mejores combinaciones)

|       k |   home_advantage |   season_regression |   log_loss |   brier |   accuracy |
|--------:|-----------------:|--------------------:|-----------:|--------:|-----------:|
| 15.0000 |          20.0000 |              0.2500 |     1.0273 |  0.6166 |     0.4882 |
| 15.0000 |          40.0000 |              0.2500 |     1.0275 |  0.6167 |     0.4882 |
| 20.0000 |          20.0000 |              0.2500 |     1.0275 |  0.6165 |     0.4794 |
| 10.0000 |          20.0000 |              0.2500 |     1.0276 |  0.6170 |     0.4824 |
| 10.0000 |          40.0000 |              0.2500 |     1.0277 |  0.6171 |     0.4853 |

|     xi |   ridge |   log_loss |   brier |   accuracy |
|-------:|--------:|-----------:|--------:|-----------:|
| 0.0020 | 10.0000 |     1.0206 |  0.6119 |     0.4941 |
| 0.0030 | 10.0000 |     1.0206 |  0.6119 |     0.4824 |
| 0.0030 |  5.0000 |     1.0209 |  0.6122 |     0.4882 |
| 0.0020 |  5.0000 |     1.0209 |  0.6123 |     0.4912 |
| 0.0010 | 10.0000 |     1.0210 |  0.6123 |     0.4941 |

Las predicciones partido por partido están en `reports/predictions-2024.csv` (no se versiona).
