"""Parámetros por defecto de los modelos.

`run_backtest.py` los vuelve a elegir con la temporada 2023 y guarda el
resultado en reports/params.json; `predict.py` usa ese archivo si existe y,
si no, estos valores.
"""
import json

from .db import PROJECT_ROOT

PARAMS_FILE = PROJECT_ROOT / "reports" / "params.json"

DEFAULT_PARAMS = {
    "elo": {"k": 20.0, "home_advantage": 70.0, "season_regression": 0.25},
    "dixon_coles": {"xi": 0.003, "ridge": 1.0},
}

# Rejillas de búsqueda que se evalúan en la temporada 2023 (walk-forward).
ELO_GRID = {
    "k": [10.0, 15.0, 20.0, 30.0, 40.0],
    "home_advantage": [20.0, 40.0, 70.0, 100.0],
    "season_regression": [0.0, 0.25, 0.5],
}
DC_GRID = {
    "xi": [0.0, 0.001, 0.002, 0.003, 0.005, 0.008],
    "ridge": [1.0, 2.0, 5.0, 10.0, 20.0],
}


def load_params() -> dict:
    if PARAMS_FILE.exists():
        saved = json.loads(PARAMS_FILE.read_text(encoding="utf-8"))
        return {k: {**DEFAULT_PARAMS[k], **saved.get(k, {})} for k in DEFAULT_PARAMS}
    return DEFAULT_PARAMS
