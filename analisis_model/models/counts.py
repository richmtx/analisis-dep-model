"""Modelo de conteos por equipo (córners, tiros a puerta, tarjetas).

Conteo del local     X ~ NB(μ_L, r)   log μ_L = m + casa + gen[local] + con[visitante] (+ árb[árbitro])
Conteo del visitante Y ~ NB(μ_V, r)   log μ_V = m        + gen[visitante] + con[local] (+ árb[árbitro])

- gen[i]: tendencia del equipo i a generar (córners, tiros a puerta) o a
  recibir tarjetas; con[j]: tendencia del rival j a conceder córners o tiros
  (o a provocar tarjetas del otro equipo). 0 = promedio de la liga.
- casa: ventaja de local (exp(casa) multiplica el conteo esperado del local).
- árb (opcional, `ref_ridge`): efecto del árbitro sobre los conteos de ambos
  equipos. Árbitro desconocido o nuevo = 0.
- Decaimiento exponencial: cada partido pesa exp(−ξ·días), igual que Dixon-Coles.
- Encogimiento: penalización L2 `ridge` · Σ(gen² + con²) hacia 0 (el promedio
  de la liga). Un equipo con pocos partidos aporta poca verosimilitud y la
  penalización lo deja cerca del promedio; uno sin partidos queda en 0.
  `ref_ridge` hace lo mismo con los árbitros.

Las medias se ajustan por máxima verosimilitud Poisson ponderada (consistente
aunque haya sobredispersión). Después se estima la dispersión r de la binomial
negativa (Var = μ + μ²/r) por máxima verosimilitud con esas medias, una para los
conteos por equipo y otra para el total del partido (los conteos de los dos
equipos no son independientes: el total tiene su propia dispersión). Con
r → ∞ la binomial negativa es Poisson. Ambas familias salen del mismo ajuste.
"""
import numpy as np
import pandas as pd
from scipy.optimize import minimize, minimize_scalar
from scipy.special import gammaln
from scipy.stats import nbinom, poisson

MAX_SIZE = 1e4  # r a partir del cual la binomial negativa es, en la práctica, Poisson
MIN_SIZE = 0.3


def _nb_loglik(y, mu, r, w) -> float:
    return float((w * (gammaln(y + r) - gammaln(r) - gammaln(y + 1)
                       + r * np.log(r / (r + mu)) + y * np.log(mu / (r + mu)))).sum())


def fit_size(y: np.ndarray, mu: np.ndarray, w: np.ndarray) -> float:
    """Dispersión r de la binomial negativa con medias fijas (máxima verosimilitud
    ponderada). Devuelve MAX_SIZE si no hay sobredispersión."""
    y, mu, w = np.asarray(y, float), np.asarray(mu, float), np.asarray(w, float)
    res = minimize_scalar(lambda lr: -_nb_loglik(y, mu, np.exp(lr), w),
                          bounds=(np.log(MIN_SIZE), np.log(MAX_SIZE)), method="bounded",
                          options={"xatol": 1e-3})
    r = float(np.exp(res.x))
    return MAX_SIZE if r > 0.99 * MAX_SIZE else r


def count_pmf(mean, size, kmax: int) -> np.ndarray:
    """P(X = 0..kmax−1) y en la última columna P(X ≥ kmax). `mean` y `size`
    pueden ser arreglos (una fila por partido). size None o ≥ MAX_SIZE = Poisson."""
    mean = np.atleast_1d(np.asarray(mean, float))[:, None]
    k = np.arange(kmax)[None, :]
    if size is None:
        size = MAX_SIZE
    size = np.broadcast_to(np.asarray(size, float).reshape(-1, 1), mean.shape)
    is_po = size >= MAX_SIZE
    p = poisson.pmf(k, mean)
    if not is_po.all():
        s = np.where(is_po, 1.0, size)
        nb = nbinom.pmf(k, s, s / (s + mean))
        p = np.where(is_po, p, nb)
    tail = np.clip(1 - p.sum(axis=1, keepdims=True), 0, None)
    out = np.hstack([p, tail])
    return out / out.sum(axis=1, keepdims=True)


def over_probs(pmf: np.ndarray, lines) -> np.ndarray:
    """P(X > línea) para cada línea (columnas), desde la distribución de count_pmf."""
    c = np.cumsum(pmf, axis=1)
    return np.stack([1 - c[:, int(np.floor(l))] for l in lines], axis=1)


class TeamCountModel:
    name = "Conteo por equipo"

    def __init__(self, stat: str, xi: float = 0.002, ridge: float = 10.0, ref_ridge: float | None = None):
        self.stat = stat
        self.xi = xi
        self.ridge = ridge
        self.ref_ridge = ref_ridge
        self.teams: list = []
        self.refs: list = []
        self.params: np.ndarray | None = None
        self.size_team = MAX_SIZE
        self.size_total = MAX_SIZE
        self.dispersion_team = 1.0  # estadístico de Pearson Σw(y−μ)²/μ / Σw
        self.dispersion_total = 1.0
        self.n_matches = 0
        self.as_of = None

    def _split(self, theta, n, m):
        return theta[0], theta[1], theta[2:2 + n], theta[2 + n:2 + 2 * n], theta[2 + 2 * n:2 + 2 * n + m]

    def fit(self, history: pd.DataFrame, as_of=None, **_) -> "TeamCountModel":
        if history.empty:
            raise ValueError("No hay partidos con estadísticas para ajustar.")
        teams = sorted(set(history["home_id"]) | set(history["away_id"]))
        use_ref = self.ref_ridge is not None
        refs = sorted(set(history["referee"].dropna())) if use_ref else []
        n, m = len(teams), len(refs)
        tidx = {t: i for i, t in enumerate(teams)}
        ridx = {r: i for i, r in enumerate(refs)}
        hi = history["home_id"].map(tidx).to_numpy()
        ai = history["away_id"].map(tidx).to_numpy()
        ri = history["referee"].map(ridx).fillna(-1).to_numpy(int) if use_ref else np.full(len(history), -1)
        has_r = ri >= 0
        ri0 = np.where(has_r, ri, 0)
        y1 = history[f"{self.stat}_h"].to_numpy(float)
        y2 = history[f"{self.stat}_a"].to_numpy(float)
        as_of = pd.Timestamp(as_of) if as_of is not None else history["date"].max() + pd.Timedelta(days=1)
        self.as_of = as_of
        age = (as_of - history["date"]).dt.days.to_numpy(float)
        w = np.exp(-self.xi * age)
        w = w * len(w) / w.sum()
        ridge, rr = self.ridge, (self.ref_ridge or 0.0)

        def f(theta):
            mu, home, g, c, r = self._split(theta, n, m)
            ref = np.where(has_r, r[ri0], 0.0) if m else 0.0
            e1 = mu + home + g[hi] + c[ai] + ref
            e2 = mu + g[ai] + c[hi] + ref
            l1, l2 = np.exp(e1), np.exp(e2)
            nll = (w * (l1 - y1 * e1 + l2 - y2 * e2)).sum() + ridge * ((g ** 2).sum() + (c ** 2).sum()) + rr * (r ** 2).sum()
            d1, d2 = w * (l1 - y1), w * (l2 - y2)
            grad = np.empty_like(theta)
            grad[0] = d1.sum() + d2.sum()
            grad[1] = d1.sum()
            grad[2:2 + n] = np.bincount(hi, d1, n) + np.bincount(ai, d2, n) + 2 * ridge * g
            grad[2 + n:2 + 2 * n] = np.bincount(ai, d1, n) + np.bincount(hi, d2, n) + 2 * ridge * c
            if m:
                grad[2 + 2 * n:] = np.bincount(ri0[has_r], (d1 + d2)[has_r], m) + 2 * rr * r
            return nll, grad

        x0 = np.zeros(2 + 2 * n + m)
        if self.params is not None:  # arranque en caliente: mismos equipos y árbitros por id
            mu, home, g, c, r = self._split(self.params, len(self.teams), len(self.refs))
            x0[0], x0[1] = mu, home
            old_t = {t: i for i, t in enumerate(self.teams)}
            for t, i in tidx.items():
                if t in old_t:
                    x0[2 + i], x0[2 + n + i] = g[old_t[t]], c[old_t[t]]
            old_r = {x: i for i, x in enumerate(self.refs)}
            for x, i in ridx.items():
                if x in old_r:
                    x0[2 + 2 * n + i] = r[old_r[x]]
        else:
            x0[0] = np.log(max((y1.mean() + y2.mean()) / 2, 0.1))
            x0[1] = np.log(max(y1.mean(), 0.1) / max(y2.mean(), 0.1))
        res = minimize(f, x0, jac=True, method="L-BFGS-B", options={"maxiter": 2000})
        self.params, self.teams, self.refs = res.x, teams, refs
        self.n_matches = len(history)

        mu, home, g, c, r = self._split(res.x, n, m)
        ref = np.where(has_r, r[ri0], 0.0) if m else 0.0
        l1 = np.exp(mu + home + g[hi] + c[ai] + ref)
        l2 = np.exp(mu + g[ai] + c[hi] + ref)
        yy, ll, ww = np.concatenate([y1, y2]), np.concatenate([l1, l2]), np.concatenate([w, w])
        self.size_team = fit_size(yy, ll, ww)
        self.size_total = fit_size(y1 + y2, l1 + l2, w)
        self.dispersion_team = float((ww * (yy - ll) ** 2 / ll).sum() / ww.sum())
        self.dispersion_total = float((w * (y1 + y2 - l1 - l2) ** 2 / (l1 + l2)).sum() / w.sum())
        return self

    def team_effects(self) -> pd.DataFrame:
        _, _, g, c, _ = self._split(self.params, len(self.teams), len(self.refs))
        return pd.DataFrame({"team_id": self.teams, "gen": g, "con": c})

    def means(self, home_ids, away_ids, referees=None) -> tuple[np.ndarray, np.ndarray]:
        """Conteos esperados (local, visitante). Equipo o árbitro sin historial = 0."""
        n, m = len(self.teams), len(self.refs)
        mu, home, g, c, r = self._split(self.params, n, m)
        tidx = {t: i for i, t in enumerate(self.teams)}
        ridx = {x: i for i, x in enumerate(self.refs)}

        def eff(arr, ids):
            return np.array([arr[tidx[t]] if t in tidx else 0.0 for t in ids])

        home_ids, away_ids = list(home_ids), list(away_ids)
        ref = np.zeros(len(home_ids))
        if m and referees is not None:
            ref = np.array([r[ridx[x]] if (x is not None and x in ridx) else 0.0 for x in referees])
        l1 = np.exp(mu + home + eff(g, home_ids) + eff(c, away_ids) + ref)
        l2 = np.exp(mu + eff(g, away_ids) + eff(c, home_ids) + ref)
        return l1, l2
