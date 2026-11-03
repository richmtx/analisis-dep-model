"""Parámetros por defecto de los modelos.

reports/params.json es lo que usa el servicio. Hoy es la versión 1 (solo MySQL,
elegidos en 2023 por `run_backtest.py`, copia de reports/params-v1.json).
`run_evaluation.py seleccion` elige la versión 2 (historial MySQL + MEX.csv,
modelo principal) con las temporadas 2016–2023 y la guarda en
reports/params-v2.json; no se activó porque perdió en la prueba final de 2024.
"""
import json

from .db import PROJECT_ROOT

PARAMS_FILE = PROJECT_ROOT / "reports" / "params.json"
PARAMS_V1_FILE = PROJECT_ROOT / "reports" / "params-v1.json"

DEFAULT_PARAMS = {
    "elo": {"k": 20.0, "home_advantage": 70.0, "season_regression": 0.25},
    "dixon_coles": {"xi": 0.003, "ridge": 1.0},
}

# Rejillas de run_backtest.py (versión 1), que se evalúan en la temporada 2023.
ELO_GRID = {
    "k": [10.0, 15.0, 20.0, 30.0, 40.0],
    "home_advantage": [20.0, 40.0, 70.0, 100.0],
    "season_regression": [0.0, 0.25, 0.5],
}
DC_GRID = {
    "xi": [0.0, 0.001, 0.002, 0.003, 0.005, 0.008],
    "ridge": [1.0, 2.0, 5.0, 10.0, 20.0],
}


# Con menos partidos previos de un equipo, su predicción es poco confiable:
# predict.py avisa y el servicio HTTP no predice.
MIN_TEAM_MATCHES = 10


MODEL_VERSION_MAX = 100  # columna predictions.model_version del backend


def model_version(params: dict) -> str:
    """Texto que identifica el modelo y sus parámetros.

    Versión 1 (solo MySQL): 'elo-k15-ha20-reg0.25_dc-xi0.002-l2_10_t2023'.
    Versión 2 (MySQL + MEX.csv), p. ej.
    'v2-ens0.5_elo-k20-ha20-r0.25-n100-th2x0.5-ph_dc-xi0.002-l10-n0.2-th20-ph_cal_h2012_s2016-2023'."""
    e, d = params["elo"], params["dixon_coles"]
    if params.get("version") != 2:
        tuned = params.get("tuned_on_season")
        return (
            f"elo-k{e['k']:g}-ha{e['home_advantage']:g}-reg{e['season_regression']:g}"
            f"_dc-xi{d['xi']:g}-l2_{d['ridge']:g}"
            + (f"_t{tuned}" if tuned is not None else "")
        )
    m = params["main"]
    head = {"ensemble": f"ens{m['weight_elo']:g}", "elo": "elo", "dixon_coles": "dc"}[m["model"]]
    elo = f"elo-k{e['k']:g}-ha{e['home_advantage']:g}-r{e['season_regression']:g}-n{e.get('newcomer_offset', 0):g}"
    if e.get("team_home_k"):
        elo += f"-th{e['team_home_k']:g}x{e.get('team_home_regression', 0.5):g}"
    if e.get("use_phase"):
        elo += "-ph"
    dc = f"dc-xi{d['xi']:g}-l{d['ridge']:g}-n{d.get('newcomer_prior', 0):g}"
    if d.get("team_home_ridge") is not None:
        dc += f"-th{d['team_home_ridge']:g}"
    if d.get("use_phase"):
        dc += "-ph"
    s0, s1 = params["tuned_on_seasons"]
    v = f"v2-{head}_{elo}_{dc}{'_cal' if m.get('calibration') else ''}_h{params['history']['first_season']}_s{s0}-{s1}"
    if len(v) > MODEL_VERSION_MAX:
        raise ValueError(f"model_version tiene {len(v)} caracteres (máximo {MODEL_VERSION_MAX}): {v}")
    return v


def load_params(path=None) -> dict:
    """reports/params.json completo (o `path`); sin archivo, los valores por
    defecto (versión 1, sin modelo principal)."""
    path = PARAMS_FILE if path is None else path
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        return {**saved, **{k: {**DEFAULT_PARAMS[k], **saved.get(k, {})} for k in DEFAULT_PARAMS}}
    return DEFAULT_PARAMS


# ------------------------------------------------------------- ligas europeas
# Los mismos parámetros para las cinco ligas, elegidos con 2023/24 por
# `run_europe.py seleccion`. Liga MX no los usa.
PARAMS_EUROPE_FILE = PROJECT_ROOT / "reports" / "params-europe.json"


def europe_model_version(league_api_id: int, params: dict) -> str:
    """Texto que identifica el modelo de una liga europea, p. ej.
    'eu39-elo-k20-ha60-r0.3-n100_dc-xi0.002-l5-n0.2_t2023'. Empieza con el id
    de la liga, así cada liga tiene su propia versión."""
    e, d = params["elo"], params["dixon_coles"]
    v = (
        f"eu{int(league_api_id)}"
        f"-elo-k{e['k']:g}-ha{e['home_advantage']:g}-r{e['season_regression']:g}-n{e.get('newcomer_offset', 0):g}"
        f"_dc-xi{d['xi']:g}-l{d['ridge']:g}-n{d.get('newcomer_prior', 0):g}"
        f"_t{params['tuned_on_season']}"
    )
    if len(v) > MODEL_VERSION_MAX:
        raise ValueError(f"model_version tiene {len(v)} caracteres (máximo {MODEL_VERSION_MAX}): {v}")
    return v
