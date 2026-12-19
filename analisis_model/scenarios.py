"""Escenarios: simulación del resto de la temporada y partido hipotético (página «Escenarios»).

GET /simulation?league=, POST /simulation y POST /hypothetical.

No hay modelos ni parámetros nuevos: todo sale del mismo Dixon-Coles (y Elo,
en el partido hipotético) que usa /predictions, ajustado con el mismo
Predictor.fitted_for.

Simulación (método Monte Carlo)
- Partidos jugados: los de la temporada actual de liga regular con estado
  terminado (FT, AET, PEN y los resultados administrativos AWD y WO) y marcador.
  La tabla actual sale de ellos (más los ajustes de puntos de la tabla
  guardada, ver abajo).
- Partidos pendientes: todos los demás de la temporada (en cualquier otro
  estado). Cada uno se sortea con la matriz de marcadores de Dixon-Coles
  (0 a 10 goles por equipo), exactamente la que usa /predictions.
- RATINGS FIJOS: el modelo se ajusta UNA vez, con los partidos anteriores a hoy
  (fecha local de México), y esos ratings se usan para TODOS los partidos
  pendientes de TODAS las simulaciones. El modelo no «aprende» de los resultados
  simulados ni de lo que pasará después de hoy. Por eso la incertidumbre de
  largo plazo (lesiones, fichajes, cambios de forma) no está incluida.
- 10,000 simulaciones vectorizadas con numpy y semilla fija: el mismo pedido
  da exactamente el mismo resultado. Los escenarios «¿y si…?» usan la misma
  semilla y los mismos números aleatorios en los demás partidos, así la
  diferencia contra la base sale solo de los resultados fijados.
- Desempates: el orden de config/zonas.json de cada liga (puntos, diferencia
  de goles, goles a favor, enfrentamientos directos…). Los criterios de
  enfrentamiento directo («h2h_…») se calculan solo con los partidos entre los
  equipos que siguen empatados en todos los criterios anteriores. Después del
  último criterio, sorteo.
- Spareggi (hoy solo Serie A, «spareggi» en config/zonas.json): si los dos
  equipos de una frontera (1.º-2.º, título; 17.º-18.º, descenso) terminan con
  los mismos puntos, se juega un partido de desempate en lugar de usar los
  criterios de la tabla. Con tres o más empatados, los criterios (la
  «classifica avulsa») deciden quiénes quedan a los lados de la frontera y esos
  dos lo juegan. Se sortea con Dixon-Coles (los mismos ratings fijos, partido
  normal de liga): a un partido, en casa del mejor clasificado; a dos, con la
  vuelta en casa del mejor clasificado y el marcador global. Un empate (a los 90
  minutos o en el global) va directo a penales, modelados como 50 % y 50 %.
- Zonas (campeón, Champions, Europa League, Conference, playoff de descenso,
  descenso directo): config/zonas.json, con la fecha en que se verificó cada
  liga.

Tabla guardada (tabla `standings` del backend, de API-Football)
- Se compara con la calculada equipo por equipo y se explica cada diferencia.
- Ajustes de puntos: si en la tabla guardada los puntos de un equipo no son
  3 × ganados + empatados, la diferencia es un ajuste (sanción o
  bonificación) que no sale de los resultados; se suma en la simulación.

Partido hipotético
- Dos equipos de la temporada actual de la misma liga, con los ratings de hoy.
- venue="home": el primero es local; es exactamente lo que /predictions daría a
  un partido de hoy entre ellos (con árbitro desconocido).
- venue="neutral": sin ventaja de local. Dixon-Coles: la ventaja de local de la
  liga se reparte por igual (cada equipo recibe la mitad del efecto, así el
  total de goles esperado se parece al de un partido normal y ninguno tiene
  ventaja). Elo: sin los puntos de ventaja de local y con los umbrales del
  logit ordenado centrados (se conserva la probabilidad de empate, se quita el
  desplazamiento hacia el local). Mercados adicionales: la misma regla en la
  ventaja de local de cada modelo de conteo; primer tiempo con la fracción
  promedio de goles de local y de visitante. Ningún resultado en cancha neutral
  está validado: no hay partidos en cancha neutral en los datos.
"""
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Callable

import numpy as np
import pandas as pd
from scipy.special import expit
from scipy.stats import poisson

from .data import history_before, load_competition_fixtures, load_standings
from .db import PROJECT_ROOT
from .europe import REGULAR_ROUND
from .evaluation import fit_as_of
from .extra_markets import HT_KMAX, MARKETS, _count_leaf, _ht_columns, line_key
from .models import DixonColesModel
from .models.counts import over_probs
from .models.dixon_coles import match_markets
from .ratings import _LRU, today_local

log = logging.getLogger("analisis_model.scenarios")

ZONES_FILE = PROJECT_ROOT / "config" / "zonas.json"
VALIDATION_FILE = PROJECT_ROOT / "reports" / "escenarios-validacion.json"
PLAYED_STATUSES = ("FT", "AET", "PEN", "AWD", "WO")
N_SIMULATIONS = 10_000
SEED = 20261210
TOP_SCORES = 4
MAX_FIXED_RESULTS = 400
MAX_FIXED_GOALS = 20
CACHE_SIZE = 32

STAT_CRITERIA = ("points", "goal_difference", "goals_for", "away_goals_for", "wins")
H2H_CRITERIA = ("h2h_points", "h2h_goal_difference", "h2h_goals_for", "h2h_away_goals")
CRITERIA_TEXT = {
    "points": "puntos",
    "goal_difference": "diferencia de goles",
    "goals_for": "goles a favor",
    "away_goals_for": "goles a favor de visitante",
    "wins": "partidos ganados",
    "h2h_points": "puntos entre los empatados",
    "h2h_goal_difference": "diferencia de goles entre los empatados",
    "h2h_goals_for": "goles a favor entre los empatados",
    "h2h_away_goals": "goles de visitante entre los empatados",
}
OUTCOMES = ("home", "draw", "away")

DEFINITIONS = {
    "simulation": {
        "title": "Simulación",
        "text": ("Jugamos el resto de la temporada 10,000 veces en la computadora. En cada vuelta, cada partido que "
                 "falta recibe un marcador al azar, con las probabilidades del modelo (el mismo de las predicciones de "
                 "cada partido): un resultado probable sale muchas veces y uno raro, pocas. Al final de cada vuelta se "
                 "arma la tabla con los desempates de la liga. Los porcentajes son la proporción de vueltas en que pasó "
                 "cada cosa."),
    },
    "zone_probability": {
        "title": "Probabilidad de zona",
        "text": ("Porcentaje de las simulaciones en que el equipo terminó en esos lugares de la tabla (por ejemplo, "
                 "del 1.º al 4.º para la Champions). Los lugares de cada zona son los de la temporada actual y pueden "
                 "cambiar por las copas nacionales o por los lugares extra que reparte la UEFA."),
    },
    "expected_points": {
        "title": "Puntos esperados",
        "text": ("Puntos con que el equipo termina la temporada en promedio en las simulaciones, contando los que ya "
                 "tiene. El rango del 10 % al 90 % deja fuera el 10 % de las simulaciones más bajas y el 10 % de las "
                 "más altas: en 8 de cada 10 simulaciones terminó dentro de ese rango."),
    },
    "fixed_ratings": {
        "title": "Ratings fijos",
        "text": ("La fuerza de cada equipo se calcula una vez, con los partidos jugados antes de hoy, y no cambia "
                 "durante la simulación: el modelo no aprende de los resultados simulados. Por eso no incluye "
                 "lesiones, fichajes, cambios de entrenador ni rachas futuras; en la realidad hay más incertidumbre "
                 "que la que muestran los números, sobre todo si falta mucha temporada."),
    },
    "neutral_venue": {
        "title": "Cancha neutral",
        "text": ("Partido sin local: a ninguno de los dos le ayuda jugar en casa. El modelo reparte por igual la "
                 "ventaja de local de la liga entre los dos equipos, así ninguno tiene ventaja y el total de goles "
                 "esperado se parece al de un partido normal. No hay partidos en cancha neutral en los datos, así "
                 "que esta parte no se pudo validar."),
    },
    "scenario": {
        "title": "Escenario «¿y si…?»",
        "text": ("Fijas el resultado de uno o varios partidos que faltan y se vuelve a simular la temporada con los "
                 "mismos números al azar que la simulación base. La diferencia contra la base (en puntos "
                 "porcentuales, por ejemplo +8 pp) sale solo de los resultados que fijaste."),
    },
    "percentage_points": {
        "title": "Puntos porcentuales (pp)",
        "text": "Diferencia entre dos porcentajes: pasar de 20 % a 28 % es +8 pp.",
    },
    "tiebreakers": {
        "title": "Desempates",
        "text": ("Si dos o más equipos terminan con los mismos puntos, se ordenan con los criterios de la liga "
                 "(diferencia de goles, goles a favor, partidos entre ellos, según la liga). Si siguen empatados, "
                 "se sortea. En la Serie A, un empate en puntos por el título o en la frontera del descenso se "
                 "decide con un partido de desempate (spareggio), que también se simula."),
    },
}


class ScenarioError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ------------------------------------------------------------------ zonas
def load_zones(path=ZONES_FILE) -> dict:
    """config/zonas.json validado (criterios conocidos, posiciones dentro de la tabla)."""
    cfg = json.loads(path.read_text(encoding="utf-8"))
    for lid, lg in cfg["leagues"].items():
        crit = lg["tiebreakers"]
        bad = [c for c in crit if c not in STAT_CRITERIA + H2H_CRITERIA]
        if bad or not crit or crit[0] != "points":
            raise ValueError(f"{path.name}: liga {lid}: criterios de desempate inválidos {crit}")
        for z in lg["zones"]:
            if not z["positions"] or not all(1 <= int(p) <= int(lg["teams"]) for p in z["positions"]):
                raise ValueError(f"{path.name}: liga {lid}: zona {z['key']} con posiciones fuera de 1..{lg['teams']}")
        used = set()
        for sp in lg.get("spareggi", []):
            a, b = (int(x) for x in sp["positions"])
            if b != a + 1 or not 1 <= a < int(lg["teams"]) or sp.get("legs") not in (1, 2) or {a, b} & used:
                raise ValueError(f"{path.name}: liga {lid}: spareggio {sp.get('key')} inválido (dos lugares seguidos "
                                 "dentro de la tabla, sin repetir, y legs 1 o 2)")
            used |= {a, b}
    return cfg


def load_validation(path=VALIDATION_FILE) -> tuple[dict | None, str | None]:
    if not path.exists():
        return None, f"No existe reports/{path.name}; genéralo con: python run_escenarios.py"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError) as e:
        return None, f"No se pudo leer reports/{path.name}: {e.__class__.__name__}"


# ---------------------------------------------------------------- preparación
@dataclass
class Playoff:
    """Partido de desempate entre los lugares `upper` y `upper` + 1 (0 =
    primero) si terminan con los mismos puntos."""
    key: str
    label: str
    upper: int
    legs: int
    p_better: np.ndarray  # (T, T): prob. de que i (mejor clasificado, local o local en la vuelta) le gane a j


def _diff_pmf(m: np.ndarray) -> np.ndarray:
    """Distribución de goles del local − goles del visitante (−G+1..G−1) de una matriz de marcadores."""
    g = m.shape[0]
    return np.array([np.trace(m, offset=-d) for d in range(-(g - 1), g)])


def playoff_probabilities(dc: DixonColesModel, team_db: np.ndarray, legs: int) -> np.ndarray:
    """(T, T): probabilidad de que el equipo i le gane el desempate al equipo j
    siendo i el mejor clasificado. legs=1: partido único en casa de i; legs=2:
    ida en casa de j, vuelta en casa de i, marcador global. Empate (90 minutos o
    global): penales, 50 % y 50 %."""
    T = len(team_db)
    mats = {(i, j): dc.score_matrix(int(team_db[i]), int(team_db[j])) for i in range(T) for j in range(T) if i != j}
    out = np.full((T, T), 0.5)
    for i in range(T):
        for j in range(T):
            if i == j:
                continue
            d = _diff_pmf(mats[i, j])  # i de local: goles de i − goles de j
            if legs == 2:
                d = np.convolve(d, _diff_pmf(mats[j, i])[::-1])  # ida en casa de j, desde el lado de i
            c = len(d) // 2
            out[i, j] = d[c + 1:].sum() + 0.5 * d[c]
    return out


@dataclass
class SeasonSetup:
    league: int
    season: int
    team_db: np.ndarray  # (T,) teams.id
    team_api: np.ndarray  # (T,) id de API-Football
    names: list
    criteria: list
    adjustments: np.ndarray  # (T,) puntos que no salen de los resultados
    played: pd.DataFrame  # columnas h, a (índices de equipo), hg, ag
    pending: pd.DataFrame  # en orden fijo (kickoff, id); columnas h, a y datos del partido
    matrices: np.ndarray  # (M, G, G) Dixon-Coles de cada pendiente
    playoffs: list = field(default_factory=list)  # [Playoff]; vacío si la liga no tiene spareggi

    @property
    def n(self) -> int:
        return len(self.team_db)


def is_played(fx: pd.DataFrame) -> pd.Series:
    return fx["status"].isin(PLAYED_STATUSES) & fx["home_goals"].notna() & fx["away_goals"].notna()


def season_team_table(fx: pd.DataFrame) -> pd.DataFrame:
    cols = (("home_id", "home_api_id", "home_name"), ("away_id", "away_api_id", "away_name"))
    t = pd.concat([fx[list(c)].set_axis(["db_id", "team_id", "name"], axis=1) for c in cols])
    t = t.drop_duplicates("db_id").astype({"db_id": int, "team_id": int})
    return t.sort_values(["name", "db_id"]).reset_index(drop=True)


def build_setup(league: int, season: int, fx: pd.DataFrame, dc: DixonColesModel, criteria: list,
                adjustments: dict | None = None, spareggi: list | None = None) -> SeasonSetup:
    """`fx`: TODOS los partidos de liga regular de la temporada (cualquier
    estado). `adjustments`: {id de API-Football: puntos}. `spareggi`: los de
    config/zonas.json (sin modelo no se simulan)."""
    teams = season_team_table(fx)
    idx = {int(d): i for i, d in enumerate(teams["db_id"])}
    played_mask = is_played(fx)
    pl = fx[played_mask]
    played = pd.DataFrame({
        "h": pl["home_id"].map(idx).to_numpy(int), "a": pl["away_id"].map(idx).to_numpy(int),
        "hg": pl["home_goals"].to_numpy(int), "ag": pl["away_goals"].to_numpy(int),
    })
    pend = fx[~played_mask].sort_values(["kickoff_utc", "api_fixture_id"], kind="stable").reset_index(drop=True)
    pend = pend.assign(h=pend["home_id"].map(idx).astype(int), a=pend["away_id"].map(idx).astype(int))
    g = (dc.max_goals if dc is not None else 10) + 1
    mats = (np.stack([dc.score_matrix(int(h), int(a)) for h, a in zip(pend["home_id"], pend["away_id"])])
            if len(pend) and dc is not None else np.zeros((0, g, g)))  # sin modelo: solo la tabla
    adj = np.zeros(len(teams), dtype=np.int32)
    for api, pts in (adjustments or {}).items():
        hit = np.flatnonzero(teams["team_id"].to_numpy() == int(api))
        if len(hit):
            adj[hit[0]] = int(pts)
    team_db = teams["db_id"].to_numpy(int)
    playoffs = []
    if dc is not None:
        probs = {}
        for sp in spareggi or []:
            legs = int(sp["legs"])
            if legs not in probs:
                probs[legs] = playoff_probabilities(dc, team_db, legs)
            playoffs.append(Playoff(sp["key"], sp.get("label", sp["key"]), int(sp["positions"][0]) - 1, legs,
                                    probs[legs]))
    return SeasonSetup(league, season, team_db, teams["team_id"].to_numpy(int),
                       teams["name"].tolist(), list(criteria), adj, played, pend, mats, playoffs)


# ---------------------------------------------------------------- tabla
def _h2h_keys(criteria) -> tuple:
    return tuple(c for c in H2H_CRITERIA if c in criteria)


def _accumulate(T: int, h: np.ndarray, a: np.ndarray, hg: np.ndarray, ag: np.ndarray, h2h_keys: tuple = ()):
    """Estadísticas por equipo de los partidos (h, a) con goles hg, ag de forma
    (S, M). Devuelve ({criterio: (S, T)}, {h2h: (S, T, T)} o None); solo se
    calculan los criterios h2h de `h2h_keys`."""
    S, M = hg.shape
    hw, dr, aw = hg > ag, hg == ag, hg < ag
    hp = 3 * hw + dr
    ap = 3 * aw + dr
    Hm = np.zeros((M, T), np.float32)
    Am = np.zeros((M, T), np.float32)
    if M:
        Hm[np.arange(M), h] = 1
        Am[np.arange(M), a] = 1

    def tot(x_home, x_away):
        return np.rint(x_home.astype(np.float32) @ Hm + x_away.astype(np.float32) @ Am).astype(np.int32)

    gf, ga = tot(hg, ag), tot(ag, hg)
    stats = {
        "points": tot(hp, ap),
        "goals_for": gf,
        "goal_difference": gf - ga,
        "goals_against": ga,
        "away_goals_for": np.rint(ag.astype(np.float32) @ Am).astype(np.int32),
        "wins": tot(hw, aw),
        "draws": tot(dr, dr),
        "losses": tot(aw, hw),
        "played": np.broadcast_to(np.rint(Hm.sum(0) + Am.sum(0)).astype(np.int32), (S, T)).copy(),
    }
    if not h2h_keys:
        return stats, None
    # valor del equipo i contra el equipo j, en filas (par, simulación): cada par
    # (local, visitante) aparece una vez por temporada, así la suma por filas es
    # directa; si se repite, np.add.at (más lento) suma bien
    unique = len(set(zip(h.tolist(), a.tolist()))) == M
    sources = {
        "h2h_points": ((h, a, hp), (a, h, ap)),
        "h2h_goal_difference": ((h, a, hg - ag), (a, h, ag - hg)),
        "h2h_goals_for": ((h, a, hg), (a, h, ag)),
        "h2h_away_goals": ((a, h, ag),),
    }
    h2h = {}
    for k in h2h_keys:
        flat = np.zeros((T * T, S), np.int16)
        for i, j, v in sources[k]:
            rows, vals = i * T + j, np.ascontiguousarray(v.T, dtype=np.int16)
            if unique:
                flat[rows] += vals
            else:
                np.add.at(flat, rows, vals)
        h2h[k] = flat.T.reshape(S, T, T)
    return stats, h2h


def pair_counts(T: int, h: np.ndarray, a: np.ndarray) -> np.ndarray:
    """(T, T): partidos jugados entre cada par de equipos (en cualquier sede)."""
    c = np.zeros((T, T), np.int16)
    np.add.at(c, (h, a), 1)
    return c + c.T


def rank_positions(stats: dict, h2h: dict | None, criteria: list, noise: np.ndarray,
                   pairs: np.ndarray | None = None, scheduled: np.ndarray | None = None) -> np.ndarray:
    """Posición (0 = primero) de cada equipo en cada simulación (S, T), con
    los criterios en orden. Un criterio h2h_* suma solo los partidos contra los
    equipos que siguen empatados en todos los criterios anteriores. El último
    desempate es `noise` (menor = mejor).

    `pairs` y `scheduled` (T, T): partidos jugados y programados en la
    temporada entre cada par. Si se dan, un grupo de empatados usa los
    criterios h2h_* solo si ya jugaron entre ellos todos sus partidos
    programados; si no, se los salta (regla de LaLiga a media
    temporada, y así ordena API-Football). Sin `pairs` (temporada completa)
    siempre se usan."""
    keys = []
    group = np.zeros(noise.shape, np.int64)  # clave combinada de los criterios anteriores (|valor| < 500)
    for c in criteria:
        if c in H2H_CRITERIA:
            same = group[:, :, None] == group[:, None, :]  # (S, T, T) siguen empatados en todo lo anterior
            val = (h2h[c] * same).sum(axis=-1, dtype=np.int32)
            if pairs is not None:
                T = same.shape[1]
                short = (pairs < scheduled) & ~np.eye(T, dtype=bool)
                incomplete = (same & short[None]).any(axis=-1)  # el equipo no ha jugado todo contra su grupo
                group_incomplete = (same & incomplete[:, None, :]).any(axis=-1)
                val = np.where(group_incomplete, 0, val)
        else:
            val = stats[c]
        keys.append(np.asarray(val, dtype=np.int32))
        group = group * 1000 + (keys[-1] + 500)
    order = np.lexsort([noise] + [-k for k in reversed(keys)], axis=-1)  # el último es el principal
    S, T = order.shape
    pos = np.empty_like(order)
    np.put_along_axis(pos, order, np.broadcast_to(np.arange(T), (S, T)), axis=1)
    return pos


def _played_stats(setup: SeasonSetup):
    p = setup.played
    return _accumulate(setup.n, p["h"].to_numpy(int), p["a"].to_numpy(int),
                       p["hg"].to_numpy(int)[None, :], p["ag"].to_numpy(int)[None, :], _h2h_keys(setup.criteria))


def current_table(setup: SeasonSetup) -> list[dict]:
    """Tabla actual calculada con los resultados (más los ajustes de puntos),
    ordenada con los desempates de la liga. A media temporada, los criterios
    entre empatados solo cuentan si ya jugaron entre ellos todos sus partidos
    (ver rank_positions). Un empate total queda en orden alfabético."""
    st, h2h = _played_stats(setup)
    st = {**st, "points": st["points"] + setup.adjustments[None, :]}
    ph, pa = setup.played["h"].to_numpy(int), setup.played["a"].to_numpy(int)
    qh, qa = setup.pending["h"].to_numpy(int), setup.pending["a"].to_numpy(int)
    pairs = pair_counts(setup.n, ph, pa)
    scheduled = pair_counts(setup.n, np.concatenate([ph, qh]), np.concatenate([pa, qa]))
    pos = rank_positions(st, h2h, setup.criteria, np.zeros((1, setup.n)), pairs=pairs, scheduled=scheduled)[0]
    rows = []
    for i in range(setup.n):
        rows.append({
            "position": int(pos[i]) + 1,
            "team_id": int(setup.team_api[i]), "db_id": int(setup.team_db[i]), "name": setup.names[i],
            "played": int(st["played"][0, i]), "win": int(st["wins"][0, i]), "draw": int(st["draws"][0, i]),
            "lose": int(st["losses"][0, i]), "goals_for": int(st["goals_for"][0, i]),
            "goals_against": int(st["goals_against"][0, i]), "goal_difference": int(st["goal_difference"][0, i]),
            "points": int(st["points"][0, i]), "points_adjustment": int(setup.adjustments[i]),
        })
    return sorted(rows, key=lambda r: r["position"])


# ---------------------------------------------------------------- simulación
@dataclass
class SimResult:
    positions: np.ndarray  # (S, T), 0 = primero
    points: np.ndarray  # (S, T)
    home_goals: np.ndarray | None  # (S, M) goles simulados de los pendientes
    away_goals: np.ndarray | None
    seconds: float
    playoffs: dict = field(default_factory=dict)  # {clave: {"played": proporción, "better_won": proporción}}


def _outcome_masks(g: int) -> dict:
    d = np.arange(g)[:, None] - np.arange(g)[None, :]
    return {"home": (d > 0).ravel(), "draw": (d == 0).ravel(), "away": (d < 0).ravel()}


def apply_playoffs(pos: np.ndarray, points: np.ndarray, playoffs: list, u: np.ndarray) -> tuple[np.ndarray, dict]:
    """Juega los spareggi: si los equipos de los lugares `upper` y `upper` + 1
    tienen los mismos puntos, el de abajo pasa arriba con probabilidad
    1 − p_better (u[:, k] ≥ p_better). Los criterios de la tabla ya los
    ordenaron (classifica avulsa), así que con tres o más empatados juegan los
    dos que quedaron a los lados de la frontera."""
    pos = pos.copy()
    S = pos.shape[0]
    rows = np.arange(S)
    at = np.argsort(pos, axis=1)  # equipo en cada lugar
    info = {}
    for k, sp in enumerate(playoffs):
        hi, lo = at[:, sp.upper], at[:, sp.upper + 1]
        tied = points[rows, hi] == points[rows, lo]
        lose = tied & (u[:, k] >= sp.p_better[hi, lo])
        pos[rows[lose], hi[lose]] = sp.upper + 1
        pos[rows[lose], lo[lose]] = sp.upper
        n = int(tied.sum())
        info[sp.key] = {"played": n / S, "better_won": (1 - lose.sum() / n) if n else None}
    return pos, info


def simulate(setup: SeasonSetup, n_sims: int = N_SIMULATIONS, seed: int = SEED, fixed: dict | None = None,
             keep_goals: bool = False) -> SimResult:
    """Simula los partidos pendientes `n_sims` veces con la matriz de
    Dixon-Coles de cada uno (ratings fijos). `fixed`: {índice del pendiente:
    ("score", goles local, goles visitante) o ("result", "home"|"draw"|"away")}.
    Un resultado fijado sortea el marcador solo entre los de ese resultado, con
    el mismo número aleatorio que en la simulación base. Los spareggi usan
    números al azar propios, sacados después de todos los demás (las ligas sin
    spareggi dan exactamente lo mismo que antes)."""
    t0 = time.perf_counter()
    fixed = fixed or {}
    rng = np.random.default_rng(seed)
    M, T = len(setup.pending), setup.n
    u = rng.random((M, n_sims))  # un número al azar por partido pendiente y simulación
    noise = rng.random((n_sims, T))
    g = setup.matrices.shape[1] if M else 1
    masks = _outcome_masks(g)
    hgT = np.empty((M, n_sims), np.int16)
    agT = np.empty((M, n_sims), np.int16)
    for m in range(M):
        f = fixed.get(m)
        if f is not None and f[0] == "score":
            hgT[m], agT[m] = f[1], f[2]
            continue
        p = setup.matrices[m].ravel()
        if f is not None:
            p = p * masks[f[1]]
        cdf = np.cumsum(p)
        k = np.minimum(np.searchsorted(cdf, u[m] * cdf[-1], side="right"), len(p) - 1)
        if f is not None:
            while True:  # con un resultado fijado, nunca cae en una celda de probabilidad 0
                bad = p[k] == 0
                if not bad.any():
                    break
                k[bad] = np.minimum(k[bad] + 1, len(p) - 1)
        hgT[m], agT[m] = k // g, k % g
    hg, ag = hgT.T, agT.T
    keys = _h2h_keys(setup.criteria)
    base, base_h2h = _played_stats(setup)
    sim, sim_h2h = _accumulate(T, setup.pending["h"].to_numpy(int), setup.pending["a"].to_numpy(int), hg, ag, keys)
    stats = {k: sim[k] + base[k] for k in ("points", "goal_difference", "goals_for", "away_goals_for", "wins")}
    stats["points"] = stats["points"] + setup.adjustments[None, :]
    h2h = {k: sim_h2h[k] + base_h2h[k] for k in keys} if keys else None
    pos = rank_positions(stats, h2h, setup.criteria, noise)
    playoff_info = {}
    if setup.playoffs:
        pos, playoff_info = apply_playoffs(pos, stats["points"], setup.playoffs,
                                           rng.random((n_sims, len(setup.playoffs))))
    return SimResult(pos.astype(np.int16), stats["points"], hg if keep_goals else None, ag if keep_goals else None,
                     time.perf_counter() - t0, playoff_info)


def position_probabilities(res: SimResult, T: int) -> np.ndarray:
    """(T equipos, T posiciones): proporción de simulaciones."""
    S = res.positions.shape[0]
    team = np.broadcast_to(np.arange(T), res.positions.shape)
    counts = np.bincount((team * T + res.positions).ravel(), minlength=T * T).reshape(T, T)
    return counts / S


def summarize(setup: SeasonSetup, res: SimResult, zones: list) -> dict:
    """Salida por equipo y verificaciones de las sumas."""
    T = setup.n
    probs = position_probabilities(res, T)
    pts = res.points
    mean = pts.mean(axis=0)
    p10, p90 = np.percentile(pts, [10, 90], axis=0)
    table = {r["db_id"]: r for r in current_table(setup)}
    remaining = np.bincount(setup.pending["h"].to_numpy(int), minlength=T) + np.bincount(
        setup.pending["a"].to_numpy(int), minlength=T)
    teams = []
    for i in range(T):
        cur = table[int(setup.team_db[i])]
        teams.append({
            "team_id": int(setup.team_api[i]),
            "db_id": int(setup.team_db[i]),
            "name": setup.names[i],
            "current": {k: cur[k] for k in ("position", "points", "played", "win", "draw", "lose", "goals_for",
                                            "goals_against", "goal_difference", "points_adjustment")},
            "remaining_matches": int(remaining[i]),
            "expected_points": {"mean": float(mean[i]), "p10": float(p10[i]), "p90": float(p90[i])},
            "expected_position": float((probs[i] * np.arange(1, T + 1)).sum()),
            "positions": [float(x) for x in probs[i]],
            "title": float(probs[i, 0]),
            "zones": {z["key"]: float(probs[i, [p - 1 for p in z["positions"]]].sum()) for z in zones},
        })
    teams.sort(key=lambda t: t["current"]["position"])
    team_sums, pos_sums = probs.sum(axis=1), probs.sum(axis=0)
    checks = {
        "team_sums_min": float(team_sums.min()), "team_sums_max": float(team_sums.max()),
        "position_sums_min": float(pos_sums.min()), "position_sums_max": float(pos_sums.max()),
        "ok": bool(np.allclose(team_sums, 1, atol=1e-9) and np.allclose(pos_sums, 1, atol=1e-9)),
        "rule": ("Cada equipo suma 100 % entre todas las posiciones y cada posición suma 100 % entre todos los "
                 "equipos (tolerancia 1e-9)."),
    }
    return {"teams": teams, "checks": checks}


# ---------------------------------------------------------- tabla guardada
def stored_adjustments(stored: dict | None, team_api: set) -> dict:
    """{id de API-Football: puntos} cuando en la tabla guardada los puntos no
    son 3 × ganados + empatados."""
    rows = _stored_rows(stored, team_api)
    out = {}
    for r in rows:
        a = r["all"]
        adj = int(r["points"]) - (3 * int(a["win"]) + int(a["draw"]))
        if adj:
            out[int(r["teamApiId"])] = adj
    return out


def _stored_rows(stored: dict | None, team_api: set) -> list:
    if not stored or not stored.get("groups"):
        return []
    best = max(stored["groups"], key=lambda g: sum(int(r["teamApiId"]) in team_api for r in g["rows"]))
    return best["rows"]


def compare_with_stored(table: list[dict], stored: dict | None, fx: pd.DataFrame) -> dict:
    """Compara la tabla calculada con la guardada por el backend y explica cada
    diferencia por equipo. `fx`: partidos de la temporada (para fechas)."""
    if stored is None:
        return {"stored_available": False, "matches": None, "mismatches": [], "point_adjustments": [],
                "note": "El backend no ha guardado la tabla de esta temporada (tabla standings)."}
    api = {r["team_id"] for r in table}
    rows = _stored_rows(stored, api)
    by_api = {int(r["teamApiId"]): r for r in rows}
    fetched = pd.Timestamp(stored["fetched_at"])
    fetched_utc = fetched.tz_localize("UTC") if fetched.tzinfo is None else fetched.tz_convert("UTC")
    played = fx[is_played(fx)]
    mismatches, adjustments = [], []
    for c in table:
        s = by_api.get(c["team_id"])
        if s is None:
            mismatches.append({"team_id": c["team_id"], "name": c["name"], "computed": _brief(c), "stored": None,
                               "reason": "El equipo no aparece en la tabla guardada."})
            continue
        a = s["all"]
        st = {"position": int(s["rank"]), "played": int(a["played"]), "win": int(a["win"]), "draw": int(a["draw"]),
              "lose": int(a["lose"]), "goals_for": int(a["goalsFor"]), "goals_against": int(a["goalsAgainst"]),
              "points": int(s["points"])}
        adj = st["points"] - (3 * st["win"] + st["draw"])
        if adj:
            adjustments.append({"team_id": c["team_id"], "name": c["name"], "points": adj})
        cb = _brief(c)
        if cb == st:
            continue
        record = [k for k in ("played", "win", "draw", "lose", "goals_for", "goals_against") if cb[k] != st[k]]
        mine = played[(played["home_api_id"] == c["team_id"]) | (played["away_api_id"] == c["team_id"])]
        after = mine[pd.to_datetime(mine["kickoff_utc"], utc=True) >= fetched_utc]
        if record and st["played"] < cb["played"]:
            reason = (f"La tabla guardada se descargó el {fetched_utc:%Y-%m-%d %H:%M} UTC y cuenta {st['played']} "
                      f"partidos; en la base hay {cb['played']} terminados ({len(after)} de ellos empezaron después "
                      "de la descarga). Se usan los resultados de la base.")
        elif record and st["played"] > cb["played"]:
            reason = (f"La tabla guardada cuenta {st['played']} partidos y la base solo tiene {cb['played']} con "
                      "estado terminado: falta registrar algún resultado en fixtures. Se usan los resultados de la base.")
        elif record:
            reason = ("Mismo número de partidos pero distinto registro (" + ", ".join(record) + "): algún marcador "
                      "guardado en fixtures no coincide con el que API-Football usa para la tabla.")
        elif cb["points"] != st["points"]:
            reason = (f"Ajuste de {adj:+d} puntos en la tabla oficial (sanción o bonificación) que no sale de los "
                      "resultados. Se aplica en la simulación.")
        else:
            reason = ("Mismos números, distinto lugar: el orden de los equipos empatados no es el mismo (desempate de "
                      "API-Football distinto al de config/zonas.json, o un equipo empatado tiene otra diferencia).")
        mismatches.append({"team_id": c["team_id"], "name": c["name"], "computed": cb, "stored": st,
                           "fields": record + [k for k in ("points", "position") if cb[k] != st[k]], "reason": reason})
    missing = [{"team_id": int(r["teamApiId"]), "name": r["teamName"]} for r in rows if int(r["teamApiId"]) not in api]
    for m in missing:
        mismatches.append({**m, "computed": None, "stored": None,
                           "reason": "Está en la tabla guardada pero no tiene partidos de liga regular en la base."})
    return {
        "stored_available": True,
        "stored_fetched_at": f"{fetched_utc:%Y-%m-%dT%H:%M:%SZ}",
        "last_result_kickoff": (f"{pd.to_datetime(played['kickoff_utc'], utc=True).max():%Y-%m-%dT%H:%M:%SZ}"
                                if len(played) else None),
        "matches": not mismatches,
        "teams_compared": len(table),
        "mismatches": mismatches,
        "point_adjustments": adjustments,
        "rule": ("Se comparan partidos jugados, ganados, empatados, perdidos, goles, puntos y lugar de cada equipo. "
                 "La simulación siempre parte de los resultados de la base; de la tabla guardada solo toma los "
                 "ajustes de puntos (puntos distintos de 3 × ganados + empatados)."),
    }


def _brief(c: dict) -> dict:
    return {k: c[k] for k in ("position", "played", "win", "draw", "lose", "goals_for", "goals_against", "points")}


# ------------------------------------------------------------ hipotético
def dc_block(d: dict) -> dict:
    """La misma forma que `dixon_coles` de /predictions."""
    return {
        "home": d["p_home"], "draw": d["p_draw"], "away": d["p_away"],
        "expected_goals": {"home": d["xg_home"], "away": d["xg_away"]},
        "over_2_5": d["p_over_2_5"], "btts": d["p_btts"],
        "top_scores": [{"home": h, "away": a, "probability": p} for h, a, p in d["top_scores"]],
        **d["markets"],
    }


def dc_matrix(lam: float, nu: float, rho: float, max_goals: int) -> np.ndarray:
    """Matriz de Dixon-Coles (igual a DixonColesModel.score_matrix) con λ, ν dados."""
    g = np.arange(max_goals + 1)
    m = np.outer(poisson.pmf(g, lam), poisson.pmf(g, nu))
    m[0, 0] *= 1 - lam * nu * rho
    m[0, 1] *= 1 + lam * rho
    m[1, 0] *= 1 + nu * rho
    m[1, 1] *= 1 - rho
    return m / m.sum()


def dc_neutral(dc: DixonColesModel, a: int, b: int) -> tuple[float, float, np.ndarray]:
    """Goles esperados y matriz en cancha neutral: cada equipo recibe la mitad
    de la ventaja de local de la liga (y ninguna ventaja propia por equipo)."""
    half = 0.5 * dc.home_advantage
    aa, da, _ = dc.team_params(a)
    ab, db, _ = dc.team_params(b)
    lam = float(np.exp(dc.mu + half + aa + db))
    nu = float(np.exp(dc.mu + half + ab + da))
    return lam, nu, dc_matrix(lam, nu, dc.rho, dc.max_goals)


def dc_predict_matrix(m: np.ndarray, lam: float, nu: float, top_scores: int = TOP_SCORES) -> dict:
    """Lo mismo que DixonColesModel.predict(markets=True) a partir de una matriz."""
    g = np.arange(m.shape[0])
    total = g[:, None] + g[None, :]
    flat = np.argsort(m, axis=None, kind="stable")[::-1][:top_scores]
    scores = [(int(i), int(j), float(m[i, j])) for i, j in zip(*np.unravel_index(flat, m.shape))]
    return {
        "p_home": float(np.tril(m, -1).sum()), "p_draw": float(np.trace(m)), "p_away": float(np.triu(m, 1).sum()),
        "xg_home": lam, "xg_away": nu,
        "p_over_2_5": float(m[total > 2.5].sum()), "p_btts": float(m[1:, 1:].sum()),
        "top_scores": scores, "markets": match_markets(m),
    }


def elo_neutral(elo, a: int, b: int) -> dict:
    """Elo sin ventaja de local: diferencia sin los puntos de local (ni ajustes
    por equipo) y umbrales del logit ordenado centrados en 0 (mismo ancho de la
    franja de empate)."""
    ra, rb = elo._rating_for(a), elo._rating_for(b)
    d = (ra - rb) / 400.0
    c1, c2, s, _, _ = elo.logit
    half = (c2 - c1) / 2
    p_b = float(expit(-half - s * d))
    p_a = float(1 - expit(half - s * d))
    return {"p_home": p_a, "p_draw": 1 - p_a - p_b, "p_away": p_b, "elo_home": ra, "elo_away": rb}


def _count_means_neutral(model, a: int, b: int) -> tuple[float, float]:
    n, m = len(model.teams), len(model.refs)
    mu, home, g, c, _ = model._split(model.params, n, m)
    idx = {t: i for i, t in enumerate(model.teams)}

    def eff(arr, t):
        return float(arr[idx[t]]) if t in idx else 0.0

    half = 0.5 * home
    return (float(np.exp(mu + half + eff(g, a) + eff(c, b))), float(np.exp(mu + half + eff(g, b) + eff(c, a))))


def extra_markets_hypothetical(extra, dc, date: pd.Timestamp, a: int, b: int, venue: str) -> tuple[dict, list]:
    """extra_markets aprobados (misma forma que /predictions) y los omitidos
    con su motivo. Árbitro siempre desconocido."""
    omitted = []
    if "cards_total_referee" in extra.markets:
        omitted.append({"market": "cards_total_referee",
                        "reason": ("Necesita el árbitro designado y un partido hipotético no tiene árbitro. "
                                   + ("Las tarjetas salen del modelo sin árbitro, como en /predictions cuando no se "
                                      "conoce." if "cards_total" in extra.markets else
                                      "Esta liga no tiene aprobado el modelo sin árbitro, así que no hay tarjetas."))})
    if venue == "home":
        fixture = SimpleNamespace(date=date, home_id=a, away_id=b, playoff=False, api_fixture_id=0)
        return extra.predict(fixture, dc, referee=None), omitted
    if not extra.markets:
        return {}, omitted
    fitted = extra._fitted(extra.loader(), date)
    out: dict = {}

    def count(name):
        entry, spec_m = extra.markets[name], MARKETS[name]
        eng = fitted[name][1]
        ma, mb = _count_means_neutral(eng.model, a, b)
        return entry, spec_m, eng, ma, mb, entry["family"] == "negbin"

    for name, group in (("corners_total", "corners"), ("shots_on_target_total", "shots_on_target")):
        if name in fitted:
            entry, s, eng, ma, mb, nb = count(name)
            out.setdefault(group, {})["total"] = _count_leaf(
                entry["model_version"], ma + mb, eng.model.size_total if nb else None, s["kmax"], s["lines"])
    for name, group in (("corners_team", "corners"), ("shots_on_target_team", "shots_on_target")):
        if name in fitted:
            entry, s, eng, ma, mb, nb = count(name)
            size = eng.model.size_team if nb else None
            out.setdefault(group, {})["home"] = _count_leaf(entry["model_version"], ma, size, s["kmax"], s["lines"])
            out[group]["away"] = _count_leaf(entry["model_version"], mb, size, s["kmax"], s["lines"])
    if "cards_total" in fitted:
        entry, s, eng, ma, mb, nb = count("cards_total")
        leaf = _count_leaf(entry["model_version"], ma + mb, eng.model.size_total if nb else None, s["kmax"], s["lines"])
        leaf["referee_used"] = False
        out["cards"] = {"total": leaf}
    for name in ("first_half_result", "first_half_goals"):
        if name not in fitted:
            continue
        kind, obj = fitted[name]
        if kind == "ft_scaled":
            lam, nu, _ = dc_neutral(dc, a, b)
            f = 0.5 * (obj[0] + obj[1])  # fracción promedio de local y visitante en el primer tiempo
            g = np.arange(HT_KMAX + 1)
            mat = np.outer(poisson.pmf(g, lam * f), poisson.pmf(g, nu * f))
            mat = mat / mat.sum()
        else:
            mat = dc_neutral(obj.model, a, b)[2]
        cols = _ht_columns([mat])
        entry = extra.markets[name]
        fh = out.setdefault("first_half", {})
        if name == "first_half_result":
            fh["result"] = {"model_version": entry["model_version"], "home": float(cols["ht_pH"][0]),
                            "draw": float(cols["ht_pD"][0]), "away": float(cols["ht_pA"][0])}
        else:
            pmf = np.array([[cols[f"ht_g{k}"][0] for k in range(HT_KMAX + 1)]])
            over = over_probs(pmf, MARKETS[name]["lines"])[0]
            fh["goals"] = {
                "model_version": entry["model_version"], "expected": float(cols["ht_mean"][0]),
                "distribution": [float(x) for x in pmf[0]], "distribution_max": HT_KMAX,
                "lines": {k: float(v) for l, o in zip(MARKETS[name]["lines"], over)
                          for k, v in ((f"over_{line_key(l)}", o), (f"under_{line_key(l)}", 1 - o))},
            }
    return out, omitted


NEUTRAL_METHOD = {
    "dixon_coles": ("La ventaja de local de la liga se reparte por igual: cada equipo recibe la mitad del efecto. "
                    "Ninguno tiene ventaja y el total de goles esperado se parece al de un partido normal."),
    "elo": ("Sin los puntos de ventaja de local y con los umbrales de la fórmula de probabilidades centrados: se "
            "conserva la probabilidad de empate y se quita el desplazamiento hacia el local."),
    "extra_markets": ("Córners, tiros a puerta y tarjetas: la ventaja de local de cada modelo se reparte por igual, "
                      "como en Dixon-Coles. Primer tiempo: goles esperados en cancha neutral × la fracción promedio "
                      "de goles que llegan en el primer tiempo (de local y de visitante)."),
    "validated": False,
    "note": "No hay partidos en cancha neutral en los datos: estos números no se pudieron validar.",
}


# ----------------------------------------------------------------- backtest
def cut_date(fx: pd.DataFrame, round_n: int) -> pd.Timestamp:
    """Fecha de corte «después de la jornada `round_n`»: el día siguiente a
    aquel en que se completa el número de partidos de `round_n` jornadas
    completas (round_n × equipos / 2), contando los partidos en el orden en que
    se jugaron. Se cuenta por partidos y no por la etiqueta de la jornada para
    que un partido aplazado no mueva el corte semanas."""
    n_teams = len(season_team_table(fx))
    played = fx[is_played(fx)].sort_values(["kickoff_utc", "api_fixture_id"])
    k = round_n * n_teams // 2
    return pd.Timestamp(played["date"].iloc[k - 1]) + pd.Timedelta(days=1)


def as_of_cut(fx: pd.DataFrame, cut: pd.Timestamp) -> pd.DataFrame:
    """Los partidos de la temporada como se veían el día `cut`: los de días
    anteriores conservan su resultado; los demás quedan pendientes sin goles."""
    out = fx.copy()
    later = out["date"] >= cut
    out.loc[later, "status"] = "NS"
    out.loc[later, ["home_goals", "away_goals"]] = np.nan
    return out


def backtest_point(league: int, season: int, fx: pd.DataFrame, history: pd.DataFrame, dc_params: dict,
                   criteria: list, round_n: int, n_sims: int = N_SIMULATIONS, seed: int = SEED,
                   spareggi: list | None = None) -> dict:
    """Simulación desde «después de la jornada `round_n`» usando SOLO datos
    anteriores al corte: Dixon-Coles ajustado con history_before(cut) (la regla
    de siempre) y la tabla de ese día. `fx`: todos los partidos de liga
    regular de la temporada; `history`: partidos terminados de liga regular de
    la liga (todas las temporadas)."""
    cut = cut_date(fx, round_n)
    dc, hist = fit_as_of(DixonColesModel(**dc_params), history, cut, season)
    known = as_of_cut(fx, cut)
    setup = build_setup(league, season, known, dc, criteria, spareggi=spareggi)
    res = simulate(setup, n_sims, seed)
    probs = position_probabilities(res, setup.n)
    table = {r["db_id"]: r for r in current_table(setup)}
    return {
        "cut": cut, "round": round_n, "setup": setup, "probs": probs, "seconds": res.seconds,
        "playoffs": res.playoffs,
        "history_matches": len(hist), "history_last_date": hist["date"].max(),
        "points": np.array([table[d]["points"] for d in setup.team_db]),
        "played": np.array([table[d]["played"] for d in setup.team_db]),
    }


def final_positions(fx: pd.DataFrame, setup: SeasonSetup) -> np.ndarray:
    """Posición final real (0 = primero) de cada equipo de `setup` con todos los
    resultados de la temporada y los mismos desempates (empate total: orden
    alfabético). No incluye spareggi: si la temporada real tuvo uno, se ve como
    empate en puntos en la frontera (run_escenarios.py lo revisa)."""
    pl = fx[is_played(fx)]
    idx = {int(d): i for i, d in enumerate(setup.team_db)}
    h, a = pl["home_id"].map(idx).to_numpy(int), pl["away_id"].map(idx).to_numpy(int)
    st, h2h = _accumulate(setup.n, h, a, pl["home_goals"].to_numpy(int)[None, :],
                          pl["away_goals"].to_numpy(int)[None, :], _h2h_keys(setup.criteria))
    return rank_positions(st, h2h, setup.criteria, np.zeros((1, setup.n)))[0]


def baseline_probs(points: np.ndarray, played: np.ndarray, remaining: np.ndarray, scale: float,
                   n_sims: int = N_SIMULATIONS, seed: int = SEED) -> np.ndarray:
    """Referencia simple: puntos finales = puntos actuales + puntos por partido
    actuales × partidos que faltan + ruido normal con desviación
    scale × √(partidos que faltan), la misma regla para todos los equipos. El
    orden es por puntos (empates por sorteo). Devuelve (T, T) como
    position_probabilities."""
    rng = np.random.default_rng(seed)
    T = len(points)
    ppg = points / np.maximum(played, 1)
    mean = points + ppg * remaining
    sd = scale * np.sqrt(remaining)
    final = mean[None, :] + sd[None, :] * rng.standard_normal((n_sims, T))
    order = np.argsort(-final, axis=1, kind="stable")
    pos = np.empty_like(order)
    np.put_along_axis(pos, order, np.broadcast_to(np.arange(T), (n_sims, T)), axis=1)
    team = np.broadcast_to(np.arange(T), pos.shape)
    return np.bincount((team * T + pos).ravel(), minlength=T * T).reshape(T, T) / n_sims


# ----------------------------------------------------------------- servicio
@dataclass
class _Base:
    setup: SeasonSetup
    result: SimResult
    summary: dict
    table_check: dict
    info: dict
    fx: pd.DataFrame


def _fx_fingerprint(fx: pd.DataFrame) -> int:
    cols = ["api_fixture_id", "status", "home_goals", "away_goals", "kickoff_utc"]
    return int(pd.util.hash_pandas_object(fx[cols].astype(str), index=False).sum()) if len(fx) else 0


class ScenarioService:
    """`predictors`: {liga: service.Predictor}, los mismos de /predictions."""

    def __init__(self, predictors: dict, names: dict, zones: dict | None = None, validation: dict | None = None,
                 validation_error: str | None = None, fingerprint: Callable | None = None,
                 fixtures_loader: Callable[[int], pd.DataFrame] = load_competition_fixtures,
                 standings_loader: Callable[[int, int], dict | None] = load_standings,
                 today: Callable[[], pd.Timestamp] = today_local,
                 n_simulations: int = N_SIMULATIONS, seed: int = SEED):
        self.predictors = predictors
        self.names = names
        self.zones = zones if zones is not None else load_zones()
        self.validation = validation
        self.validation_error = validation_error
        self.fingerprint = fingerprint
        self.fixtures_loader = fixtures_loader
        self.standings_loader = standings_loader
        self.today = today
        self.n_simulations = n_simulations
        self.seed = seed
        self._cache = _LRU(CACHE_SIZE)
        self._locks = {int(l): threading.RLock() for l in self.zones["leagues"]}
        self.status = {"state": "idle", "seconds": None, "leagues": {}, "error": None}
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    # ----------------------------------------------------------- utilidades
    def enabled_leagues(self) -> list[int]:
        return [int(l) for l, c in self.zones["leagues"].items() if c.get("enabled") and int(l) in self.predictors]

    def _league(self, league: int):
        league = int(league)
        cfg = self.zones["leagues"].get(str(league))
        if cfg is not None and not cfg.get("enabled"):
            raise ScenarioError(409, "league_disabled",
                                cfg.get("disabled_message") or f"{cfg['name']}: no disponible por ahora.")
        p = self.predictors.get(league)
        if cfg is None or p is None:
            ok = ", ".join(f"{self.names.get(l, l)} ({l})" for l in self.enabled_leagues())
            raise ScenarioError(404, "unsupported_league", f"Liga {league} sin escenarios. Ligas: {ok}.")
        return p, cfg

    def _season(self, league: int, p, today: pd.Timestamp) -> tuple[int, pd.DataFrame]:
        fx = self.fixtures_loader(league)
        if p.regular_only:
            fx = fx[fx["round"].astype(str).str.match(REGULAR_ROUND)]
        if fx.empty:
            raise ScenarioError(404, "no_fixtures", f"No hay partidos de la liga {league} en la base.")
        starts = fx.groupby("season")["date"].min()
        started = starts[starts <= today]
        season = int(started.index.max()) if len(started) else int(starts.index.min())
        return season, fx[fx["season"] == season].reset_index(drop=True)

    def _head(self, league: int, p, cfg: dict, b: "_Base") -> dict:
        return {
            "api_football_id": league,
            "name": self.names.get(league, cfg["name"]),
            "season": b.setup.season,
            "season_label": cfg.get("season_label"),
            "model_version": p.version,
            **b.info,
            "played_matches": int(len(b.setup.played)),
            "pending_matches": int(len(b.setup.pending)),
            "n_teams": b.setup.n,
        }

    # ------------------------------------------------------------ base
    def base(self, league: int) -> _Base:
        p, cfg = self._league(league)
        league = int(league)
        today = self.today().normalize()
        with self._locks[league]:
            season, fx = self._season(league, p, today)
            matches = p.matches_loader()
            hist = history_before(matches, today)
            hist_fp = self.fingerprint(hist) if self.fingerprint else len(hist)
            try:
                stored, stored_error = self.standings_loader(league, season), None
            except Exception as e:
                log.exception("No se pudo leer la tabla guardada de %s", league)
                stored, stored_error = None, f"No se pudo leer la tabla guardada: {e.__class__.__name__}"
            key = (league, today, _fx_fingerprint(fx), hist_fp, str(stored["fetched_at"]) if stored else None)
            hit = self._cache.get(key)
            if hit is not None:
                return hit
            t0 = time.perf_counter()
            day = p.fitted_for(matches, today, season)  # el mismo ajuste (y caché) que /predictions
            t_fit = time.perf_counter() - t0
            teams = season_team_table(fx)
            adj = stored_adjustments(stored, set(teams["team_id"]))
            t1 = time.perf_counter()
            setup = build_setup(league, season, fx, day.dc, cfg["tiebreakers"], adj, cfg.get("spareggi"))
            t_setup = time.perf_counter() - t1
            res = simulate(setup, self.n_simulations, self.seed)
            summary = summarize(setup, res, cfg["zones"])
            check = compare_with_stored(current_table(setup), stored, fx)
            if stored_error:
                check["error"] = stored_error
            info = {
                "ratings_date": f"{today:%Y-%m-%d}",
                "cutoff_rule": ("Ratings fijos: el modelo se ajustó una vez con los partidos jugados antes de esta "
                                "fecha (fecha local de México) y no cambia durante la simulación."),
                "history_matches": day.n_history,
                "last_history_date": (f"{day.last_history_date:%Y-%m-%d}" if day.last_history_date is not None
                                      else None),
            }
            b = _Base(setup, res, summary, check, info, fx)
            b.info["seconds"] = {"fit": round(t_fit, 3), "setup": round(t_setup, 3),
                                 "simulation": round(res.seconds, 3)}
            log.info("Simulación de %s: %d pendientes, %d simulaciones en %.2f s (ajuste %.2f s)",
                     self.names.get(league, league), len(setup.pending), self.n_simulations, res.seconds, t_fit)
            self._cache.put(key, b)
            return b

    def _method(self, cfg: dict, res: SimResult | None = None) -> dict:
        spareggi = [{"key": sp["key"], "label": sp.get("label"), "positions": sp["positions"], "legs": sp["legs"],
                     "note": sp.get("nota"),
                     "played": res.playoffs.get(sp["key"], {}).get("played") if res else None,
                     "better_ranked_won": res.playoffs.get(sp["key"], {}).get("better_won") if res else None}
                    for sp in cfg.get("spareggi", [])]
        return {
            "type": "monte_carlo",
            "simulations": self.n_simulations,
            "seed": self.seed,
            "fixed_ratings": True,
            "text": ("Cada partido que falta se sortea con la matriz de marcadores de Dixon-Coles que usa /predictions. "
                     "RATINGS FIJOS: el modelo se ajustó una sola vez con los partidos jugados antes de ratings_date y "
                     "esos ratings se usan para todos los partidos pendientes de todas las simulaciones; el modelo no "
                     "se actualiza con los resultados simulados."),
            "tiebreakers": {"criteria": cfg["tiebreakers"],
                            "criteria_text": [CRITERIA_TEXT[c] for c in cfg["tiebreakers"]],
                            "text": cfg.get("tiebreakers_text"),
                            "approximation": cfg.get("tiebreakers_approximation"),
                            "final": "Si siguen empatados después del último criterio, sorteo.",
                            "spareggi": spareggi,
                            "spareggi_text": (
                                "Partido de desempate simulado con Dixon-Coles cuando los dos lugares terminan con los "
                                "mismos puntos. «played»: proporción de simulaciones en que se jugó; "
                                "«better_ranked_won»: proporción de esas en que lo ganó el mejor clasificado según la "
                                "classifica avulsa. Empate a los 90 minutos o en el global: penales, 50 % y 50 %."
                                if spareggi else None)},
        }

    def _zones(self, cfg: dict) -> dict:
        verified = cfg.get("verificado")
        target = f" Deciden las plazas de las copas europeas de {cfg['plazas_para']}." if cfg.get("plazas_para") else ""
        if verified:
            note = (f"Lugares de la temporada actual, verificados el {verified}.{target} Todavía pueden cambiar por "
                    "las copas nacionales o por los European Performance Spots de la UEFA (ver la nota de cada "
                    "zona). Se editan en config/zonas.json.")
        else:
            note = ("Lugares de la temporada actual; valores a verificar: pueden cambiar por las copas "
                    "nacionales o los lugares extra de la UEFA. Se editan en config/zonas.json.")
        return {"verify": not verified and bool(cfg.get("verificar", True)), "verified_on": verified,
                "for_competitions": cfg.get("plazas_para"), "note": note, "items": cfg["zones"]}

    def _pending(self, b: _Base) -> list[dict]:
        out = []
        m = b.setup.matrices
        for i, r in enumerate(b.setup.pending.itertuples()):
            mat = m[i]
            out.append({
                "fixture_id": int(r.api_fixture_id),
                "round": r.round,
                "date": f"{pd.Timestamp(r.date):%Y-%m-%d}",
                "kickoff_at": pd.Timestamp(r.kickoff_utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": r.status,
                "home_team": {"team_id": int(r.home_api_id), "name": r.home_name},
                "away_team": {"team_id": int(r.away_api_id), "name": r.away_name},
                "probabilities": {"home": float(np.tril(mat, -1).sum()), "draw": float(np.trace(mat)),
                                  "away": float(np.triu(mat, 1).sum())},
            })
        return out

    def _validation(self) -> dict:
        if self.validation is None:
            return {"available": False, "error": self.validation_error}
        return {"available": True, **self.validation.get("summary", {})}

    # ------------------------------------------------------- /simulation
    def simulation(self, league: int) -> dict:
        t0 = time.perf_counter()
        p, cfg = self._league(league)
        b = self.base(league)
        out = {
            "league": self._head(int(league), p, cfg, b),
            "method": self._method(cfg, b.result),
            "zones": self._zones(cfg),
            "table_check": b.table_check,
            "teams": b.summary["teams"],
            "checks": b.summary["checks"],
            "pending_fixtures": self._pending(b),
            "validation": self._validation(),
            "definitions": DEFINITIONS,
        }
        out["league"]["seconds"] = {**b.info["seconds"], "request": round(time.perf_counter() - t0, 3)}
        return out

    def _parse_fixed(self, b: _Base, fixed_results: list[dict]) -> tuple[dict, list[dict]]:
        if len(fixed_results) > MAX_FIXED_RESULTS:
            raise ScenarioError(422, "too_many_fixed_results", f"Máximo {MAX_FIXED_RESULTS} resultados fijados.")
        pend = b.setup.pending
        pos = {int(f): i for i, f in enumerate(pend["api_fixture_id"])}
        played_ids = set(b.fx.loc[is_played(b.fx), "api_fixture_id"].astype(int))
        fixed, desc, errors = {}, [], []
        for item in fixed_results:
            fid = int(item["fixture_id"])
            if fid not in pos:
                errors.append(f"{fid}: " + ("ya se jugó." if fid in played_ids else
                                            "no es un partido pendiente de esta liga y temporada."))
                continue
            i = pos[fid]
            if i in fixed:
                errors.append(f"{fid}: repetido.")
                continue
            res, hg, ag = item.get("result"), item.get("home_goals"), item.get("away_goals")
            if (hg is None) != (ag is None):
                errors.append(f"{fid}: para un marcador exacto manda home_goals y away_goals.")
                continue
            if hg is not None:
                if not (0 <= hg <= MAX_FIXED_GOALS and 0 <= ag <= MAX_FIXED_GOALS):
                    errors.append(f"{fid}: goles fuera de 0..{MAX_FIXED_GOALS}.")
                    continue
                implied = "home" if hg > ag else "away" if hg < ag else "draw"
                if res is not None and res != implied:
                    errors.append(f"{fid}: result «{res}» no coincide con el marcador {hg}-{ag}.")
                    continue
                fixed[i] = ("score", int(hg), int(ag))
            elif res in OUTCOMES:
                fixed[i] = ("result", res)
            else:
                errors.append(f"{fid}: manda result (home, draw o away) o home_goals y away_goals.")
                continue
            r = pend.iloc[i]
            desc.append({"fixture_id": fid, "round": r["round"], "date": f"{pd.Timestamp(r['date']):%Y-%m-%d}",
                         "home_team": {"team_id": int(r["home_api_id"]), "name": r["home_name"]},
                         "away_team": {"team_id": int(r["away_api_id"]), "name": r["away_name"]},
                         "type": fixed[i][0],
                         "result": fixed[i][1] if fixed[i][0] == "result" else implied,
                         "home_goals": fixed[i][1] if fixed[i][0] == "score" else None,
                         "away_goals": fixed[i][2] if fixed[i][0] == "score" else None})
        if errors:
            raise ScenarioError(422, "invalid_fixed_results", "Resultados fijados inválidos: " + " ".join(errors))
        return fixed, desc

    def scenario(self, league: int, fixed_results: list[dict]) -> dict:
        t0 = time.perf_counter()
        p, cfg = self._league(league)
        b = self.base(league)
        fixed, desc = self._parse_fixed(b, fixed_results)
        res = simulate(b.setup, self.n_simulations, self.seed, fixed, keep_goals=True)
        respected = all(
            ((res.home_goals[:, i] == f[1]) & (res.away_goals[:, i] == f[2])).all() if f[0] == "score" else
            {"home": res.home_goals[:, i] > res.away_goals[:, i],
             "draw": res.home_goals[:, i] == res.away_goals[:, i],
             "away": res.home_goals[:, i] < res.away_goals[:, i]}[f[1]].all()
            for i, f in fixed.items())
        summary = summarize(b.setup, res, cfg["zones"])
        base_by = {t["team_id"]: t for t in b.summary["teams"]}
        for t in summary["teams"]:
            bt = base_by[t["team_id"]]
            t["delta_vs_base"] = {
                "title_pp": 100 * (t["title"] - bt["title"]),
                "zones_pp": {k: 100 * (v - bt["zones"][k]) for k, v in t["zones"].items()},
                "expected_points": t["expected_points"]["mean"] - bt["expected_points"]["mean"],
                "expected_position": t["expected_position"] - bt["expected_position"],
                "positions_pp": [100 * (x - y) for x, y in zip(t["positions"], bt["positions"])],
            }
        head = self._head(int(league), p, cfg, b)
        head["seconds"] = {**b.info["seconds"], "scenario_simulation": round(res.seconds, 3),
                           "request": round(time.perf_counter() - t0, 3)}
        return {
            "league": head,
            "method": self._method(cfg, res),
            "scenario": {
                "fixed_results": desc,
                "all_simulations_respect_fixed_results": bool(respected),
                "base": ("Misma semilla y mismos números al azar que GET /simulation: la diferencia contra la base "
                         "sale solo de los resultados fijados. Con un resultado (local, empate o visitante) el "
                         "marcador se sortea solo entre los marcadores de ese resultado."),
            },
            "zones": self._zones(cfg),
            "table_check": b.table_check,
            "teams": summary["teams"],
            "checks": summary["checks"],
            "validation": self._validation(),
            "definitions": DEFINITIONS,
        }

    # ------------------------------------------------------- /hypothetical
    def hypothetical(self, league: int, home_team_id: int, away_team_id: int, venue: str) -> dict:
        p, cfg = self._league(league)
        league = int(league)
        if venue not in ("home", "neutral"):
            raise ScenarioError(422, "invalid_venue", "venue debe ser «home» o «neutral».")
        if int(home_team_id) == int(away_team_id):
            raise ScenarioError(422, "same_team", "Elige dos equipos distintos.")
        today = self.today().normalize()
        with self._locks[league]:
            season, fx = self._season(league, p, today)
            teams = season_team_table(fx).set_index("team_id")
            missing = [t for t in (int(home_team_id), int(away_team_id)) if t not in teams.index]
            if missing:
                raise ScenarioError(404, "team_not_in_league",
                                    f"Equipos que no juegan la temporada {season} de {cfg['name']}: {missing}.")
            matches = p.matches_loader()
            day = p.fitted_for(matches, today, season)
        h = int(teams.loc[int(home_team_id), "db_id"])
        a = int(teams.loc[int(away_team_id), "db_id"])
        if venue == "home":
            e = day.elo.predict(h, a)
            d = day.dc.predict(h, a, top_scores=TOP_SCORES, markets=True)
        else:
            e = elo_neutral(day.elo, h, a)
            lam, nu, m = dc_neutral(day.dc, h, a)
            d = dc_predict_matrix(m, lam, nu)
        out = {
            "league": {"api_football_id": league, "name": self.names.get(league, cfg["name"]), "season": season,
                       "model_version": p.version, "ratings_date": f"{today:%Y-%m-%d}",
                       "cutoff_rule": ("Los ratings de hoy: el modelo se ajustó con los partidos jugados antes de esta "
                                       "fecha (fecha local de México), como /predictions para un partido de hoy.")},
            "venue": venue,
            "venue_note": ("Local: el primer equipo (home_team). Es lo mismo que /predictions daría a un partido de hoy "
                           "entre ellos, con árbitro desconocido." if venue == "home" else
                           "Cancha neutral: «home» y «away» solo indican el orden de los equipos del pedido; ninguno "
                           "tiene ventaja de local."),
            "home_team": {"team_id": int(home_team_id), "db_id": h, "name": teams.loc[int(home_team_id), "name"]},
            "away_team": {"team_id": int(away_team_id), "db_id": a, "name": teams.loc[int(away_team_id), "name"]},
            "history": {"cutoff_date": f"{today:%Y-%m-%d}", "matches": day.n_history,
                        "last_match_date": (f"{day.last_history_date:%Y-%m-%d}" if day.last_history_date is not None
                                            else None)},
            "elo": {"home": e["p_home"], "draw": e["p_draw"], "away": e["p_away"]},
            "dixon_coles": dc_block(d),
        }
        if venue == "neutral":
            out["neutral_method"] = NEUTRAL_METHOD
        if p.extra is not None:
            try:
                out["extra_markets"], out["extra_markets_omitted"] = extra_markets_hypothetical(
                    p.extra, day.dc, today, h, a, venue)
            except Exception:
                log.exception("Falló extra_markets del partido hipotético")
                out["extra_markets"], out["extra_markets_omitted"] = {}, [
                    {"market": "all", "reason": "No se pudieron leer las estadísticas de la liga."}]
        out["definitions"] = {k: DEFINITIONS[k] for k in ("fixed_ratings", "neutral_venue")}
        return out

    # ------------------------------------------------------------ precálculo
    def precompute(self) -> None:
        """Simulación base de hoy de cada liga habilitada (serve.py, en segundo plano)."""
        t0 = time.perf_counter()
        self.status.update(state="running", error=None)
        try:
            for lid in self.enabled_leagues():
                if self._stop.is_set():
                    self.status["state"] = "stopped"
                    return
                t1 = time.perf_counter()
                b = self.base(lid)
                self.status["leagues"][str(lid)] = {"seconds": round(time.perf_counter() - t1, 2),
                                                    "simulation_seconds": b.info["seconds"]["simulation"],
                                                    "table_matches_stored": b.table_check.get("matches")}
            self.status["state"] = "ready"
        except Exception as e:
            log.exception("Falló el precálculo de simulaciones")
            self.status.update(state="error", error=f"{e.__class__.__name__}: {e}")
        finally:
            self.status["seconds"] = round(time.perf_counter() - t0, 2)
