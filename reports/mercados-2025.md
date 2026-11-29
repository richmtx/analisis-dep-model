# Mercados adicionales: prueba final 2025

Córners, tiros a puerta, tarjetas y primer tiempo en Liga MX, Premier League, La Liga, Serie A, Bundesliga y Ligue 1. Cada liga se modeló por separado. Los parámetros se eligieron con 2023 y 2024 y la temporada 2025 se evaluó una sola vez, con esos parámetros congelados. Solo los mercados aprobados aparecen en el servicio (`extra_markets` de `POST /predictions`).

Se genera con `python run_mercados.py todo`.

## Resumen: mercados aprobados por liga

| Mercado | Liga MX | Premier League | La Liga | Serie A | Bundesliga | Ligue 1 |
|---|---|---|---|---|---|---|
| Córners totales | ❌ no | ❌ no | ❌ no | ❌ no | ❌ no | ❌ no |
| Córners por equipo | ✅ sí | ✅ sí | ✅ sí | ✅ sí | ✅ sí | ✅ sí |
| Tiros a puerta totales | ❌ no | ❌ no | ❌ no | ❌ no | ❌ no | ❌ no |
| Tiros a puerta por equipo | ✅ sí | ✅ sí | ❌ no | ✅ sí | ✅ sí | ❌ no |
| Tarjetas totales (sin árbitro) | ❌ no | ❌ no | ❌ no | ✅ sí | ❌ no | ✅ sí |
| Tarjetas totales (con árbitro conocido) | ❌ no | ❌ no | ❌ no | ✅ sí | ❌ no | ✅ sí |
| Resultado al descanso | ✅ sí | ✅ sí | ✅ sí | ✅ sí | ✅ sí | ✅ sí |
| Goles del primer tiempo | ❌ no | ❌ no | ❌ no | ❌ no | ❌ no | ❌ no |

Aprobados: 20 de 48 combinaciones de mercado y liga.

## Cómo leer los números

- **Log loss**: castigo por cada predicción; más bajo es mejor. Si un modelo da 80 % a algo que no pasa, el castigo es grande. Es la medida principal porque premia probabilidades honestas, no solo acertar.
- **Brier**: error cuadrático de la probabilidad (0 = perfecto). Más bajo es mejor.
- **Referencia**: la frecuencia histórica de la liga con los partidos anteriores al día del partido. Por ejemplo, si en los partidos anteriores de la Premier hubo más de 9.5 córners el 52 % de las veces, la referencia dice 52 % para todos los partidos. Un modelo solo sirve si conoce a los equipos mejor que ese promedio.
- **Diferencia (IC 95 %)**: log loss del modelo − log loss de la referencia, por partido. Negativo = el modelo es mejor. El intervalo sale de un bootstrap pareado: se remuestrean los partidos 2000 veces y se ve entre qué valores queda la diferencia. Si el intervalo entero está debajo de 0, la mejora no es suerte.
- **Log loss del mercado**: el promedio, por partido, del log loss de todas sus líneas (más/menos de cada línea). En el resultado al descanso es el log loss de local/empate/visitante.
- **Distribución**: el log loss de la probabilidad que el modelo dio al conteo exacto que ocurrió (por ejemplo, exactamente 10 córners). Mide la distribución completa que devuelve el servicio.
- **Calibración**: todas las probabilidades se agrupan en rangos de 10 % y se compara la probabilidad media con lo que pasó. Si el modelo dice 70 % en un grupo de partidos, debería pasar cerca del 70 %.

## Regla de aprobación

Un mercado se aprueba en una liga solo si en la prueba final 2025 cumple todo esto:

1. El log loss del mercado es mejor que la referencia con el IC 95 % completamente debajo de 0.
2. Si el mercado devuelve una distribución (conteos y goles del primer tiempo), su log loss también mejora con IC debajo de 0.
3. Ninguna línea es significativamente peor que la referencia (IC completamente arriba de 0).
4. Calibración sin desviaciones grandes: en ningún rango con al menos 50 probabilidades la frecuencia real se aleja más de 5 puntos de la probabilidad media con una diferencia mayor a 2.58 errores estándar.

Las tarjetas se evalúan dos veces. **Sin árbitro** es lo que el servicio puede dar hoy, porque la base casi nunca tiene el árbitro antes del partido (0 de 260 partidos por jugar en la Premier). **Con árbitro** mide cuánto ayudaría conocerlo. El servicio solo la usa cuando el partido ya tiene árbitro y esa variante quedó aprobada.

## Datos

Partidos terminados por temporada. En las ligas europeas solo la liga regular: la promoción y los desempates no se usan ni para entrenar ni para evaluar. En Liga MX se usan todos los partidos, igual que el modelo actual, liguilla incluida. Los partidos sin estadísticas completas no se usan en los mercados de córners, tiros a puerta ni tarjetas.

| Liga | Temporada | Partidos | Con estadísticas | Sin estadísticas | Con árbitro | Excluidos por ronda | Liguilla |
|---|---|---|---|---|---|---|---|
| Liga MX | 2022 | 342 | 342 | 0 | 342 | 0 | 36 |
| Liga MX | 2023 | 340 | 339 | 1 | 340 | 0 | 34 |
| Liga MX | 2024 | 340 | 339 | 1 | 340 | 0 | 34 |
| Liga MX | 2025 | 337 | 337 | 0 | 337 | 0 | 31 |
| Premier League | 2022 | 380 | 380 | 0 | 380 | 0 | 0 |
| Premier League | 2023 | 380 | 380 | 0 | 380 | 0 | 0 |
| Premier League | 2024 | 380 | 380 | 0 | 380 | 0 | 0 |
| Premier League | 2025 | 380 | 380 | 0 | 380 | 0 | 0 |
| La Liga | 2022 | 380 | 380 | 0 | 380 | 0 | 0 |
| La Liga | 2023 | 380 | 380 | 0 | 380 | 0 | 0 |
| La Liga | 2024 | 380 | 380 | 0 | 380 | 0 | 0 |
| La Liga | 2025 | 380 | 380 | 0 | 380 | 0 | 0 |
| Serie A | 2022 | 380 | 380 | 0 | 380 | 1 | 0 |
| Serie A | 2023 | 380 | 380 | 0 | 380 | 0 | 0 |
| Serie A | 2024 | 380 | 379 | 1 | 380 | 0 | 0 |
| Serie A | 2025 | 380 | 380 | 0 | 380 | 0 | 0 |
| Bundesliga | 2022 | 306 | 306 | 0 | 306 | 2 | 0 |
| Bundesliga | 2023 | 306 | 306 | 0 | 306 | 2 | 0 |
| Bundesliga | 2024 | 306 | 306 | 0 | 306 | 2 | 0 |
| Bundesliga | 2025 | 306 | 306 | 0 | 306 | 2 | 0 |
| Ligue 1 | 2022 | 380 | 380 | 0 | 380 | 0 | 0 |
| Ligue 1 | 2023 | 306 | 306 | 0 | 306 | 2 | 0 |
| Ligue 1 | 2024 | 306 | 306 | 0 | 306 | 2 | 0 |
| Ligue 1 | 2025 | 305 | 305 | 0 | 305 | 2 | 0 |

2022 es solo historial inicial. 2023 y 2024 eligen los parámetros. 2025 es la prueba final. Cada predicción usa solo partidos de días anteriores, y el modelo se reajusta antes de cada día con partidos.

Nota de transparencia: una primera selección con rejillas más chicas eligió varias veces el valor máximo probado (encogimiento 100, ξ 0.005 en tarjetas, encogimiento del árbitro 100). Las rejillas se ampliaron y la selección se repitió **antes** de mirar 2025; la temporada 2025 se evaluó una sola vez, con la selección ampliada.

Aun con las rejillas ampliadas, estas elecciones quedaron en el borde. No se volvió a ampliar porque 2025 ya se había evaluado; ampliar ahora sería elegir mirando la prueba final.

- Liga MX · Córners totales: encogimiento = 500 (máximo probado) (no aprobado).
- Liga MX · Tarjetas totales (sin árbitro): ξ = 0.008 (máximo probado) (no aprobado).
- Liga MX · Tarjetas totales (con árbitro conocido): ξ = 0.008 (máximo probado), encogimiento del árbitro = 1000 (máximo probado) (no aprobado).
- Liga MX · Goles del primer tiempo: encogimiento = 50 (máximo probado) (no aprobado).
- Premier League · Tarjetas totales (sin árbitro): ξ = 0.008 (máximo probado) (no aprobado).
- Premier League · Tarjetas totales (con árbitro conocido): ξ = 0.008 (máximo probado), encogimiento del árbitro = 1000 (máximo probado) (no aprobado).
- Bundesliga · Tarjetas totales (sin árbitro): ξ = 0.008 (máximo probado) (no aprobado).
- Bundesliga · Tarjetas totales (con árbitro conocido): ξ = 0.008 (máximo probado), encogimiento del árbitro = 1000 (máximo probado) (no aprobado).
- Ligue 1 · Córners totales: encogimiento = 500 (máximo probado) (no aprobado).
- Ligue 1 · Tarjetas totales (con árbitro conocido): encogimiento del árbitro = 1000 (máximo probado) (aprobado).

Un encogimiento del árbitro de 1000 significa que el efecto del árbitro queda prácticamente en cero: en esas ligas conocer al árbitro casi no cambia la predicción. Un encogimiento de 500 en un total deja a todos los equipos casi en el promedio de la liga.

## Córners totales

Total de córners del partido. Líneas 7.5 a 12.5.

**Qué se probó.** Modelo por equipo: tendencia a generar y a conceder córners, ventaja de local, decaimiento exponencial ξ (vida media ln 2 / ξ días) y encogimiento L2 hacia el promedio de la liga. Rejilla: ξ ∈ [0.0, 0.001, 0.002, 0.004, 0.008, 0.012], encogimiento ∈ [5.0, 10.0, 20.0, 50.0, 100.0, 200.0, 500.0], y para cada una Poisson y binomial negativa (42 × 2 = 84 candidatos por liga).

**Sobredispersión (2023–2024).** φ es la varianza de los residuos entre la media: con Poisson debería ser cerca de 1, y si es mayor hay sobredispersión. La familia se eligió por log loss en 2023–2024.

| Liga | φ por equipo | φ total | Mejor Poisson | Mejor binomial negativa | Elegida |
|---|---|---|---|---|---|
| Liga MX | 1.43 | 1.03 | 0.6112 | 0.6113 | Poisson |
| Premier League | 1.39 | 0.99 | 0.6137 | 0.6135 | binomial negativa |
| La Liga | 1.37 | 1.04 | 0.5916 | 0.5918 | Poisson |
| Serie A | 1.33 | 1.16 | 0.6046 | 0.6040 | binomial negativa |
| Bundesliga | 1.34 | 1.04 | 0.6163 | 0.6161 | binomial negativa |
| Ligue 1 | 1.42 | 1.08 | 0.6082 | 0.6080 | binomial negativa |

**Parámetros elegidos y resultado en 2025.**

| Liga | Parámetros (2023–2024) | Partidos | Log loss modelo | Log loss referencia | Diferencia (IC 95 %) | Brier modelo / ref. | Distribución: diferencia (IC 95 %) | Aprobado |
|---|---|---|---|---|---|---|---|---|
| Liga MX | Poisson, ξ = 0.001, encogimiento = 500 | 337 | 0.6104 | 0.6100 | +0.0003 (-0.0046 a +0.0051) | 0.2107 / 0.2105 | -0.0112 (-0.0287 a +0.0067) | no |
| Premier League | binomial negativa, ξ = 0.008, encogimiento = 200 | 380 | 0.6237 | 0.6215 | +0.0022 (-0.0137 a +0.0183) | 0.2163 / 0.2155 | -0.0148 (-0.0419 a +0.0145) | no |
| La Liga | Poisson, ξ = 0.004, encogimiento = 200 | 380 | 0.6100 | 0.6213 | -0.0113 (-0.0249 a +0.0020) | 0.2105 / 0.2156 | -0.0205 (-0.0492 a +0.0095) | no |
| Serie A | binomial negativa, ξ = 0.002, encogimiento = 100 | 380 | 0.5801 | 0.5860 | -0.0059 (-0.0172 a +0.0062) | 0.1978 / 0.2003 | -0.0240 (-0.0472 a -0.0002) | no |
| Bundesliga | binomial negativa, ξ = 0.001, encogimiento = 200 | 306 | 0.6251 | 0.6282 | -0.0031 (-0.0125 a +0.0066) | 0.2172 / 0.2187 | -0.0238 (-0.0490 a +0.0022) | no |
| Ligue 1 | binomial negativa, ξ = 0.001, encogimiento = 500 | 305 | 0.6247 | 0.6269 | -0.0022 (-0.0067 a +0.0024) | 0.2170 / 0.2179 | +0.0067 (-0.0210 a +0.0429) | no |

**Por qué.**

- **Liga MX**: no aprobado: log loss no mejora con claridad (IC -0.0046 a +0.0051); la distribución no mejora con claridad (IC -0.0287 a +0.0067); calibración con desviaciones grandes en 50%–60% (53 % predicho vs 44 % real), 70%–80% (76 % predicho vs 68 % real).
- **Premier League**: no aprobado: log loss no mejora con claridad (IC -0.0137 a +0.0183); la distribución no mejora con claridad (IC -0.0419 a +0.0145); calibración con desviaciones grandes en 80%–90% (83 % predicho vs 74 % real).
- **La Liga**: no aprobado: log loss no mejora con claridad (IC -0.0249 a +0.0020); la distribución no mejora con claridad (IC -0.0492 a +0.0095).
- **Serie A**: no aprobado: log loss no mejora con claridad (IC -0.0172 a +0.0062).
- **Bundesliga**: no aprobado: log loss no mejora con claridad (IC -0.0125 a +0.0066); la distribución no mejora con claridad (IC -0.0490 a +0.0022).
- **Ligue 1**: no aprobado: log loss no mejora con claridad (IC -0.0067 a +0.0024); la distribución no mejora con claridad (IC -0.0210 a +0.0429).

<details><summary>Resultados por línea (2025)</summary>

| Liga | Línea | Frecuencia real | Prob. media modelo | Log loss modelo | Log loss ref. | Diferencia (IC 95 %) | Brier modelo / ref. |
|---|---|---|---|---|---|---|---|
| Liga MX | over_7_5 | 68.5 % | 76.0 % | 0.6374 | 0.6360 | +0.0014 (-0.0044 a +0.0074) | 0.2212 / 0.2208 |
| Liga MX | over_8_5 | 59.6 % | 64.4 % | 0.6782 | 0.6787 | -0.0005 (-0.0066 a +0.0055) | 0.2424 / 0.2427 |
| Liga MX | over_9_5 | 44.8 % | 51.6 % | 0.6993 | 0.6974 | +0.0020 (-0.0039 a +0.0078) | 0.2531 / 0.2521 |
| Liga MX | over_10_5 | 34.1 % | 39.2 % | 0.6480 | 0.6462 | +0.0018 (-0.0045 a +0.0080) | 0.2277 / 0.2268 |
| Liga MX | over_11_5 | 23.1 % | 28.1 % | 0.5490 | 0.5485 | +0.0005 (-0.0055 a +0.0064) | 0.1810 / 0.1808 |
| Liga MX | over_12_5 | 16.6 % | 19.0 % | 0.4502 | 0.4534 | -0.0031 (-0.0092 a +0.0028) | 0.1386 / 0.1397 |
| Premier League | over_7_5 | 75.3 % | 75.8 % | 0.5631 | 0.5621 | +0.0009 (-0.0158 a +0.0174) | 0.1871 / 0.1871 |
| Premier League | over_8_5 | 66.1 % | 64.4 % | 0.6459 | 0.6430 | +0.0028 (-0.0162 a +0.0219) | 0.2265 / 0.2253 |
| Premier League | over_9_5 | 56.1 % | 52.1 % | 0.6982 | 0.6867 | +0.0114 (-0.0091 a +0.0322) | 0.2521 / 0.2468 |
| Premier League | over_10_5 | 43.7 % | 40.0 % | 0.6917 | 0.6880 | +0.0037 (-0.0188 a +0.0272) | 0.2485 / 0.2474 |
| Premier League | over_11_5 | 31.1 % | 29.2 % | 0.6216 | 0.6223 | -0.0007 (-0.0201 a +0.0197) | 0.2146 / 0.2153 |
| Premier League | over_12_5 | 21.6 % | 20.3 % | 0.5217 | 0.5266 | -0.0049 (-0.0236 a +0.0158) | 0.1691 / 0.1711 |
| La Liga | over_7_5 | 71.1 % | 73.7 % | 0.5890 | 0.6021 | -0.0131 (-0.0267 a +0.0015) | 0.2012 / 0.2059 |
| La Liga | over_8_5 | 60.8 % | 61.8 % | 0.6541 | 0.6707 | -0.0166 (-0.0321 a -0.0002) | 0.2313 / 0.2389 |
| La Liga | over_9_5 | 48.2 % | 49.1 % | 0.6809 | 0.6929 | -0.0121 (-0.0287 a +0.0047) | 0.2439 / 0.2499 |
| La Liga | over_10_5 | 38.2 % | 37.0 % | 0.6554 | 0.6661 | -0.0107 (-0.0278 a +0.0062) | 0.2313 / 0.2366 |
| La Liga | over_11_5 | 28.4 % | 26.3 % | 0.5925 | 0.5997 | -0.0072 (-0.0247 a +0.0100) | 0.2009 / 0.2045 |
| La Liga | over_12_5 | 19.5 % | 17.7 % | 0.4880 | 0.4962 | -0.0083 (-0.0262 a +0.0084) | 0.1544 / 0.1577 |
| Serie A | over_7_5 | 65.0 % | 67.5 % | 0.6501 | 0.6498 | +0.0003 (-0.0128 a +0.0149) | 0.2286 / 0.2286 |
| Serie A | over_8_5 | 51.3 % | 55.4 % | 0.6938 | 0.7005 | -0.0067 (-0.0214 a +0.0086) | 0.2503 / 0.2536 |
| Serie A | over_9_5 | 40.3 % | 43.4 % | 0.6728 | 0.6813 | -0.0085 (-0.0237 a +0.0066) | 0.2399 / 0.2441 |
| Serie A | over_10_5 | 28.9 % | 32.4 % | 0.6049 | 0.6095 | -0.0046 (-0.0196 a +0.0106) | 0.2069 / 0.2091 |
| Serie A | over_11_5 | 19.2 % | 23.0 % | 0.4859 | 0.4959 | -0.0100 (-0.0231 a +0.0042) | 0.1538 / 0.1575 |
| Serie A | over_12_5 | 12.1 % | 15.7 % | 0.3731 | 0.3791 | -0.0060 (-0.0187 a +0.0074) | 0.1072 / 0.1090 |
| Bundesliga | over_7_5 | 73.2 % | 73.7 % | 0.5776 | 0.5817 | -0.0041 (-0.0147 a +0.0064) | 0.1947 / 0.1963 |
| Bundesliga | over_8_5 | 61.4 % | 62.1 % | 0.6641 | 0.6672 | -0.0031 (-0.0146 a +0.0086) | 0.2356 / 0.2371 |
| Bundesliga | over_9_5 | 52.0 % | 49.8 % | 0.6897 | 0.6931 | -0.0034 (-0.0148 a +0.0083) | 0.2483 / 0.2500 |
| Bundesliga | over_10_5 | 38.6 % | 38.0 % | 0.6623 | 0.6672 | -0.0049 (-0.0170 a +0.0077) | 0.2347 / 0.2371 |
| Bundesliga | over_11_5 | 31.0 % | 27.6 % | 0.6210 | 0.6205 | +0.0005 (-0.0123 a +0.0134) | 0.2145 / 0.2145 |
| Bundesliga | over_12_5 | 22.9 % | 19.1 % | 0.5359 | 0.5393 | -0.0034 (-0.0152 a +0.0087) | 0.1757 / 0.1769 |
| Ligue 1 | over_7_5 | 69.2 % | 70.0 % | 0.6175 | 0.6183 | -0.0008 (-0.0057 a +0.0042) | 0.2131 / 0.2135 |
| Ligue 1 | over_8_5 | 59.0 % | 57.9 % | 0.6757 | 0.6777 | -0.0020 (-0.0072 a +0.0030) | 0.2413 / 0.2423 |
| Ligue 1 | over_9_5 | 48.2 % | 45.5 % | 0.6941 | 0.6960 | -0.0019 (-0.0079 a +0.0043) | 0.2505 / 0.2514 |
| Ligue 1 | over_10_5 | 36.1 % | 34.0 % | 0.6544 | 0.6569 | -0.0026 (-0.0087 a +0.0037) | 0.2308 / 0.2320 |
| Ligue 1 | over_11_5 | 26.9 % | 24.2 % | 0.5823 | 0.5856 | -0.0033 (-0.0087 a +0.0024) | 0.1966 / 0.1978 |
| Ligue 1 | over_12_5 | 21.3 % | 16.4 % | 0.5240 | 0.5267 | -0.0026 (-0.0075 a +0.0025) | 0.1695 / 0.1702 |

</details>

<details><summary>Calibración (2025, rangos de 10 %)</summary>

| Liga | Rango | n | Prob. media | Frecuencia real |
|---|---|---|---|---|
| Liga MX | 10%–20% | 241 | 18.0 % | 15.4 % |
| Liga MX | 20%–30% | 361 | 25.6 % | 21.9 % |
| Liga MX | 30%–40% | 292 | 36.1 % | 32.2 % |
| Liga MX | 40%–50% | 223 | 45.3 % | 40.8 % |
| Liga MX | 50%–60% | 240 | 53.3 % | 43.8 % |
| Liga MX | 60%–70% | 314 | 64.2 % | 58.9 % |
| Liga MX | 70%–80% | 330 | 75.5 % | 68.5 % |
| Liga MX | 80%–90% | 21 | 80.7 % | 71.4 % |
| Premier League | 0%–10% | 9 | 8.5 % | 22.2 % |
| Premier League | 10%–20% | 226 | 16.1 % | 21.7 % |
| Premier League | 20%–30% | 372 | 24.9 % | 27.7 % |
| Premier League | 30%–40% | 344 | 34.9 % | 37.8 % |
| Premier League | 40%–50% | 310 | 45.0 % | 46.1 % |
| Premier League | 50%–60% | 294 | 54.9 % | 60.5 % |
| Premier League | 60%–70% | 313 | 64.9 % | 65.8 % |
| Premier League | 70%–80% | 309 | 74.7 % | 74.4 % |
| Premier League | 80%–90% | 102 | 83.2 % | 73.5 % |
| Premier League | 90%–100% | 1 | 91.1 % | 0.0 % |
| La Liga | 0%–10% | 23 | 8.7 % | 21.7 % |
| La Liga | 10%–20% | 310 | 15.8 % | 17.7 % |
| La Liga | 20%–30% | 386 | 24.9 % | 26.7 % |
| La Liga | 30%–40% | 332 | 34.9 % | 36.1 % |
| La Liga | 40%–50% | 303 | 45.0 % | 44.2 % |
| La Liga | 50%–60% | 295 | 55.1 % | 54.2 % |
| La Liga | 60%–70% | 299 | 65.1 % | 60.5 % |
| La Liga | 70%–80% | 264 | 74.5 % | 73.1 % |
| La Liga | 80%–90% | 67 | 82.5 % | 88.1 % |
| La Liga | 90%–100% | 1 | 91.2 % | 100.0 % |
| Serie A | 0%–10% | 38 | 8.4 % | 15.8 % |
| Serie A | 10%–20% | 398 | 15.5 % | 12.8 % |
| Serie A | 20%–30% | 433 | 24.8 % | 20.8 % |
| Serie A | 30%–40% | 345 | 34.9 % | 32.8 % |
| Serie A | 40%–50% | 313 | 44.7 % | 39.6 % |
| Serie A | 50%–60% | 316 | 54.8 % | 50.9 % |
| Serie A | 60%–70% | 297 | 65.0 % | 62.6 % |
| Serie A | 70%–80% | 138 | 73.7 % | 65.9 % |
| Serie A | 80%–90% | 2 | 80.6 % | 100.0 % |
| Bundesliga | 10%–20% | 205 | 16.9 % | 18.5 % |
| Bundesliga | 20%–30% | 339 | 25.0 % | 31.0 % |
| Bundesliga | 30%–40% | 290 | 35.3 % | 34.1 % |
| Bundesliga | 40%–50% | 239 | 45.3 % | 48.1 % |
| Bundesliga | 50%–60% | 248 | 55.0 % | 56.5 % |
| Bundesliga | 60%–70% | 241 | 64.7 % | 65.1 % |
| Bundesliga | 70%–80% | 253 | 74.2 % | 72.7 % |
| Bundesliga | 80%–90% | 21 | 81.1 % | 76.2 % |
| Ligue 1 | 10%–20% | 304 | 16.3 % | 21.7 % |
| Ligue 1 | 20%–30% | 316 | 24.3 % | 26.9 % |
| Ligue 1 | 30%–40% | 296 | 34.2 % | 36.5 % |
| Ligue 1 | 40%–50% | 295 | 45.4 % | 47.5 % |
| Ligue 1 | 50%–60% | 260 | 56.9 % | 58.5 % |
| Ligue 1 | 60%–70% | 213 | 66.6 % | 63.4 % |
| Ligue 1 | 70%–80% | 146 | 71.6 % | 74.7 % |

</details>

## Córners por equipo

Córners de cada equipo (local y visitante). Líneas 3.5 a 6.5 para cada uno.

**Qué se probó.** Modelo por equipo: tendencia a generar y a conceder córners, ventaja de local, decaimiento exponencial ξ (vida media ln 2 / ξ días) y encogimiento L2 hacia el promedio de la liga. Rejilla: ξ ∈ [0.0, 0.001, 0.002, 0.004, 0.008, 0.012], encogimiento ∈ [5.0, 10.0, 20.0, 50.0, 100.0, 200.0, 500.0], y para cada una Poisson y binomial negativa (42 × 2 = 84 candidatos por liga).

**Sobredispersión (2023–2024).** φ es la varianza de los residuos entre la media: con Poisson debería ser cerca de 1, y si es mayor hay sobredispersión. La familia se eligió por log loss en 2023–2024.

| Liga | φ por equipo | φ total | Mejor Poisson | Mejor binomial negativa | Elegida |
|---|---|---|---|---|---|
| Liga MX | 1.36 | 1.00 | 0.6143 | 0.6120 | binomial negativa |
| Premier League | 1.35 | 0.99 | 0.6032 | 0.5975 | binomial negativa |
| La Liga | 1.34 | 1.03 | 0.5999 | 0.5966 | binomial negativa |
| Serie A | 1.29 | 1.15 | 0.6023 | 0.5990 | binomial negativa |
| Bundesliga | 1.26 | 1.01 | 0.5897 | 0.5887 | binomial negativa |
| Ligue 1 | 1.32 | 1.04 | 0.6053 | 0.6037 | binomial negativa |

**Parámetros elegidos y resultado en 2025.**

| Liga | Parámetros (2023–2024) | Partidos | Log loss modelo | Log loss referencia | Diferencia (IC 95 %) | Brier modelo / ref. | Distribución: diferencia (IC 95 %) | Aprobado |
|---|---|---|---|---|---|---|---|---|
| Liga MX | binomial negativa, ξ = 0.002, encogimiento = 100 | 337 | 0.6140 | 0.6365 | -0.0225 (-0.0351 a -0.0099) | 0.2128 / 0.2226 | -0.0363 (-0.0583 a -0.0152) | sí |
| Premier League | binomial negativa, ξ = 0.004, encogimiento = 50 | 380 | 0.6129 | 0.6346 | -0.0217 (-0.0396 a -0.0031) | 0.2123 / 0.2219 | -0.0510 (-0.0766 a -0.0244) | sí |
| La Liga | binomial negativa, ξ = 0.004, encogimiento = 100 | 380 | 0.5952 | 0.6257 | -0.0304 (-0.0467 a -0.0143) | 0.2051 / 0.2177 | -0.0480 (-0.0741 a -0.0221) | sí |
| Serie A | binomial negativa, ξ = 0.004, encogimiento = 50 | 380 | 0.5859 | 0.6157 | -0.0298 (-0.0464 a -0.0125) | 0.2007 / 0.2136 | -0.0413 (-0.0699 a -0.0129) | sí |
| Bundesliga | binomial negativa, ξ = 0.002, encogimiento = 50 | 306 | 0.5989 | 0.6196 | -0.0207 (-0.0371 a -0.0048) | 0.2063 / 0.2153 | -0.0427 (-0.0686 a -0.0181) | sí |
| Ligue 1 | binomial negativa, ξ = 0.001, encogimiento = 50 | 305 | 0.5994 | 0.6298 | -0.0303 (-0.0457 a -0.0158) | 0.2068 / 0.2196 | -0.0524 (-0.0840 a -0.0234) | sí |

**Por qué.**

- **Liga MX**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Premier League**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **La Liga**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Serie A**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Bundesliga**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Ligue 1**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.

<details><summary>Resultados por línea (2025)</summary>

| Liga | Línea | Frecuencia real | Prob. media modelo | Log loss modelo | Log loss ref. | Diferencia (IC 95 %) | Brier modelo / ref. |
|---|---|---|---|---|---|---|---|
| Liga MX | home_over_3_5 | 66.2 % | 71.6 % | 0.6201 | 0.6544 | -0.0344 (-0.0535 a -0.0152) | 0.2152 / 0.2298 |
| Liga MX | home_over_4_5 | 51.3 % | 56.9 % | 0.6754 | 0.7021 | -0.0266 (-0.0459 a -0.0068) | 0.2412 / 0.2544 |
| Liga MX | home_over_5_5 | 40.9 % | 42.5 % | 0.6541 | 0.6791 | -0.0250 (-0.0444 a -0.0052) | 0.2311 / 0.2430 |
| Liga MX | home_over_6_5 | 27.6 % | 30.1 % | 0.5696 | 0.5949 | -0.0252 (-0.0445 a -0.0054) | 0.1918 / 0.2023 |
| Liga MX | away_over_3_5 | 60.5 % | 60.2 % | 0.6582 | 0.6711 | -0.0130 (-0.0302 a +0.0046) | 0.2331 / 0.2391 |
| Liga MX | away_over_4_5 | 37.7 % | 43.8 % | 0.6494 | 0.6672 | -0.0178 (-0.0373 a +0.0007) | 0.2288 / 0.2371 |
| Liga MX | away_over_5_5 | 30.9 % | 29.7 % | 0.6026 | 0.6194 | -0.0168 (-0.0367 a +0.0012) | 0.2070 / 0.2139 |
| Liga MX | away_over_6_5 | 20.2 % | 19.0 % | 0.4828 | 0.5040 | -0.0213 (-0.0401 a -0.0033) | 0.1544 / 0.1614 |
| Premier League | home_over_3_5 | 71.1 % | 70.5 % | 0.5742 | 0.6036 | -0.0294 (-0.0581 a -0.0006) | 0.1939 / 0.2064 |
| Premier League | home_over_4_5 | 60.0 % | 56.1 % | 0.6449 | 0.6734 | -0.0285 (-0.0581 a +0.0020) | 0.2267 / 0.2402 |
| Premier League | home_over_5_5 | 47.4 % | 42.3 % | 0.6607 | 0.6921 | -0.0314 (-0.0634 a +0.0014) | 0.2348 / 0.2495 |
| Premier League | home_over_6_5 | 32.9 % | 30.4 % | 0.6021 | 0.6367 | -0.0346 (-0.0640 a -0.0035) | 0.2083 / 0.2222 |
| Premier League | away_over_3_5 | 60.8 % | 62.0 % | 0.6618 | 0.6701 | -0.0083 (-0.0377 a +0.0207) | 0.2339 / 0.2385 |
| Premier League | away_over_4_5 | 43.2 % | 46.3 % | 0.6577 | 0.6845 | -0.0268 (-0.0571 a +0.0028) | 0.2326 / 0.2457 |
| Premier League | away_over_5_5 | 30.3 % | 32.6 % | 0.6020 | 0.6149 | -0.0129 (-0.0398 a +0.0164) | 0.2070 / 0.2118 |
| Premier League | away_over_6_5 | 20.0 % | 21.8 % | 0.4997 | 0.5016 | -0.0019 (-0.0274 a +0.0244) | 0.1610 / 0.1604 |
| La Liga | home_over_3_5 | 72.6 % | 72.3 % | 0.5638 | 0.5875 | -0.0236 (-0.0443 a -0.0017) | 0.1904 / 0.1990 |
| La Liga | home_over_4_5 | 57.9 % | 57.8 % | 0.6605 | 0.6811 | -0.0206 (-0.0462 a +0.0049) | 0.2344 / 0.2440 |
| La Liga | home_over_5_5 | 42.4 % | 43.6 % | 0.6788 | 0.6819 | -0.0031 (-0.0318 a +0.0258) | 0.2422 / 0.2444 |
| La Liga | home_over_6_5 | 30.8 % | 31.3 % | 0.6069 | 0.6178 | -0.0109 (-0.0392 a +0.0178) | 0.2082 / 0.2133 |
| La Liga | away_over_3_5 | 56.6 % | 56.4 % | 0.6481 | 0.6854 | -0.0373 (-0.0581 a -0.0146) | 0.2289 / 0.2461 |
| La Liga | away_over_4_5 | 39.5 % | 39.9 % | 0.6312 | 0.6721 | -0.0409 (-0.0665 a -0.0153) | 0.2200 / 0.2395 |
| La Liga | away_over_5_5 | 28.7 % | 26.4 % | 0.5506 | 0.6021 | -0.0515 (-0.0774 a -0.0267) | 0.1842 / 0.2057 |
| La Liga | away_over_6_5 | 18.2 % | 16.5 % | 0.4219 | 0.4775 | -0.0556 (-0.0826 a -0.0294) | 0.1324 / 0.1496 |
| Serie A | home_over_3_5 | 66.1 % | 67.7 % | 0.6103 | 0.6421 | -0.0318 (-0.0574 a -0.0049) | 0.2106 / 0.2249 |
| Serie A | home_over_4_5 | 50.5 % | 52.8 % | 0.6682 | 0.6960 | -0.0278 (-0.0560 a +0.0008) | 0.2378 / 0.2514 |
| Serie A | home_over_5_5 | 38.7 % | 38.9 % | 0.6312 | 0.6694 | -0.0382 (-0.0667 a -0.0102) | 0.2208 / 0.2382 |
| Serie A | home_over_6_5 | 28.4 % | 27.2 % | 0.5575 | 0.5987 | -0.0413 (-0.0695 a -0.0142) | 0.1879 / 0.2042 |
| Serie A | away_over_3_5 | 51.1 % | 52.9 % | 0.6734 | 0.6978 | -0.0245 (-0.0514 a +0.0030) | 0.2402 / 0.2523 |
| Serie A | away_over_4_5 | 36.6 % | 36.8 % | 0.6301 | 0.6588 | -0.0287 (-0.0562 a +0.0020) | 0.2190 / 0.2330 |
| Serie A | away_over_5_5 | 24.2 % | 24.1 % | 0.5234 | 0.5572 | -0.0338 (-0.0600 a -0.0065) | 0.1723 / 0.1849 |
| Serie A | away_over_6_5 | 13.7 % | 14.9 % | 0.3932 | 0.4056 | -0.0124 (-0.0387 a +0.0140) | 0.1167 / 0.1199 |
| Bundesliga | home_over_3_5 | 72.9 % | 72.6 % | 0.5727 | 0.5853 | -0.0125 (-0.0358 a +0.0121) | 0.1933 / 0.1980 |
| Bundesliga | home_over_4_5 | 58.8 % | 58.1 % | 0.6566 | 0.6782 | -0.0216 (-0.0474 a +0.0033) | 0.2327 / 0.2426 |
| Bundesliga | home_over_5_5 | 44.1 % | 43.9 % | 0.6504 | 0.6866 | -0.0362 (-0.0635 a -0.0075) | 0.2292 / 0.2467 |
| Bundesliga | home_over_6_5 | 32.7 % | 31.4 % | 0.5970 | 0.6322 | -0.0353 (-0.0611 a -0.0081) | 0.2049 / 0.2202 |
| Bundesliga | away_over_3_5 | 56.5 % | 57.3 % | 0.6660 | 0.6864 | -0.0204 (-0.0455 a +0.0047) | 0.2365 / 0.2466 |
| Bundesliga | away_over_4_5 | 43.1 % | 40.8 % | 0.6709 | 0.6845 | -0.0136 (-0.0402 a +0.0134) | 0.2384 / 0.2457 |
| Bundesliga | away_over_5_5 | 25.8 % | 27.1 % | 0.5578 | 0.5729 | -0.0151 (-0.0387 a +0.0091) | 0.1867 / 0.1922 |
| Bundesliga | away_over_6_5 | 15.4 % | 16.9 % | 0.4202 | 0.4307 | -0.0105 (-0.0299 a +0.0096) | 0.1285 / 0.1305 |
| Ligue 1 | home_over_3_5 | 71.5 % | 67.5 % | 0.5595 | 0.6006 | -0.0411 (-0.0621 a -0.0199) | 0.1877 / 0.2050 |
| Ligue 1 | home_over_4_5 | 56.1 % | 52.2 % | 0.6539 | 0.6886 | -0.0347 (-0.0603 a -0.0109) | 0.2308 / 0.2477 |
| Ligue 1 | home_over_5_5 | 41.0 % | 38.1 % | 0.6390 | 0.6786 | -0.0397 (-0.0644 a -0.0153) | 0.2245 / 0.2428 |
| Ligue 1 | home_over_6_5 | 30.8 % | 26.3 % | 0.5873 | 0.6229 | -0.0355 (-0.0605 a -0.0108) | 0.2012 / 0.2153 |
| Ligue 1 | away_over_3_5 | 54.8 % | 57.8 % | 0.6708 | 0.6903 | -0.0195 (-0.0450 a +0.0058) | 0.2388 / 0.2485 |
| Ligue 1 | away_over_4_5 | 38.7 % | 41.6 % | 0.6571 | 0.6698 | -0.0127 (-0.0375 a +0.0129) | 0.2323 / 0.2384 |
| Ligue 1 | away_over_5_5 | 28.2 % | 28.0 % | 0.5696 | 0.5952 | -0.0257 (-0.0490 a -0.0010) | 0.1926 / 0.2026 |
| Ligue 1 | away_over_6_5 | 19.3 % | 17.8 % | 0.4584 | 0.4922 | -0.0339 (-0.0557 a -0.0105) | 0.1461 / 0.1563 |

</details>

<details><summary>Calibración (2025, rangos de 10 %)</summary>

| Liga | Rango | n | Prob. media | Frecuencia real |
|---|---|---|---|---|
| Liga MX | 0%–10% | 20 | 9.0 % | 5.0 % |
| Liga MX | 10%–20% | 265 | 16.0 % | 15.5 % |
| Liga MX | 20%–30% | 443 | 25.2 % | 24.6 % |
| Liga MX | 30%–40% | 452 | 34.9 % | 32.3 % |
| Liga MX | 40%–50% | 462 | 44.8 % | 42.0 % |
| Liga MX | 50%–60% | 425 | 55.1 % | 52.5 % |
| Liga MX | 60%–70% | 358 | 64.8 % | 61.5 % |
| Liga MX | 70%–80% | 217 | 74.1 % | 70.5 % |
| Liga MX | 80%–90% | 54 | 82.5 % | 79.6 % |
| Premier League | 0%–10% | 91 | 7.0 % | 6.6 % |
| Premier League | 10%–20% | 310 | 15.2 % | 18.1 % |
| Premier League | 20%–30% | 415 | 25.0 % | 28.2 % |
| Premier League | 30%–40% | 485 | 35.1 % | 35.9 % |
| Premier League | 40%–50% | 466 | 45.1 % | 44.8 % |
| Premier League | 50%–60% | 436 | 54.8 % | 56.0 % |
| Premier League | 60%–70% | 405 | 64.8 % | 65.2 % |
| Premier League | 70%–80% | 297 | 74.9 % | 71.0 % |
| Premier League | 80%–90% | 132 | 83.9 % | 79.5 % |
| Premier League | 90%–100% | 3 | 90.4 % | 100.0 % |
| La Liga | 0%–10% | 94 | 7.4 % | 3.2 % |
| La Liga | 10%–20% | 396 | 15.2 % | 17.9 % |
| La Liga | 20%–30% | 459 | 24.9 % | 26.4 % |
| La Liga | 30%–40% | 476 | 34.9 % | 35.9 % |
| La Liga | 40%–50% | 474 | 45.1 % | 44.9 % |
| La Liga | 50%–60% | 411 | 54.9 % | 54.5 % |
| La Liga | 60%–70% | 367 | 64.7 % | 63.8 % |
| La Liga | 70%–80% | 235 | 74.6 % | 72.8 % |
| La Liga | 80%–90% | 113 | 83.9 % | 84.1 % |
| La Liga | 90%–100% | 15 | 91.9 % | 93.3 % |
| Serie A | 0%–10% | 195 | 7.0 % | 7.7 % |
| Serie A | 10%–20% | 435 | 15.1 % | 13.8 % |
| Serie A | 20%–30% | 501 | 24.8 % | 27.7 % |
| Serie A | 30%–40% | 507 | 35.1 % | 34.9 % |
| Serie A | 40%–50% | 439 | 45.2 % | 42.8 % |
| Serie A | 50%–60% | 377 | 54.6 % | 53.6 % |
| Serie A | 60%–70% | 323 | 64.7 % | 61.6 % |
| Serie A | 70%–80% | 194 | 74.9 % | 71.1 % |
| Serie A | 80%–90% | 65 | 84.3 % | 81.5 % |
| Serie A | 90%–100% | 4 | 91.1 % | 100.0 % |
| Bundesliga | 0%–10% | 71 | 7.4 % | 7.0 % |
| Bundesliga | 10%–20% | 274 | 15.4 % | 17.2 % |
| Bundesliga | 20%–30% | 376 | 25.1 % | 23.4 % |
| Bundesliga | 30%–40% | 409 | 35.0 % | 35.9 % |
| Bundesliga | 40%–50% | 361 | 45.0 % | 45.4 % |
| Bundesliga | 50%–60% | 371 | 54.7 % | 56.6 % |
| Bundesliga | 60%–70% | 296 | 64.9 % | 64.2 % |
| Bundesliga | 70%–80% | 213 | 74.3 % | 73.2 % |
| Bundesliga | 80%–90% | 72 | 83.7 % | 79.2 % |
| Bundesliga | 90%–100% | 5 | 90.9 % | 100.0 % |
| Ligue 1 | 0%–10% | 62 | 7.9 % | 6.5 % |
| Ligue 1 | 10%–20% | 310 | 15.5 % | 16.1 % |
| Ligue 1 | 20%–30% | 428 | 25.0 % | 27.1 % |
| Ligue 1 | 30%–40% | 425 | 35.0 % | 36.0 % |
| Ligue 1 | 40%–50% | 384 | 45.0 % | 47.7 % |
| Ligue 1 | 50%–60% | 349 | 54.8 % | 53.9 % |
| Ligue 1 | 60%–70% | 294 | 64.5 % | 65.3 % |
| Ligue 1 | 70%–80% | 155 | 74.5 % | 79.4 % |
| Ligue 1 | 80%–90% | 33 | 82.8 % | 87.9 % |

</details>

## Tiros a puerta totales

Total de tiros a puerta del partido. Líneas 6.5 a 10.5.

**Qué se probó.** El mismo modelo con tiros a puerta. Misma rejilla (84 candidatos por liga).

**Sobredispersión (2023–2024).** φ es la varianza de los residuos entre la media: con Poisson debería ser cerca de 1, y si es mayor hay sobredispersión. La familia se eligió por log loss en 2023–2024.

| Liga | φ por equipo | φ total | Mejor Poisson | Mejor binomial negativa | Elegida |
|---|---|---|---|---|---|
| Liga MX | 1.03 | 1.00 | 0.6125 | 0.6124 | binomial negativa |
| Premier League | 1.06 | 0.95 | 0.6004 | 0.6005 | Poisson |
| La Liga | 1.08 | 1.07 | 0.6076 | 0.6077 | Poisson |
| Serie A | 1.00 | 1.00 | 0.6129 | 0.6129 | Poisson |
| Bundesliga | 1.04 | 0.93 | 0.6017 | 0.6017 | binomial negativa |
| Ligue 1 | 1.06 | 1.01 | 0.6128 | 0.6128 | binomial negativa |

**Parámetros elegidos y resultado en 2025.**

| Liga | Parámetros (2023–2024) | Partidos | Log loss modelo | Log loss referencia | Diferencia (IC 95 %) | Brier modelo / ref. | Distribución: diferencia (IC 95 %) | Aprobado |
|---|---|---|---|---|---|---|---|---|
| Liga MX | binomial negativa, ξ = 0.008, encogimiento = 200 | 337 | 0.6238 | 0.6239 | -0.0001 (-0.0139 a +0.0152) | 0.2168 / 0.2169 | -0.0085 (-0.0333 a +0.0211) | no |
| Premier League | Poisson, ξ = 0.008, encogimiento = 200 | 380 | 0.6242 | 0.6350 | -0.0108 (-0.0281 a +0.0070) | 0.2169 / 0.2213 | -0.0343 (-0.0604 a -0.0085) | no |
| La Liga | Poisson, ξ = 0.001, encogimiento = 50 | 380 | 0.6120 | 0.6313 | -0.0193 (-0.0383 a -0.0007) | 0.2115 / 0.2200 | -0.0391 (-0.0732 a +0.0020) | no |
| Serie A | Poisson, ξ = 0.004, encogimiento = 100 | 380 | 0.6135 | 0.6143 | -0.0008 (-0.0135 a +0.0118) | 0.2124 / 0.2126 | -0.0152 (-0.0363 a +0.0048) | no |
| Bundesliga | binomial negativa, ξ = 0.002, encogimiento = 50 | 306 | 0.6136 | 0.6222 | -0.0086 (-0.0278 a +0.0111) | 0.2124 / 0.2164 | -0.0331 (-0.0656 a -0.0020) | no |
| Ligue 1 | binomial negativa, ξ = 0.004, encogimiento = 100 | 305 | 0.6343 | 0.6401 | -0.0058 (-0.0244 a +0.0127) | 0.2213 / 0.2240 | -0.0230 (-0.0541 a +0.0081) | no |

**Por qué.**

- **Liga MX**: no aprobado: log loss no mejora con claridad (IC -0.0139 a +0.0152); la distribución no mejora con claridad (IC -0.0333 a +0.0211).
- **Premier League**: no aprobado: log loss no mejora con claridad (IC -0.0281 a +0.0070).
- **La Liga**: no aprobado: la distribución no mejora con claridad (IC -0.0732 a +0.0020).
- **Serie A**: no aprobado: log loss no mejora con claridad (IC -0.0135 a +0.0118); la distribución no mejora con claridad (IC -0.0363 a +0.0048).
- **Bundesliga**: no aprobado: log loss no mejora con claridad (IC -0.0278 a +0.0111).
- **Ligue 1**: no aprobado: log loss no mejora con claridad (IC -0.0244 a +0.0127); la distribución no mejora con claridad (IC -0.0541 a +0.0081).

<details><summary>Resultados por línea (2025)</summary>

| Liga | Línea | Frecuencia real | Prob. media modelo | Log loss modelo | Log loss ref. | Diferencia (IC 95 %) | Brier modelo / ref. |
|---|---|---|---|---|---|---|---|
| Liga MX | over_6_5 | 79.2 % | 77.2 % | 0.5115 | 0.5114 | +0.0001 (-0.0162 a +0.0161) | 0.1646 / 0.1647 |
| Liga MX | over_7_5 | 65.9 % | 65.5 % | 0.6465 | 0.6435 | +0.0030 (-0.0144 a +0.0213) | 0.2268 / 0.2255 |
| Liga MX | over_8_5 | 54.0 % | 52.7 % | 0.6930 | 0.6904 | +0.0026 (-0.0143 a +0.0219) | 0.2498 / 0.2486 |
| Liga MX | over_9_5 | 38.6 % | 40.1 % | 0.6605 | 0.6704 | -0.0099 (-0.0273 a +0.0096) | 0.2342 / 0.2387 |
| Liga MX | over_10_5 | 29.1 % | 28.9 % | 0.6075 | 0.6040 | +0.0035 (-0.0144 a +0.0230) | 0.2085 / 0.2067 |
| Premier League | over_6_5 | 73.9 % | 73.2 % | 0.5788 | 0.5908 | -0.0121 (-0.0359 a +0.0113) | 0.1944 / 0.1983 |
| Premier League | over_7_5 | 60.0 % | 60.2 % | 0.6873 | 0.6882 | -0.0009 (-0.0218 a +0.0199) | 0.2466 / 0.2468 |
| Premier League | over_8_5 | 46.6 % | 46.6 % | 0.6998 | 0.7053 | -0.0055 (-0.0263 a +0.0174) | 0.2531 / 0.2560 |
| Premier League | over_9_5 | 32.9 % | 33.9 % | 0.6412 | 0.6528 | -0.0117 (-0.0340 a +0.0098) | 0.2241 / 0.2300 |
| Premier League | over_10_5 | 20.8 % | 23.1 % | 0.5143 | 0.5381 | -0.0238 (-0.0435 a -0.0030) | 0.1662 / 0.1754 |
| La Liga | over_6_5 | 75.3 % | 72.5 % | 0.5362 | 0.5621 | -0.0260 (-0.0448 a -0.0062) | 0.1772 / 0.1872 |
| La Liga | over_7_5 | 64.5 % | 59.7 % | 0.6305 | 0.6538 | -0.0233 (-0.0451 a -0.0011) | 0.2200 / 0.2305 |
| La Liga | over_8_5 | 52.1 % | 46.4 % | 0.6820 | 0.6991 | -0.0171 (-0.0402 a +0.0061) | 0.2443 / 0.2530 |
| La Liga | over_9_5 | 36.8 % | 34.0 % | 0.6505 | 0.6603 | -0.0098 (-0.0341 a +0.0135) | 0.2285 / 0.2337 |
| La Liga | over_10_5 | 26.3 % | 23.5 % | 0.5608 | 0.5812 | -0.0204 (-0.0433 a +0.0027) | 0.1877 / 0.1957 |
| Serie A | over_6_5 | 68.4 % | 69.5 % | 0.6292 | 0.6244 | +0.0048 (-0.0101 a +0.0194) | 0.2182 / 0.2164 |
| Serie A | over_7_5 | 58.2 % | 56.0 % | 0.6767 | 0.6803 | -0.0036 (-0.0194 a +0.0116) | 0.2418 / 0.2436 |
| Serie A | over_8_5 | 43.9 % | 42.3 % | 0.6891 | 0.6862 | +0.0029 (-0.0128 a +0.0194) | 0.2478 / 0.2465 |
| Serie A | over_9_5 | 29.5 % | 29.9 % | 0.6064 | 0.6074 | -0.0010 (-0.0163 a +0.0148) | 0.2080 / 0.2083 |
| Serie A | over_10_5 | 17.9 % | 19.9 % | 0.4662 | 0.4732 | -0.0070 (-0.0200 a +0.0067) | 0.1461 / 0.1480 |
| Bundesliga | over_6_5 | 81.7 % | 80.6 % | 0.4772 | 0.4765 | +0.0007 (-0.0186 a +0.0185) | 0.1503 / 0.1497 |
| Bundesliga | over_7_5 | 70.9 % | 69.6 % | 0.6008 | 0.6035 | -0.0027 (-0.0225 a +0.0178) | 0.2062 / 0.2065 |
| Bundesliga | over_8_5 | 58.2 % | 57.2 % | 0.6762 | 0.6804 | -0.0041 (-0.0261 a +0.0194) | 0.2424 / 0.2436 |
| Bundesliga | over_9_5 | 48.0 % | 44.5 % | 0.6814 | 0.6941 | -0.0126 (-0.0372 a +0.0120) | 0.2439 / 0.2505 |
| Bundesliga | over_10_5 | 36.3 % | 32.8 % | 0.6323 | 0.6564 | -0.0242 (-0.0498 a +0.0020) | 0.2196 / 0.2318 |
| Ligue 1 | over_6_5 | 73.1 % | 76.3 % | 0.5786 | 0.5901 | -0.0115 (-0.0305 a +0.0087) | 0.1947 / 0.1994 |
| Ligue 1 | over_7_5 | 63.6 % | 64.4 % | 0.6495 | 0.6579 | -0.0084 (-0.0283 a +0.0136) | 0.2285 / 0.2325 |
| Ligue 1 | over_8_5 | 52.1 % | 51.5 % | 0.6949 | 0.6939 | +0.0010 (-0.0222 a +0.0234) | 0.2506 / 0.2503 |
| Ligue 1 | over_9_5 | 38.4 % | 39.0 % | 0.6639 | 0.6704 | -0.0065 (-0.0304 a +0.0167) | 0.2353 / 0.2387 |
| Ligue 1 | over_10_5 | 26.9 % | 28.0 % | 0.5846 | 0.5881 | -0.0035 (-0.0268 a +0.0190) | 0.1975 / 0.1991 |

</details>

<details><summary>Calibración (2025, rangos de 10 %)</summary>

| Liga | Rango | n | Prob. media | Frecuencia real |
|---|---|---|---|---|
| Liga MX | 10%–20% | 33 | 16.9 % | 15.2 % |
| Liga MX | 20%–30% | 196 | 25.5 % | 30.1 % |
| Liga MX | 30%–40% | 279 | 35.0 % | 34.1 % |
| Liga MX | 40%–50% | 260 | 45.1 % | 46.2 % |
| Liga MX | 50%–60% | 250 | 55.0 % | 55.6 % |
| Liga MX | 60%–70% | 259 | 64.7 % | 62.9 % |
| Liga MX | 70%–80% | 279 | 74.7 % | 77.4 % |
| Liga MX | 80%–90% | 128 | 83.2 % | 78.9 % |
| Liga MX | 90%–100% | 1 | 91.3 % | 100.0 % |
| Premier League | 0%–10% | 1 | 9.7 % | 0.0 % |
| Premier League | 10%–20% | 118 | 17.1 % | 18.6 % |
| Premier League | 20%–30% | 326 | 25.0 % | 25.8 % |
| Premier League | 30%–40% | 309 | 34.8 % | 32.4 % |
| Premier League | 40%–50% | 286 | 44.8 % | 46.5 % |
| Premier League | 50%–60% | 283 | 55.2 % | 54.1 % |
| Premier League | 60%–70% | 272 | 65.1 % | 62.5 % |
| Premier League | 70%–80% | 261 | 74.4 % | 75.5 % |
| Premier League | 80%–90% | 44 | 82.0 % | 70.5 % |
| La Liga | 0%–10% | 14 | 9.3 % | 21.4 % |
| La Liga | 10%–20% | 169 | 15.9 % | 18.9 % |
| La Liga | 20%–30% | 292 | 25.1 % | 28.4 % |
| La Liga | 30%–40% | 292 | 35.1 % | 40.4 % |
| La Liga | 40%–50% | 271 | 45.0 % | 49.8 % |
| La Liga | 50%–60% | 284 | 55.0 % | 57.7 % |
| La Liga | 60%–70% | 269 | 65.1 % | 68.8 % |
| La Liga | 70%–80% | 215 | 74.7 % | 78.1 % |
| La Liga | 80%–90% | 84 | 83.7 % | 85.7 % |
| La Liga | 90%–100% | 10 | 91.8 % | 90.0 % |
| Serie A | 0%–10% | 9 | 9.1 % | 11.1 % |
| Serie A | 10%–20% | 217 | 16.1 % | 15.7 % |
| Serie A | 20%–30% | 353 | 24.9 % | 23.8 % |
| Serie A | 30%–40% | 311 | 35.0 % | 38.3 % |
| Serie A | 40%–50% | 284 | 45.3 % | 46.8 % |
| Serie A | 50%–60% | 246 | 55.0 % | 54.1 % |
| Serie A | 60%–70% | 287 | 64.8 % | 66.2 % |
| Serie A | 70%–80% | 179 | 74.4 % | 69.8 % |
| Serie A | 80%–90% | 14 | 81.4 % | 64.3 % |
| Bundesliga | 10%–20% | 31 | 17.4 % | 35.5 % |
| Bundesliga | 20%–30% | 128 | 26.2 % | 32.8 % |
| Bundesliga | 30%–40% | 202 | 35.3 % | 35.6 % |
| Bundesliga | 40%–50% | 231 | 45.1 % | 48.9 % |
| Bundesliga | 50%–60% | 232 | 55.3 % | 57.8 % |
| Bundesliga | 60%–70% | 232 | 65.2 % | 65.9 % |
| Bundesliga | 70%–80% | 258 | 75.0 % | 76.0 % |
| Bundesliga | 80%–90% | 191 | 84.1 % | 83.2 % |
| Bundesliga | 90%–100% | 25 | 91.9 % | 92.0 % |
| Ligue 1 | 10%–20% | 56 | 17.0 % | 23.2 % |
| Ligue 1 | 20%–30% | 200 | 25.5 % | 26.5 % |
| Ligue 1 | 30%–40% | 232 | 35.3 % | 36.6 % |
| Ligue 1 | 40%–50% | 226 | 44.9 % | 44.2 % |
| Ligue 1 | 50%–60% | 230 | 54.7 % | 51.7 % |
| Ligue 1 | 60%–70% | 240 | 64.9 % | 62.5 % |
| Ligue 1 | 70%–80% | 237 | 74.9 % | 73.4 % |
| Ligue 1 | 80%–90% | 100 | 84.0 % | 78.0 % |
| Ligue 1 | 90%–100% | 4 | 91.9 % | 75.0 % |

</details>

## Tiros a puerta por equipo

Tiros a puerta de cada equipo. Líneas 2.5 a 5.5 para cada uno.

**Qué se probó.** El mismo modelo con tiros a puerta. Misma rejilla (84 candidatos por liga).

**Sobredispersión (2023–2024).** φ es la varianza de los residuos entre la media: con Poisson debería ser cerca de 1, y si es mayor hay sobredispersión. La familia se eligió por log loss en 2023–2024.

| Liga | φ por equipo | φ total | Mejor Poisson | Mejor binomial negativa | Elegida |
|---|---|---|---|---|---|
| Liga MX | 0.98 | 0.96 | 0.5796 | 0.5793 | binomial negativa |
| Premier League | 1.00 | 0.95 | 0.5546 | 0.5547 | Poisson |
| La Liga | 1.07 | 1.06 | 0.5651 | 0.5650 | binomial negativa |
| Serie A | 0.96 | 0.98 | 0.5753 | 0.5753 | Poisson |
| Bundesliga | 1.01 | 0.90 | 0.5677 | 0.5678 | Poisson |
| Ligue 1 | 1.01 | 0.98 | 0.5643 | 0.5643 | binomial negativa |

**Parámetros elegidos y resultado en 2025.**

| Liga | Parámetros (2023–2024) | Partidos | Log loss modelo | Log loss referencia | Diferencia (IC 95 %) | Brier modelo / ref. | Distribución: diferencia (IC 95 %) | Aprobado |
|---|---|---|---|---|---|---|---|---|
| Liga MX | binomial negativa, ξ = 0.008, encogimiento = 50 | 337 | 0.5789 | 0.6173 | -0.0384 (-0.0602 a -0.0159) | 0.1969 / 0.2140 | -0.0693 (-0.1048 a -0.0328) | sí |
| Premier League | Poisson, ξ = 0.004, encogimiento = 20 | 380 | 0.5836 | 0.6153 | -0.0317 (-0.0502 a -0.0142) | 0.1993 / 0.2129 | -0.0706 (-0.0985 a -0.0412) | sí |
| La Liga | binomial negativa, ξ = 0.002, encogimiento = 20 | 380 | 0.5608 | 0.6095 | -0.0486 (-0.0687 a -0.0278) | 0.1904 / 0.2107 | -0.0846 (-0.1242 a -0.0463) | no |
| Serie A | Poisson, ξ = 0.004, encogimiento = 20 | 380 | 0.5763 | 0.6227 | -0.0464 (-0.0662 a -0.0255) | 0.1965 / 0.2163 | -0.0790 (-0.1128 a -0.0420) | sí |
| Bundesliga | Poisson, ξ = 0.004, encogimiento = 50 | 306 | 0.5638 | 0.6000 | -0.0362 (-0.0557 a -0.0165) | 0.1922 / 0.2067 | -0.0985 (-0.1389 a -0.0615) | sí |
| Ligue 1 | binomial negativa, ξ = 0.004, encogimiento = 20 | 305 | 0.5941 | 0.6306 | -0.0365 (-0.0608 a -0.0123) | 0.2038 / 0.2196 | -0.0547 (-0.0968 a -0.0145) | no |

**Por qué.**

- **Liga MX**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Premier League**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **La Liga**: no aprobado: calibración con desviaciones grandes en 10%–20% (15 % predicho vs 21 % real).
- **Serie A**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Bundesliga**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Ligue 1**: no aprobado: calibración con desviaciones grandes en 80%–90% (85 % predicho vs 79 % real).

<details><summary>Resultados por línea (2025)</summary>

| Liga | Línea | Frecuencia real | Prob. media modelo | Log loss modelo | Log loss ref. | Diferencia (IC 95 %) | Brier modelo / ref. |
|---|---|---|---|---|---|---|---|
| Liga MX | home_over_2_5 | 83.1 % | 83.1 % | 0.4279 | 0.4568 | -0.0288 (-0.0630 a +0.0043) | 0.1319 / 0.1411 |
| Liga MX | home_over_3_5 | 69.7 % | 68.2 % | 0.5921 | 0.6141 | -0.0221 (-0.0584 a +0.0154) | 0.2011 / 0.2115 |
| Liga MX | home_over_4_5 | 49.6 % | 51.7 % | 0.6620 | 0.7005 | -0.0385 (-0.0768 a +0.0017) | 0.2346 / 0.2537 |
| Liga MX | home_over_5_5 | 36.2 % | 36.4 % | 0.6315 | 0.6567 | -0.0252 (-0.0645 a +0.0160) | 0.2193 / 0.2320 |
| Liga MX | away_over_2_5 | 72.1 % | 73.4 % | 0.5550 | 0.5924 | -0.0375 (-0.0690 a -0.0042) | 0.1855 / 0.2013 |
| Liga MX | away_over_3_5 | 55.5 % | 55.1 % | 0.6456 | 0.6877 | -0.0421 (-0.0768 a -0.0064) | 0.2273 / 0.2473 |
| Liga MX | away_over_4_5 | 39.5 % | 37.5 % | 0.6229 | 0.6712 | -0.0483 (-0.0848 a -0.0101) | 0.2151 / 0.2391 |
| Liga MX | away_over_5_5 | 24.6 % | 23.4 % | 0.4941 | 0.5589 | -0.0648 (-0.0998 a -0.0306) | 0.1606 / 0.1859 |
| Premier League | home_over_2_5 | 80.8 % | 81.4 % | 0.4625 | 0.4914 | -0.0289 (-0.0591 a +0.0014) | 0.1459 / 0.1558 |
| Premier League | home_over_3_5 | 63.7 % | 65.5 % | 0.6178 | 0.6638 | -0.0460 (-0.0806 a -0.0117) | 0.2131 / 0.2350 |
| Premier League | home_over_4_5 | 45.5 % | 48.2 % | 0.6755 | 0.7025 | -0.0271 (-0.0620 a +0.0093) | 0.2406 / 0.2547 |
| Premier League | home_over_5_5 | 32.9 % | 32.5 % | 0.6138 | 0.6407 | -0.0269 (-0.0589 a +0.0102) | 0.2124 / 0.2241 |
| Premier League | away_over_2_5 | 74.2 % | 73.5 % | 0.5543 | 0.5715 | -0.0173 (-0.0446 a +0.0110) | 0.1855 / 0.1916 |
| Premier League | away_over_3_5 | 52.1 % | 54.8 % | 0.6466 | 0.6963 | -0.0497 (-0.0782 a -0.0192) | 0.2283 / 0.2516 |
| Premier League | away_over_4_5 | 31.8 % | 36.8 % | 0.5963 | 0.6378 | -0.0415 (-0.0707 a -0.0128) | 0.2056 / 0.2226 |
| Premier League | away_over_5_5 | 21.1 % | 22.5 % | 0.5021 | 0.5183 | -0.0161 (-0.0438 a +0.0113) | 0.1630 / 0.1675 |
| La Liga | home_over_2_5 | 84.5 % | 81.6 % | 0.4006 | 0.4332 | -0.0326 (-0.0549 a -0.0102) | 0.1246 / 0.1316 |
| La Liga | home_over_3_5 | 68.9 % | 65.9 % | 0.5608 | 0.6204 | -0.0596 (-0.0875 a -0.0302) | 0.1921 / 0.2145 |
| La Liga | home_over_4_5 | 51.1 % | 49.1 % | 0.6107 | 0.6943 | -0.0836 (-0.1165 a -0.0489) | 0.2122 / 0.2506 |
| La Liga | home_over_5_5 | 37.4 % | 34.0 % | 0.5756 | 0.6642 | -0.0886 (-0.1288 a -0.0477) | 0.1934 / 0.2355 |
| La Liga | away_over_2_5 | 67.4 % | 68.5 % | 0.6062 | 0.6326 | -0.0264 (-0.0563 a +0.0044) | 0.2090 / 0.2203 |
| La Liga | away_over_3_5 | 51.1 % | 49.0 % | 0.6533 | 0.6954 | -0.0421 (-0.0741 a -0.0092) | 0.2319 / 0.2511 |
| La Liga | away_over_4_5 | 33.7 % | 31.7 % | 0.6246 | 0.6416 | -0.0170 (-0.0526 a +0.0188) | 0.2161 / 0.2245 |
| La Liga | away_over_5_5 | 19.5 % | 18.8 % | 0.4548 | 0.4941 | -0.0393 (-0.0736 a -0.0054) | 0.1439 / 0.1571 |
| Serie A | home_over_2_5 | 75.3 % | 78.3 % | 0.5121 | 0.5631 | -0.0511 (-0.0801 a -0.0219) | 0.1693 / 0.1875 |
| Serie A | home_over_3_5 | 61.3 % | 61.4 % | 0.6059 | 0.6677 | -0.0618 (-0.0916 a -0.0287) | 0.2100 / 0.2374 |
| Serie A | home_over_4_5 | 44.7 % | 44.0 % | 0.6136 | 0.6882 | -0.0746 (-0.1061 a -0.0411) | 0.2137 / 0.2475 |
| Serie A | home_over_5_5 | 31.6 % | 28.9 % | 0.5526 | 0.6247 | -0.0721 (-0.1030 a -0.0380) | 0.1873 / 0.2165 |
| Serie A | away_over_2_5 | 68.2 % | 69.0 % | 0.6035 | 0.6261 | -0.0226 (-0.0551 a +0.0102) | 0.2078 / 0.2172 |
| Serie A | away_over_3_5 | 48.2 % | 49.6 % | 0.6673 | 0.6933 | -0.0260 (-0.0595 a +0.0100) | 0.2368 / 0.2501 |
| Serie A | away_over_4_5 | 33.7 % | 32.2 % | 0.6029 | 0.6394 | -0.0365 (-0.0710 a +0.0016) | 0.2062 / 0.2236 |
| Serie A | away_over_5_5 | 18.4 % | 19.0 % | 0.4525 | 0.4792 | -0.0267 (-0.0589 a +0.0098) | 0.1413 / 0.1507 |
| Bundesliga | home_over_2_5 | 87.9 % | 85.7 % | 0.3456 | 0.3703 | -0.0247 (-0.0471 a -0.0015) | 0.1020 / 0.1066 |
| Bundesliga | home_over_3_5 | 74.2 % | 71.8 % | 0.5240 | 0.5727 | -0.0487 (-0.0761 a -0.0200) | 0.1749 / 0.1921 |
| Bundesliga | home_over_4_5 | 54.6 % | 55.4 % | 0.6649 | 0.6900 | -0.0251 (-0.0585 a +0.0125) | 0.2376 / 0.2484 |
| Bundesliga | home_over_5_5 | 41.8 % | 39.4 % | 0.6407 | 0.6802 | -0.0395 (-0.0766 a -0.0011) | 0.2255 / 0.2436 |
| Bundesliga | away_over_2_5 | 74.5 % | 75.6 % | 0.5450 | 0.5688 | -0.0238 (-0.0515 a +0.0043) | 0.1827 / 0.1904 |
| Bundesliga | away_over_3_5 | 55.6 % | 57.4 % | 0.6476 | 0.6875 | -0.0398 (-0.0726 a -0.0068) | 0.2290 / 0.2472 |
| Bundesliga | away_over_4_5 | 39.9 % | 39.5 % | 0.6407 | 0.6730 | -0.0323 (-0.0692 a +0.0067) | 0.2237 / 0.2400 |
| Bundesliga | away_over_5_5 | 24.5 % | 24.8 % | 0.5023 | 0.5577 | -0.0554 (-0.0931 a -0.0164) | 0.1617 / 0.1853 |
| Ligue 1 | home_over_2_5 | 77.7 % | 81.7 % | 0.4854 | 0.5392 | -0.0537 (-0.0831 a -0.0229) | 0.1602 / 0.1759 |
| Ligue 1 | home_over_3_5 | 66.6 % | 66.5 % | 0.6004 | 0.6389 | -0.0385 (-0.0762 a -0.0024) | 0.2085 / 0.2233 |
| Ligue 1 | home_over_4_5 | 51.8 % | 50.0 % | 0.6533 | 0.6932 | -0.0399 (-0.0822 a +0.0045) | 0.2294 / 0.2500 |
| Ligue 1 | home_over_5_5 | 38.0 % | 35.0 % | 0.6168 | 0.6648 | -0.0480 (-0.0928 a -0.0030) | 0.2100 / 0.2359 |
| Ligue 1 | away_over_2_5 | 66.6 % | 72.1 % | 0.6315 | 0.6525 | -0.0210 (-0.0588 a +0.0169) | 0.2177 / 0.2287 |
| Ligue 1 | away_over_3_5 | 49.8 % | 53.8 % | 0.6794 | 0.7022 | -0.0228 (-0.0627 a +0.0169) | 0.2428 / 0.2545 |
| Ligue 1 | away_over_4_5 | 29.5 % | 36.7 % | 0.5947 | 0.6277 | -0.0330 (-0.0722 a +0.0065) | 0.2045 / 0.2177 |
| Ligue 1 | away_over_5_5 | 21.3 % | 23.1 % | 0.4914 | 0.5264 | -0.0350 (-0.0762 a +0.0061) | 0.1575 / 0.1708 |

</details>

<details><summary>Calibración (2025, rangos de 10 %)</summary>

| Liga | Rango | n | Prob. media | Frecuencia real |
|---|---|---|---|---|
| Liga MX | 0%–10% | 78 | 6.9 % | 12.8 % |
| Liga MX | 10%–20% | 222 | 15.3 % | 18.5 % |
| Liga MX | 20%–30% | 272 | 25.3 % | 27.2 % |
| Liga MX | 30%–40% | 310 | 34.8 % | 35.8 % |
| Liga MX | 40%–50% | 320 | 45.4 % | 47.2 % |
| Liga MX | 50%–60% | 312 | 54.9 % | 55.4 % |
| Liga MX | 60%–70% | 352 | 65.1 % | 63.9 % |
| Liga MX | 70%–80% | 342 | 74.9 % | 71.6 % |
| Liga MX | 80%–90% | 322 | 84.7 % | 83.5 % |
| Liga MX | 90%–100% | 166 | 93.5 % | 91.0 % |
| Premier League | 0%–10% | 90 | 6.5 % | 6.7 % |
| Premier League | 10%–20% | 252 | 15.2 % | 17.9 % |
| Premier League | 20%–30% | 341 | 25.0 % | 27.0 % |
| Premier League | 30%–40% | 372 | 34.9 % | 30.9 % |
| Premier League | 40%–50% | 375 | 45.2 % | 44.0 % |
| Premier League | 50%–60% | 378 | 54.9 % | 50.3 % |
| Premier League | 60%–70% | 379 | 65.2 % | 66.5 % |
| Premier League | 70%–80% | 389 | 74.9 % | 69.9 % |
| Premier League | 80%–90% | 342 | 84.6 % | 81.6 % |
| Premier League | 90%–100% | 122 | 92.8 % | 91.8 % |
| La Liga | 0%–10% | 129 | 7.1 % | 9.3 % |
| La Liga | 10%–20% | 341 | 15.2 % | 21.1 % |
| La Liga | 20%–30% | 347 | 24.9 % | 25.6 % |
| La Liga | 30%–40% | 358 | 34.9 % | 37.7 % |
| La Liga | 40%–50% | 357 | 44.9 % | 44.8 % |
| La Liga | 50%–60% | 356 | 55.0 % | 56.5 % |
| La Liga | 60%–70% | 370 | 65.1 % | 67.3 % |
| La Liga | 70%–80% | 337 | 74.9 % | 76.9 % |
| La Liga | 80%–90% | 281 | 84.7 % | 84.3 % |
| La Liga | 90%–100% | 164 | 94.2 % | 95.7 % |
| Serie A | 0%–10% | 177 | 6.4 % | 7.9 % |
| Serie A | 10%–20% | 335 | 15.2 % | 17.9 % |
| Serie A | 20%–30% | 360 | 25.1 % | 28.1 % |
| Serie A | 30%–40% | 386 | 35.1 % | 33.4 % |
| Serie A | 40%–50% | 352 | 45.0 % | 48.3 % |
| Serie A | 50%–60% | 374 | 54.9 % | 52.4 % |
| Serie A | 60%–70% | 359 | 65.3 % | 65.2 % |
| Serie A | 70%–80% | 322 | 74.9 % | 72.0 % |
| Serie A | 80%–90% | 283 | 84.7 % | 79.2 % |
| Serie A | 90%–100% | 92 | 93.0 % | 96.7 % |
| Bundesliga | 0%–10% | 33 | 6.6 % | 12.1 % |
| Bundesliga | 10%–20% | 158 | 15.5 % | 18.4 % |
| Bundesliga | 20%–30% | 247 | 25.0 % | 28.3 % |
| Bundesliga | 30%–40% | 281 | 35.3 % | 33.8 % |
| Bundesliga | 40%–50% | 283 | 45.1 % | 49.1 % |
| Bundesliga | 50%–60% | 302 | 55.0 % | 51.7 % |
| Bundesliga | 60%–70% | 304 | 65.3 % | 65.8 % |
| Bundesliga | 70%–80% | 340 | 75.0 % | 71.8 % |
| Bundesliga | 80%–90% | 313 | 84.7 % | 86.6 % |
| Bundesliga | 90%–100% | 187 | 93.9 % | 95.2 % |
| Ligue 1 | 0%–10% | 86 | 6.9 % | 12.8 % |
| Ligue 1 | 10%–20% | 216 | 15.5 % | 20.8 % |
| Ligue 1 | 20%–30% | 253 | 25.2 % | 22.5 % |
| Ligue 1 | 30%–40% | 283 | 35.0 % | 36.4 % |
| Ligue 1 | 40%–50% | 289 | 44.8 % | 41.2 % |
| Ligue 1 | 50%–60% | 300 | 55.1 % | 54.3 % |
| Ligue 1 | 60%–70% | 299 | 64.9 % | 57.9 % |
| Ligue 1 | 70%–80% | 316 | 75.0 % | 70.3 % |
| Ligue 1 | 80%–90% | 267 | 84.9 % | 79.0 % |
| Ligue 1 | 90%–100% | 131 | 93.9 % | 91.6 % |

</details>

## Tarjetas totales (sin árbitro)

Tarjetas del partido (amarillas + rojas), sin usar el árbitro. Es lo que el servicio puede dar casi siempre: hoy el árbitro no está cargado antes del partido. Líneas 2.5 a 6.5.

**Qué se probó.** Modelo por equipo: tendencia de cada equipo a recibir tarjetas y del rival a provocarlas, ventaja de local, ξ y encogimiento. Rejilla sin árbitro: ξ ∈ [0.0, 0.002, 0.005, 0.008], encogimiento ∈ [10.0, 20.0, 50.0, 100.0, 200.0, 500.0], Poisson y binomial negativa (48 candidatos). Con árbitro se agrega el efecto de cada árbitro con su propio encogimiento ∈ [20.0, 100.0, 300.0, 1000.0] (192 candidatos).

**Sobredispersión (2023–2024).** φ es la varianza de los residuos entre la media: con Poisson debería ser cerca de 1, y si es mayor hay sobredispersión. La familia se eligió por log loss en 2023–2024.

| Liga | φ por equipo | φ total | Mejor Poisson | Mejor binomial negativa | Elegida |
|---|---|---|---|---|---|
| Liga MX | 0.87 | 1.06 | 0.5867 | 0.5863 | binomial negativa |
| Premier League | 0.94 | 1.13 | 0.5754 | 0.5754 | binomial negativa |
| La Liga | 0.99 | 1.21 | 0.5853 | 0.5835 | binomial negativa |
| Serie A | 0.82 | 0.95 | 0.5507 | 0.5506 | binomial negativa |
| Bundesliga | 0.88 | 1.03 | 0.5712 | 0.5709 | binomial negativa |
| Ligue 1 | 0.93 | 1.10 | 0.5469 | 0.5478 | Poisson |

**Parámetros elegidos y resultado en 2025.**

| Liga | Parámetros (2023–2024) | Partidos | Log loss modelo | Log loss referencia | Diferencia (IC 95 %) | Brier modelo / ref. | Distribución: diferencia (IC 95 %) | Aprobado |
|---|---|---|---|---|---|---|---|---|
| Liga MX | binomial negativa, ξ = 0.008, encogimiento = 100 | 337 | 0.5993 | 0.5898 | +0.0095 (-0.0035 a +0.0237) | 0.2048 / 0.2015 | +0.0158 (-0.0074 a +0.0412) | no |
| Premier League | binomial negativa, ξ = 0.008, encogimiento = 100 | 380 | 0.5611 | 0.5648 | -0.0037 (-0.0165 a +0.0103) | 0.1899 / 0.1911 | -0.0096 (-0.0329 a +0.0151) | no |
| La Liga | binomial negativa, ξ = 0.005, encogimiento = 50 | 380 | 0.6034 | 0.6038 | -0.0004 (-0.0158 a +0.0163) | 0.2072 / 0.2077 | +0.0014 (-0.0292 a +0.0334) | no |
| Serie A | binomial negativa, ξ = 0.005, encogimiento = 50 | 380 | 0.5258 | 0.5545 | -0.0287 (-0.0461 a -0.0119) | 0.1749 / 0.1862 | -0.0557 (-0.0861 a -0.0255) | sí |
| Bundesliga | binomial negativa, ξ = 0.008, encogimiento = 50 | 306 | 0.5729 | 0.5748 | -0.0020 (-0.0199 a +0.0153) | 0.1940 / 0.1949 | -0.0044 (-0.0372 a +0.0282) | no |
| Ligue 1 | Poisson, ξ = 0.002, encogimiento = 100 | 305 | 0.5245 | 0.5418 | -0.0173 (-0.0258 a -0.0090) | 0.1740 / 0.1807 | -0.0319 (-0.0502 a -0.0132) | sí |

**Por qué.**

- **Liga MX**: no aprobado: log loss no mejora con claridad (IC -0.0035 a +0.0237); la distribución no mejora con claridad (IC -0.0074 a +0.0412); líneas peores que la referencia: over_2_5; calibración con desviaciones grandes en 90%–100% (92 % predicho vs 80 % real).
- **Premier League**: no aprobado: log loss no mejora con claridad (IC -0.0165 a +0.0103); la distribución no mejora con claridad (IC -0.0329 a +0.0151).
- **La Liga**: no aprobado: log loss no mejora con claridad (IC -0.0158 a +0.0163); la distribución no mejora con claridad (IC -0.0292 a +0.0334).
- **Serie A**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Bundesliga**: no aprobado: log loss no mejora con claridad (IC -0.0199 a +0.0153); la distribución no mejora con claridad (IC -0.0372 a +0.0282).
- **Ligue 1**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.

<details><summary>Resultados por línea (2025)</summary>

| Liga | Línea | Frecuencia real | Prob. media modelo | Log loss modelo | Log loss ref. | Diferencia (IC 95 %) | Brier modelo / ref. |
|---|---|---|---|---|---|---|---|
| Liga MX | over_2_5 | 84.6 % | 85.6 % | 0.4466 | 0.4310 | +0.0155 (+0.0000 a +0.0327) | 0.1342 / 0.1307 |
| Liga MX | over_3_5 | 73.6 % | 71.4 % | 0.5948 | 0.5814 | +0.0134 (-0.0021 a +0.0300) | 0.2015 / 0.1960 |
| Liga MX | over_4_5 | 56.7 % | 54.6 % | 0.6945 | 0.6886 | +0.0059 (-0.0116 a +0.0242) | 0.2503 / 0.2477 |
| Liga MX | over_5_5 | 37.7 % | 38.3 % | 0.6708 | 0.6632 | +0.0076 (-0.0105 a +0.0263) | 0.2383 / 0.2351 |
| Liga MX | over_6_5 | 27.0 % | 24.7 % | 0.5901 | 0.5848 | +0.0053 (-0.0120 a +0.0228) | 0.1996 / 0.1977 |
| Premier League | over_2_5 | 71.8 % | 73.4 % | 0.5947 | 0.6002 | -0.0054 (-0.0222 a +0.0112) | 0.2023 / 0.2044 |
| Premier League | over_3_5 | 57.1 % | 54.2 % | 0.6829 | 0.6840 | -0.0011 (-0.0194 a +0.0186) | 0.2450 / 0.2454 |
| Premier League | over_4_5 | 38.4 % | 36.0 % | 0.6686 | 0.6672 | +0.0014 (-0.0162 a +0.0208) | 0.2376 / 0.2371 |
| Premier League | over_5_5 | 22.1 % | 21.6 % | 0.5251 | 0.5308 | -0.0057 (-0.0228 a +0.0119) | 0.1710 / 0.1731 |
| Premier League | over_6_5 | 10.5 % | 11.8 % | 0.3344 | 0.3419 | -0.0075 (-0.0212 a +0.0076) | 0.0937 / 0.0954 |
| La Liga | over_2_5 | 81.3 % | 80.6 % | 0.4799 | 0.4835 | -0.0036 (-0.0174 a +0.0103) | 0.1520 / 0.1525 |
| La Liga | over_3_5 | 64.2 % | 64.7 % | 0.6526 | 0.6592 | -0.0066 (-0.0257 a +0.0129) | 0.2301 / 0.2329 |
| La Liga | over_4_5 | 47.6 % | 47.7 % | 0.6957 | 0.6995 | -0.0038 (-0.0253 a +0.0183) | 0.2511 / 0.2532 |
| La Liga | over_5_5 | 33.7 % | 32.4 % | 0.6489 | 0.6426 | +0.0064 (-0.0143 a +0.0286) | 0.2274 / 0.2251 |
| La Liga | over_6_5 | 22.4 % | 20.4 % | 0.5401 | 0.5344 | +0.0056 (-0.0160 a +0.0284) | 0.1757 / 0.1747 |
| Serie A | over_2_5 | 75.8 % | 75.3 % | 0.5576 | 0.5596 | -0.0020 (-0.0255 a +0.0199) | 0.1852 / 0.1855 |
| Serie A | over_3_5 | 55.5 % | 56.3 % | 0.6606 | 0.6991 | -0.0385 (-0.0651 a -0.0120) | 0.2340 / 0.2527 |
| Serie A | over_4_5 | 35.3 % | 37.6 % | 0.6147 | 0.6651 | -0.0504 (-0.0735 a -0.0272) | 0.2130 / 0.2360 |
| Serie A | over_5_5 | 20.3 % | 22.5 % | 0.4883 | 0.5143 | -0.0260 (-0.0477 a -0.0047) | 0.1567 / 0.1654 |
| Serie A | over_6_5 | 9.7 % | 12.2 % | 0.3076 | 0.3343 | -0.0267 (-0.0464 a -0.0062) | 0.0854 / 0.0914 |
| Bundesliga | over_2_5 | 72.9 % | 74.1 % | 0.5854 | 0.5867 | -0.0013 (-0.0211 a +0.0199) | 0.1974 / 0.1985 |
| Bundesliga | over_3_5 | 53.9 % | 55.5 % | 0.6971 | 0.6957 | +0.0014 (-0.0229 a +0.0241) | 0.2513 / 0.2512 |
| Bundesliga | over_4_5 | 35.9 % | 37.6 % | 0.6632 | 0.6621 | +0.0011 (-0.0243 a +0.0260) | 0.2349 / 0.2346 |
| Bundesliga | over_5_5 | 20.6 % | 23.2 % | 0.5071 | 0.5171 | -0.0099 (-0.0321 a +0.0134) | 0.1634 / 0.1667 |
| Bundesliga | over_6_5 | 14.4 % | 13.2 % | 0.4115 | 0.4126 | -0.0011 (-0.0231 a +0.0221) | 0.1228 / 0.1233 |
| Ligue 1 | over_2_5 | 78.0 % | 75.8 % | 0.5084 | 0.5295 | -0.0211 (-0.0330 a -0.0094) | 0.1646 / 0.1725 |
| Ligue 1 | over_3_5 | 59.0 % | 56.4 % | 0.6566 | 0.6795 | -0.0229 (-0.0356 a -0.0100) | 0.2320 / 0.2432 |
| Ligue 1 | over_4_5 | 36.7 % | 37.1 % | 0.6371 | 0.6578 | -0.0207 (-0.0325 a -0.0085) | 0.2234 / 0.2325 |
| Ligue 1 | over_5_5 | 19.3 % | 21.6 % | 0.4783 | 0.4920 | -0.0137 (-0.0243 a -0.0026) | 0.1522 / 0.1563 |
| Ligue 1 | over_6_5 | 11.1 % | 11.3 % | 0.3420 | 0.3500 | -0.0079 (-0.0170 a +0.0012) | 0.0978 / 0.0991 |

</details>

<details><summary>Calibración (2025, rangos de 10 %)</summary>

| Liga | Rango | n | Prob. media | Frecuencia real |
|---|---|---|---|---|
| Liga MX | 0%–10% | 2 | 9.4 % | 50.0 % |
| Liga MX | 10%–20% | 92 | 17.1 % | 23.9 % |
| Liga MX | 20%–30% | 218 | 25.1 % | 29.4 % |
| Liga MX | 30%–40% | 232 | 34.9 % | 33.6 % |
| Liga MX | 40%–50% | 202 | 45.0 % | 48.0 % |
| Liga MX | 50%–60% | 199 | 55.1 % | 58.3 % |
| Liga MX | 60%–70% | 192 | 65.3 % | 65.1 % |
| Liga MX | 70%–80% | 214 | 74.9 % | 75.2 % |
| Liga MX | 80%–90% | 284 | 85.2 % | 83.8 % |
| Liga MX | 90%–100% | 50 | 92.0 % | 80.0 % |
| Premier League | 0%–10% | 161 | 7.9 % | 8.7 % |
| Premier League | 10%–20% | 376 | 15.0 % | 14.9 % |
| Premier League | 20%–30% | 265 | 24.8 % | 25.7 % |
| Premier League | 30%–40% | 233 | 34.6 % | 37.8 % |
| Premier League | 40%–50% | 194 | 44.8 % | 47.9 % |
| Premier League | 50%–60% | 212 | 54.6 % | 55.2 % |
| Premier League | 60%–70% | 174 | 65.2 % | 66.1 % |
| Premier League | 70%–80% | 235 | 74.6 % | 71.9 % |
| Premier League | 80%–90% | 50 | 83.1 % | 80.0 % |
| La Liga | 0%–10% | 13 | 9.2 % | 38.5 % |
| La Liga | 10%–20% | 206 | 16.0 % | 21.8 % |
| La Liga | 20%–30% | 303 | 25.3 % | 27.7 % |
| La Liga | 30%–40% | 238 | 35.1 % | 35.3 % |
| La Liga | 40%–50% | 235 | 44.6 % | 45.5 % |
| La Liga | 50%–60% | 224 | 55.4 % | 53.6 % |
| La Liga | 60%–70% | 212 | 64.8 % | 61.3 % |
| La Liga | 70%–80% | 256 | 75.5 % | 76.2 % |
| La Liga | 80%–90% | 204 | 84.1 % | 82.4 % |
| La Liga | 90%–100% | 9 | 91.6 % | 100.0 % |
| Serie A | 0%–10% | 187 | 7.0 % | 5.9 % |
| Serie A | 10%–20% | 320 | 14.5 % | 12.2 % |
| Serie A | 20%–30% | 278 | 24.5 % | 20.9 % |
| Serie A | 30%–40% | 209 | 35.1 % | 34.0 % |
| Serie A | 40%–50% | 194 | 44.3 % | 42.3 % |
| Serie A | 50%–60% | 192 | 55.0 % | 53.6 % |
| Serie A | 60%–70% | 183 | 64.6 % | 70.5 % |
| Serie A | 70%–80% | 218 | 74.8 % | 72.0 % |
| Serie A | 80%–90% | 109 | 84.3 % | 80.7 % |
| Serie A | 90%–100% | 10 | 92.4 % | 90.0 % |
| Bundesliga | 0%–10% | 115 | 7.4 % | 11.3 % |
| Bundesliga | 10%–20% | 265 | 14.7 % | 17.4 % |
| Bundesliga | 20%–30% | 242 | 24.7 % | 22.3 % |
| Bundesliga | 30%–40% | 191 | 35.3 % | 31.9 % |
| Bundesliga | 40%–50% | 161 | 45.2 % | 46.0 % |
| Bundesliga | 50%–60% | 157 | 55.0 % | 51.0 % |
| Bundesliga | 60%–70% | 164 | 65.4 % | 65.2 % |
| Bundesliga | 70%–80% | 161 | 74.7 % | 71.4 % |
| Bundesliga | 80%–90% | 73 | 83.6 % | 74.0 % |
| Bundesliga | 90%–100% | 1 | 90.7 % | 100.0 % |
| Ligue 1 | 0%–10% | 96 | 7.7 % | 5.2 % |
| Ligue 1 | 10%–20% | 306 | 13.9 % | 11.8 % |
| Ligue 1 | 20%–30% | 244 | 24.4 % | 23.0 % |
| Ligue 1 | 30%–40% | 171 | 36.1 % | 36.8 % |
| Ligue 1 | 40%–50% | 141 | 43.6 % | 42.6 % |
| Ligue 1 | 50%–60% | 170 | 56.0 % | 60.0 % |
| Ligue 1 | 60%–70% | 131 | 63.5 % | 64.1 % |
| Ligue 1 | 70%–80% | 220 | 76.3 % | 80.0 % |
| Ligue 1 | 80%–90% | 46 | 81.2 % | 89.1 % |

</details>

## Tarjetas totales (con árbitro conocido)

Las mismas tarjetas, pero con el efecto del árbitro designado. El servicio solo la usaría cuando el partido ya tenga árbitro en la base. Líneas 2.5 a 6.5.

**Qué se probó.** Modelo por equipo: tendencia de cada equipo a recibir tarjetas y del rival a provocarlas, ventaja de local, ξ y encogimiento. Rejilla sin árbitro: ξ ∈ [0.0, 0.002, 0.005, 0.008], encogimiento ∈ [10.0, 20.0, 50.0, 100.0, 200.0, 500.0], Poisson y binomial negativa (48 candidatos). Con árbitro se agrega el efecto de cada árbitro con su propio encogimiento ∈ [20.0, 100.0, 300.0, 1000.0] (192 candidatos).

**Sobredispersión (2023–2024).** φ es la varianza de los residuos entre la media: con Poisson debería ser cerca de 1, y si es mayor hay sobredispersión. La familia se eligió por log loss en 2023–2024.

| Liga | φ por equipo | φ total | Mejor Poisson | Mejor binomial negativa | Elegida |
|---|---|---|---|---|---|
| Liga MX | 0.86 | 1.04 | 0.5864 | 0.5861 | binomial negativa |
| Premier League | 0.94 | 1.11 | 0.5755 | 0.5755 | Poisson |
| La Liga | 0.94 | 1.12 | 0.5780 | 0.5771 | binomial negativa |
| Serie A | 0.78 | 0.87 | 0.5425 | 0.5425 | Poisson |
| Bundesliga | 0.87 | 1.01 | 0.5715 | 0.5713 | binomial negativa |
| Ligue 1 | 0.92 | 1.09 | 0.5471 | 0.5480 | Poisson |

**Parámetros elegidos y resultado en 2025.**

| Liga | Parámetros (2023–2024) | Partidos | Log loss modelo | Log loss referencia | Diferencia (IC 95 %) | Brier modelo / ref. | Distribución: diferencia (IC 95 %) | Aprobado |
|---|---|---|---|---|---|---|---|---|
| Liga MX | binomial negativa, ξ = 0.008, encogimiento = 100, árbitro = 1000 | 337 | 0.5982 | 0.5898 | +0.0084 (-0.0050 a +0.0231) | 0.2042 / 0.2015 | +0.0142 (-0.0098 a +0.0408) | no |
| Premier League | Poisson, ξ = 0.008, encogimiento = 100, árbitro = 1000 | 380 | 0.5598 | 0.5648 | -0.0051 (-0.0183 a +0.0091) | 0.1894 / 0.1911 | -0.0121 (-0.0368 a +0.0152) | no |
| La Liga | binomial negativa, ξ = 0.005, encogimiento = 50, árbitro = 100 | 380 | 0.5978 | 0.6038 | -0.0060 (-0.0250 a +0.0138) | 0.2046 / 0.2077 | -0.0045 (-0.0424 a +0.0356) | no |
| Serie A | Poisson, ξ = 0.002, encogimiento = 20, árbitro = 20 | 380 | 0.5105 | 0.5545 | -0.0439 (-0.0637 a -0.0237) | 0.1695 / 0.1862 | -0.0810 (-0.1161 a -0.0438) | sí |
| Bundesliga | binomial negativa, ξ = 0.008, encogimiento = 50, árbitro = 1000 | 306 | 0.5716 | 0.5748 | -0.0033 (-0.0214 a +0.0140) | 0.1934 / 0.1949 | -0.0060 (-0.0390 a +0.0272) | no |
| Ligue 1 | Poisson, ξ = 0.002, encogimiento = 100, árbitro = 1000 | 305 | 0.5239 | 0.5418 | -0.0179 (-0.0267 a -0.0094) | 0.1737 / 0.1807 | -0.0332 (-0.0519 a -0.0143) | sí |

**Por qué.**

- **Liga MX**: no aprobado: log loss no mejora con claridad (IC -0.0050 a +0.0231); la distribución no mejora con claridad (IC -0.0098 a +0.0408); líneas peores que la referencia: over_2_5; calibración con desviaciones grandes en 90%–100% (92 % predicho vs 77 % real).
- **Premier League**: no aprobado: log loss no mejora con claridad (IC -0.0183 a +0.0091); la distribución no mejora con claridad (IC -0.0368 a +0.0152).
- **La Liga**: no aprobado: log loss no mejora con claridad (IC -0.0250 a +0.0138); la distribución no mejora con claridad (IC -0.0424 a +0.0356).
- **Serie A**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Bundesliga**: no aprobado: log loss no mejora con claridad (IC -0.0214 a +0.0140); la distribución no mejora con claridad (IC -0.0390 a +0.0272).
- **Ligue 1**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.

<details><summary>Resultados por línea (2025)</summary>

| Liga | Línea | Frecuencia real | Prob. media modelo | Log loss modelo | Log loss ref. | Diferencia (IC 95 %) | Brier modelo / ref. |
|---|---|---|---|---|---|---|---|
| Liga MX | over_2_5 | 84.6 % | 85.8 % | 0.4482 | 0.4310 | +0.0171 (+0.0011 a +0.0352) | 0.1345 / 0.1307 |
| Liga MX | over_3_5 | 73.6 % | 71.7 % | 0.5947 | 0.5814 | +0.0133 (-0.0026 a +0.0304) | 0.2015 / 0.1960 |
| Liga MX | over_4_5 | 56.7 % | 54.8 % | 0.6924 | 0.6886 | +0.0038 (-0.0139 a +0.0223) | 0.2492 / 0.2477 |
| Liga MX | over_5_5 | 37.7 % | 38.4 % | 0.6678 | 0.6632 | +0.0047 (-0.0135 a +0.0238) | 0.2369 / 0.2351 |
| Liga MX | over_6_5 | 27.0 % | 24.6 % | 0.5878 | 0.5848 | +0.0030 (-0.0151 a +0.0207) | 0.1987 / 0.1977 |
| Premier League | over_2_5 | 71.8 % | 74.7 % | 0.5960 | 0.6002 | -0.0042 (-0.0202 a +0.0122) | 0.2027 / 0.2044 |
| Premier League | over_3_5 | 57.1 % | 55.1 % | 0.6814 | 0.6840 | -0.0026 (-0.0209 a +0.0167) | 0.2443 / 0.2454 |
| Premier League | over_4_5 | 38.4 % | 35.9 % | 0.6664 | 0.6672 | -0.0009 (-0.0193 a +0.0196) | 0.2366 / 0.2371 |
| Premier League | over_5_5 | 22.1 % | 20.9 % | 0.5231 | 0.5308 | -0.0078 (-0.0262 a +0.0108) | 0.1704 / 0.1731 |
| Premier League | over_6_5 | 10.5 % | 10.9 % | 0.3320 | 0.3419 | -0.0099 (-0.0245 a +0.0065) | 0.0931 / 0.0954 |
| La Liga | over_2_5 | 81.3 % | 81.8 % | 0.4738 | 0.4835 | -0.0097 (-0.0277 a +0.0085) | 0.1498 / 0.1525 |
| La Liga | over_3_5 | 64.2 % | 65.8 % | 0.6490 | 0.6592 | -0.0103 (-0.0340 a +0.0130) | 0.2278 / 0.2329 |
| La Liga | over_4_5 | 47.6 % | 48.1 % | 0.6945 | 0.6995 | -0.0050 (-0.0303 a +0.0211) | 0.2500 / 0.2532 |
| La Liga | over_5_5 | 33.7 % | 32.2 % | 0.6399 | 0.6426 | -0.0027 (-0.0279 a +0.0234) | 0.2231 / 0.2251 |
| La Liga | over_6_5 | 22.4 % | 19.8 % | 0.5319 | 0.5344 | -0.0026 (-0.0284 a +0.0242) | 0.1723 / 0.1747 |
| Serie A | over_2_5 | 75.8 % | 75.5 % | 0.5403 | 0.5596 | -0.0193 (-0.0498 a +0.0099) | 0.1788 / 0.1855 |
| Serie A | over_3_5 | 55.5 % | 57.2 % | 0.6444 | 0.6991 | -0.0547 (-0.0861 a -0.0212) | 0.2262 / 0.2527 |
| Serie A | over_4_5 | 35.3 % | 39.1 % | 0.5935 | 0.6651 | -0.0716 (-0.0988 a -0.0416) | 0.2036 / 0.2360 |
| Serie A | over_5_5 | 20.3 % | 24.4 % | 0.4800 | 0.5143 | -0.0343 (-0.0608 a -0.0074) | 0.1551 / 0.1654 |
| Serie A | over_6_5 | 9.7 % | 13.9 % | 0.2944 | 0.3343 | -0.0399 (-0.0611 a -0.0197) | 0.0837 / 0.0914 |
| Bundesliga | over_2_5 | 72.9 % | 74.5 % | 0.5866 | 0.5867 | -0.0001 (-0.0204 a +0.0214) | 0.1976 / 0.1985 |
| Bundesliga | over_3_5 | 53.9 % | 55.8 % | 0.6966 | 0.6957 | +0.0009 (-0.0231 a +0.0234) | 0.2511 / 0.2512 |
| Bundesliga | over_4_5 | 35.9 % | 37.7 % | 0.6605 | 0.6621 | -0.0016 (-0.0273 a +0.0232) | 0.2337 / 0.2346 |
| Bundesliga | over_5_5 | 20.6 % | 23.1 % | 0.5041 | 0.5171 | -0.0130 (-0.0357 a +0.0107) | 0.1624 / 0.1667 |
| Bundesliga | over_6_5 | 14.4 % | 13.0 % | 0.4100 | 0.4126 | -0.0026 (-0.0250 a +0.0203) | 0.1225 / 0.1233 |
| Ligue 1 | over_2_5 | 78.0 % | 75.8 % | 0.5077 | 0.5295 | -0.0218 (-0.0339 a -0.0101) | 0.1644 / 0.1725 |
| Ligue 1 | over_3_5 | 59.0 % | 56.4 % | 0.6561 | 0.6795 | -0.0234 (-0.0363 a -0.0104) | 0.2317 / 0.2432 |
| Ligue 1 | over_4_5 | 36.7 % | 37.1 % | 0.6367 | 0.6578 | -0.0211 (-0.0330 a -0.0088) | 0.2232 / 0.2325 |
| Ligue 1 | over_5_5 | 19.3 % | 21.7 % | 0.4774 | 0.4920 | -0.0146 (-0.0256 a -0.0036) | 0.1519 / 0.1563 |
| Ligue 1 | over_6_5 | 11.1 % | 11.3 % | 0.3414 | 0.3500 | -0.0085 (-0.0179 a +0.0009) | 0.0976 / 0.0991 |

</details>

<details><summary>Calibración (2025, rangos de 10 %)</summary>

| Liga | Rango | n | Prob. media | Frecuencia real |
|---|---|---|---|---|
| Liga MX | 0%–10% | 2 | 9.2 % | 50.0 % |
| Liga MX | 10%–20% | 93 | 16.8 % | 23.7 % |
| Liga MX | 20%–30% | 225 | 25.2 % | 28.0 % |
| Liga MX | 30%–40% | 222 | 35.1 % | 35.1 % |
| Liga MX | 40%–50% | 198 | 44.9 % | 45.5 % |
| Liga MX | 50%–60% | 197 | 55.0 % | 58.4 % |
| Liga MX | 60%–70% | 194 | 65.2 % | 69.1 % |
| Liga MX | 70%–80% | 213 | 75.0 % | 73.2 % |
| Liga MX | 80%–90% | 284 | 85.2 % | 84.2 % |
| Liga MX | 90%–100% | 57 | 92.0 % | 77.2 % |
| Premier League | 0%–10% | 191 | 7.5 % | 7.9 % |
| Premier League | 10%–20% | 366 | 14.7 % | 15.8 % |
| Premier League | 20%–30% | 255 | 24.7 % | 26.7 % |
| Premier League | 30%–40% | 222 | 34.6 % | 36.5 % |
| Premier League | 40%–50% | 186 | 45.0 % | 47.3 % |
| Premier League | 50%–60% | 200 | 54.6 % | 58.0 % |
| Premier League | 60%–70% | 164 | 65.1 % | 62.8 % |
| Premier League | 70%–80% | 238 | 74.7 % | 71.0 % |
| Premier League | 80%–90% | 78 | 83.1 % | 79.5 % |
| La Liga | 0%–10% | 34 | 8.3 % | 23.5 % |
| La Liga | 10%–20% | 229 | 15.5 % | 21.0 % |
| La Liga | 20%–30% | 261 | 25.0 % | 25.7 % |
| La Liga | 30%–40% | 230 | 34.7 % | 39.6 % |
| La Liga | 40%–50% | 226 | 44.9 % | 43.4 % |
| La Liga | 50%–60% | 201 | 54.9 % | 52.7 % |
| La Liga | 60%–70% | 209 | 64.8 % | 62.2 % |
| La Liga | 70%–80% | 242 | 75.0 % | 71.1 % |
| La Liga | 80%–90% | 228 | 84.4 % | 83.3 % |
| La Liga | 90%–100% | 40 | 92.4 % | 92.5 % |
| Serie A | 0%–10% | 210 | 6.3 % | 3.3 % |
| Serie A | 10%–20% | 282 | 14.7 % | 11.3 % |
| Serie A | 20%–30% | 259 | 24.7 % | 22.4 % |
| Serie A | 30%–40% | 210 | 35.0 % | 26.7 % |
| Serie A | 40%–50% | 191 | 44.6 % | 43.5 % |
| Serie A | 50%–60% | 199 | 54.9 % | 54.3 % |
| Serie A | 60%–70% | 184 | 64.8 % | 63.6 % |
| Serie A | 70%–80% | 198 | 74.9 % | 73.7 % |
| Serie A | 80%–90% | 132 | 84.9 % | 81.8 % |
| Serie A | 90%–100% | 35 | 92.5 % | 91.4 % |
| Bundesliga | 0%–10% | 118 | 7.3 % | 11.0 % |
| Bundesliga | 10%–20% | 266 | 14.7 % | 16.2 % |
| Bundesliga | 20%–30% | 237 | 24.6 % | 22.8 % |
| Bundesliga | 30%–40% | 184 | 35.1 % | 32.1 % |
| Bundesliga | 40%–50% | 163 | 44.9 % | 49.1 % |
| Bundesliga | 50%–60% | 157 | 54.9 % | 49.7 % |
| Bundesliga | 60%–70% | 160 | 65.2 % | 64.4 % |
| Bundesliga | 70%–80% | 168 | 74.7 % | 70.2 % |
| Bundesliga | 80%–90% | 76 | 83.9 % | 73.7 % |
| Bundesliga | 90%–100% | 1 | 90.6 % | 100.0 % |
| Ligue 1 | 0%–10% | 92 | 7.6 % | 5.4 % |
| Ligue 1 | 10%–20% | 305 | 13.8 % | 11.8 % |
| Ligue 1 | 20%–30% | 249 | 24.3 % | 22.9 % |
| Ligue 1 | 30%–40% | 170 | 36.1 % | 35.9 % |
| Ligue 1 | 40%–50% | 140 | 43.6 % | 43.6 % |
| Ligue 1 | 50%–60% | 171 | 55.9 % | 60.8 % |
| Ligue 1 | 60%–70% | 130 | 63.5 % | 63.1 % |
| Ligue 1 | 70%–80% | 221 | 76.3 % | 79.6 % |
| Ligue 1 | 80%–90% | 47 | 81.3 % | 87.2 % |

</details>

## Resultado al descanso

Resultado al descanso: local, empate o visitante.

**Qué se probó.** Dos caminos: (a) Dixon-Coles ajustado con los marcadores al medio tiempo, rejilla ξ ∈ [0.001, 0.002, 0.003, 0.005] × encogimiento ∈ [2.0, 5.0, 10.0, 20.0, 50.0]; (b) el Dixon-Coles actual del servicio (marcador final) con sus goles esperados multiplicados por la fracción histórica de goles que la liga anota en el primer tiempo (Poisson independientes). Se quedó el de menor log loss en 2023–2024 en cada liga.

**Comparación de los dos caminos (log loss 2023–2024).**

| Liga | Dixon-Coles al descanso | Dixon-Coles actual × fracción | Elegido |
|---|---|---|---|
| Liga MX | 1.0524 | 1.0517 | actual × fracción |
| Premier League | 1.0466 | 1.0365 | actual × fracción |
| La Liga | 1.0393 | 1.0335 | actual × fracción |
| Serie A | 1.0384 | 1.0342 | actual × fracción |
| Bundesliga | 1.0563 | 1.0417 | actual × fracción |
| Ligue 1 | 1.0524 | 1.0480 | actual × fracción |

**Parámetros elegidos y resultado en 2025.**

| Liga | Parámetros (2023–2024) | Partidos | Log loss modelo | Log loss referencia | Diferencia (IC 95 %) | Brier modelo / ref. | Distribución: diferencia (IC 95 %) | Aprobado |
|---|---|---|---|---|---|---|---|---|
| Liga MX | Dixon-Coles actual × fracción de goles en el primer tiempo | 337 | 1.0398 | 1.0679 | -0.0281 (-0.0559 a -0.0012) | 0.6309 / 0.6486 | — | sí |
| Premier League | Dixon-Coles actual × fracción de goles en el primer tiempo | 380 | 1.0436 | 1.0797 | -0.0361 (-0.0593 a -0.0116) | 0.6330 / 0.6548 | — | sí |
| La Liga | Dixon-Coles actual × fracción de goles en el primer tiempo | 380 | 1.0319 | 1.0676 | -0.0357 (-0.0658 a -0.0061) | 0.6236 / 0.6473 | — | sí |
| Serie A | Dixon-Coles actual × fracción de goles en el primer tiempo | 380 | 1.0366 | 1.0761 | -0.0396 (-0.0681 a -0.0093) | 0.6269 / 0.6510 | — | sí |
| Bundesliga | Dixon-Coles actual × fracción de goles en el primer tiempo | 306 | 1.0464 | 1.0916 | -0.0451 (-0.0796 a -0.0103) | 0.6355 / 0.6621 | — | sí |
| Ligue 1 | Dixon-Coles actual × fracción de goles en el primer tiempo | 305 | 1.0542 | 1.0896 | -0.0354 (-0.0659 a -0.0052) | 0.6418 / 0.6607 | — | sí |

**Por qué.**

- **Liga MX**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Premier League**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **La Liga**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Serie A**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Bundesliga**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.
- **Ligue 1**: aprobado. Mejora a la referencia con claridad, ninguna línea queda peor y la calibración no tiene desviaciones grandes.

<details><summary>Resultados por línea (2025)</summary>

| Liga | Línea | Frecuencia real | Prob. media modelo | Log loss modelo | Log loss ref. | Diferencia (IC 95 %) | Brier modelo / ref. |
|---|---|---|---|---|---|---|---|
| Liga MX | home | 40.9 % | 35.8 % | 0.6583 | 0.6846 | -0.0263 (-0.0493 a -0.0027) | 0.2333 / 0.2455 |
| Liga MX | draw | 38.3 % | 39.4 % | 0.6661 | 0.6692 | -0.0030 (-0.0126 a +0.0064) | 0.2366 / 0.2381 |
| Liga MX | away | 20.8 % | 24.8 % | 0.4999 | 0.5123 | -0.0125 (-0.0338 a +0.0084) | 0.1610 / 0.1651 |
| Premier League | home | 38.2 % | 33.7 % | 0.6288 | 0.6661 | -0.0374 (-0.0573 a -0.0167) | 0.2198 / 0.2366 |
| Premier League | draw | 37.9 % | 40.1 % | 0.6636 | 0.6640 | -0.0004 (-0.0096 a +0.0085) | 0.2354 / 0.2355 |
| Premier League | away | 23.9 % | 26.1 % | 0.5366 | 0.5518 | -0.0152 (-0.0337 a +0.0040) | 0.1777 / 0.1826 |
| La Liga | home | 36.1 % | 34.7 % | 0.6345 | 0.6547 | -0.0203 (-0.0474 a +0.0060) | 0.2197 / 0.2310 |
| La Liga | draw | 41.8 % | 42.3 % | 0.6693 | 0.6810 | -0.0117 (-0.0241 a +0.0004) | 0.2382 / 0.2439 |
| La Liga | away | 22.1 % | 23.0 % | 0.5061 | 0.5286 | -0.0225 (-0.0430 a -0.0012) | 0.1657 / 0.1723 |
| Serie A | home | 28.9 % | 29.9 % | 0.5690 | 0.6035 | -0.0345 (-0.0563 a -0.0115) | 0.1930 / 0.2064 |
| Serie A | draw | 43.9 % | 43.8 % | 0.6831 | 0.6868 | -0.0037 (-0.0126 a +0.0050) | 0.2450 / 0.2468 |
| Serie A | away | 27.1 % | 26.3 % | 0.5658 | 0.5847 | -0.0189 (-0.0441 a +0.0062) | 0.1889 / 0.1977 |
| Bundesliga | home | 35.9 % | 34.4 % | 0.6236 | 0.6537 | -0.0301 (-0.0601 a +0.0005) | 0.2170 / 0.2305 |
| Bundesliga | draw | 36.6 % | 36.9 % | 0.6605 | 0.6573 | +0.0032 (-0.0092 a +0.0158) | 0.2340 / 0.2323 |
| Bundesliga | away | 27.5 % | 28.7 % | 0.5507 | 0.5882 | -0.0375 (-0.0648 a -0.0087) | 0.1846 / 0.1993 |
| Ligue 1 | home | 32.8 % | 34.2 % | 0.6107 | 0.6332 | -0.0225 (-0.0481 a +0.0025) | 0.2117 / 0.2206 |
| Ligue 1 | draw | 39.3 % | 39.2 % | 0.6710 | 0.6707 | +0.0003 (-0.0106 a +0.0106) | 0.2391 / 0.2389 |
| Ligue 1 | away | 27.9 % | 26.6 % | 0.5654 | 0.5921 | -0.0267 (-0.0519 a -0.0011) | 0.1911 / 0.2012 |

</details>

<details><summary>Calibración (2025, rangos de 10 %)</summary>

| Liga | Rango | n | Prob. media | Frecuencia real |
|---|---|---|---|---|
| Liga MX | 0%–10% | 5 | 9.3 % | 20.0 % |
| Liga MX | 10%–20% | 121 | 16.1 % | 14.9 % |
| Liga MX | 20%–30% | 233 | 25.3 % | 22.7 % |
| Liga MX | 30%–40% | 363 | 35.8 % | 37.5 % |
| Liga MX | 40%–50% | 255 | 43.1 % | 42.7 % |
| Liga MX | 50%–60% | 31 | 53.6 % | 61.3 % |
| Liga MX | 60%–70% | 3 | 62.0 % | 33.3 % |
| Premier League | 0%–10% | 5 | 8.2 % | 0.0 % |
| Premier League | 10%–20% | 120 | 16.5 % | 12.5 % |
| Premier League | 20%–30% | 288 | 25.2 % | 27.4 % |
| Premier League | 30%–40% | 420 | 35.8 % | 34.8 % |
| Premier League | 40%–50% | 277 | 43.5 % | 44.4 % |
| Premier League | 50%–60% | 27 | 53.2 % | 55.6 % |
| Premier League | 60%–70% | 3 | 62.5 % | 66.7 % |
| La Liga | 0%–10% | 24 | 8.5 % | 12.5 % |
| La Liga | 10%–20% | 164 | 16.1 % | 17.7 % |
| La Liga | 20%–30% | 262 | 24.7 % | 24.8 % |
| La Liga | 30%–40% | 300 | 35.0 % | 33.0 % |
| La Liga | 40%–50% | 313 | 44.5 % | 44.1 % |
| La Liga | 50%–60% | 62 | 53.2 % | 61.3 % |
| La Liga | 60%–70% | 14 | 63.6 % | 57.1 % |
| La Liga | 70%–80% | 1 | 71.0 % | 0.0 % |
| Serie A | 0%–10% | 10 | 8.4 % | 30.0 % |
| Serie A | 10%–20% | 196 | 15.8 % | 15.8 % |
| Serie A | 20%–30% | 245 | 24.8 % | 23.3 % |
| Serie A | 30%–40% | 245 | 35.4 % | 35.1 % |
| Serie A | 40%–50% | 403 | 44.4 % | 44.7 % |
| Serie A | 50%–60% | 38 | 52.7 % | 57.9 % |
| Serie A | 60%–70% | 3 | 63.5 % | 33.3 % |
| Bundesliga | 0%–10% | 12 | 7.6 % | 8.3 % |
| Bundesliga | 10%–20% | 103 | 16.6 % | 15.5 % |
| Bundesliga | 20%–30% | 225 | 25.5 % | 26.7 % |
| Bundesliga | 30%–40% | 361 | 35.4 % | 37.4 % |
| Bundesliga | 40%–50% | 166 | 43.8 % | 41.0 % |
| Bundesliga | 50%–60% | 30 | 53.2 % | 46.7 % |
| Bundesliga | 60%–70% | 16 | 64.4 % | 50.0 % |
| Bundesliga | 70%–80% | 5 | 72.9 % | 80.0 % |
| Ligue 1 | 0%–10% | 8 | 8.5 % | 0.0 % |
| Ligue 1 | 10%–20% | 120 | 16.6 % | 15.0 % |
| Ligue 1 | 20%–30% | 203 | 25.3 % | 27.6 % |
| Ligue 1 | 30%–40% | 334 | 35.9 % | 38.3 % |
| Ligue 1 | 40%–50% | 218 | 43.7 % | 39.4 % |
| Ligue 1 | 50%–60% | 24 | 54.4 % | 41.7 % |
| Ligue 1 | 60%–70% | 7 | 62.1 % | 85.7 % |
| Ligue 1 | 70%–80% | 1 | 72.4 % | 100.0 % |

</details>

## Goles del primer tiempo

Goles del primer tiempo: más o menos de 0.5 y 1.5.

**Qué se probó.** Dos caminos: (a) Dixon-Coles ajustado con los marcadores al medio tiempo, rejilla ξ ∈ [0.001, 0.002, 0.003, 0.005] × encogimiento ∈ [2.0, 5.0, 10.0, 20.0, 50.0]; (b) el Dixon-Coles actual del servicio (marcador final) con sus goles esperados multiplicados por la fracción histórica de goles que la liga anota en el primer tiempo (Poisson independientes). Se quedó el de menor log loss en 2023–2024 en cada liga.

**Comparación de los dos caminos (log loss 2023–2024).**

| Liga | Dixon-Coles al descanso | Dixon-Coles actual × fracción | Elegido |
|---|---|---|---|
| Liga MX | 0.6344 | 0.6351 | Dixon-Coles al descanso |
| Premier League | 0.6084 | 0.6090 | Dixon-Coles al descanso |
| La Liga | 0.6167 | 0.6100 | actual × fracción |
| Serie A | 0.6188 | 0.6177 | actual × fracción |
| Bundesliga | 0.6023 | 0.6028 | Dixon-Coles al descanso |
| Ligue 1 | 0.6236 | 0.6231 | actual × fracción |

**Parámetros elegidos y resultado en 2025.**

| Liga | Parámetros (2023–2024) | Partidos | Log loss modelo | Log loss referencia | Diferencia (IC 95 %) | Brier modelo / ref. | Distribución: diferencia (IC 95 %) | Aprobado |
|---|---|---|---|---|---|---|---|---|
| Liga MX | Dixon-Coles con marcadores al descanso (ξ = 0.002, encogimiento = 50) | 337 | 0.6332 | 0.6309 | +0.0023 (-0.0038 a +0.0086) | 0.2208 / 0.2198 | +0.0028 (-0.0133 a +0.0166) | no |
| Premier League | Dixon-Coles con marcadores al descanso (ξ = 0.001, encogimiento = 10) | 380 | 0.6185 | 0.6210 | -0.0025 (-0.0139 a +0.0082) | 0.2137 / 0.2147 | -0.0019 (-0.0171 a +0.0123) | no |
| La Liga | Dixon-Coles actual × fracción de goles en el primer tiempo | 380 | 0.6029 | 0.6161 | -0.0132 (-0.0275 a +0.0015) | 0.2067 / 0.2124 | -0.0252 (-0.0465 a -0.0033) | no |
| Serie A | Dixon-Coles actual × fracción de goles en el primer tiempo | 380 | 0.6232 | 0.6213 | +0.0019 (-0.0089 a +0.0122) | 0.2158 / 0.2149 | -0.0018 (-0.0187 a +0.0148) | no |
| Bundesliga | Dixon-Coles con marcadores al descanso (ξ = 0.001, encogimiento = 10) | 306 | 0.6010 | 0.6137 | -0.0127 (-0.0261 a +0.0003) | 0.2066 / 0.2122 | -0.0261 (-0.0456 a -0.0064) | no |
| Ligue 1 | Dixon-Coles actual × fracción de goles en el primer tiempo | 305 | 0.6356 | 0.6260 | +0.0097 (-0.0032 a +0.0226) | 0.2213 / 0.2171 | +0.0084 (-0.0092 a +0.0255) | no |

**Por qué.**

- **Liga MX**: no aprobado: log loss no mejora con claridad (IC -0.0038 a +0.0086); la distribución no mejora con claridad (IC -0.0133 a +0.0166).
- **Premier League**: no aprobado: log loss no mejora con claridad (IC -0.0139 a +0.0082); la distribución no mejora con claridad (IC -0.0171 a +0.0123).
- **La Liga**: no aprobado: log loss no mejora con claridad (IC -0.0275 a +0.0015).
- **Serie A**: no aprobado: log loss no mejora con claridad (IC -0.0089 a +0.0122); la distribución no mejora con claridad (IC -0.0187 a +0.0148).
- **Bundesliga**: no aprobado: log loss no mejora con claridad (IC -0.0261 a +0.0003).
- **Ligue 1**: no aprobado: log loss no mejora con claridad (IC -0.0032 a +0.0226); la distribución no mejora con claridad (IC -0.0092 a +0.0255).

<details><summary>Resultados por línea (2025)</summary>

| Liga | Línea | Frecuencia real | Prob. media modelo | Log loss modelo | Log loss ref. | Diferencia (IC 95 %) | Brier modelo / ref. |
|---|---|---|---|---|---|---|---|
| Liga MX | over_0_5 | 72.4 % | 70.9 % | 0.5910 | 0.5902 | +0.0008 (-0.0057 a +0.0075) | 0.2005 / 0.2003 |
| Liga MX | over_1_5 | 39.5 % | 38.2 % | 0.6754 | 0.6715 | +0.0039 (-0.0038 a +0.0116) | 0.2411 / 0.2393 |
| Premier League | over_0_5 | 71.6 % | 72.7 % | 0.5968 | 0.5999 | -0.0030 (-0.0155 a +0.0082) | 0.2035 / 0.2046 |
| Premier League | over_1_5 | 33.4 % | 35.9 % | 0.6402 | 0.6421 | -0.0020 (-0.0156 a +0.0117) | 0.2239 / 0.2248 |
| La Liga | over_0_5 | 70.0 % | 67.7 % | 0.6017 | 0.6122 | -0.0105 (-0.0254 a +0.0054) | 0.2062 / 0.2106 |
| La Liga | over_1_5 | 31.1 % | 32.0 % | 0.6041 | 0.6199 | -0.0158 (-0.0339 a +0.0018) | 0.2072 / 0.2143 |
| Serie A | over_0_5 | 65.5 % | 65.8 % | 0.6472 | 0.6476 | -0.0004 (-0.0133 a +0.0120) | 0.2273 / 0.2274 |
| Serie A | over_1_5 | 27.9 % | 29.4 % | 0.5993 | 0.5950 | +0.0043 (-0.0082 a +0.0167) | 0.2043 / 0.2024 |
| Bundesliga | over_0_5 | 76.8 % | 75.2 % | 0.5388 | 0.5422 | -0.0034 (-0.0174 a +0.0098) | 0.1777 / 0.1784 |
| Bundesliga | over_1_5 | 43.5 % | 41.5 % | 0.6632 | 0.6852 | -0.0220 (-0.0394 a -0.0033) | 0.2355 / 0.2460 |
| Ligue 1 | over_0_5 | 70.2 % | 72.4 % | 0.6227 | 0.6109 | +0.0118 (-0.0028 a +0.0264) | 0.2146 / 0.2099 |
| Ligue 1 | over_1_5 | 33.8 % | 37.4 % | 0.6485 | 0.6410 | +0.0076 (-0.0086 a +0.0237) | 0.2280 / 0.2243 |

</details>

<details><summary>Calibración (2025, rangos de 10 %)</summary>

| Liga | Rango | n | Prob. media | Frecuencia real |
|---|---|---|---|---|
| Liga MX | 20%–30% | 2 | 29.3 % | 50.0 % |
| Liga MX | 30%–40% | 234 | 36.5 % | 41.0 % |
| Liga MX | 40%–50% | 101 | 42.3 % | 35.6 % |
| Liga MX | 60%–70% | 118 | 68.1 % | 66.9 % |
| Liga MX | 70%–80% | 219 | 72.5 % | 75.3 % |
| Premier League | 20%–30% | 66 | 27.3 % | 28.8 % |
| Premier League | 30%–40% | 215 | 35.0 % | 34.9 % |
| Premier League | 40%–50% | 95 | 43.2 % | 31.6 % |
| Premier League | 50%–60% | 5 | 52.8 % | 80.0 % |
| Premier League | 60%–70% | 111 | 66.9 % | 67.6 % |
| Premier League | 70%–80% | 245 | 74.6 % | 72.2 % |
| Premier League | 80%–90% | 23 | 81.4 % | 82.6 % |
| La Liga | 10%–20% | 18 | 18.0 % | 16.7 % |
| La Liga | 20%–30% | 143 | 25.3 % | 25.2 % |
| La Liga | 30%–40% | 155 | 34.3 % | 32.3 % |
| La Liga | 40%–50% | 51 | 43.8 % | 41.2 % |
| La Liga | 50%–60% | 74 | 56.3 % | 62.2 % |
| La Liga | 60%–70% | 177 | 65.6 % | 67.2 % |
| La Liga | 70%–80% | 126 | 74.0 % | 76.2 % |
| La Liga | 80%–90% | 16 | 82.7 % | 81.2 % |
| Serie A | 10%–20% | 8 | 18.2 % | 25.0 % |
| Serie A | 20%–30% | 209 | 26.2 % | 29.7 % |
| Serie A | 30%–40% | 150 | 33.4 % | 26.7 % |
| Serie A | 40%–50% | 12 | 42.2 % | 16.7 % |
| Serie A | 50%–60% | 40 | 57.2 % | 65.0 % |
| Serie A | 60%–70% | 272 | 65.2 % | 64.7 % |
| Serie A | 70%–80% | 67 | 72.5 % | 67.2 % |
| Serie A | 80%–90% | 2 | 81.0 % | 100.0 % |
| Bundesliga | 20%–30% | 21 | 27.3 % | 19.0 % |
| Bundesliga | 30%–40% | 109 | 36.0 % | 33.0 % |
| Bundesliga | 40%–50% | 137 | 44.7 % | 51.8 % |
| Bundesliga | 50%–60% | 38 | 53.2 % | 55.3 % |
| Bundesliga | 60%–70% | 50 | 66.2 % | 78.0 % |
| Bundesliga | 70%–80% | 197 | 75.3 % | 73.6 % |
| Bundesliga | 80%–90% | 60 | 82.1 % | 86.7 % |
| Ligue 1 | 20%–30% | 45 | 26.7 % | 31.1 % |
| Ligue 1 | 30%–40% | 154 | 35.3 % | 35.1 % |
| Ligue 1 | 40%–50% | 91 | 43.5 % | 31.9 % |
| Ligue 1 | 50%–60% | 21 | 54.9 % | 47.6 % |
| Ligue 1 | 60%–70% | 88 | 66.6 % | 73.9 % |
| Ligue 1 | 70%–80% | 189 | 74.4 % | 69.3 % |
| Ligue 1 | 80%–90% | 22 | 82.5 % | 63.6 % |

</details>

## Qué significa para la interfaz

- Solo se muestran los mercados con ✅ en la tabla de resumen, cada uno en su liga. El servicio los devuelve en `extra_markets` con sus líneas, su valor esperado, su distribución y su propio `model_version`.
- Un ❌ no significa que el modelo sea inútil. Significa que en 2025 no superó con claridad a la frecuencia histórica de la liga, o que alguna de sus probabilidades se alejó de lo que pasó. Mostrarlo sería presentar como pronóstico algo que no demostró serlo.
- El modelo de cada mercado se reajusta cada día con los partidos anteriores. Los parámetros (ξ, encogimiento, familia) quedan fijos hasta que se vuelva a correr la selección.
