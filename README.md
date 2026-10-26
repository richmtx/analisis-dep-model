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
```

## Estructura

- `analisis_model/data.py`: carga de partidos terminados (FT, AET, PEN) con el marcador del tiempo regular.
- `analisis_model/models/`: `base.py` (frecuencias), `elo.py` (Elo + logit ordenado), `dixon_coles.py`.
- `analisis_model/evaluation.py`: walk-forward, log loss, Brier, calibración.
- `analisis_model/config.py`: parámetros por defecto y rejillas de búsqueda.
- `reports/`: reporte y parámetros elegidos (las predicciones `.csv` no se versionan).
