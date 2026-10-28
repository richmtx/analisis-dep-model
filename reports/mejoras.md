# Mejoras del modelo · Liga MX

Generado por `run_evaluation.py`. Selección: 2026-10-27 21:57 · evaluación final de 2024: 2026-10-27 22:32.

## Resumen

- **Decisión: el servicio se queda con los modelos actuales (versión 1).** El modelo nuevo ganó en las temporadas de selección pero perdió contra los actuales en la prueba final de 2024, así que no cumple la condición para reemplazarlos. `reports/params.json` sigue siendo el de la versión 1 y `model_version` no cambia; lo elegido queda en `reports/params-v2.json`.
- **Modelo elegido en selección: ensamble 45% Elo + 55% Dixon-Coles** (`v2-ens0.45_elo-k3-ha50-r0-n50-th2x0-ph_dc-xi0.0015-l10-n0.1-th100-ph_h2012_s2016-2023`). Todo se eligió con las temporadas 2016/2017 a 2023/2024; la temporada 2024/2025 se evaluó una sola vez al final.
- En los 2,643 partidos de selección el modelo principal tiene log loss 1.0320 (Elo 1.0339, Dixon-Coles 1.0335, Base 1.0724). En los 2,627 con cuota, Pinnacle al cierre tiene 1.0227: el modelo queda +0.0099 por partido, IC 95 % [+0.0033, +0.0163].
- **Prueba final 2024/2025** (340 partidos): principal 0.9963, Pinnacle 0.9606 → +0.0357 por partido, IC 95 % [+0.0144, +0.0563] (peor (IC > 0)).
- Contra los modelos actuales en 2024: +0.0210 vs Elo v1 (IC [+0.0019, +0.0402]) y +0.0143 vs Dixon-Coles v1 (IC [+0.0018, +0.0270]). Negativo = el nuevo es mejor.
- Se quedaron: ventaja de local por equipo (Elo), ventaja de local por equipo (Dixon-Coles), liguilla distinta de fase regular (Elo), liguilla distinta de fase regular (Dixon-Coles); ensamble. Se descartaron: ninguna; recalibración.

## Reglas de la evaluación

- **La temporada 2024/2025 (Apertura 2024 + Clausura 2025) es la prueba final.** El paso `seleccion` quita esos partidos del historial antes de empezar, así que ningún parámetro, mejora, peso o recalibración pudo verlos. El paso `final` solo lee `reports/params-v2.json` ya congelado y no elige nada.
- **Rejillas**: la primera búsqueda dejó varios parámetros de Elo en el borde de la rejilla (K = 10, el mínimo; ventaja de local y K de la ventaja por equipo en el máximo). Se amplió la rejilla y se repitió toda la selección dos veces, siempre sin 2024. K terminó en 3, otra vez el mínimo, pero ya en una meseta: K = 3 y K = 4 difieren en 0.000003 de log loss.
- **Walk-forward por día** sobre 2016/2017–2023/2024 (8 temporadas): antes de cada día con partidos, cada modelo se reajusta solo con partidos de días anteriores (fecha local de México; el mismo día queda fuera) y predice los de ese día. 2012/2013–2015/2016 solo son historial inicial.
- **Criterio**: log loss total de los partidos de selección (todos juntos). Las diferencias entre modelos se miden partido por partido con un bootstrap pareado de 10,000 remuestreos (IC 95 %).
- **Una mejora se queda solo si baja el log loss de selección** contra el modelo sin ella. La recalibración se exige fuera de muestra: se ajusta con temporadas anteriores y se mide en la siguiente.

## Historial

| Temporada   | Fuente   |   Partidos |   Liguilla y repechaje | Desde      | Hasta      | Uso            |
|:------------|:---------|-----------:|-----------------------:|:-----------|:-----------|:---------------|
| 2012/2013   | MEX.csv  |        334 |                     28 | 2012-07-20 | 2013-05-26 | solo historial |
| 2013/2014   | MEX.csv  |        334 |                     28 | 2013-07-19 | 2014-05-18 | solo historial |
| 2014/2015   | MEX.csv  |        334 |                     28 | 2014-07-18 | 2015-05-31 | solo historial |
| 2015/2016   | MEX.csv  |        334 |                     28 | 2015-07-24 | 2016-05-29 | solo historial |
| 2016/2017   | MEX.csv  |        334 |                     28 | 2016-07-15 | 2017-05-28 | selección      |
| 2017/2018   | MEX.csv  |        334 |                     28 | 2017-07-21 | 2018-05-20 | selección      |
| 2018/2019   | MEX.csv  |        334 |                     28 | 2018-07-20 | 2019-05-26 | selección      |
| 2019/2020   | MEX.csv  |        275 |                     14 | 2019-07-19 | 2020-03-15 | selección      |
| 2020/2021   | MEX.csv  |        342 |                     36 | 2020-07-24 | 2021-05-30 | selección      |
| 2021/2022   | MEX.csv  |        342 |                     36 | 2021-07-22 | 2022-05-29 | selección      |
| 2022/2023   | MySQL    |        342 |                     36 | 2022-07-01 | 2023-05-28 | selección      |
| 2023/2024   | MySQL    |        340 |                     34 | 2023-06-30 | 2024-05-26 | selección      |

2024/2025 (MySQL, 340 partidos) es la prueba final y no está en esta tabla.

- **Sin duplicados**: del CSV solo entran temporadas anteriores a la primera de MySQL (2022) y con fecha anterior al primer partido de MySQL. Desde 2022/2023 la fuente es MySQL.
- **Equipos históricos**: Chiapas, Monarcas, Veracruz, Lobos BUAP, Dorados de Sinaloa, Leones Negros y Atlante tienen en `data/team_map.csv` un id propio ≥ 900000 (no existe en MySQL; se valida al cargar). No se fusionan con los equipos que heredaron su lugar (Monarcas ≠ Mazatlán, Lobos BUAP ≠ Juárez). También «Atl. San Luis» de 2012/2013, que en el CSV es el San Luis FC desaparecido en 2013, tiene id histórico propio solo para esa temporada; desde 2019/2020 es el Atlético San Luis de MySQL.
- **Marcador de 90 minutos**: en 2022–2024 el CSV coincide con `fulltime_*` de MySQL salvo en la final del Clausura 2023, donde el CSV trae la prórroga (2-3; a los 90' fue 2-2). Para el historial anterior se revisaron las seis finales de 2012–2022 que tuvieron prórroga (C2013, C2014, A2015, A2016, A2019, A2021): el CSV trae el marcador de los 90' en todas (p. ej. Pumas 3-0 Tigres en A2015, que terminó 4-1 en prórroga), así que no hubo que corregir nada.
- **Fecha**: la hora del CSV está en hora del Reino Unido; se convierte a la de la Ciudad de México y su fecha es la del corte. En 2022–2024, donde hay ambas fuentes, esa fecha coincide con la de MySQL en 1,015 de 1,022 partidos; los 7 restantes son errores de ±1 día de la hora del propio CSV. En el historial del CSV se espera una tasa parecida (≈0.7 %): en esos partidos el corte puede quedar un día corrido, un ruido mínimo que no afecta 2022 en adelante (ahí la fecha es la de MySQL).
- **Fase**: MySQL la trae en `round`. En el CSV se infiere: cada equipo juega n_equipos − 1 partidos de fase regular por torneo; los siguientes son liguilla o repechaje. La regla reproduce `round` en los 1,022 partidos de MySQL de 2022–2024 sin un solo error.

## Cómo arranca un equipo que aparece por primera vez

Los equipos de la primera temporada del historial (2012/2013) arrancan en el promedio. Un equipo que aparece después (ascendido o franquicia nueva: Veracruz 2013, Leones Negros 2014, Dorados 2015, Necaxa 2016, Lobos BUAP 2017, Juárez y Atlético San Luis 2019, Mazatlán 2020) arranca por debajo del promedio y **no hereda** el rating del equipo cuyo lugar ocupa. Cuánto por debajo se eligió en las temporadas de selección:

- **Elo**: arranca con 1500 − 50 = 1450 puntos. Después se mueve como cualquier otro equipo (y regresa hacia 1500 al inicio de cada temporada).

|   Puntos por debajo de 1500 |   Mejor log loss de selección |
|----------------------------:|------------------------------:|
|                     0.00000 |                       1.03758 |
|                    50.00000 |                       1.03610 |
|                   100.00000 |                       1.03648 |
|                   150.00000 |                       1.03752 |
|                   200.00000 |                       1.03870 |

  Elegido contra arrancar en 1500: -0.00150 por partido, IC [-0.00445, +0.00142].

- **Dixon-Coles**: su ataque se encoge hacia −0.1 y su defensa hacia +0.1 (en escala log de goles) en lugar de 0, y ese prior se desvanece linealmente en sus primeros 34 partidos. Un equipo nuevo sin partidos se predice con esos valores.

|   Prior δ |   Mejor log loss de selección |
|----------:|------------------------------:|
|   0.00000 |                       1.03526 |
|   0.10000 |                       1.03521 |
|   0.20000 |                       1.03528 |
|   0.30000 |                       1.03548 |

  Elegido contra δ = 0: -0.00005 por partido, IC [-0.00049, +0.00037].

El efecto en el log loss total es pequeño porque los equipos nuevos son pocos y solo pesan en sus primeros partidos.

## Modelos base con el historial largo

- **Elo**: K = 3, ventaja de local = 50 puntos, regresión entre temporadas = 0%, equipos nuevos −50.
- **Dixon-Coles**: ξ = 0.0015 por día (vida media 462 días), L2 = 10, prior de equipos nuevos δ = 0.1.

Elo, 5 mejores combinaciones (ventaja de local fija en 20 durante la búsqueda):

|   home_advantage |   k |   season_regression |   newcomer_offset |   log_loss |
|-----------------:|----:|--------------------:|------------------:|-----------:|
|               20 |   3 |                0    |                50 |     1.0361 |
|               20 |   4 |                0    |                50 |     1.0361 |
|               20 |   5 |                0    |                50 |     1.0362 |
|               20 |   4 |                0.15 |                50 |     1.0364 |
|               20 |   3 |                0.15 |                50 |     1.0365 |

Ventaja de local de Elo con lo demás fijo (casi no importa: la ventaja en las probabilidades la aprende el logit ordenado):

|   home_advantage |   log_loss |
|-----------------:|-----------:|
|          0.00000 |    1.03611 |
|         20.00000 |    1.03610 |
|         50.00000 |    1.03608 |
|        100.00000 |    1.03609 |
|        150.00000 |    1.03614 |
|        200.00000 |    1.03624 |

Dixon-Coles, 5 mejores combinaciones:

|     xi |   ridge |   newcomer_prior |   log_loss |
|-------:|--------:|-----------------:|-----------:|
| 0.0015 |      10 |              0.1 |     1.0352 |
| 0.0015 |      10 |              0   |     1.0353 |
| 0.0015 |      10 |              0.2 |     1.0353 |
| 0.0015 |      20 |              0.1 |     1.0353 |
| 0.001  |      10 |              0.1 |     1.0353 |

## Mejoras probadas

Cada mejora se probó por separado, agregada al modelo base de su familia con los demás parámetros fijos. Δ = log loss con la mejora − sin ella (negativo = mejora). «Temporadas» = en cuántas de las 8 temporadas de selección bajó el log loss.

| Modelo      | Mejora                            | Parámetros                                |   Sin mejora |   Con mejora |        Δ | IC 95 %              | Temporadas   | ¿Se queda?   |
|:------------|:----------------------------------|:------------------------------------------|-------------:|-------------:|---------:|:---------------------|:-------------|:-------------|
| Elo         | Ventaja de local por equipo       | team_home_k = 2, team_home_regression = 0 |      1.03608 |      1.03397 | -0.00211 | [-0.00461, +0.00036] | 6/8          | sí           |
| Dixon-Coles | Ventaja de local por equipo       | team_home_ridge = 100                     |      1.03521 |      1.03347 | -0.00174 | [-0.00417, +0.00067] | 6/8          | sí           |
| Elo         | Liguilla distinta de fase regular | use_phase                                 |      1.03608 |      1.03608 | -0.00001 | [-0.00101, +0.00105] | 4/8          | sí           |
| Dixon-Coles | Liguilla distinta de fase regular | use_phase                                 |      1.03521 |      1.03519 | -0.00002 | [-0.00107, +0.00109] | 2/8          | sí           |

- Elo con ambas mejoras juntas: log loss 1.03392; contra la mejor sola -0.00005 (IC [-0.00110, +0.00104]). Se quedan las dos.
- Dixon-Coles con ambas mejoras juntas: log loss 1.03347; contra la mejor sola -0.00001 (IC [-0.00110, +0.00115]). Se quedan las dos.

### Ventaja de local por equipo

Cada equipo tiene un ajuste h (cuánto mejor rinde de local que de visitante) que se suma a la ventaja promedio de la liga; en un partido cuenta (h_local + h_visitante) / 2. El encogimiento hacia el promedio es explícito: en Dixon-Coles con una penalización L2 sobre h (más alta = más cerca de 0); en Elo con un K chico para h y una regresión de h hacia 0 al inicio de cada temporada.

Elo:

|   team_home_k |   team_home_regression |   log_loss |
|--------------:|-----------------------:|-----------:|
|       1.00000 |                0.00000 |    1.03444 |
|       1.00000 |                0.10000 |    1.03484 |
|       1.00000 |                0.25000 |    1.03527 |
|       1.00000 |                0.50000 |    1.03563 |
|       1.00000 |                1.00000 |    1.03586 |
|       2.00000 |                0.00000 |    1.03397 |
|       2.00000 |                0.10000 |    1.03425 |
|       2.00000 |                0.25000 |    1.03476 |
|       2.00000 |                0.50000 |    1.03529 |
|       2.00000 |                1.00000 |    1.03570 |
|       4.00000 |                0.00000 |    1.03446 |
|       4.00000 |                0.10000 |    1.03417 |
|       4.00000 |                0.25000 |    1.03441 |
|       4.00000 |                0.50000 |    1.03492 |
|       4.00000 |                1.00000 |    1.03550 |
|       8.00000 |                0.00000 |    1.03669 |
|       8.00000 |                0.10000 |    1.03567 |
|       8.00000 |                0.25000 |    1.03512 |
|       8.00000 |                0.50000 |    1.03507 |
|       8.00000 |                1.00000 |    1.03562 |
|      12.00000 |                0.00000 |    1.03887 |
|      12.00000 |                0.10000 |    1.03764 |
|      12.00000 |                0.25000 |    1.03660 |
|      12.00000 |                0.50000 |    1.03595 |
|      12.00000 |                1.00000 |    1.03628 |
|      16.00000 |                0.00000 |    1.04076 |
|      16.00000 |                0.10000 |    1.03952 |
|      16.00000 |                0.25000 |    1.03826 |
|      16.00000 |                0.50000 |    1.03722 |
|      16.00000 |                1.00000 |    1.03732 |
|      24.00000 |                0.00000 |    1.04379 |
|      24.00000 |                0.10000 |    1.04271 |
|      24.00000 |                0.25000 |    1.04143 |
|      24.00000 |                0.50000 |    1.04010 |
|      24.00000 |                1.00000 |    1.03996 |

(Sin la mejora: 1.03608.)

Dixon-Coles:

|   team_home_ridge |   log_loss |
|------------------:|-----------:|
|           2.00000 |    1.03877 |
|           5.00000 |    1.03751 |
|          10.00000 |    1.03643 |
|          20.00000 |    1.03528 |
|          50.00000 |    1.03394 |
|         100.00000 |    1.03347 |
|         200.00000 |    1.03359 |

(Sin la mejora: 1.03521.)

### Fase regular contra liguilla

Primero se revisó si los modelos base fallan distinto en liguilla y repechaje: frecuencia real menos probabilidad media predicha, por fase, en las temporadas de selección (IC por bootstrap):

Elo:

| Fase                 |   Partidos |   Log loss | Local: real − pred.   | Empate: real − pred.   | Visitante: real − pred.   |
|:---------------------|-----------:|-----------:|:----------------------|:-----------------------|:--------------------------|
| Fase regular         |       2403 |     1.0340 | -0.4 pts [-2.4, +1.5] | -0.2 pts [-1.9, +1.6]  | +0.6 pts [-1.1, +2.3]     |
| Liguilla y repechaje |        240 |     1.0573 | +2.5 pts [-3.8, +8.8] | +2.1 pts [-3.5, +7.9]  | -4.6 pts [-9.8, +0.8]     |

Dixon-Coles:

| Fase                 |   Partidos |   Log loss | Local: real − pred.   | Empate: real − pred.   | Visitante: real − pred.   |
|:---------------------|-----------:|-----------:|:----------------------|:-----------------------|:--------------------------|
| Fase regular         |       2403 |     1.0344 | -0.4 pts [-2.3, +1.5] | +0.5 pts [-1.2, +2.3]  | -0.1 pts [-1.9, +1.6]     |
| Liguilla y repechaje |        240 |     1.0433 | +3.1 pts [-3.1, +9.3] | +2.4 pts [-3.3, +8.2]  | -5.5 pts [-10.6, -0.1]    |

Con ~240 partidos de liguilla los intervalos son anchos. Aun así se probó la mejora: Elo aprende en su logit ordenado un desplazamiento hacia el local y un cambio en la tasa de empates para liguilla; Dixon-Coles, otra ventaja de local y otro nivel de goles. La tabla de mejoras muestra el resultado.

### Ensamble Elo + Dixon-Coles

p = w · p_Elo + (1 − w) · p_DC para local, empate y visitante, con los Elo y Dixon-Coles finales (con las mejoras que se quedaron). w se eligió en las temporadas de selección:

|   w (peso de Elo) |   Log loss |
|------------------:|-----------:|
|           0.00000 |    1.03347 |
|           0.20000 |    1.03251 |
|           0.40000 |    1.03208 |
|           0.45000 |    1.03205 |
|           0.50000 |    1.03205 |
|           0.60000 |    1.03216 |
|           0.80000 |    1.03277 |
|           1.00000 |    1.03392 |

- Elegido **w = 0.45**. Contra el mejor modelo solo (Dixon-Coles): -0.00142, IC [-0.00340, +0.00057], mejor en 6/8 temporadas. Se queda.
- Verificación fuera de muestra (el peso de cada temporada se elige solo con las anteriores, 2017/2018–2023/2024): -0.00135 contra el mejor modelo solo, IC [-0.00303, +0.00038].

| Temporada   |   w elegido con anteriores |   Ensamble |    Elo |   Dixon-Coles |
|:------------|---------------------------:|-----------:|-------:|--------------:|
| 2017/2018   |                     0.1000 |     1.0465 | 1.0489 |        1.0468 |
| 2018/2019   |                     0.2000 |     0.9898 | 0.9874 |        0.9913 |
| 2019/2020   |                     0.4000 |     1.0513 | 1.0532 |        1.0524 |
| 2020/2021   |                     0.4000 |     0.9999 | 1.0007 |        1.0022 |
| 2021/2022   |                     0.4500 |     1.0762 | 1.0831 |        1.0739 |
| 2022/2023   |                     0.3500 |     1.0245 | 1.0205 |        1.0294 |
| 2023/2024   |                     0.4500 |     1.0163 | 1.0190 |        1.0180 |

### Recalibración

p'_k ∝ exp(a · ln p_k + b_k): a < 1 suaviza, a > 1 hace las probabilidades más extremas, b_k mueve un resultado. Fuera de muestra: para cada temporada desde 2018/2019 se ajusta con las anteriores (con el peso del ensamble también elegido solo con las anteriores) y se mide en ella.

| Temporada   |      a |   b_home |   b_draw |   Recalibrado |   Sin recalibrar |
|:------------|-------:|---------:|---------:|--------------:|-----------------:|
| 2018/2019   | 1.3667 |  -0.1501 |   0.1371 |        0.9851 |           0.9898 |
| 2019/2020   | 1.4745 |  -0.1477 |   0.0857 |        1.0730 |           1.0513 |
| 2020/2021   | 1.1511 |  -0.0820 |  -0.0201 |        0.9987 |           0.9999 |
| 2021/2022   | 1.1726 |  -0.0595 |   0.0052 |        1.0825 |           1.0762 |
| 2022/2023   | 1.0579 |  -0.0464 |   0.0126 |        1.0236 |           1.0245 |
| 2023/2024   | 1.0812 |  -0.0555 |   0.0261 |        1.0166 |           1.0163 |

Recalibrado − sin recalibrar: +0.00299, IC [-0.00003, +0.00619], mejor en 3/6 temporadas. **Se descarta**: fuera de muestra no mejora, así que las probabilidades del ensamble ya están bien calibradas para lo que la recalibración puede corregir.

## Resultados por temporada (selección)

Log loss del walk-forward en todos los partidos de cada temporada. «Principal» es el modelo elegido con los parámetros finales; como esos parámetros se eligieron con estas mismas temporadas, estos números son algo optimistas (la prueba limpia es 2024).

| Temporada   |   Partidos |   Base |    Elo |   Dixon-Coles |   Principal |
|:------------|-----------:|-------:|-------:|--------------:|------------:|
| 2016/2017   |        334 | 1.0716 | 1.0623 |        1.0573 |      1.0581 |
| 2017/2018   |        334 | 1.0824 | 1.0489 |        1.0468 |      1.0465 |
| 2018/2019   |        334 | 1.0578 | 0.9874 |        0.9913 |      0.9884 |
| 2019/2020   |        275 | 1.0730 | 1.0532 |        1.0524 |      1.0513 |
| 2020/2021   |        342 | 1.0546 | 1.0007 |        1.0022 |      0.9998 |
| 2021/2022   |        342 | 1.0928 | 1.0831 |        1.0739 |      1.0762 |
| 2022/2023   |        342 | 1.0789 | 1.0205 |        1.0294 |      1.0234 |
| 2023/2024   |        340 | 1.0683 | 1.0190 |        1.0180 |      1.0163 |
| Total       |       2643 | 1.0724 | 1.0339 |        1.0335 |      1.0320 |

### Contra Pinnacle al cierre

Solo partidos con cuota de cierre de Pinnacle (cuotas sin margen: 1/cuota normalizado). Δ = modelo − Pinnacle por partido (positivo = peor que Pinnacle), IC 95 % por bootstrap pareado.

| Temporada   |   Con cuota |   Pinnacle |   Principal |   Δ Principal | IC 95 %            |   Δ Elo |   Δ Dixon-Coles |   Δ Base |
|:------------|------------:|-----------:|------------:|--------------:|:-------------------|--------:|----------------:|---------:|
| 2016/2017   |         331 |     1.0541 |      1.0611 |        0.0070 | [-0.0099, +0.0233] |  0.0114 |          0.0061 |   0.0197 |
| 2017/2018   |         333 |     1.0396 |      1.0467 |        0.0072 | [-0.0082, +0.0225] |  0.0093 |          0.0077 |   0.0422 |
| 2018/2019   |         332 |     0.9817 |      0.9892 |        0.0076 | [-0.0051, +0.0203] |  0.0068 |          0.0103 |   0.0762 |
| 2019/2020   |         270 |     1.0438 |      1.0555 |        0.0118 | [-0.0071, +0.0302] |  0.0143 |          0.0123 |   0.0305 |
| 2020/2021   |         342 |     1.0010 |      0.9998 |       -0.0013 | [-0.0214, +0.0194] | -0.0003 |          0.0011 |   0.0535 |
| 2021/2022   |         341 |     1.0550 |      1.0748 |        0.0198 | [-0.0038, +0.0425] |  0.0264 |          0.0177 |   0.0373 |
| 2022/2023   |         342 |     1.0096 |      1.0234 |        0.0138 | [-0.0041, +0.0321] |  0.0109 |          0.0198 |   0.0693 |
| 2023/2024   |         336 |     1.0010 |      1.0144 |        0.0133 | [-0.0055, +0.0319] |  0.0158 |          0.0152 |   0.0661 |
| Total       |        2627 |     1.0227 |      1.0325 |        0.0099 | [+0.0033, +0.0163] |  0.0117 |          0.0113 |   0.0499 |

Del modelo Base a Pinnacle hay 0.0499 de log loss en selección; el principal recorre 0.0400 (80% del camino). Gana a Pinnacle en 1 de 8 temporadas.

## Evaluación final · 2024/2025

Una sola corrida con `reports/params-v2.json` congelado (`v2-ens0.45_elo-k3-ha50-r0-n50-th2x0-ph_dc-xi0.0015-l10-n0.1-th100-ph_h2012_s2016-2023`). Walk-forward por día igual que en selección; 340 partidos, 340 con cuota de Pinnacle. Los modelos actuales (v1) son los que usaba el servicio: solo historial de MySQL (desde 2022) y `reports/params-v1.json` (elegidos con 2023).

| Fuente                  |   Log loss |   Brier | Acierto   |   Δ vs Pinnacle | IC 95 %            | % remuestreos que gana a Pinnacle   |
|:------------------------|-----------:|--------:|:----------|----------------:|:-------------------|:------------------------------------|
| Base                    |     1.0516 |  0.6337 | 48.8 %    |          0.0910 | [+0.0543, +0.1264] | 0.0 %                               |
| Elo actual (v1)         |     0.9752 |  0.5778 | 53.8 %    |          0.0147 | [-0.0052, +0.0344] | 7.4 %                               |
| Dixon-Coles actual (v1) |     0.9820 |  0.5834 | 53.5 %    |          0.0214 | [+0.0028, +0.0396] | 1.1 %                               |
| Elo nuevo               |     1.0032 |  0.5988 | 52.9 %    |          0.0426 | [+0.0174, +0.0677] | 0.1 %                               |
| Dixon-Coles nuevo       |     0.9941 |  0.5924 | 53.2 %    |          0.0335 | [+0.0138, +0.0525] | 0.1 %                               |
| Principal (nuevo)       |     0.9963 |  0.5941 | 53.2 %    |          0.0357 | [+0.0144, +0.0563] | 0.1 %                               |
| Pinnacle                |     0.9606 |  0.5700 | 54.1 %    |          0.0000 | —                  | —                                   |

Modelo principal contra los demás en los 340 partidos (Δ = principal − otro; negativo = el principal es mejor):

| Contra                  |   Δ log loss | IC 95 %            | Lectura         |
|:------------------------|-------------:|:-------------------|:----------------|
| Elo actual (v1)         |       0.0210 | [+0.0019, +0.0402] | peor (IC > 0)   |
| Dixon-Coles actual (v1) |       0.0143 | [+0.0018, +0.0270] | peor (IC > 0)   |
| Elo nuevo               |      -0.0069 | [-0.0143, +0.0004] | no se distingue |
| Dixon-Coles nuevo       |       0.0022 | [-0.0035, +0.0080] | no se distingue |
| Base                    |      -0.0553 | [-0.0883, -0.0215] | mejor (IC < 0)  |

Por torneo y fase (log loss; la liguilla tiene pocos partidos y varía mucho):

| torneo   | fase                 |   n |   Base |   Elo actual (v1) |   Dixon-Coles actual (v1) |   Elo nuevo |   Dixon-Coles nuevo |   Principal (nuevo) |   Pinnacle |
|:---------|:---------------------|----:|-------:|------------------:|--------------------------:|------------:|--------------------:|--------------------:|-----------:|
| Apertura | Fase regular         | 153 | 1.0544 |            0.9751 |                    0.9894 |      1.0162 |              1.0048 |              1.0081 |     0.9569 |
| Apertura | Liguilla y repechaje |  17 | 1.0329 |            1.0676 |                    1.0470 |      1.0115 |              1.0347 |              1.0217 |     1.1030 |
| Clausura | Fase regular         | 153 | 1.0525 |            0.9646 |                    0.9643 |      0.9866 |              0.9775 |              0.9798 |     0.9471 |
| Clausura | Liguilla y repechaje |  17 | 1.0361 |            0.9802 |                    1.0099 |      1.0268 |              1.0061 |              1.0128 |     0.9735 |

Calibración del modelo principal en 2024 (las tres probabilidades de cada partido, en rangos de 10 %):

| Rango   |   n | Prob. media   | Frecuencia real   | Real − modelo   |
|:--------|----:|:--------------|:------------------|:----------------|
| 0%–10%  |   4 | 8.8 %         | 25.0 %            | +16.2 pts       |
| 10%–20% | 124 | 16.2 %        | 12.9 %            | -3.3 pts        |
| 20%–30% | 455 | 25.8 %        | 24.4 %            | -1.4 pts        |
| 30%–40% | 162 | 34.7 %        | 36.4 %            | +1.7 pts        |
| 40%–50% | 125 | 45.1 %        | 48.8 %            | +3.7 pts        |
| 50%–60% |  89 | 55.2 %        | 55.1 %            | -0.2 pts        |
| 60%–70% |  51 | 64.6 %        | 74.5 %            | +9.9 pts        |
| 70%–80% |  10 | 72.6 %        | 50.0 %            | -22.6 pts       |

### Diagnóstico: ¿por qué perdió en 2024?

Esta tabla se calculó después de la evaluación final y **no se usó para decidir nada**: solo separa el efecto del historial largo del de los parámetros. Log loss de Elo y Dixon-Coles solos (sin ensamble), con los parámetros de cada versión y cada historial:

| Modelo      | Parámetros                 |   Selección, historial largo |   2024, historial largo |   2024, solo MySQL | Temporadas de selección que gana v2   |
|:------------|:---------------------------|-----------------------------:|------------------------:|-------------------:|:--------------------------------------|
| Elo         | v1 (elegidos en 2023)      |                       1.0401 |                  0.9803 |             0.9752 |                                       |
| Elo         | v2 (elegidos en 2016–2023) |                       1.0339 |                  1.0032 |             0.9938 | 6/8                                   |
| Dixon-Coles | v1 (elegidos en 2023)      |                       1.0356 |                  0.9858 |             0.9820 |                                       |
| Dixon-Coles | v2 (elegidos en 2016–2023) |                       1.0335 |                  0.9941 |             0.9859 | 6/8                                   |

- **Parámetros**: con el mismo historial (solo MySQL), pasar de los parámetros v1 a los v2 suma +0.0185 en Elo y +0.0039 en Dixon-Coles. Los v2 son más lentos (Elo K = 3 sin regresión entre temporadas contra K = 15 con 25 %; Dixon-Coles con vida media de 462 días contra 347): en 2016–2023 eso ayudó, en 2024 convenía reaccionar rápido a la forma reciente.
- **Historial largo**: con los parámetros v1, agregar el CSV suma +0.0050 en Elo y +0.0038 en Dixon-Coles. En Elo casi toda la pérdida viene de los parámetros; en Dixon-Coles los dos efectos pesan más o menos lo mismo.
- En selección los parámetros v2 sí son mejores que los v1 con el mismo historial, pero por poco y no en todas las temporadas. Una temporada de 340 partidos basta para que esa ventaja se invierta: la variación entre temporadas es mayor que las mejoras probadas.

## Conclusión

- **El modelo no alcanza al mercado.** En las 8 temporadas de selección queda +0.0099 por partido detrás de Pinnacle al cierre (IC [+0.0033, +0.0163]) y recorre 80% del camino entre el modelo Base y Pinnacle.
- En 2024/2025, la prueba limpia, queda +0.0357 por partido contra Pinnacle (IC [+0.0144, +0.0563]; peor (IC > 0)) y recorre 61% del camino Base → Pinnacle.
- Contra los modelos actuales en 2024: +0.0210 vs Elo v1 (peor (IC > 0)) y +0.0143 vs Dixon-Coles v1 (peor (IC > 0)). **En la prueba final el modelo nuevo es peor que los dos actuales**, y en ambos casos el intervalo queda por encima de 0. Por eso no reemplaza a los actuales en el servicio.
- Ganancia de cada mejora en selección (log loss por partido): ventaja de local por equipo en Elo -0.00211; ventaja de local por equipo en Dixon-Coles -0.00174; el ensamble -0.00142; liguilla distinta de fase regular en Dixon-Coles -0.00002; liguilla distinta de fase regular en Elo -0.00001. La más útil fue ventaja de local por equipo en Elo; ninguna tiene un intervalo de 95 % completamente por debajo de 0, así que cada una por separado es del tamaño del ruido de unas pocas temporadas. El efecto de liguilla se quedó porque la regla es «baja el log loss», pero su ganancia (menos de 0.0001) es prácticamente cero: los datos no muestran una diferencia útil entre fases. Sumadas dan unas -0.0053, mucho menos que la brecha con el mercado (+0.0099).
- En 2024, Elo y Dixon-Coles nuevos (historial largo y parámetros elegidos en 8 temporadas, sin ensamble) quedan +0.0280 y +0.0121 frente a su versión actual. El diagnóstico muestra que la pérdida viene sobre todo de los parámetros más lentos (en Dixon-Coles también del historial largo); el ensamble no empeora: queda entre Elo y Dixon-Coles nuevos.
- **Qué tan cerca quedó del mercado:** en 8 temporadas el modelo cierra 80% de la distancia entre no saber nada (Base) y Pinnacle, pero sigue ~0.01 de log loss por partido detrás; en 2024 los modelos actuales quedaron más cerca de Pinnacle que el nuevo.
- La brecha con el mercado es de información, no de ajuste: el cierre de Pinnacle incorpora alineaciones, lesiones, rotaciones, clima y el dinero de apostadores profesionales; el modelo solo ve marcadores anteriores. Por eso una diferencia modelo − mercado sigue sin ser una ventaja aprovechable y en la interfaz conviene presentarla como desacuerdo, no como valor.

## Cómo reproducirlo

```powershell
python run_evaluation.py seleccion   # 2016–2023: elige todo y escribe reports/params-v2.json (≈30 min)
python run_evaluation.py final       # 2024 una sola vez y este reporte (≈1 min)
python run_evaluation.py reporte     # solo vuelve a escribir este archivo
```

Detalle por partido: `reports/predictions-seleccion.csv` y `reports/predictions-2024.csv` (no se versionan). Números completos: `reports/seleccion.json` y `reports/final-2024.json`.
