"""Modelo de Poisson con la corrección de Dixon y Coles (1997).

Goles del local     X ~ Poisson(λ),  log λ = μ + casa + ataque[local] + defensa[visitante] + g
Goles del visitante Y ~ Poisson(ν),  log ν = μ        + ataque[visitante] + defensa[local] − g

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
- Una penalización L2 (`ridge`) sobre ataque y defensa evita estimaciones
  extremas con pocos datos y fija la escala (sus promedios tienden a 0).

Opciones (apagadas por defecto, así el modelo es el mismo de antes):

- newcomer_prior δ: un equipo que aparece después de la primera temporada del
  historial (ascendido o franquicia nueva) se encoge hacia ataque −δ y defensa +δ
  en lugar de 0. El efecto se desvanece linealmente en sus primeros 34 partidos
  (una temporada). Un equipo nuevo sin partidos se predice con (−δ, +δ).
- team_home_ridge (None = apagado): ventaja de local propia de cada equipo, h[i]
  = cuánto mejor rinde de local que de visitante. En un partido
  g = (h[local] + h[visitante]) / 2. La penalización team_home_ridge · Σh²
  encoge cada h hacia 0, es decir, hacia la ventaja promedio de la liga (`casa`).
- use_phase: en liguilla y repechaje se suman `casa_L` a log λ y `goles_L` a
  log λ y log ν (otra ventaja de local y otro nivel de goles).

Se ajusta por máxima verosimilitud ponderada (L-BFGS-B con gradiente analítico).
"""
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import poisson

MAX_GOALS = 10
NEWCOMER_FADE_MATCHES = 34
GRID_GOALS = 5  # cuadrícula de marcadores exactos que se devuelve: 0..5 por equipo
TOTAL_LINES = (0.5, 1.5, 2.5, 3.5, 4.5)


def _line_key(line: float) -> str:
    return str(line).replace(".", "_")


def match_markets(m: np.ndarray, grid_goals: int = GRID_GOALS) -> dict:
    """Mercados derivados de la matriz de marcadores `m` (la misma de predict,
    normalizada a 1), así son coherentes con p_home, p_draw, p_away, over 2.5 y
    btts: todo es una suma de celdas de `m`.

    - score_matrix: P(local i, visitante j) para i, j = 0..grid_goals (filas =
      local) y `other` = marcadores con más de grid_goals goles de algún equipo.
    - totals: más y menos de cada línea de TOTAL_LINES.
    - team_totals: goles de cada equipo (0, 1, 2, 3 o más).
    - double_chance, clean_sheet y margin (diferencia local − visitante, de
      «visitante por 3 o más» a «local por 3 o más»)."""
    g = np.arange(m.shape[0])
    total = g[:, None] + g[None, :]
    diff = g[:, None] - g[None, :]
    k = grid_goals + 1
    grid = m[:k, :k]
    p_home, p_draw, p_away = float(np.tril(m, -1).sum()), float(np.trace(m)), float(np.triu(m, 1).sum())
    home_goals, away_goals = m.sum(axis=1), m.sum(axis=0)  # marginales de cada equipo

    def team(p):
        return {"0": float(p[0]), "1": float(p[1]), "2": float(p[2]), "3_plus": float(p[3:].sum())}

    totals = {}
    for line in TOTAL_LINES:
        over = float(m[total > line].sum())
        totals[f"over_{_line_key(line)}"] = over
        totals[f"under_{_line_key(line)}"] = float(m[total < line].sum())
    return {
        "score_matrix": {
            "max_goals": grid_goals,
            "probabilities": [[float(v) for v in row] for row in grid],
            "other": float(m.sum() - grid.sum()),
        },
        "totals": totals,
        "team_totals": {"home": team(home_goals), "away": team(away_goals)},
        "double_chance": {
            "home_or_draw": p_home + p_draw,
            "home_or_away": p_home + p_away,
            "draw_or_away": p_draw + p_away,
        },
        "clean_sheet": {"home": float(away_goals[0]), "away": float(home_goals[0])},
        "margin": {
            "away_3_plus": float(m[diff <= -3].sum()),
            "away_2": float(m[diff == -2].sum()),
            "away_1": float(m[diff == -1].sum()),
            "draw": float(m[diff == 0].sum()),
            "home_1": float(m[diff == 1].sum()),
            "home_2": float(m[diff == 2].sum()),
            "home_3_plus": float(m[diff >= 3].sum()),
        },
    }


class DixonColesModel:
    name = "Dixon-Coles"

    def __init__(
        self,
        xi: float = 0.003,
        ridge: float = 1.0,
        max_goals: int = MAX_GOALS,
        newcomer_prior: float = 0.0,
        team_home_ridge: float | None = None,
        use_phase: bool = False,
    ):
        self.xi = xi
        self.ridge = ridge
        self.max_goals = max_goals
        self.newcomer_prior = newcomer_prior
        self.team_home_ridge = team_home_ridge
        self.use_phase = use_phase
        self.teams: list[int] = []
        self.params: np.ndarray | None = None
        self.n_matches = 0
        self.as_of = None
        self._newcomer_unseen = False

    # ---- ajuste ----------------------------------------------------------------
    @property
    def _n_global(self) -> int:
        return 5 if self.use_phase else 3

    def _unpack(self, theta):
        n, k = len(self.teams), self._n_global
        mu, home, rho = theta[0], theta[1], theta[2]
        home_po, mu_po = (theta[3], theta[4]) if self.use_phase else (0.0, 0.0)
        att = theta[k : k + n]
        dfn = theta[k + n : k + 2 * n]
        th = theta[k + 2 * n : k + 3 * n] if self.team_home_ridge is not None else np.zeros(n)
        return mu, home, rho, home_po, mu_po, att, dfn, th

    def _newcomer_centers(self, history: pd.DataFrame, teams: list[int]) -> np.ndarray:
        """Centro de la penalización (δ · fracción que falta de su primera
        temporada) para cada equipo; 0 para los de la primera temporada."""
        if not self.newcomer_prior:
            return np.zeros(len(teams))
        first_season = history["season"].min()
        founders = set(history.loc[history["season"] == first_season, "home_id"]) | set(
            history.loc[history["season"] == first_season, "away_id"]
        )
        counts = pd.concat([history["home_id"], history["away_id"]]).value_counts()
        c = np.array(
            [0.0 if t in founders else max(0.0, 1 - counts.get(t, 0) / NEWCOMER_FADE_MATCHES) for t in teams]
        )
        return self.newcomer_prior * c

    def fit(self, history: pd.DataFrame, as_of=None, **_) -> "DixonColesModel":
        """Ajusta con `history`. `as_of` (fecha) es el día de referencia para los
        pesos por antigüedad; por defecto, el día siguiente al último partido."""
        if history.empty:
            raise ValueError("No hay partidos en el historial para ajustar Dixon-Coles.")
        teams = sorted(set(history["home_id"]) | set(history["away_id"]))
        prev = self.params if (self.params is not None and teams == self.teams) else None
        self.teams = teams
        idx = {t: i for i, t in enumerate(teams)}
        n, k = len(teams), self._n_global
        hi = history["home_id"].map(idx).to_numpy()
        ai = history["away_id"].map(idx).to_numpy()
        x = history["home_goals"].to_numpy(dtype=float)
        y = history["away_goals"].to_numpy(dtype=float)
        po = history["playoff"].to_numpy(float) if (self.use_phase and "playoff" in history) else np.zeros(len(x))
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
        ridge_h = self.team_home_ridge
        center = self._newcomer_centers(history, teams)
        self._newcomer_unseen = bool(self.newcomer_prior) and history["season"].nunique() > 0

        def nll_grad(theta):
            mu, home, rho, home_po, mu_po, att, dfn, th = self._unpack(theta)
            g_match = 0.5 * (th[hi] + th[ai])
            eta1 = mu + home + att[hi] + dfn[ai] + g_match + (home_po + mu_po) * po
            eta2 = mu + att[ai] + dfn[hi] - g_match + mu_po * po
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

            da, dd = att + center, dfn - center  # centro: ataque −δ, defensa +δ
            f = -(w * ll).sum() + ridge * ((da**2).sum() + (dd**2).sum())
            wg1, wg2 = w * g1, w * g2
            g = np.empty_like(theta)
            g[0] = -(wg1.sum() + wg2.sum())
            g[1] = -wg1.sum()
            g[2] = -(w * grho).sum()
            if self.use_phase:
                g[3] = -(wg1 * po).sum()
                g[4] = -((wg1 + wg2) * po).sum()
            g[k : k + n] = -(np.bincount(hi, wg1, n) + np.bincount(ai, wg2, n)) + 2 * ridge * da
            g[k + n : k + 2 * n] = -(np.bincount(ai, wg1, n) + np.bincount(hi, wg2, n)) + 2 * ridge * dd
            if ridge_h is not None:
                gd = 0.5 * (wg1 - wg2)
                f += ridge_h * (th**2).sum()
                g[k + 2 * n :] = -(np.bincount(hi, gd, n) + np.bincount(ai, gd, n)) + 2 * ridge_h * th
            return f, g

        n_params = k + (3 if ridge_h is not None else 2) * n
        if prev is not None and len(prev) == n_params:
            x0 = prev.copy()  # arranque en caliente con el ajuste anterior
        else:
            x0 = np.zeros(n_params)
            x0[0] = np.log(max((x.mean() + y.mean()) / 2, 0.1))
            x0[1] = 0.2
            x0[2] = -0.05
            x0[k : k + n] = -center
            x0[k + n : k + 2 * n] = center
        bounds = [(None, None), (None, None), (-0.2, 0.2)] + [(None, None)] * (n_params - 3)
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
        *_, att, dfn, th = self._unpack(self.params)
        return pd.DataFrame({"team_id": self.teams, "attack": att, "defense": dfn, "team_home": th})

    @property
    def mu(self) -> float:
        return float(self.params[0])

    def team_params(self, team_id: int) -> tuple[float, float, float]:
        """(ataque, defensa, ventaja de local propia) con que el modelo predice a
        ese equipo. Sin historial: fuerza promedio (0), o (−δ, +δ) si hay prior
        de equipo nuevo."""
        *_, att, dfn, th = self._unpack(self.params)
        idx = {t: i for i, t in enumerate(self.teams)}
        if team_id in idx:
            i = idx[team_id]
            return float(att[i]), float(dfn[i]), float(th[i])
        d0 = self.newcomer_prior if self._newcomer_unseen else 0.0
        return -d0, d0, 0.0

    def expected_goals(self, home_id: int, away_id: int, playoff: bool = False) -> tuple[float, float]:
        mu, home, _, home_po, mu_po, *_ = self._unpack(self.params)
        ah, dh, hh = self.team_params(home_id)
        aa, da, ha = self.team_params(away_id)
        g = 0.5 * (hh + ha)
        po = 1.0 if playoff else 0.0
        lam = np.exp(mu + home + ah + da + g + (home_po + mu_po) * po)
        nu = np.exp(mu + aa + dh - g + mu_po * po)
        return float(lam), float(nu)

    def score_matrix(self, home_id: int, away_id: int, playoff: bool = False) -> np.ndarray:
        """Matriz P[i, j] = P(local anota i, visitante anota j), i, j = 0..max_goals."""
        lam, nu = self.expected_goals(home_id, away_id, playoff)
        rho = self.rho
        g = np.arange(self.max_goals + 1)
        m = np.outer(poisson.pmf(g, lam), poisson.pmf(g, nu))
        m[0, 0] *= 1 - lam * nu * rho
        m[0, 1] *= 1 + lam * rho
        m[1, 0] *= 1 + nu * rho
        m[1, 1] *= 1 - rho
        return m / m.sum()

    def predict(
        self, home_id: int, away_id: int, top_scores: int = 4, playoff: bool = False, markets: bool = False, **_
    ) -> dict:
        """Probabilidades del partido. Con `markets=True` agrega `markets`
        (match_markets de la misma matriz); las demás claves no cambian."""
        lam, nu = self.expected_goals(home_id, away_id, playoff)
        m = self.score_matrix(home_id, away_id, playoff)
        g = np.arange(m.shape[0])
        total = g[:, None] + g[None, :]
        flat = np.argsort(m, axis=None)[::-1][:top_scores]
        scores = [(int(i), int(j), float(m[i, j])) for i, j in zip(*np.unravel_index(flat, m.shape))]
        out = {
            "p_home": float(np.tril(m, -1).sum()),
            "p_draw": float(np.trace(m)),
            "p_away": float(np.triu(m, 1).sum()),
            "xg_home": lam,
            "xg_away": nu,
            "p_over_2_5": float(m[total > 2.5].sum()),
            "p_btts": float(m[1:, 1:].sum()),
            "top_scores": scores,
        }
        if markets:
            out["markets"] = match_markets(m)
        return out
