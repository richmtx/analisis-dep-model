"""Modelo principal: ensamble de Elo y Dixon-Coles y recalibración opcional.

- Ensamble (mezcla lineal): p = w · p_Elo + (1 − w) · p_DC para local, empate y
  visitante. w se elige en las temporadas de selección.
- Recalibración (temperatura + sesgo): p'_k ∝ exp(a · ln p_k + b_k) con b_visitante
  = 0. a < 1 suaviza las probabilidades, a > 1 las hace más extremas; b_k mueve
  un resultado (p. ej. más empates). Se ajusta con predicciones fuera de muestra
  de las temporadas de selección y solo se usa si mejora fuera de muestra.
"""
import numpy as np
from scipy.optimize import minimize

OUTCOMES = ("home", "draw", "away")


def blend(p_elo: np.ndarray, p_dc: np.ndarray, weight_elo: float) -> np.ndarray:
    """Mezcla lineal de dos matrices n×3 (o vectores de 3)."""
    return weight_elo * np.asarray(p_elo, float) + (1 - weight_elo) * np.asarray(p_dc, float)


def mean_log_loss(p: np.ndarray, y: np.ndarray) -> float:
    """y: índice del resultado real (0 local, 1 empate, 2 visitante)."""
    p = np.asarray(p, float)
    return float(-np.log(np.clip(p[np.arange(len(y)), y], 1e-15, None)).mean())


class Calibrator:
    """p'_k ∝ exp(a · ln p_k + b_k), b = (b_local, b_empate, 0)."""

    def __init__(self, a: float = 1.0, b_home: float = 0.0, b_draw: float = 0.0):
        self.a, self.b_home, self.b_draw = a, b_home, b_draw

    def apply(self, p: np.ndarray) -> np.ndarray:
        p = np.atleast_2d(np.asarray(p, float))
        z = self.a * np.log(np.clip(p, 1e-15, None)) + np.array([self.b_home, self.b_draw, 0.0])
        z -= z.max(axis=1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=1, keepdims=True)

    def fit(self, p: np.ndarray, y: np.ndarray) -> "Calibrator":
        def f(theta):
            return mean_log_loss(Calibrator(*theta).apply(p), y)

        res = minimize(f, x0=[1.0, 0.0, 0.0], method="L-BFGS-B")
        self.a, self.b_home, self.b_draw = (float(v) for v in res.x)
        return self

    def to_dict(self) -> dict:
        return {"a": self.a, "b_home": self.b_home, "b_draw": self.b_draw}


def main_probabilities(elo: dict, dc: dict, cfg: dict) -> dict:
    """Probabilidades del modelo principal a partir de las predicciones de Elo y
    Dixon-Coles (dicts con p_home, p_draw, p_away) y la configuración `main` de
    reports/params.json."""
    pe = np.array([elo["p_home"], elo["p_draw"], elo["p_away"]])
    pd_ = np.array([dc["p_home"], dc["p_draw"], dc["p_away"]])
    p = blend(pe, pd_, cfg.get("weight_elo", 0.0))
    cal = cfg.get("calibration")
    if cal:
        p = Calibrator(**cal).apply(p)[0]
    return dict(zip(OUTCOMES, (float(x) for x in p)))
