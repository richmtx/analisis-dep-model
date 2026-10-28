"""Evaluación walk-forward y métricas de probabilidades."""
import itertools
from typing import Callable

import numpy as np
import pandas as pd

from .data import history_before

OUTCOMES = ("H", "D", "A")
PROB_COLS = ("p_home", "p_draw", "p_away")


def fit_as_of(model, matches: pd.DataFrame, date, season: int):
    """Ajusta `model` SOLO con los partidos de días anteriores a `date` (fecha
    local de México; se excluye el mismo día). Devuelve (modelo, historial).
    Es la única regla de corte: la usan el backtest y el servicio HTTP."""
    history = history_before(matches, date)
    model.fit(history, season=season, as_of=pd.Timestamp(date).normalize())
    return model, history


def walk_forward(matches: pd.DataFrame, model, season: int) -> pd.DataFrame:
    """Predice cada partido de `season` con un modelo ajustado SOLO con partidos
    de días anteriores. Se reajusta antes de cada día con partidos, que es igual
    o más estricto que hacerlo por jornada (también cubre partidos reprogramados
    de una jornada que se juegan semanas después)."""
    target = matches[matches["season"] == season]
    rows = []
    for date, day in target.groupby("date", sort=True):
        model, history = fit_as_of(model, matches, date, season)
        for m in day.itertuples():
            playoff = bool(getattr(m, "playoff", False))
            p = model.predict(m.home_id, m.away_id, playoff=playoff)
            rows.append(
                {
                    "fixture_id": m.fixture_id,
                    "date": date,
                    "round": m.round,
                    "home_id": m.home_id,
                    "away_id": m.away_id,
                    "home_goals": m.home_goals,
                    "away_goals": m.away_goals,
                    "result": m.result,
                    "playoff": playoff,
                    "source": getattr(m, "source", "mysql"),
                    "n_history": len(history),
                    **{k: v for k, v in p.items() if k != "top_scores"},
                }
            )
    return pd.DataFrame(rows)


def _onehot(result: pd.Series) -> np.ndarray:
    return np.stack([(result == o).to_numpy(float) for o in OUTCOMES], axis=1)


def per_match_losses(pred: pd.DataFrame) -> pd.DataFrame:
    p = pred[list(PROB_COLS)].to_numpy()
    o = _onehot(pred["result"])
    p_true = (p * o).sum(axis=1)
    return pd.DataFrame(
        {"log_loss": -np.log(np.clip(p_true, 1e-15, None)), "brier": ((p - o) ** 2).sum(axis=1)},
        index=pred.index,
    )


def summary(pred: pd.DataFrame) -> dict:
    losses = per_match_losses(pred)
    p = pred[list(PROB_COLS)].to_numpy()
    accuracy = (np.array(OUTCOMES)[p.argmax(axis=1)] == pred["result"].to_numpy()).mean()
    return {
        "n": len(pred),
        "log_loss": losses["log_loss"].mean(),
        "brier": losses["brier"].mean(),
        "accuracy": accuracy,
    }


def calibration_table(pred: pd.DataFrame, bins: int = 10) -> pd.DataFrame:
    """Agrupa TODAS las probabilidades (local, empate y visitante de cada partido)
    en rangos de 10 % y compara la probabilidad media con la frecuencia real."""
    p = pred[list(PROB_COLS)].to_numpy().ravel()
    o = _onehot(pred["result"]).ravel()
    edges = np.linspace(0, 1, bins + 1)
    b = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    rows = []
    for i in range(bins):
        mask = b == i
        n = int(mask.sum())
        rows.append(
            {
                "rango": f"{edges[i]:.0%}–{edges[i + 1]:.0%}",
                "n": n,
                "prob_media": p[mask].mean() if n else np.nan,
                "frecuencia_real": o[mask].mean() if n else np.nan,
            }
        )
    return pd.DataFrame(rows)


def paired_difference(a: pd.DataFrame, b: pd.DataFrame, metric: str = "log_loss") -> dict:
    """Diferencia media por partido (a − b) con error estándar. Negativo = a es mejor."""
    da = per_match_losses(a)[metric].to_numpy()
    db = per_match_losses(b)[metric].to_numpy()
    diff = da - db
    se = diff.std(ddof=1) / np.sqrt(len(diff))
    return {"mean": diff.mean(), "se": se, "low": diff.mean() - 1.96 * se, "high": diff.mean() + 1.96 * se}


def grid_search(
    matches: pd.DataFrame, factory: Callable[..., object], grid: dict, season: int
) -> pd.DataFrame:
    """Evalúa cada combinación de la rejilla con walk-forward sobre `season`."""
    rows = []
    for vals in itertools.product(*grid.values()):
        c = dict(zip(grid, vals))
        pred = walk_forward(matches, factory(**c), season)
        rows.append({**c, **summary(pred)})
    return pd.DataFrame(rows).sort_values("log_loss").reset_index(drop=True)
