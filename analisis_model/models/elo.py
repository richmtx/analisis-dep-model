"""Modelo Elo con ventaja de local.

Parámetros (los elegidos están en reports/params.json):

- initial (1500): rating de arranque de los equipos de la primera temporada del
  historial. Solo fija la escala.
- newcomer_offset: un equipo que aparece por primera vez DESPUÉS de la primera
  temporada del historial (casi siempre un ascendido o una franquicia nueva)
  arranca con `initial − newcomer_offset`. No hereda el rating del equipo cuyo
  lugar ocupa. Con 0 arranca en el promedio, como antes.
- k: cuánto se mueve el rating tras cada partido. K alto = reacciona rápido a
  la forma reciente pero es ruidoso; K bajo = estable pero lento.
- home_advantage: puntos Elo que se suman al local al calcular el resultado
  esperado. Con 400 puntos de escala, 70 puntos ≈ 60 % de puntuación esperada
  para el local entre equipos iguales.
- season_regression: fracción del camino de regreso a 1500 al inicio de cada
  temporada (planteles cambian entre temporadas).
- Multiplicador por diferencia de goles (como el World Football Elo): ganar
  por 2 vale 1.5 veces, por 3 o más (11 + dif) / 8 veces.
- team_home_k (0 = apagado): ventaja de local propia de cada equipo. Cada equipo
  tiene un ajuste h que mide cuánto mejor rinde de local que de visitante; la
  diferencia de un partido suma (h_local + h_visitante) / 2. Tras cada partido
  ambos h se mueven team_home_k · mult · (resultado − esperado); el encogimiento
  hacia el promedio de la liga (h = 0) viene de usar un K chico y de
  team_home_regression, la fracción que regresa a 0 al inicio de cada temporada.
- use_phase: el logit ordenado aprende un desplazamiento hacia el local y un
  cambio en la tasa de empates para liguilla y repechaje.

Elo solo da un "resultado esperado" (victoria = 1, empate = 0.5), no tres
probabilidades. Para obtener local/empate/visitante se ajusta un logit ordenado
sobre la diferencia de ratings previa a cada partido del historial:

    P(visitante) = σ(c1 − g·L − z),  P(local) = 1 − σ(c2 + g·L − z),  z = s·d + b·L

donde d = (R_local + ventaja − R_visitante) / 400 y L = 1 en liguilla (b = g = 0
si use_phase es falso). Así la tasa de empates y la pendiente se aprenden de los
datos, usando solo partidos anteriores.

Ajuste incremental: los ratings de un día solo dependen de los partidos
anteriores, así que si el historial nuevo es el anterior más días posteriores,
`fit` continúa desde donde iba en vez de recorrer todo otra vez. Si el historial
cambió en cualquier punto, se recalcula desde cero; el resultado es el mismo.
"""
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit

PROB_FLOOR = 1e-12


class EloModel:
    name = "Elo"

    def __init__(
        self,
        k: float = 20.0,
        home_advantage: float = 70.0,
        season_regression: float = 0.25,
        initial: float = 1500.0,
        burn_in: int = 90,
        newcomer_offset: float = 0.0,
        team_home_k: float = 0.0,
        team_home_regression: float = 0.5,
        use_phase: bool = False,
    ):
        self.k = k
        self.home_advantage = home_advantage
        self.season_regression = season_regression
        self.initial = initial
        self.burn_in = burn_in  # primeros partidos excluidos del ajuste del logit
        self.newcomer_offset = newcomer_offset
        self.team_home_k = team_home_k
        self.team_home_regression = team_home_regression
        self.use_phase = use_phase
        self.ratings: dict[int, float] = {}
        self.team_home: dict[int, float] = {}
        self.logit = (-0.6, 0.6, 1.0, 0.0, 0.0)  # c1, c2, s, b (liguilla), g (liguilla)
        self._reset_state()

    # ---------------------------------------------------------------- estado
    def _reset_state(self) -> None:
        self._r: dict[int, float] = {}  # ratings al final del historial procesado
        self._h: dict[int, float] = {}
        self._season = None
        self._first_season = None
        self._n = 0
        self._last_date = None
        self._sig = None  # arrays del historial procesado, para detectar cambios
        self._diffs = np.empty(0)

    @property
    def min_history(self) -> int:
        """Partidos de historial necesarios para ajustar el logit ordenado; con
        menos se quedan los valores iniciales y las probabilidades no sirven."""
        return self.burn_in + 31

    @staticmethod
    def _goal_multiplier(gd: np.ndarray) -> np.ndarray:
        a = np.abs(gd)
        return np.where(a <= 1, 1.0, np.where(a == 2, 1.5, (11 + a) / 8))

    def _start_rating(self, team) -> float:
        newcomer = self._season != self._first_season
        return self.initial - (self.newcomer_offset if newcomer else 0.0)

    def _regress(self, r: dict, h: dict) -> None:
        for t in r:
            r[t] = self.initial + (1 - self.season_regression) * (r[t] - self.initial)
        for t in h:
            h[t] = (1 - self.team_home_regression) * h[t]

    def _process(self, home, away, gd, dates, seasons, start: int) -> np.ndarray:
        """Procesa los partidos [start:] (ya ordenados) y devuelve su d previa.
        Los partidos del mismo día usan los ratings del inicio del día."""
        n = len(home)
        score = np.where(gd > 0, 1.0, np.where(gd < 0, 0.0, 0.5))
        mult = self._goal_multiplier(gd)
        r, h = self._r, self._h
        diffs = np.empty(n - start)
        i = start
        while i < n:
            end = i
            while end < n and dates[end] == dates[i]:
                end += 1
            if seasons[i] != self._season:
                if self._first_season is None:
                    self._first_season = seasons[i]
                self._season = seasons[i]
                self._regress(r, h)
            upd_r: dict = {}
            upd_h: dict = {}
            for j in range(i, end):
                hi, ai = home[j], away[j]
                if hi not in r:
                    r[hi] = self._start_rating(hi)
                if ai not in r:
                    r[ai] = self._start_rating(ai)
                d = (r[hi] + self.home_advantage - r[ai] + 0.5 * (h.get(hi, 0.0) + h.get(ai, 0.0))) / 400.0
                diffs[j - start] = d
                x = mult[j] * (score[j] - 1.0 / (1.0 + 10.0 ** (-d)))
                upd_r[hi] = upd_r.get(hi, 0.0) + self.k * x
                upd_r[ai] = upd_r.get(ai, 0.0) - self.k * x
                if self.team_home_k:
                    # h = rendimiento de local − de visitante: sube si el local rinde de más
                    # y si el visitante rinde de menos (ambos con el mismo signo de x).
                    upd_h[hi] = upd_h.get(hi, 0.0) + self.team_home_k * x
                    upd_h[ai] = upd_h.get(ai, 0.0) + self.team_home_k * x
            for t, v in upd_r.items():
                r[t] += v
            for t, v in upd_h.items():
                h[t] = h.get(t, 0.0) + v
            i = end
        return diffs

    def _run_ratings(self, history: pd.DataFrame) -> np.ndarray:
        """Recorre el historial en orden y devuelve la diferencia d previa a
        cada partido (en el orden original de `history`)."""
        hs = history.sort_values(["date", "kickoff_utc"], kind="stable")
        home = hs["home_id"].to_numpy()
        away = hs["away_id"].to_numpy()
        gd = (hs["home_goals"] - hs["away_goals"]).to_numpy()
        dates = hs["date"].to_numpy()
        seasons = hs["season"].to_numpy()
        sig = (home, away, gd, dates)
        n0 = self._n
        reuse = (
            self._sig is not None
            and len(home) >= n0
            and all(np.array_equal(a[:n0], b) for a, b in zip(sig, self._sig))
            and (len(home) == n0 or dates[n0] > self._last_date)
        )
        if not reuse:
            self._reset_state()
            n0 = 0
        new = self._process(home, away, gd, dates, seasons, n0)
        self._diffs = np.concatenate([self._diffs, new]) if n0 else new
        self._n = len(home)
        self._sig = sig
        self._last_date = dates[-1] if len(dates) else None
        out = np.empty(len(hs))
        out[history.index.get_indexer(hs.index)] = self._diffs
        return out

    # ----------------------------------------------------------- logit ordenado
    def _fit_logit(self, d: np.ndarray, result: np.ndarray, po: np.ndarray) -> None:
        y = np.select([result == "A", result == "D"], [0, 1], 2)
        is_a, is_d, is_h = y == 0, y == 1, y == 2
        phase = self.use_phase and po.any()

        def nll_grad(theta):
            c1, lg, s, b, g = theta if phase else (*theta, 0.0, 0.0)
            gap = np.exp(lg)
            z = s * d + b * po
            lo = c1 - g * po - z
            up = c1 + gap + g * po - z
            sl, su = expit(lo), expit(up)
            pa, ph = sl, 1 - su
            pd_ = np.clip(su - sl, PROB_FLOOR, None)
            p = np.where(is_a, pa, np.where(is_d, pd_, ph))
            f = -np.log(np.clip(p, PROB_FLOOR, None)).sum()
            # derivadas de log p respecto a lo y up
            dlo = np.where(is_a, 1 - sl, np.where(is_d, -sl * (1 - sl) / pd_, 0.0))
            dup = np.where(is_h, -su, np.where(is_d, su * (1 - su) / pd_, 0.0))
            grad = [
                -(dlo + dup).sum(),
                -(dup * gap).sum(),
                ((dlo + dup) * d).sum(),
            ]
            if phase:
                grad += [((dlo + dup) * po).sum(), ((dlo - dup) * po).sum()]
            return f, np.array(grad)

        c1, c2, s, b, g = self.logit
        x0 = [c1, np.log(max(c2 - c1, 1e-3)), s] + ([b, g] if phase else [])
        res = minimize(nll_grad, x0=x0, jac=True, method="L-BFGS-B")
        if phase:
            c1, lg, s, b, g = res.x
        else:
            (c1, lg, s), b, g = res.x, 0.0, 0.0
        self.logit = (c1, c1 + np.exp(lg), s, b, g)

    def fit(self, history: pd.DataFrame, season: int | None = None, **_) -> "EloModel":
        """`season`: temporada del partido a predecir. Si es nueva respecto al
        historial, se aplica ya la regresión a la media de inicio de temporada."""
        diffs = self._run_ratings(history)
        self.ratings, self.team_home = dict(self._r), dict(self._h)
        if season is not None and len(history) and season != self._season:
            self._regress(self.ratings, self.team_home)
        self._pred_season = season if season is not None else self._season
        if len(history) >= self.min_history:
            po = history["playoff"].to_numpy(float) if "playoff" in history else np.zeros(len(history))
            self._fit_logit(diffs[self.burn_in:], history["result"].to_numpy()[self.burn_in:], po[self.burn_in:])
        return self

    def _rating_for(self, team) -> float:
        if team in self.ratings:
            return self.ratings[team]
        newcomer = self._first_season is not None and self._pred_season != self._first_season
        return self.initial - (self.newcomer_offset if newcomer else 0.0)

    def predict(self, home_id: int, away_id: int, playoff: bool = False, **_) -> dict:
        rh, ra = self._rating_for(home_id), self._rating_for(away_id)
        hh, ha = self.team_home.get(home_id, 0.0), self.team_home.get(away_id, 0.0)
        d = (rh + self.home_advantage - ra + 0.5 * (hh + ha)) / 400.0
        c1, c2, s, b, g = self.logit
        po = 1.0 if playoff else 0.0
        z = s * d + b * po
        p_away = float(expit(c1 - g * po - z))
        p_home = float(1 - expit(c2 + g * po - z))
        return {
            "p_home": p_home,
            "p_draw": 1 - p_home - p_away,
            "p_away": p_away,
            "elo_home": rh,
            "elo_away": ra,
        }
