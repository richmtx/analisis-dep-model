"""Competiciones europeas (Champions 2, Europa League 3, Conference 848) entre
equipos de las cinco ligas de europe.LEAGUES. SOLO ESTUDIO: el servicio no
importa este módulo. Lo usa run_uefa.py; resultados en reports/europa-viabilidad.md.

Un Dixon-Coles por liga mide a cada equipo contra SU liga. Para un partido entre
el equipo i (liga A, local) y el j (liga B, visitante) hace falta además una
fuerza por liga, s:

    log λ = (μ_A + μ_B)/2 + ataque_i + defensa_j + (s_A − s_B) + nivel + casa_E
    log ν = (μ_A + μ_B)/2 + ataque_j + defensa_i − (s_A − s_B) + nivel

donde casa_E = (casa_A + casa_B)/2 + Δcasa es la ventaja de local en partidos
europeos, con Δcasa estimada solo con ellos. En la final (cancha neutral) casa_E
se reparte por igual entre los dos, igual que en scenarios.py.

Enfoques (`spec["kind"]`):
- naive: s = 0 para todas las ligas. Conserva Δcasa y nivel, así la comparación
  contra `ajuste` mide únicamente el valor de la fuerza por liga.
- ajuste (a): ratings de cada liga fijos + s por liga (o ataque y defensa por
  separado) estimados con partidos europeos anteriores, pesados por antigüedad.
- conjunto (b): un solo Dixon-Coles con las cinco ligas y los partidos europeos.
- elo (c): un solo Elo con una parte del equipo y otra de su liga.
- freq: proporción histórica de local/empate/visitante en partidos europeos.

Corte: toda predicción de un día usa solo partidos de días anteriores (fecha
local de México, data.history_before, la misma regla del servicio).
"""
import re

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import minimize
from scipy.special import expit, gammaln

from .data import FINISHED_STATUSES, history_before, load_competition_fixtures
from .europe import LEAGUES, split_regular
from .models import DixonColesModel
from .models.dixon_coles import NEWCOMER_FADE_MATCHES

COMPETITIONS = {2: "Champions League", 3: "Europa League", 848: "Conference League"}
LEAGUE_IDS = tuple(LEAGUES)
PHASES = ("previas", "grupos", "eliminatorias")
MIN_LEAGUE_MATCHES = 30  # con menos historial de liga, el partido no entra a estimar la fuerza por liga
RIDGE_HOME = 20.0  # encoge Δcasa y nivel hacia 0 (la ventaja de local de las ligas)
GOALS = np.arange(11)
_LOG_FACT = gammaln(GOALS + 1)


# -------------------------------------------------------------------- datos
def phase_of(round_name: str) -> str:
    """previas, grupos (fase de grupos o fase de liga) o eliminatorias. Una
    ronda desconocida detiene el estudio: no se adivina."""
    r = str(round_name).lower()
    if "group" in r or "league stage" in r or "league phase" in r:
        return "grupos"
    if "knockout" in r or "round of" in r or "final" in r:  # final, semi-finals, quarter-finals
        return "eliminatorias"
    if "qualifying" in r or "preliminary" in r or re.search(r"play-?\s?offs?", r):
        return "previas"
    raise ValueError(f"Ronda europea desconocida: {round_name!r}")


def membership(domestic_all: pd.DataFrame) -> dict[tuple[int, int], int]:
    """{(temporada, equipo): liga} según el calendario de liga regular."""
    out = {}
    for side in ("home_id", "away_id"):
        u = domestic_all[["season", side, "competition_api_id"]].drop_duplicates()
        out.update({(int(s), int(t)): int(lg) for s, t, lg in u.itertuples(index=False)})
    return out


def add_result(df: pd.DataFrame) -> pd.DataFrame:
    """Solo terminados y con marcador de los 90 minutos (fulltime_*)."""
    out = df[df["status"].isin(FINISHED_STATUSES)].dropna(subset=["home_goals", "away_goals"]).copy()
    out[["home_goals", "away_goals"]] = out[["home_goals", "away_goals"]].astype(int)
    d = out["home_goals"] - out["away_goals"]
    out["result"] = np.select([d > 0, d < 0], ["H", "A"], "D")
    return out


def load_uefa(loader=load_competition_fixtures) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(partidos de liga regular terminados, TODOS los partidos europeos guardados
    en cualquier estado). Los europeos traen home_league y away_league (NaN si el
    equipo no está esa temporada en una de las cinco ligas), phase y neutral."""
    sched = pd.concat([split_regular(loader(lg))[0] for lg in LEAGUE_IDS], ignore_index=True)
    member = membership(sched)
    dom = add_result(sched).rename(columns={"competition_api_id": "league"})
    dom = dom.sort_values(["date", "kickoff_utc", "fixture_id"], kind="stable").reset_index(drop=True)
    eu = pd.concat([loader(c) for c in COMPETITIONS], ignore_index=True)
    for side in ("home", "away"):
        eu[f"{side}_league"] = [member.get((int(s), int(t)), np.nan) for s, t in zip(eu["season"], eu[f"{side}_id"])]
    eu["phase"] = eu["round"].map(phase_of)
    eu["neutral"] = eu["round"].astype(str).str.strip().eq("Final")
    return dom, eu.sort_values(["date", "kickoff_utc", "fixture_id"], kind="stable").reset_index(drop=True)


def ours_finished(eu: pd.DataFrame) -> pd.DataFrame:
    """Partidos europeos terminados entre dos equipos de las cinco ligas."""
    out = add_result(eu[eu["home_league"].notna() & eu["away_league"].notna()])
    out[["home_league", "away_league"]] = out[["home_league", "away_league"]].astype(int)
    return out.reset_index(drop=True)


# ------------------------------------------------------------ Poisson con τ
def tau(x, y, lam, nu, rho):
    return np.select(
        [(x == 0) & (y == 0), (x == 0) & (y == 1), (x == 1) & (y == 0), (x == 1) & (y == 1)],
        [1 - lam * nu * rho, 1 + lam * rho, 1 + nu * rho, 1 - rho], 1.0)


def probs_1x2(lam: float, nu: float, rho: float) -> tuple[float, float, float]:
    """(local, empate, visitante) a 90 minutos; la misma matriz de Dixon-Coles."""
    m = np.outer(np.exp(GOALS * np.log(lam) - lam - _LOG_FACT), np.exp(GOALS * np.log(nu) - nu - _LOG_FACT))
    m[0, 0] *= 1 - lam * nu * rho
    m[0, 1] *= 1 + lam * rho
    m[1, 0] *= 1 + nu * rho
    m[1, 1] *= 1 - rho
    m /= m.sum()
    return float(np.tril(m, -1).sum()), float(np.trace(m)), float(np.triu(m, 1).sum())


def fit_goals(X1, X2, off1, off2, x, y, w, penalty, center, x0, rho=None):
    """Máxima verosimilitud penalizada de goles Poisson con corrección de
    Dixon-Coles y log λ = off1 + X1·θ, log ν = off2 + X2·θ. Penalización
    Σ penalty·(θ − center)². Con rho=None, ρ es el último elemento de x0."""
    free = rho is None
    m00, m01 = (x == 0) & (y == 0), (x == 0) & (y == 1)
    m10, m11 = (x == 1) & (y == 0), (x == 1) & (y == 1)
    X1t, X2t = X1.T.tocsr(), X2.T.tocsr()

    def f(th):
        b, r = (th[:-1], th[-1]) if free else (th, rho)
        e1, e2 = off1 + X1 @ b, off2 + X2 @ b
        lam, nu = np.exp(e1), np.exp(e2)
        t = np.clip(tau(x, y, lam, nu, r), 1e-10, None)
        g1, g2 = x - lam, y - nu
        a = -lam * nu * r / t
        g1 = g1 + np.where(m00, a, 0) + np.where(m01, lam * r / t, 0)
        g2 = g2 + np.where(m00, a, 0) + np.where(m10, nu * r / t, 0)
        dev = b - center
        val = -(w * (x * e1 - lam + y * e2 - nu + np.log(t))).sum() + (penalty * dev**2).sum()
        grad = -(X1t @ (w * g1) + X2t @ (w * g2)) + 2 * penalty * dev
        if free:
            gr = np.select([m00, m01, m10, m11], [-lam * nu, lam, nu, -1.0], 0.0) / t
            grad = np.append(grad, -(w * gr).sum())
        return val, grad

    bounds = [(None, None)] * (len(x0) - 1) + [(-0.2, 0.2)] if free else None
    return minimize(f, x0, jac=True, method="L-BFGS-B", bounds=bounds, options={"maxiter": 1000}).x


# ------------------------------------------- ratings de liga antes de cada partido
BASE_COLS = ["mu", "home", "rho", "att_h", "def_h", "att_a", "def_a", "n_league"]


def league_ratings(dom: pd.DataFrame, euro: pd.DataFrame, dc_params: dict) -> pd.DataFrame:
    """Para cada partido europeo, los ratings de Dixon-Coles de las dos ligas
    ajustados con partidos de liga de días ANTERIORES al partido (promedio de μ,
    casa y ρ de las dos ligas). NaN si alguna liga aún no tiene historial."""
    out = pd.DataFrame(np.nan, index=euro.index, columns=BASE_COLS)
    by_league = {lg: g for lg, g in dom.groupby("league")}
    models: dict[int, DixonColesModel] = {}
    for date, day in euro.groupby("date", sort=True):
        fitted = {}
        for lg in sorted(set(day["home_league"]) | set(day["away_league"])):
            h = history_before(by_league[lg], date) if lg in by_league else dom.iloc[:0]
            if len(h):
                fitted[lg] = models.setdefault(lg, DixonColesModel(**dc_params)).fit(h, as_of=date)
        for r in day.itertuples():
            a, b = fitted.get(r.home_league), fitted.get(r.away_league)
            if a is None or b is None:
                continue
            ah, dh, _ = a.team_params(r.home_id)
            aa, da, _ = b.team_params(r.away_id)
            out.loc[r.Index] = [(a.mu + b.mu) / 2, (a.home_advantage + b.home_advantage) / 2, (a.rho + b.rho) / 2,
                                ah, dh, aa, da, min(a.n_matches, b.n_matches)]
    return out


def offsets(e: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """log λ y log ν de los ratings de liga, con ligas igual de fuertes."""
    h1 = np.where(e["neutral"], 0.5, 1.0) * e["home"]
    h2 = np.where(e["neutral"], 0.5, 0.0) * e["home"]
    return ((e["mu"] + e["att_h"] + e["def_a"] + h1).to_numpy(float),
            (e["mu"] + e["att_a"] + e["def_h"] + h2).to_numpy(float))


def league_design(e: pd.DataFrame, mode: str) -> tuple[sparse.csr_matrix, sparse.csr_matrix]:
    """Columnas: nivel, Δcasa y la fuerza de cada liga. mode: "cero" (ninguna),
    "unica" (s por liga) o "separada" (ataque y defensa por liga). Entre equipos
    de la misma liga el ajuste es 0."""
    n, k = len(e), len(LEAGUE_IDS)
    pos = {lg: i for i, lg in enumerate(LEAGUE_IDS)}
    H = np.eye(k)[e["home_league"].map(pos).to_numpy(int)] if n else np.zeros((0, k))
    A = np.eye(k)[e["away_league"].map(pos).to_numpy(int)] if n else np.zeros((0, k))
    cross = (e["home_league"] != e["away_league"]).to_numpy(float)[:, None]
    H, A = H * cross, A * cross
    neu = e["neutral"].to_numpy(bool)
    g1 = np.column_stack([np.ones(n), np.where(neu, 0.5, 1.0)])
    g2 = np.column_stack([np.ones(n), np.where(neu, 0.5, 0.0)])
    blocks = {"cero": ([], []), "unica": ([H - A], [A - H]), "separada": ([H, -A], [A, -H])}[mode]
    return sparse.csr_matrix(np.hstack([g1, *blocks[0]])), sparse.csr_matrix(np.hstack([g2, *blocks[1]]))


class LeagueAdjust:
    """Enfoque (a) y referencia ingenua (mode="cero"). `euro` ya trae BASE_COLS."""

    def __init__(self, mode: str = "unica", xi: float = 0.001, ridge: float = 20.0):
        self.mode, self.xi, self.ridge = mode, xi, ridge

    def fit(self, dom, euro, as_of):
        e = euro[(euro["n_league"] >= MIN_LEAGUE_MATCHES)]
        X1, X2 = league_design(e, self.mode)
        o1, o2 = offsets(e)
        w = np.exp(-self.xi * (pd.Timestamp(as_of) - e["date"]).dt.days.to_numpy(float))
        k = X1.shape[1]
        self.penalty = np.r_[RIDGE_HOME, RIDGE_HOME, np.full(k - 2, self.ridge)]
        x, y = e["home_goals"].to_numpy(float), e["away_goals"].to_numpy(float)
        self.theta = fit_goals(X1, X2, o1, o2, x, y, w, self.penalty, np.zeros(k), np.zeros(k),
                               rho=e["rho"].to_numpy(float)) if len(e) else np.zeros(k)
        # covarianza aproximada (Laplace, sin τ) para los intervalos de la fuerza de liga
        l1, l2 = np.exp(o1 + X1 @ self.theta), np.exp(o2 + X2 @ self.theta)
        info = X1.T @ sparse.diags(w * l1) @ X1 + X2.T @ sparse.diags(w * l2) @ X2
        self.cov = np.linalg.inv(np.asarray(info.todense()) + 2 * np.diag(self.penalty))
        self.n = len(e)
        return self

    def predict(self, day: pd.DataFrame) -> np.ndarray:
        X1, X2 = league_design(day, self.mode)
        o1, o2 = offsets(day)
        lam, nu = np.exp(o1 + X1 @ self.theta), np.exp(o2 + X2 @ self.theta)
        return np.array([probs_1x2(a, b, r) for a, b, r in zip(lam, nu, day["rho"])])

    def strengths(self) -> pd.DataFrame:
        """Fuerza de cada liga respecto al promedio de las cinco (mode="unica")."""
        k = len(LEAGUE_IDS)
        C = np.hstack([np.zeros((k, 2)), np.eye(k) - 1 / k])
        return pd.DataFrame({"league": LEAGUE_IDS, "s": C @ self.theta,
                             "se": np.sqrt(np.diag(C @ self.cov @ C.T))})


class JointDixonColes:
    """Enfoque (b): un solo ajuste con las cinco ligas y los partidos europeos.
    Cada liga tiene nivel de goles μ_L, ventaja de local y fuerza s_L; cada
    equipo, ataque y defensa respecto a su liga (con ridge y el mismo prior de
    ascendidos del Dixon-Coles por liga). `euro_weight` multiplica el peso de los
    partidos europeos."""

    def __init__(self, xi=0.003, ridge=5.0, newcomer_prior=0.4, league_ridge=20.0, euro_weight=1.0):
        self.xi, self.ridge, self.newcomer_prior = xi, ridge, newcomer_prior
        self.league_ridge, self.euro_weight = league_ridge, euro_weight
        self._prev: dict = {}

    def _design(self, m: pd.DataFrame, is_euro: np.ndarray):
        n, k, t = len(m), len(LEAGUE_IDS), len(self.teams)
        pos = {lg: i for i, lg in enumerate(LEAGUE_IDS)}
        idx = {x: i for i, x in enumerate(self.teams)}
        hl, al = m["home_league"].map(pos).to_numpy(int), m["away_league"].map(pos).to_numpy(int)
        hi, ai = m["home_id"].map(idx).to_numpy(), m["away_id"].map(idx).to_numpy()
        neu = m["neutral"].to_numpy(bool)
        f1, f2 = np.where(neu, 0.5, 1.0), np.where(neu, 0.5, 0.0)
        e = is_euro.astype(float)
        r = np.arange(n)
        MU, HOME, S, LV, DH, T = 0, k, 2 * k, 3 * k, 3 * k + 1, 3 * k + 2

        def build(f, sg, att, dfn):
            parts = [(MU + hl, 0.5), (MU + al, 0.5), (HOME + hl, 0.5 * f), (HOME + al, 0.5 * f), (S + hl, sg),
                     (S + al, -sg), (np.full(n, LV), e), (np.full(n, DH), e * f)]
            parts += [(T + att, 1.0), (T + t + dfn, 1.0)]
            rows, cols, vals = [], [], []
            for c, v in parts:
                ok = ~pd.isna(c)  # equipo sin historial: se suma aparte en predict
                rows.append(r[ok]); cols.append(np.asarray(c)[ok].astype(int))
                vals.append(np.broadcast_to(v, n)[ok])
            return sparse.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                                     shape=(n, T + 2 * t))

        return build(f1, 1.0, hi, ai), build(f2, -1.0, ai, hi)

    def fit(self, dom, euro, as_of):
        d = dom.assign(home_league=dom["league"], away_league=dom["league"], neutral=False)
        cols = ["date", "season", "home_id", "away_id", "home_league", "away_league", "neutral", "home_goals", "away_goals"]
        m = pd.concat([d[cols], euro[cols]], ignore_index=True)
        is_euro = np.arange(len(m)) >= len(d)
        self.teams = sorted(set(m["home_id"]) | set(m["away_id"]))
        self.team_league = {**dict(zip(dom["home_id"], dom["league"])), **dict(zip(dom["away_id"], dom["league"]))}
        X1, X2 = self._design(m, is_euro)
        w = np.exp(-self.xi * (pd.Timestamp(as_of) - m["date"]).dt.days.to_numpy(float))
        scale = len(w) / w.sum()  # igual que el Dixon-Coles por liga; league_ridge conserva la escala de (a)
        w = w * scale * np.where(is_euro, self.euro_weight, 1.0)
        # ascendidos: misma regla de DixonColesModel (temporadas de liga)
        first = dom["season"].min()
        f = dom[dom["season"] == first]
        founders = set(f["home_id"]) | set(f["away_id"])
        counts = pd.concat([dom["home_id"], dom["away_id"]]).value_counts()
        c = self.newcomer_prior * np.array(
            [0.0 if t in founders else max(0.0, 1 - counts.get(t, 0) / NEWCOMER_FADE_MATCHES) for t in self.teams])
        k, t = len(LEAGUE_IDS), len(self.teams)
        penalty = np.r_[np.full(2 * k, 1e-3), np.full(k, self.league_ridge * scale),
                        np.full(2, RIDGE_HOME * scale), np.full(2 * t, self.ridge)]
        center = np.r_[np.full(k, 0.25), np.full(k, 0.2), np.zeros(k + 2), -c, c]
        x0 = np.append(center, -0.05)
        if self._prev:  # arranque en caliente
            x0[: 3 * k + 2], x0[-1] = self._prev["glob"], self._prev["rho"]
            for i, tm in enumerate(self.teams):
                if tm in self._prev["team"]:
                    x0[3 * k + 2 + i], x0[3 * k + 2 + t + i] = self._prev["team"][tm]
        x, y = m["home_goals"].to_numpy(float), m["away_goals"].to_numpy(float)
        th = fit_goals(X1, X2, 0.0, 0.0, x, y, w, penalty, center, x0)
        self.theta, self.rho = th[:-1], float(th[-1])
        g = 3 * k + 2
        self._prev = {"glob": self.theta[:g], "rho": self.rho,
                      "team": {tm: (self.theta[g + i], self.theta[g + t + i]) for i, tm in enumerate(self.teams)}}
        return self

    def predict(self, day: pd.DataFrame) -> np.ndarray:
        X1, X2 = self._design(day, np.ones(len(day), bool))
        known = set(self.teams)
        nh, na = (~day["home_id"].isin(known)).to_numpy(float), (~day["away_id"].isin(known)).to_numpy(float)
        d0 = self.newcomer_prior
        lam = np.exp(X1 @ self.theta - d0 * nh + d0 * na)
        nu = np.exp(X2 @ self.theta - d0 * na + d0 * nh)
        return np.array([probs_1x2(a, b, self.rho) for a, b in zip(lam, nu)])

    def strengths(self) -> pd.DataFrame:
        """Fuerza de cada liga respecto al promedio: s_L más lo que el ajuste
        repartió entre sus equipos (promedio de (ataque − defensa)/2), porque el
        ridge divide la misma diferencia entre ambas partes."""
        k, t = len(LEAGUE_IDS), len(self.teams)
        g = 3 * k + 2
        team = pd.Series((self.theta[g : g + t] - self.theta[g + t :]) / 2)
        team = team.groupby([self.team_league[x] for x in self.teams]).mean()
        s = np.array([self.theta[2 * k + i] + team.get(lg, 0.0) for i, lg in enumerate(LEAGUE_IDS)])
        return pd.DataFrame({"league": LEAGUE_IDS, "s": s - s.mean()})


# ---------------------------------------------------------------------- Elo
def elo_path(dom, euro, k=20.0, home_advantage=30.0, newcomer_offset=100.0, k_euro=20.0, k_league=10.0):
    """Recorre todos los partidos por día. rating = equipo + liga; entre ligas
    distintas, además del equipo, se mueve la parte de la liga (k_league).
    Devuelve los partidos con d (diferencia/400 ANTES del día, sin ventaja de
    local) y el estado final."""
    cols = ["date", "season", "home_id", "away_id", "home_league", "away_league", "neutral", "home_goals", "away_goals", "result"]
    dd = dom.assign(home_league=dom["league"], away_league=dom["league"], neutral=False)[cols].assign(euro=False, pos=-1)
    ee = euro[cols].assign(euro=True, pos=np.arange(len(euro)))
    m = pd.concat([dd, ee], ignore_index=True).sort_values("date", kind="stable").reset_index(drop=True)
    first = dom["season"].min()
    R: dict = {}
    L = {lg: 0.0 for lg in LEAGUE_IDS}
    diffs = np.empty(len(m))
    for _, day in m.groupby("date", sort=True):
        up_r, up_l = {}, {}
        for q in day.itertuples():
            for t in (q.home_id, q.away_id):
                if t not in R:
                    R[t] = 1500.0 - (newcomer_offset if q.season != first else 0.0)
            d = (R[q.home_id] + L[q.home_league] - R[q.away_id] - L[q.away_league]) / 400
            diffs[q.Index] = d
            gd = q.home_goals - q.away_goals
            a = abs(gd)
            mult = 1.0 if a <= 1 else 1.5 if a == 2 else (11 + a) / 8
            h = 0.0 if q.neutral else home_advantage / 400
            u = mult * ((gd > 0) + 0.5 * (gd == 0) - 1 / (1 + 10 ** (-(d + h))))
            kk = k_euro if q.euro else k
            up_r[q.home_id] = up_r.get(q.home_id, 0.0) + kk * u
            up_r[q.away_id] = up_r.get(q.away_id, 0.0) - kk * u
            if q.euro and q.home_league != q.away_league:
                up_l[q.home_league] = up_l.get(q.home_league, 0.0) + k_league * u
                up_l[q.away_league] = up_l.get(q.away_league, 0.0) - k_league * u
        for t, v in up_r.items():
            R[t] += v
        for lg, v in up_l.items():
            L[lg] += v
    return m.assign(d=diffs), R, L


def fit_elo_logit(h: pd.DataFrame, x0=None) -> np.ndarray:
    """Logit ordenado con cortes simétricos ±c, así en cancha neutral entre
    iguales local y visitante tienen la misma probabilidad. θ = (log c,
    pendiente, casa, Δcasa en partidos europeos)."""
    d, e = h["d"].to_numpy(), h["euro"].to_numpy(float)
    at_home = 1.0 - h["neutral"].to_numpy(float)
    r = h["result"].to_numpy()

    def nll(t):
        p = elo_probs(t, d, e, at_home)
        pt = np.where(r == "H", p[:, 0], np.where(r == "D", p[:, 1], p[:, 2]))
        return -np.log(np.clip(pt, 1e-12, None)).sum() + 5.0 * t[3] ** 2

    return minimize(nll, [np.log(0.6), 1.5, 0.3, 0.0] if x0 is None else x0, method="L-BFGS-B").x


def elo_probs(t, d, euro, at_home) -> np.ndarray:
    z = t[1] * d + at_home * (t[2] + t[3] * euro)
    c = np.exp(t[0])
    away, home = expit(-c - z), expit(z - c)
    return np.column_stack([home, 1 - home - away, away])


def _elo_season(params, dom, euro, days) -> dict:
    path, *_ = elo_path(dom, euro, **params)
    burn = int((path["season"] == path["season"].min()).sum()) // 4  # al inicio los ratings aún no dicen nada
    path = path.iloc[burn:]
    out, x0 = {}, None
    for date in days:
        x0 = fit_elo_logit(history_before(path, date), x0)
        q = path[(path["date"] == date) & path["euro"]]
        for i, p in zip(q["pos"], elo_probs(x0, q["d"].to_numpy(), 1.0, 1.0 - q["neutral"].to_numpy(float))):
            out[int(i)] = p
    return out


# --------------------------------------------------------------- walk-forward
def freq_probs(h: pd.DataFrame, day: pd.DataFrame) -> np.ndarray:
    """Frecuencia histórica (una observación ficticia por resultado para que
    nunca sea 0). La final reparte por igual lo de local y visitante."""
    h = h[~h["neutral"].astype(bool)]
    c = np.array([(h["result"] == r).sum() + 1 for r in "HDA"], float)
    p = c / c.sum()
    neu = np.array([(p[0] + p[2]) / 2, p[1], (p[0] + p[2]) / 2])
    return np.array([neu if n else p for n in day["neutral"]])


def walk_forward(spec: dict, dom: pd.DataFrame, euro: pd.DataFrame, season: int) -> pd.DataFrame:
    """Predice cada partido europeo de `season` con partidos de días anteriores.
    `euro` = ours_finished(...) con las columnas de league_ratings."""
    kind, params = spec["kind"], spec.get("params", {})
    euro = euro.reset_index(drop=True)
    target = euro[euro["season"] == season]
    days = sorted(target["date"].unique())
    P = np.full((len(euro), 3), np.nan)
    if kind == "elo":
        for i, p in _elo_season(params, dom, euro, days).items():
            P[i] = p
    else:
        model = {"naive": lambda: LeagueAdjust(mode="cero", **params), "ajuste": lambda: LeagueAdjust(**params),
                 "conjunto": lambda: JointDixonColes(**params), "freq": lambda: None}[kind]()
        for date in days:
            day = target[target["date"] == date]
            he = history_before(euro, date)
            if kind == "freq":
                P[day.index] = freq_probs(he, day)
            else:
                P[day.index] = model.fit(history_before(dom, date), he, date).predict(day)
    keep = ["fixture_id", "season", "date", "round", "phase", "neutral", "home_id", "away_id", "home_name", "away_name",
            "home_league", "away_league", "home_goals", "away_goals", "result"]
    out = target[[c for c in keep if c in target]].copy()
    out[["p_home", "p_draw", "p_away"]] = P[target.index]
    if out[["p_home", "p_draw", "p_away"]].isna().any().any():
        raise RuntimeError(f"{kind}: hay partidos sin predicción en {season}.")
    return out.reset_index(drop=True)
