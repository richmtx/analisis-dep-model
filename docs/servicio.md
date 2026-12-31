# Servicio HTTP: referencia técnica

Detalle de los campos de cada endpoint del servicio de analisis-dep-model. Resumen en el [README](../README.md).

Solo lo usa el backend `../analisis-dep-api` en la misma máquina; no tiene CORS y no escucha fuera de 127.0.0.1.

- `GET /health`: conexión a MySQL, si cargó `reports/params.json`, `model_version` y estado de las cuotas.
- `POST /predictions` con `{"fixture_ids": [1375861]}` (ids de API-Football, máximo 50). Devuelve
  `predictions` (Elo, Dixon-Coles, mercado Pinnacle al cierre o `null`, `intervals: null`) y `errors`
  (`not_found`, `insufficient_history`, `unsupported_competition`, `model_error`).
- Ligas soportadas: Liga MX (262) y, si existe `reports/params-europe.json`, Premier League (39), La Liga (140),
  Serie A (135), Bundesliga (78) y Ligue 1 (61). Cada liga europea tiene su propio `model_version` (`eu<liga>-…`),
  usa solo sus partidos de liga regular y el mercado de Pinnacle de `data/europe/`. El `model_version` de arriba
  de la respuesta y de `/health` sigue siendo el de Liga MX; `/health` trae `supported_leagues` con la versión de
  cada liga. Los partidos de promoción o desempate y las demás ligas responden `unsupported_competition`.
- Campos nuevos y opcionales: `main` (modelo principal: `model`, `home`, `draw`, `away`, `weight_elo`,
  `calibrated`, `playoff`) y `history.csv_matches`. Los demás campos no cambiaron de forma.
- `response_schema_version` (arriba de la respuesta): 2 = `dixon_coles` trae además `score_matrix`, `totals`,
  `team_totals`, `double_chance`, `clean_sheet` y `margin`; 3 = cada predicción trae además `extra_markets`.
- `extra_markets`: solo los mercados adicionales **aprobados** para la liga del partido en la prueba final 2025
  (`reports/mercados-aprobados.json`, ver `reports/mercados-2025.md`): `corners` (`total`, `home`, `away`),
  `shots_on_target` (`total`, `home`, `away`), `cards` (`total`) y `first_half` (`result`, `goals`). Cada uno trae su
  `model_version`, `expected`, `distribution` (de 0 a `distribution_max`; el último valor es «ese número o más») y
  `lines` (`over_x_5` / `under_x_5`). Sin mercados aprobados en la liga, `extra_markets` es `{}`; sin el archivo,
  no aparece. `/health` trae `extra_markets.leagues` con los aprobados de cada liga.
- Cada predicción usa solo partidos de días anteriores al del partido (`evaluation.fit_as_of`, la misma
  regla de la evaluación), con MySQL más el CSV de las temporadas anteriores a MySQL. Los modelos ajustados se guardan en memoria por fecha de corte.
- `GET /performance`: `reports/desempeno.json` tal cual (`run_desempeno.py`), leído al arrancar: 1X2 contra Pinnacle
  al cierre por liga y temporada (2023, 2024 y 2025, prueba final), desempeño por tamaño del desacuerdo con el mercado,
  mercados nuevos de `reports/mercados-final-2025.json` y definiciones para la interfaz. Sin el archivo responde 503
  con el motivo; `/health` trae `performance` (`loaded`, `generated_at`, `error`). Usa las cuotas de 2025/26 de
  `data/europe/2526/`, que el servicio no carga para `/predictions`.
- `GET /ratings?league=262&date=2026-12-06` (`date` opcional, por defecto hoy en México): fuerza de cada equipo de la
  temporada actual de la liga según el modelo, con los partidos anteriores a `date`: Elo, ataque y defensa de
  Dixon-Coles, goles esperados contra un rival promedio de local y de visitante, posición en cada medida, partidos
  usados y marcas (`newly_promoted`, `few_matches`, `insufficient_history`). Sale del mismo ajuste que `/predictions`
  para ese día. El modelo usa una sola ventaja de local por liga (`league.home_advantage`).
- `GET /ratings/history?league=262&team=2295,2287` (uno o dos ids de API-Football): evolución cada 7 días en la
  temporada actual; cada punto usa solo partidos anteriores a su fecha. `serve.py` la precalcula en segundo plano al
  arrancar (≈10 s las seis ligas; estado en `/health` → `ratings`). Código en `analisis_model/ratings.py`.
- `GET /simulation?league=39`: simulación Monte Carlo del resto de la temporada (10,000 simulaciones, semilla fija)
  con el Dixon-Coles de `/predictions` y los ratings de hoy **fijos** durante toda la simulación. Por equipo: puntos
  actuales y esperados (promedio, 10 % y 90 %), probabilidad de cada posición, del título y de cada zona de
  `config/zonas.json` (valores a verificar cada temporada). Trae `table_check` (tabla calculada contra la tabla
  `standings` del backend, con el motivo de cada diferencia; los ajustes de puntos de la tabla guardada se aplican),
  `pending_fixtures`, `checks` (sumas de 100 %), `validation` (resumen de `reports/escenarios-validacion.json`) y
  `definitions`. En caché por liga y día (se recalcula si cambian los resultados); `serve.py` la precalcula al arrancar.
- `POST /simulation` con `{"league": 39, "fixed_results": [{"fixture_id": 1557507, "result": "home"}, {"fixture_id": …,
  "home_goals": 2, "away_goals": 0}]}`: escenario «¿y si…?» con la misma semilla; cada equipo trae `delta_vs_base`
  (puntos porcentuales y puntos esperados).
- `POST /hypothetical` con `{"league": 39, "home_team_id": 42, "away_team_id": 50, "venue": "home" | "neutral"}` (ids de
  API-Football de la temporada actual): lo mismo que `/predictions` (Elo, Dixon-Coles con sus mercados y
  `extra_markets` aprobados) más `extra_markets_omitted`. En cancha neutral la ventaja de local se reparte por igual
  (`neutral_method`; no validado: no hay partidos en cancha neutral en los datos).
- Escenarios solo para las cinco ligas europeas. Liga MX responde 409 `{"code": "league_disabled", "message": "No
  disponible: se habilitará en el Clausura 2027."}` (se habilita en `config/zonas.json`). Código en
  `analisis_model/scenarios.py`; estado en `/health` → `simulation`.
- Documentación interactiva en http://127.0.0.1:8000/docs.