"""Modelo base: frecuencias históricas de local, empate y visitante."""
import pandas as pd


class BaseRateModel:
    """Predice para todo partido la misma distribución: la proporción histórica
    de victorias locales, empates y victorias visitantes en el historial.

    Se suma `prior` partidos ficticios a cada resultado (suavizado de Laplace)
    para que ninguna probabilidad sea 0 cuando el historial es corto.
    """

    name = "Base"

    def __init__(self, prior: float = 1.0):
        self.prior = prior
        self.probs = (1 / 3, 1 / 3, 1 / 3)

    def fit(self, history: pd.DataFrame, **_) -> "BaseRateModel":
        counts = history["result"].value_counts()
        n = [counts.get(r, 0) + self.prior for r in ("H", "D", "A")]
        total = sum(n)
        self.probs = tuple(x / total for x in n)
        return self

    def predict(self, home_id: int, away_id: int, **_) -> dict:
        p_home, p_draw, p_away = self.probs
        return {"p_home": p_home, "p_draw": p_draw, "p_away": p_away}
