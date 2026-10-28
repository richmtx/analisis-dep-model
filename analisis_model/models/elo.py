"""Modelo Elo con ventaja de local.

Parámetros (valores por defecto en config.py, elegidos en la temporada 2023):

- initial (1500): rating de arranque de cada equipo. Solo fija la escala.
- k: cuánto se mueve el rating tras cada partido. K alto = reacciona rápido a
  la forma reciente pero es ruidoso; K bajo = estable pero lento.
- home_advantage: puntos Elo que se suman al local al calcular el resultado
  esperado. Con 400 puntos de escala, 70 puntos ≈ 60 % de puntuación esperada
  para el local entre equipos iguales.
- season_regression: fracción del camino de regreso a 1500 al inicio de cada
  temporada (planteles cambian entre temporadas).
- Multiplicador por diferencia de goles (como el World Football Elo): ganar
  por 2 vale 1.5 veces, por 3 o más (11 + dif) / 8 veces.

Elo solo da un "resultado esperado" (victoria = 1, empate = 0.5), no tres
probabilidades. Para obtener local/empate/visitante se ajusta un logit ordenado
sobre la diferencia de ratings previa a cada partido del historial:

    P(visitante) = σ(c1 − s·d),  P(local) = 1 − σ(c2 − s·d),  empate = el resto

donde d = (R_local + ventaja − R_visitante) / 400. Así la tasa de empates y la
pendiente se aprenden de los datos, usando solo partidos anteriores.
"""
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit


class EloModel:
    name = "Elo"

    def __init__(
        self,
        k: float = 20.0,
        home_advantage: float = 70.0,
        season_regression: float = 0.25,
        initial: float = 1500.0,
        burn_in: int = 90,
    ):
        self.k = k
        self.home_advantage = home_advantage
        self.season_regression = season_regression
        self.initial = initial
        self.burn_in = burn_in  # primeros partidos excluidos del ajuste del logit
        self.ratings: dict[int, float] = {}
        self.logit = (-0.6, 0.6, 1.0)  # c1, c2, s

    @property
    def min_history(self) -> int:
        """Partidos de historial necesarios para ajustar el logit ordenado; con
        menos se quedan los valores iniciales y las probabilidades no sirven."""
        return self.burn_in + 31

    @staticmethod
    def _goal_multiplier(diff: int) -> float:
        diff = abs(diff)
        if diff <= 1:
            return 1.0
        if diff == 2:
            return 1.5
        return (11 + diff) / 8

    def _run_ratings(self, history: pd.DataFrame) -> np.ndarray:
        """Recorre el historial en orden. Los partidos del mismo día usan los
        ratings del inicio del día (ninguno ve el resultado de otro del mismo día).
        Devuelve la diferencia d previa a cada partido."""
        h = history.sort_values(["date", "kickoff_utc"], kind="stable")
        home = h["home_id"].to_numpy()
        away = h["away_id"].to_numpy()
        gd = (h["home_goals"] - h["away_goals"]).to_numpy()
        score = np.where(gd > 0, 1.0, np.where(gd < 0, 0.0, 0.5))
        mult = np.array([self._goal_multiplier(g) for g in gd])
        dates = h["date"].to_numpy()
        seasons = h["season"].to_numpy()
        n = len(h)

        ratings: dict[int, float] = {}
        diffs = np.empty(n)
        season = None
        start = 0
        while start < n:
            end = start
            while end < n and dates[end] == dates[start]:
                end += 1
            if seasons[start] != season:
                season = seasons[start]
                for t in ratings:
                    ratings[t] = self.initial + (1 - self.season_regression) * (ratings[t] - self.initial)
            updates: dict[int, float] = {}
            for i in range(start, end):
                rh = ratings.get(home[i], self.initial)
                ra = ratings.get(away[i], self.initial)
                d = (rh + self.home_advantage - ra) / 400.0
                diffs[i] = d
                delta = self.k * mult[i] * (score[i] - 1.0 / (1.0 + 10.0 ** (-d)))
                updates[home[i]] = updates.get(home[i], 0.0) + delta
                updates[away[i]] = updates.get(away[i], 0.0) - delta
            for t, delta in updates.items():
                ratings[t] = ratings.get(t, self.initial) + delta
            start = end
        self.ratings = ratings
        # devuelve las diferencias en el orden original del historial
        out = np.empty(n)
        out[history.index.get_indexer(h.index)] = diffs
        return out

    def _fit_logit(self, d: np.ndarray, result: np.ndarray) -> None:
        y = np.select([result == "A", result == "D"], [0, 1], 2)

        def nll(theta):
            c1, log_gap, s = theta
            c2 = c1 + np.exp(log_gap)
            p_a = expit(c1 - s * d)
            p_ad = expit(c2 - s * d)
            probs = np.stack([p_a, p_ad - p_a, 1 - p_ad], axis=1)
            return -np.log(np.clip(probs[np.arange(len(y)), y], 1e-12, None)).sum()

        c1, c2, s = self.logit
        res = minimize(nll, x0=[c1, np.log(max(c2 - c1, 1e-3)), s], method="L-BFGS-B")
        c1, log_gap, s = res.x
        self.logit = (c1, c1 + np.exp(log_gap), s)

    def fit(self, history: pd.DataFrame, season: int | None = None, **_) -> "EloModel":
        """`season`: temporada del partido a predecir. Si es nueva respecto al
        historial, se aplica ya la regresión a la media de inicio de temporada."""
        diffs = self._run_ratings(history)
        if season is not None and len(history) and season != history["season"].iloc[-1]:
            for t in self.ratings:
                self.ratings[t] = self.initial + (1 - self.season_regression) * (self.ratings[t] - self.initial)
        if len(history) >= self.min_history:
            self._fit_logit(diffs[self.burn_in:], history["result"].to_numpy()[self.burn_in:])
        return self

    def predict(self, home_id: int, away_id: int) -> dict:
        rh = self.ratings.get(home_id, self.initial)
        ra = self.ratings.get(away_id, self.initial)
        d = (rh + self.home_advantage - ra) / 400.0
        c1, c2, s = self.logit
        p_away = float(expit(c1 - s * d))
        p_home = float(1 - expit(c2 - s * d))
        return {
            "p_home": p_home,
            "p_draw": 1 - p_home - p_away,
            "p_away": p_away,
            "elo_home": rh,
            "elo_away": ra,
        }
