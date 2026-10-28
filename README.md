# analisis-dep-model

Modelos estadísticos de la plataforma analisis-dep (por ahora solo Liga MX).
Lee los partidos de la base MySQL `analisis_dep` que llena `../analisis-dep-api`, **solo en modo lectura**.

## Instalación (PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # y llenar DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME
```

## Uso

```powershell
# Evaluación walk-forward de la temporada 2024 (≈3 min). Escribe reports/backtest-2024.md
python run_backtest.py
python run_backtest.py --sin-busqueda   # reutiliza reports/params.json, sin buscar parámetros

# Predicción Dixon-Coles de un partido
python predict.py --equipos
python predict.py "America" "Chivas" --fecha 2025-03-15
python predict.py 8 9

# Comparación contra el mercado (Pinnacle y promedio) en 2024. Escribe reports/market-2024.md
python compare_market.py

# Servicio HTTP para el backend (solo escucha en 127.0.0.1:8000)
python serve.py

# Pruebas (necesitan MySQL y reports/predictions-2024.csv)
python -m pytest
```

## Servicio HTTP

Solo lo usa el backend `../analisis-dep-api` en la misma máquina; no tiene CORS y no escucha fuera de 127.0.0.1.

- `GET /health`: conexión a MySQL, si cargó `reports/params.json`, `model_version` y estado de las cuotas.
- `POST /predictions` con `{"fixture_ids": [1375861]}` (ids de API-Football, máximo 50). Devuelve
  `predictions` (Elo, Dixon-Coles, mercado Pinnacle al cierre o `null`, `intervals: null`) y `errors`
  (`not_found`, `insufficient_history`, `unsupported_competition`, `model_error`).
- Cada predicción usa solo partidos de días anteriores al del partido (`evaluation.fit_as_of`, la misma
  regla del backtest). Los modelos ajustados se guardan en memoria por fecha de corte.
- Documentación interactiva en http://127.0.0.1:8000/docs.

## Estructura

- `analisis_model/data.py`: carga de partidos terminados (FT, AET, PEN) con el marcador del tiempo regular.
- `analisis_model/models/`: `base.py` (frecuencias), `elo.py` (Elo + logit ordenado), `dixon_coles.py`.
- `analisis_model/evaluation.py`: walk-forward, log loss, Brier, calibración.
- `analisis_model/market.py`: cuotas de `data/MEX.csv`, mapa de equipos `data/team_map.csv` y probabilidades sin margen.
- `analisis_model/service.py` y `serve.py`: servicio FastAPI.
- `tests/`: pruebas con pytest.
- `analisis_model/config.py`: parámetros por defecto y rejillas de búsqueda.
- `reports/`: reporte y parámetros elegidos (las predicciones `.csv` no se versionan).
