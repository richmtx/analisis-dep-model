# analisis-dep-model

Modelos estadísticos de la plataforma analisis-dep: Liga MX y cinco ligas europeas (Premier League, La Liga,
Serie A, Bundesliga y Ligue 1; ver [reports/europe-2024.md](reports/europe-2024.md)).
Lee los partidos de la base MySQL `analisis_dep` que llena `../analisis-dep-api`, **solo en modo lectura**.
Para las temporadas anteriores a MySQL (2012/2013–2021/2022) usa los resultados de `data/MEX.csv`
(football-data.co.uk). Resultados y decisiones: [reports/mejoras.md](reports/mejoras.md).

## Instalación (PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # y llenar DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME
```

## Uso

```powershell
# Evaluación vigente (historial MySQL + MEX.csv). La temporada 2024 es la prueba final.
python run_evaluation.py seleccion   # 2016–2023: elige parámetros y mejoras, escribe reports/params-v2.json (≈30 min)
python run_evaluation.py final       # evalúa 2024 una sola vez y escribe reports/mejoras.md (≈2 min)
python run_evaluation.py reporte     # solo vuelve a escribir reports/mejoras.md

# Versión 1 (solo MySQL, parámetros elegidos en 2023): reports/backtest-2024.md y reports/market-2024.md
python run_backtest.py --sin-busqueda   # usa reports/params-v1.json; escribe reports/predictions-2024-v1.csv
python compare_market.py

# Ligas europeas (2022/23 historial, 2023/24 selección, 2024/25 prueba final; ≈5 min en total)
python run_europe.py seleccion   # escribe reports/params-europe.json (lo usa el servicio)
python run_europe.py final       # evalúa 2024/25 una sola vez y escribe reports/europe-2024.md
python run_europe.py reporte     # solo vuelve a escribir reports/europe-2024.md

# Mercados adicionales: córners, tiros a puerta, tarjetas y primer tiempo en las seis ligas
# (2022 historial, 2023–2024 selección, 2025 prueba final; ≈25 min con varios núcleos)
python run_mercados.py todo              # selección + prueba final + reports/mercados-2025.md
python run_mercados.py todo --repetir    # lo mismo, recalculando 2025 aunque ya se haya evaluado
python run_mercados.py reporte           # solo vuelve a escribir reports/mercados-2025.md

# Página «Desempeño del modelo»: reports/desempeno.json (lo sirve GET /performance)
python run_desempeno.py              # usa predicciones guardadas; regenera solo las que faltan
python run_desempeno.py --regenerar  # rehace las regeneradas (Liga MX 2023 y 2025, Europa 2025; ≈1 min)

# Página «Escenarios»: backtest del simulador de temporada (Europa 2023–2025, cortes en las jornadas 10, 19 y 28)
python run_escenarios.py   # escribe reports/escenarios-validacion.md y .json (≈30 s); reiniciar serve.py después

# Estudio de viabilidad: Champions, Europa League y Conference entre equipos de las cinco ligas (no toca el servicio)
python run_uefa.py   # europa-viabilidad.md: selección (europa-seleccion.json) y prueba final única (europa-prueba-final.json)
python run_uefa.py --seleccion   # recalcula la selección y verifica que coincide; nunca la reemplaza

# Predicción Dixon-Coles de un partido
python predict.py --equipos
python predict.py "America" "Chivas" --fecha 2025-03-15
python predict.py 8 9


# Servicio HTTP para el backend (solo escucha en 127.0.0.1:8000)
python serve.py

# Pruebas (casi todas necesitan MySQL; las de predicciones, reports/predictions-2024.csv de `run_evaluation.py final`)
python -m pytest
```

## Servicio HTTP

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

## Estructura

- `analisis_model/data.py`: carga de partidos terminados (FT, AET, PEN) con el marcador del tiempo regular.
- `analisis_model/history.py`: historial combinado MySQL + `data/MEX.csv`, sin duplicados, con la fase (regular o liguilla).
- `analisis_model/combine.py`: ensamble Elo + Dixon-Coles y recalibración (modelo principal).
- `analisis_model/parallel.py`: walk-forward de muchas configuraciones en paralelo.
- `analisis_model/models/`: `base.py` (frecuencias), `elo.py` (Elo + logit ordenado), `dixon_coles.py`.
- `analisis_model/evaluation.py`: walk-forward, log loss, Brier, calibración.
- `analisis_model/market.py`: cuotas de `data/MEX.csv`, mapa de equipos `data/team_map.csv` (con equipos históricos,
  id ≥ 900000) y probabilidades sin margen.
- `analisis_model/europe.py`: ligas europeas (partidos de liga regular, CSV de `data/europe/`, mapa
  `data/europe/team_map.csv` con columna de liga, mercado). `run_europe.py`: su evaluación.
- `analisis_model/extra_data.py`, `analisis_model/extra_markets.py`, `analisis_model/models/counts.py`: mercados
  adicionales (estadísticas por equipo, modelo de conteos, primer tiempo, referencia, métricas y regla de
  aprobación). `run_mercados.py`: su evaluación.
- `analisis_model/service.py` y `serve.py`: servicio FastAPI.
- `analisis_model/scenarios.py`: simulación de temporada, desempates, escenarios y partido hipotético;
  `config/zonas.json`: zonas y desempates por liga; `run_escenarios.py`: su validación.
- `analisis_model/uefa.py`, `run_uefa.py` y `uefa_report.py`: estudio de competiciones europeas (fuerza por liga,
  Dixon-Coles conjunto y Elo único). El servicio no los usa.
- `tests/`: pruebas con pytest.
- `analisis_model/config.py`: parámetros por defecto y rejillas de búsqueda.
- `reports/`: reportes, `params.json` (lo que usa el servicio; hoy igual a `params-v1.json`), `params-v2.json` (elegido por `run_evaluation.py`, no activo), `seleccion.json` y `final-2024.json`
  (las predicciones `.csv` no se versionan).
