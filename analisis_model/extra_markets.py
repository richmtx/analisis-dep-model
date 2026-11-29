"""Mercados adicionales: córners, tiros a puerta, tarjetas y primer tiempo.

Cada liga se modela por separado. Este módulo tiene:
- MARKETS: cada mercado, sus líneas y su distribución.
- Motores (una configuración de un modelo): CountEngine (córners, tiros a
  puerta, tarjetas con o sin árbitro), HTDixonColesEngine (Dixon-Coles ajustado
  con los marcadores al medio tiempo) y FTScaledEngine (Dixon-Coles del modelo
  actual con el marcador final, y sus goles esperados multiplicados por la
  fracción histórica de goles de la liga en el primer tiempo).
- walk_forward_extra: predicciones por día, cada una con un modelo ajustado SOLO
  con partidos de días anteriores (data.history_before, la regla de siempre).
- Referencia: frecuencia histórica de la liga, también solo con días anteriores.
- Métricas (log loss, Brier, calibración, bootstrap pareado) y regla de aprobación.
- ExtraMarkets: lo que usa el servicio con los mercados aprobados de una liga.
"""
import json
import logging
import threading
from collections import OrderedDict

import numpy as np
import pandas as pd
from scipy.stats import poisson

from .data import history_before
from .db import PROJECT_ROOT
from .models import DixonColesModel
from .models.counts import MAX_SIZE, TeamCountModel, count_pmf, over_probs

log = logging.getLogger("analisis_model.extra_markets")

APPROVED_FILE = PROJECT_ROOT / "reports" / "mercados-aprobados.json"
TUNED_ON = (2023, 2024)
HT_KMAX = 10

MARKETS = {
    "corners_total": {"label": "Córners totales", "stat": "corners", "kind": "total",
                      "lines": (7.5, 8.5, 9.5, 10.5, 11.5, 12.5), "kmax": 30},
    "corners_team": {"label": "Córners por equipo", "stat": "corners", "kind": "team",
                     "lines": (3.5, 4.5, 5.5, 6.5), "kmax": 20},
    "shots_on_target_total": {"label": "Tiros a puerta totales", "stat": "sot", "kind": "total",
                              "lines": (6.5, 7.5, 8.5, 9.5, 10.5), "kmax": 30},
    "shots_on_target_team": {"label": "Tiros a puerta por equipo", "stat": "sot", "kind": "team",
                             "lines": (2.5, 3.5, 4.5, 5.5), "kmax": 20},
    "cards_total": {"label": "Tarjetas totales (sin árbitro)", "stat": "cards", "kind": "total",
                    "lines": (2.5, 3.5, 4.5, 5.5, 6.5), "kmax": 15, "referee": False},
    "cards_total_referee": {"label": "Tarjetas totales (con árbitro conocido)", "stat": "cards", "kind": "total",
                            "lines": (2.5, 3.5, 4.5, 5.5, 6.5), "kmax": 15, "referee": True},
    "first_half_result": {"label": "Resultado al descanso", "kind": "ht_result", "lines": ("home", "draw", "away")},
    "first_half_goals": {"label": "Goles del primer tiempo", "kind": "ht_goals", "lines": (0.5, 1.5), "kmax": HT_KMAX},
}
COUNT_KINDS = ("total", "team")
HT_MARKETS = ("first_half_result", "first_half_goals")


def line_key(line: float) -> str:
    return str(line).replace(".", "_")


def needs_of(market: str) -> str:
    """Columna que dice qué partidos sirven para el mercado."""
    return "has_ht" if MARKETS[market]["kind"] in ("ht_result", "ht_goals") else "has_stats"


# ----------------------------------------------------------------- motores
class CountEngine:
    """TeamCountModel de un conteo. Con ref_ridge, predice con el árbitro del partido."""

    needs = "has_stats"

    def __init__(self, stat: str, xi: float, ridge: float, ref_ridge: float | None = None):
        self.stat = stat
        self.model = TeamCountModel(stat, xi=xi, ridge=ridge, ref_ridge=ref_ridge)

    def fit(self, history: pd.DataFrame, as_of) -> int:
        h = history[history["has_stats"]]
        self.model.fit(h, as_of=as_of)
        return len(h)

    def predict(self, day: pd.DataFrame) -> pd.DataFrame:
        refs = day["referee"].tolist() if self.model.ref_ridge is not None else None
        mh, ma = self.model.means(day["home_id"], day["away_id"], refs)
        m = self.model
        return pd.DataFrame({
            "mu_h": mh, "mu_a": ma,
            "size_team": m.size_team, "size_total": m.size_total,
            "phi_team": m.dispersion_team, "phi_total": m.dispersion_total,
            "y_h": day[f"{self.stat}_h"].to_numpy(), "y_a": day[f"{self.stat}_a"].to_numpy(),
        }, index=day.index)


def _ht_columns(mats: list[np.ndarray]) -> dict:
    g = np.arange(mats[0].shape[0])
    total = g[:, None] + g[None, :]
    out = {"ht_pH": [], "ht_pD": [], "ht_pA": [], "ht_mean": []}
    dist = []
    for m in mats:
        out["ht_pH"].append(np.tril(m, -1).sum())
        out["ht_pD"].append(np.trace(m))
        out["ht_pA"].append(np.triu(m, 1).sum())
        out["ht_mean"].append(float((m * total).sum()))
        d = np.bincount(np.minimum(total, HT_KMAX).ravel(), weights=m.ravel(), minlength=HT_KMAX + 1)
        dist.append(d / d.sum())
    dist = np.array(dist)
    out.update({f"ht_g{k}": dist[:, k] for k in range(HT_KMAX + 1)})
    return out


class HTDixonColesEngine:
    """Dixon-Coles ajustado con los marcadores al medio tiempo."""

    needs = "has_ht"

    def __init__(self, xi: float, ridge: float):
        self.model = DixonColesModel(xi=xi, ridge=ridge)

    def fit(self, history: pd.DataFrame, as_of) -> int:
        h = history[history["has_ht"]].assign(home_goals=lambda d: d["ht_home"], away_goals=lambda d: d["ht_away"])
        self.model.fit(h, as_of=as_of)
        return len(h)

    def predict(self, day: pd.DataFrame) -> pd.DataFrame:
        mats = [self.model.score_matrix(h, a) for h, a in zip(day["home_id"], day["away_id"])]
        return pd.DataFrame({**_ht_columns(mats), "y_h": day["ht_home"].to_numpy(), "y_a": day["ht_away"].to_numpy()},
                            index=day.index)


def ht_fraction(history: pd.DataFrame) -> tuple[float, float]:
    """Fracción de los goles del local y del visitante que llegan en el primer
    tiempo, en el historial de la liga (partidos con marcador al medio tiempo)."""
    h = history[history["has_ht"]]
    fh = h["ht_home"].sum() / max(h["home_goals"].sum(), 1)
    fa = h["ht_away"].sum() / max(h["away_goals"].sum(), 1)
    return float(fh), float(fa)


def ft_scaled_matrices(dc: DixonColesModel, frac: tuple[float, float], home_ids, away_ids, playoffs) -> list[np.ndarray]:
    g = np.arange(HT_KMAX + 1)
    mats = []
    for h, a, po in zip(home_ids, away_ids, playoffs):
        lam, nu = dc.expected_goals(h, a, playoff=bool(po))
        m = np.outer(poisson.pmf(g, lam * frac[0]), poisson.pmf(g, nu * frac[1]))
        mats.append(m / m.sum())
    return mats


class FTScaledEngine:
    """Dixon-Coles del modelo actual (marcador final, mismos parámetros y mismo
    historial que el servicio) × fracción histórica de goles en el primer tiempo.
    Marcador del primer tiempo: Poisson independientes con esas medias."""

    needs = "has_ht"

    def __init__(self, dc_params: dict):
        self.model = DixonColesModel(**dc_params)
        self.frac = (0.45, 0.45)

    def fit(self, history: pd.DataFrame, as_of) -> int:
        self.model.fit(history, as_of=as_of)
        self.frac = ht_fraction(history)
        return len(history)

    def predict(self, day: pd.DataFrame) -> pd.DataFrame:
        mats = ft_scaled_matrices(self.model, self.frac, day["home_id"], day["away_id"], day["playoff"])
        return pd.DataFrame({**_ht_columns(mats), "y_h": day["ht_home"].to_numpy(), "y_a": day["ht_away"].to_numpy()},
                            index=day.index)


def build_engine(spec: dict):
    kind = spec["kind"]
    if kind == "count":
        return CountEngine(spec["stat"], spec["xi"], spec["ridge"], spec.get("ref_ridge"))
    if kind == "ht_dc":
        return HTDixonColesEngine(spec["xi"], spec["ridge"])
    if kind == "ft_scaled":
        return FTScaledEngine(spec["dc"])
    raise ValueError(kind)


def walk_forward_extra(matches: pd.DataFrame, engine, season: int) -> pd.DataFrame:
    """Predice cada partido usable de `season` (columna engine.needs) con el
    motor ajustado SOLO con partidos de días anteriores. Se reajusta antes de
    cada día con partidos."""
    target = matches[(matches["season"] == season) & matches[engine.needs]]
    parts = []
    for date, day in target.groupby("date", sort=True):
        history = history_before(matches, date)
        n = engine.fit(history, as_of=pd.Timestamp(date).normalize())
        p = engine.predict(day)
        p.insert(0, "fixture_id", day["fixture_id"].to_numpy())
        p.insert(1, "date", date)
        p.insert(2, "season", season)
        p["n_history"] = n
        p["last_history_date"] = history["date"].max()
        parts.append(p)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


# ------------------------------------------------------ vista de un mercado
def market_view(market: str, pred: pd.DataFrame, family: str | None = None) -> dict:
    """Probabilidades de las líneas, distribución y resultado observado de un
    mercado a partir de las predicciones de un motor.

    Devuelve {"labels", "p" (N × líneas, P(más de)), "y" (N × líneas, 0/1),
    "dist_ll" (N, −log P(conteo observado)) o None, "match_ll" (N, log loss
    por partido del mercado), "expected" (N o N × 2)}."""
    spec = MARKETS[market]
    kind = spec["kind"]
    if kind in COUNT_KINDS:
        nb = family == "negbin"
        lines = spec["lines"]
        if kind == "total":
            size = pred["size_total"].to_numpy() if nb else None
            pmf = count_pmf(pred["mu_h"] + pred["mu_a"], size, spec["kmax"])
            y = (pred["y_h"] + pred["y_a"]).to_numpy()
            p = over_probs(pmf, lines)
            yl = np.stack([(y > l).astype(float) for l in lines], axis=1)
            dist_ll = -np.log(np.clip(pmf[np.arange(len(y)), np.minimum(y, spec["kmax"])], 1e-15, None))
            labels = [f"over_{line_key(l)}" for l in lines]
            expected = (pred["mu_h"] + pred["mu_a"]).to_numpy()
        else:
            size = pred["size_team"].to_numpy() if nb else None
            ps, ys, dl, labels = [], [], [], []
            for side, col in (("home", "h"), ("away", "a")):
                pmf = count_pmf(pred[f"mu_{col}"], size, spec["kmax"])
                y = pred[f"y_{col}"].to_numpy()
                ps.append(over_probs(pmf, lines))
                ys.append(np.stack([(y > l).astype(float) for l in lines], axis=1))
                dl.append(-np.log(np.clip(pmf[np.arange(len(y)), np.minimum(y, spec["kmax"])], 1e-15, None)))
                labels += [f"{side}_over_{line_key(l)}" for l in lines]
            p, yl = np.hstack(ps), np.hstack(ys)
            dist_ll = (dl[0] + dl[1]) / 2
            expected = pred[["mu_h", "mu_a"]].to_numpy()
        p = np.clip(p, 1e-12, 1 - 1e-12)
        return {"labels": labels, "p": p, "y": yl, "dist_ll": dist_ll, "match_ll": binary_ll(p, yl).mean(axis=1),
                "expected": expected}
    if kind == "ht_result":
        p = np.clip(pred[["ht_pH", "ht_pD", "ht_pA"]].to_numpy(), 1e-12, 1)
        p = p / p.sum(axis=1, keepdims=True)
        d = pred["y_h"].to_numpy() - pred["y_a"].to_numpy()
        yl = np.stack([d > 0, d == 0, d < 0], axis=1).astype(float)
        ll = -np.log((p * yl).sum(axis=1))
        return {"labels": ["home", "draw", "away"], "p": p, "y": yl, "dist_ll": None, "match_ll": ll,
                "expected": None}
    if kind == "ht_goals":
        pmf = pred[[f"ht_g{k}" for k in range(HT_KMAX + 1)]].to_numpy()
        y = (pred["y_h"] + pred["y_a"]).to_numpy()
        lines = spec["lines"]
        p = np.clip(over_probs(pmf, lines), 1e-12, 1 - 1e-12)
        yl = np.stack([(y > l).astype(float) for l in lines], axis=1)
        dist_ll = -np.log(np.clip(pmf[np.arange(len(y)), np.minimum(y, HT_KMAX)], 1e-15, None))
        return {"labels": [f"over_{line_key(l)}" for l in lines], "p": p, "y": yl, "dist_ll": dist_ll,
                "match_ll": binary_ll(p, yl).mean(axis=1), "expected": pred["ht_mean"].to_numpy()}
    raise ValueError(kind)


def binary_ll(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


# ---------------------------------------------------------------- referencia
def _observed(market: str, df: pd.DataFrame):
    """Conteos observados de un mercado en `df` (partidos)."""
    spec = MARKETS[market]
    if spec["kind"] == "total":
        return (df[f"{spec['stat']}_h"] + df[f"{spec['stat']}_a"]).to_numpy()
    if spec["kind"] == "team":
        return df[f"{spec['stat']}_h"].to_numpy(), df[f"{spec['stat']}_a"].to_numpy()
    if spec["kind"] == "ht_goals":
        return (df["ht_home"] + df["ht_away"]).to_numpy()
    return (df["ht_home"] - df["ht_away"]).to_numpy()


def _freq_dist(y: np.ndarray, kmax: int) -> np.ndarray:
    c = np.bincount(np.minimum(y, kmax), minlength=kmax + 1).astype(float) + 0.5
    return c / c.sum()


def reference_view(market: str, matches: pd.DataFrame, pred: pd.DataFrame) -> dict:
    """Referencia: frecuencia histórica de la liga con los partidos usables de
    días anteriores al de cada partido de `pred` (misma forma que market_view).
    Línea: (veces que pasó + 0.5) / (partidos + 1). Distribución: frecuencia de
    cada conteo + 0.5. Resultado al descanso: (veces + 0.5) / (partidos + 1.5)."""
    spec = MARKETS[market]
    kind = spec["kind"]
    usable = matches[matches[needs_of(market)]]
    obs_all = _observed(market, usable)
    dates = usable["date"].to_numpy()
    n_rows = len(pred)
    rows_by_date = pred.groupby("date").indices
    lines = spec["lines"]
    if kind == "ht_result":
        p = np.zeros((n_rows, 3))
        for date, idx in rows_by_date.items():
            d = obs_all[dates < np.datetime64(date)]
            cnt = np.array([(d > 0).sum(), (d == 0).sum(), (d < 0).sum()], float) + 0.5
            p[idx] = cnt / cnt.sum()
        model_like = pred.assign(ht_pH=p[:, 0], ht_pD=p[:, 1], ht_pA=p[:, 2])
        return market_view(market, model_like)

    kmax = spec["kmax"]
    sides = (("home", 0), ("away", 1)) if kind == "team" else ((None, None),)
    ps, dl_parts = [], []
    for side, j in sides:
        obs_side = obs_all[j] if kind == "team" else obs_all
        y = pred[f"y_{'h' if j == 0 else 'a'}"].to_numpy() if kind == "team" else (pred["y_h"] + pred["y_a"]).to_numpy()
        p = np.zeros((n_rows, len(lines)))
        dl = np.zeros(n_rows)
        for date, idx in rows_by_date.items():
            d = obs_side[dates < np.datetime64(date)]
            p[idx] = [(np.sum(d > l) + 0.5) / (len(d) + 1) for l in lines]
            dist = _freq_dist(d.astype(int), kmax)
            dl[idx] = -np.log(dist[np.minimum(y[idx], kmax)])
        ps.append(p)
        dl_parts.append(dl)
    view = market_view(market, pred) if kind == "ht_goals" else None
    p = np.clip(np.hstack(ps), 1e-12, 1 - 1e-12)
    if kind == "ht_goals":
        yl = view["y"]
        labels = view["labels"]
    elif kind == "total":
        y = (pred["y_h"] + pred["y_a"]).to_numpy()
        yl = np.stack([(y > l).astype(float) for l in lines], axis=1)
        labels = [f"over_{line_key(l)}" for l in lines]
    else:
        yl = np.hstack([np.stack([(pred[f"y_{c}"].to_numpy() > l).astype(float) for l in lines], axis=1)
                        for c in ("h", "a")])
        labels = [f"{s}_over_{line_key(l)}" for s in ("home", "away") for l in lines]
    dist_ll = dl_parts[0] if len(dl_parts) == 1 else (dl_parts[0] + dl_parts[1]) / 2
    return {"labels": labels, "p": p, "y": yl, "dist_ll": dist_ll, "match_ll": binary_ll(p, yl).mean(axis=1),
            "expected": None}


# ------------------------------------------------------------------ métricas
BOOT = 2000
SEED = 20251


def bootstrap(d: np.ndarray, n_boot: int = BOOT, seed: int = SEED) -> dict:
    """Media de d (diferencia pareada por partido, modelo − referencia) con IC
    95 % por bootstrap de partidos (percentiles 2.5 y 97.5)."""
    d = np.asarray(d, float)
    rng = np.random.default_rng(seed)
    means = np.concatenate([
        d[rng.integers(0, len(d), size=(min(500, n_boot - i), len(d)))].mean(axis=1)
        for i in range(0, n_boot, 500)
    ])
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"mean": float(d.mean()), "low": float(lo), "high": float(hi), "n": int(len(d))}


def calibration(p: np.ndarray, y: np.ndarray, bins: int = 10) -> list[dict]:
    """Todas las probabilidades del mercado (cada línea de cada partido) en
    rangos de 10 %: probabilidad media contra frecuencia real."""
    p, y = p.ravel(), y.ravel()
    edges = np.linspace(0, 1, bins + 1)
    b = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    rows = []
    for i in range(bins):
        mask = b == i
        n = int(mask.sum())
        pm = float(p[mask].mean()) if n else None
        fr = float(y[mask].mean()) if n else None
        z = None
        if n and 0 < pm < 1:
            z = (fr - pm) / np.sqrt(pm * (1 - pm) / n)
        rows.append({"bin": f"{edges[i]:.0%}–{edges[i + 1]:.0%}", "n": n, "p_mean": pm, "freq": fr,
                     "gap": (fr - pm) if n else None, "z": None if z is None else float(z)})
    return rows


# desviación grande: en un rango con al menos CAL_MIN_N probabilidades, la
# frecuencia real se aleja más de CAL_MAX_GAP de la probabilidad media y la
# diferencia supera CAL_Z errores estándar (no es ruido).
CAL_MIN_N = 50
CAL_MAX_GAP = 0.05
CAL_Z = 2.58


def calibration_problems(cal: list[dict]) -> list[dict]:
    return [r for r in cal if r["n"] >= CAL_MIN_N and abs(r["gap"]) > CAL_MAX_GAP and abs(r["z"] or 0) > CAL_Z]


def evaluate_market(market: str, model: dict, ref: dict, n_boot: int = BOOT) -> dict:
    """Métricas del mercado contra la referencia (mismas filas, mismo orden)."""
    lines = []
    for j, lab in enumerate(model["labels"]):
        lm = binary_ll(model["p"][:, j], model["y"][:, j])
        lr = binary_ll(ref["p"][:, j], ref["y"][:, j])
        lines.append({
            "line": lab,
            "freq": float(model["y"][:, j].mean()),
            "p_model": float(model["p"][:, j].mean()),
            "p_ref": float(ref["p"][:, j].mean()),
            "ll_model": float(lm.mean()), "ll_ref": float(lr.mean()),
            "brier_model": float(((model["p"][:, j] - model["y"][:, j]) ** 2).mean()),
            "brier_ref": float(((ref["p"][:, j] - ref["y"][:, j]) ** 2).mean()),
            "diff": bootstrap(lm - lr, n_boot),
        })
    if MARKETS[market]["kind"] == "ht_result":
        brier_m = float(((model["p"] - model["y"]) ** 2).sum(axis=1).mean())
        brier_r = float(((ref["p"] - ref["y"]) ** 2).sum(axis=1).mean())
    else:
        brier_m = float(((model["p"] - model["y"]) ** 2).mean())
        brier_r = float(((ref["p"] - ref["y"]) ** 2).mean())
    out = {
        "n": int(len(model["match_ll"])),
        "ll_model": float(model["match_ll"].mean()),
        "ll_ref": float(ref["match_ll"].mean()),
        "ll_diff": bootstrap(model["match_ll"] - ref["match_ll"], n_boot),
        "brier_model": brier_m,
        "brier_ref": brier_r,
        "dist": None,
        "lines": lines,
        "calibration": calibration(model["p"], model["y"]),
        "calibration_ref": calibration(ref["p"], ref["y"]),
    }
    if model["dist_ll"] is not None:
        out["dist"] = {"ll_model": float(model["dist_ll"].mean()), "ll_ref": float(ref["dist_ll"].mean()),
                       "diff": bootstrap(model["dist_ll"] - ref["dist_ll"], n_boot)}
    if model["expected"] is not None:
        e = np.asarray(model["expected"])
        out["expected_mean"] = float(e.mean())
    return out


def approval(market: str, m: dict) -> dict:
    """Regla de aprobación (prueba final):
    1. log loss del mercado (promedio de sus líneas por partido; en el resultado
       al descanso, el log loss de local/empate/visitante) mejor que la
       referencia con IC 95 % completamente debajo de 0;
    2. si el mercado devuelve una distribución, su log loss también con IC < 0;
    3. ninguna línea significativamente peor que la referencia (IC > 0);
    4. calibración sin desviaciones grandes (ver calibration_problems)."""
    reasons = []
    d = m["ll_diff"]
    if not d["high"] < 0:
        reasons.append(f"log loss no mejora con claridad (IC {d['low']:+.4f} a {d['high']:+.4f})")
    if m["dist"] is not None and not m["dist"]["diff"]["high"] < 0:
        dd = m["dist"]["diff"]
        reasons.append(f"la distribución no mejora con claridad (IC {dd['low']:+.4f} a {dd['high']:+.4f})")
    worse = [l["line"] for l in m["lines"] if l["diff"]["low"] > 0]
    if worse:
        reasons.append("líneas peores que la referencia: " + ", ".join(worse))
    bad = calibration_problems(m["calibration"])
    if bad:
        reasons.append("calibración con desviaciones grandes en " + ", ".join(
            f"{r['bin']} ({100 * r['p_mean']:.0f} % predicho vs {100 * r['freq']:.0f} % real)" for r in bad))
    return {"approved": not reasons, "reasons": reasons}


# ----------------------------------------------------------- versiones
SHORT = {
    "corners_total": "crn-tot", "corners_team": "crn-team", "shots_on_target_total": "sot-tot",
    "shots_on_target_team": "sot-team", "cards_total": "card-tot", "cards_total_referee": "card-tot-ref",
    "first_half_result": "ht-1x2", "first_half_goals": "ht-goals",
}


def market_model_version(market: str, league_api_id: int, choice: dict) -> str:
    """p. ej. 'mk1-crn-tot-l39-nb-xi0.002-r10_t2023-2024'."""
    spec, fam = choice["spec"], choice.get("family")
    head = f"mk1-{SHORT[market]}-l{int(league_api_id)}"
    if spec["kind"] == "count":
        body = f"{'nb' if fam == 'negbin' else 'po'}-xi{spec['xi']:g}-r{spec['ridge']:g}"
        if spec.get("ref_ridge") is not None:
            body += f"-ref{spec['ref_ridge']:g}"
    elif spec["kind"] == "ht_dc":
        body = f"htdc-xi{spec['xi']:g}-r{spec['ridge']:g}"
    else:
        d = spec["dc"]
        body = f"ftdc-xi{d['xi']:g}-r{d['ridge']:g}-n{d.get('newcomer_prior', 0):g}"
    v = f"{head}-{body}_t{TUNED_ON[0]}-{TUNED_ON[1]}"
    if len(v) > 100:
        raise ValueError(f"model_version demasiado largo: {v}")
    return v


# ------------------------------------------------------------ servicio
def _count_leaf(version: str, mean: float, size: float | None, kmax: int, lines) -> dict:
    pmf = count_pmf([mean], size, kmax)
    over = over_probs(pmf, lines)[0]
    return {
        "model_version": version,
        "expected": float(mean),
        "distribution": [float(x) for x in pmf[0]],
        "distribution_max": kmax,  # el último valor es la probabilidad de kmax o más
        "lines": {k: float(v) for l, o in zip(lines, over)
                  for k, v in ((f"over_{line_key(l)}", o), (f"under_{line_key(l)}", 1 - o))},
    }


def load_approved(path=APPROVED_FILE) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


class ExtraMarkets:
    """Mercados aprobados de una liga para el servicio. Ajusta cada modelo con
    los partidos de días anteriores al del partido (la misma regla que la
    evaluación) y guarda los ajustes en memoria por fecha de corte."""

    def __init__(self, league_api_id: int, league_entry: dict, loader, cache_size: int = 32):
        self.league_api_id = int(league_api_id)
        self.markets = {k: v for k, v in league_entry["markets"].items() if v.get("approved")}
        self.loader = loader
        self.cache_size = cache_size
        self._cache: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    @property
    def approved(self) -> list[str]:
        return sorted(self.markets)

    def _fitted(self, matches: pd.DataFrame, date: pd.Timestamp) -> dict:
        history = history_before(matches, date)
        cols = ["fixture_id", "date", "corners_h", "corners_a", "sot_h", "sot_a", "cards_h", "cards_a",
                "ht_home", "ht_away", "has_stats"]
        fp = int(pd.util.hash_pandas_object(history[cols], index=False).sum()) if len(history) else 0
        key = (date, fp)
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
                return hit
            fitted, engines = {}, {}
            for name, entry in self.markets.items():
                spec = entry["spec"]
                if spec["kind"] == "ft_scaled":
                    fitted[name] = ("ft_scaled", ht_fraction(history))  # el Dixon-Coles es el del servicio
                    continue
                key_spec = json.dumps(spec, sort_keys=True)
                if key_spec not in engines:  # p. ej. córners totales y por equipo con la misma configuración
                    eng = build_engine(spec)
                    eng.fit(history, as_of=date)
                    engines[key_spec] = eng
                fitted[name] = ("engine", engines[key_spec])
            self._cache[key] = fitted
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
            return fitted

    def predict(self, fixture, dc_day: DixonColesModel, referee: str | None = None,
                matches: pd.DataFrame | None = None) -> dict:
        """extra_markets de un partido (solo mercados aprobados). `dc_day` es el
        Dixon-Coles del servicio ajustado para ese día (lo usa el primer tiempo
        «actual × fracción»); `referee`, el árbitro normalizado o None."""
        if not self.markets:
            return {}
        matches = self.loader() if matches is None else matches
        date = pd.Timestamp(fixture.date).normalize()
        fitted = self._fitted(matches, date)
        home, away = int(fixture.home_id), int(fixture.away_id)
        out: dict = {}

        def count(name):
            entry = self.markets[name]
            spec_m = MARKETS[name]
            eng = fitted[name][1]
            mh, ma = eng.model.means([home], [away], [referee] if spec_m.get("referee") else None)
            nb = entry["family"] == "negbin"
            return entry, spec_m, eng, float(mh[0]), float(ma[0]), nb

        for name, group in (("corners_total", "corners"), ("shots_on_target_total", "shots_on_target")):
            if name in fitted:
                entry, s, eng, mh, ma, nb = count(name)
                out.setdefault(group, {})["total"] = _count_leaf(
                    entry["model_version"], mh + ma, eng.model.size_total if nb else None, s["kmax"], s["lines"])
        for name, group in (("corners_team", "corners"), ("shots_on_target_team", "shots_on_target")):
            if name in fitted:
                entry, s, eng, mh, ma, nb = count(name)
                size = eng.model.size_team if nb else None
                out.setdefault(group, {})["home"] = _count_leaf(entry["model_version"], mh, size, s["kmax"], s["lines"])
                out[group]["away"] = _count_leaf(entry["model_version"], ma, size, s["kmax"], s["lines"])
        # tarjetas: con árbitro solo si se conoce y esa variante quedó aprobada
        card = None
        if referee is not None and "cards_total_referee" in fitted:
            card = "cards_total_referee"
        elif "cards_total" in fitted:
            card = "cards_total"
        if card is not None:
            entry, s, eng, mh, ma, nb = count(card)
            leaf = _count_leaf(entry["model_version"], mh + ma, eng.model.size_total if nb else None, s["kmax"], s["lines"])
            leaf["referee_used"] = card == "cards_total_referee"
            out["cards"] = {"total": leaf}
        for name in HT_MARKETS:
            if name not in fitted:
                continue
            kind, obj = fitted[name]
            if kind == "ft_scaled":
                mat = ft_scaled_matrices(dc_day, obj, [home], [away], [bool(getattr(fixture, "playoff", False))])[0]
            else:
                mat = obj.model.score_matrix(home, away)
            cols = _ht_columns([mat])
            entry = self.markets[name]
            fh = out.setdefault("first_half", {})
            if name == "first_half_result":
                fh["result"] = {"model_version": entry["model_version"], "home": float(cols["ht_pH"][0]),
                                "draw": float(cols["ht_pD"][0]), "away": float(cols["ht_pA"][0])}
            else:
                pmf = np.array([[cols[f"ht_g{k}"][0] for k in range(HT_KMAX + 1)]])
                over = over_probs(pmf, MARKETS[name]["lines"])[0]
                fh["goals"] = {
                    "model_version": entry["model_version"],
                    "expected": float(cols["ht_mean"][0]),
                    "distribution": [float(x) for x in pmf[0]],
                    "distribution_max": HT_KMAX,
                    "lines": {k: float(v) for l, o in zip(MARKETS[name]["lines"], over)
                              for k, v in ((f"over_{line_key(l)}", o), (f"under_{line_key(l)}", 1 - o))},
                }
        return out
