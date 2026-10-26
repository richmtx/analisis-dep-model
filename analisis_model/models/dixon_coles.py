"""Modelo de Poisson con la corrección de Dixon y Coles (1997).

Goles del local     X ~ Poisson(λ),  log λ = μ + casa + ataque[local] + defensa[visitante]
Goles del visitante Y ~ Poisson(ν),  log ν = μ        + ataque[visitante] + defensa[local]

- ataque[i] > 0: el equipo i anota más que el promedio.
- defensa[j] > 0: el equipo j recibe más que el promedio (defensa mala).
- casa: ventaja de local (exp(casa) multiplica los goles esperados del local).
- ρ (rho): corrección de marcadores bajos. Poisson independiente suele fallar en
  0-0, 1-0, 0-1 y 1-1; Dixon-Coles multiplica esas cuatro probabilidades por τ:
      τ(0,0) = 1 − λνρ,  τ(0,1) = 1 + λρ,  τ(1,0) = 1 + νρ,  τ(1,1) = 1 − ρ
  Con ρ < 0 aumentan los empates 0-0 y 1-1. Las distribuciones marginales de
  goles de cada equipo no cambian, así que λ y ν siguen siendo los goles esperados.
- Decaimiento exponencial: cada partido del historial pesa exp(−ξ·días), así los
  partidos recientes cuentan más. Vida media = ln 2 / ξ días.
- Una penalización L2 pequeña sobre ataque y defensa evita estimaciones extremas
  con pocos datos y fija la escala (sus promedios tienden a 0).

Se ajusta por máxima verosimilitud ponderada (L-BFGS-B con gradiente analítico).
"""
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import poisson

MAX_GOALS = 10


class DixonColesModel:
    name = "Dixon-Coles"

    def __init__(self, xi: float = 0.003, ridge: float = 1.0, max_goals: int = MAX_GOALS):
        self.xi = xi
        self.ridge = ridge
        self.max_goals = max_goals
        self.teams: list[int] = []
        self.params: np.ndarray | None = None
        self.n_matches = 0
        self.as_of = None

    # ---- ajuste ----------------------------------------------------------------
    def _unpack(self, theta):
        n = len(self.teams)
        return theta[0], theta[1], theta[2], theta[3 : 3 + n], theta[3 + n : 3 + 2 * n]

    def fit(self, history: pd.DataFrame, as_of=None, **_) -> "DixonColesModel":
        """Ajusta con `history`. `as_of` (fecha) es el día de referencia para los
        pesos por antigüedad; por defecto, el día siguiente al último partido."""
        if history.empty:
            raise ValueError("No hay partidos en el historial para ajustar Dixon-Coles.")
        teams = sorted(set(history["home_id"]) | set(history["away_id"]))
        prev = self.params if (self.params is not None and teams == self.teams) else None
        self.teams = teams
        idx = {t: i for i, t in enumerate(teams)}
        n = len(teams)
        hi = history["home_id"].map(idx).to_numpy()
        ai = history["away_id"].map(idx).to_numpy()
        x = history["home_goals"].to_numpy(dtype=float)
        y = history["away_goals"].to_numpy(dtype=float)
        as_of = pd.Timestamp(as_of) if as_of is not None else history["date"].max() + pd.Timedelta(days=1)
        self.as_of = as_of
        age = (as_of - history["date"]).dt.days.to_numpy(dtype=float)
        w = np.exp(-self.xi * age)
        w = w * len(w) / w.sum()  # normaliza para que la penalización pese igual con cualquier ξ
        m00 = (x == 0) & (y == 0)
        m01 = (x == 0) & (y == 1)
        m10 = (x == 1) & (y == 0)
        m11 = (x == 1) & (y == 1)
        ridge = self.ridge

        def nll_grad(theta):
            mu, home, rho, att, dfn = self._unpack(theta)
            eta1 = mu + home + att[hi] + dfn[ai]
            eta2 = mu + att[ai] + dfn[hi]
            lam, nu = np.exp(eta1), np.exp(eta2)
            # parte Poisson (sin factoriales, que no dependen de los parámetros)
            ll = x * eta1 - lam + y * eta2 - nu
            g1 = x - lam  # d ll / d eta1
            g2 = y - nu  # d ll / d eta2
            grho = np.zeros_like(x)
            # corrección τ de marcadores bajos
            ln = lam * nu
            t = np.ones_like(x)
            t[m00] = 1 - ln[m00] * rho
            t[m01] = 1 + lam[m01] * rho
            t[m10] = 1 + nu[m10] * rho
            t[m11] = 1 - rho
            t = np.clip(t, 1e-10, None)
            ll = ll + np.log(t)
            g1[m00] -= ln[m00] * rho / t[m00]
            g2[m00] -= ln[m00] * rho / t[m00]
            grho[m00] = -ln[m00] / t[m00]
            g1[m01] += lam[m01] * rho / t[m01]
            grho[m01] = lam[m01] / t[m01]
            g2[m10] += nu[m10] * rho / t[m10]
            grho[m10] = nu[m10] / t[m10]
            grho[m11] = -1 / t[m11]

            f = -(w * ll).sum() + ridge * ((att**2).sum() + (dfn**2).sum())
            wg1, wg2 = w * g1, w * g2
            g = np.empty_like(theta)
            g[0] = -(wg1.sum() + wg2.sum())
            g[1] = -wg1.sum()
            g[2] = -(w * grho).sum()
            g[3 : 3 + n] = -(np.bincount(hi, wg1, n) + np.bincount(ai, wg2, n)) + 2 * ridge * att
            g[3 + n :] = -(np.bincount(ai, wg1, n) + np.bincount(hi, wg2, n)) + 2 * ridge * dfn
            return f, g

        if prev is not None:
            x0 = prev.copy()  # arranque en caliente con el ajuste anterior
        else:
            x0 = np.zeros(3 + 2 * n)
            x0[0] = np.log(max((x.mean() + y.mean()) / 2, 0.1))
            x0[1] = 0.2
            x0[2] = -0.05
        bounds = [(None, None), (None, None), (-0.2, 0.2)] + [(None, None)] * (2 * n)
        res = minimize(nll_grad, x0, jac=True, method="L-BFGS-B", bounds=bounds, options={"maxiter": 1000})
        self.params = res.x
        self.n_matches = len(history)
        self._check_grad = nll_grad  # útil para pruebas
        return self

    # ---- predicción --------------------------------------------------------------
    @property
    def home_advantage(self) -> float:
        return float(self.params[1])

    @property
    def rho(self) -> float:
        return float(self.params[2])

    def team_strengths(self) -> pd.DataFrame:
        _, _, _, att, dfn = self._unpack(self.params)
        return pd.DataFrame({"team_id": self.teams, "attack": att, "defense": dfn})

    def expected_goals(self, home_id: int, away_id: int) -> tuple[float, float]:
        mu, home, _, att, dfn = self._unpack(self.params)
        idx = {t: i for i, t in enumerate(self.teams)}
        # equipo sin historial: fuerza promedio (0)
        ah, dh = (att[idx[home_id]], dfn[idx[home_id]]) if home_id in idx else (0.0, 0.0)
        aa, da = (att[idx[away_id]], dfn[idx[away_id]]) if away_id in idx else (0.0, 0.0)
        return float(np.exp(mu + home + ah + da)), float(np.exp(mu + aa + dh))

    def score_matrix(self, home_id: int, away_id: int) -> np.ndarray:
        """Matriz P[i, j] = P(local anota i, visitante anota j), i, j = 0..max_goals."""
        lam, nu = self.expected_goals(home_id, away_id)
        rho = self.rho
        g = np.arange(self.max_goals + 1)
        m = np.outer(poisson.pmf(g, lam), poisson.pmf(g, nu))
        m[0, 0] *= 1 - lam * nu * rho
        m[0, 1] *= 1 + lam * rho
        m[1, 0] *= 1 + nu * rho
        m[1, 1] *= 1 - rho
        return m / m.sum()

    def predict(self, home_id: int, away_id: int, top_scores: int = 4) -> dict:
        lam, nu = self.expected_goals(home_id, away_id)
        m = self.score_matrix(home_id, away_id)
        g = np.arange(m.shape[0])
        total = g[:, None] + g[None, :]
        flat = np.argsort(m, axis=None)[::-1][:top_scores]
        scores = [(int(i), int(j), float(m[i, j])) for i, j in zip(*np.unravel_index(flat, m.shape))]
        return {
            "p_home": float(np.tril(m, -1).sum()),
            "p_draw": float(np.trace(m)),
            "p_away": float(np.triu(m, 1).sum()),
            "xg_home": lam,
            "xg_away": nu,
            "p_over_2_5": float(m[total > 2.5].sum()),
            "p_btts": float(m[1:, 1:].sum()),
            "top_scores": scores,
        }
