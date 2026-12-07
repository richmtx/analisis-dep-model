"""Fuerza de cada equipo según el modelo (página «Comparativa»).

GET /ratings?league=&date=   y   GET /ratings/history?league=&team=

No hay modelos nuevos ni parámetros nuevos: todo sale de los mismos Elo y
Dixon-Coles que usa /predictions.

- Corte: los ratings «en la fecha D» se ajustan solo con partidos de días
  anteriores a D (fecha local de México), exactamente el estado con que
  /predictions predice un partido del día D. /ratings toma el ajuste del mismo
  Predictor.fitted_for (y de su caché) que /predictions; la historia usa la
  misma función de ajuste (service.fit_day) con un modelo nuevo en cada punto.
- Temporada actual en D: la última temporada de la liga cuyo primer partido es
  el día D o antes. Sus equipos son los de sus partidos en la base (en cualquier
  estado); en las ligas europeas solo liga regular, como el modelo.
- Rival promedio: un equipo con el ataque y la defensa promedio de los equipos
  de esa temporada. Los modelos vigentes tienen UNA ventaja de local para toda
  la liga (Dixon-Coles sin ventaja por equipo, Elo sin ajuste por equipo), así
  que los goles esperados de local y de visitante solo difieren por ella.
- Caché: por liga, fecha de corte y huella del historial (si el backend carga
  o corrige un resultado, se recalcula). La historia de la temporada actual de
  las seis ligas se precalcula en segundo plano al arrancar.
"""
import logging
import threading
import time
from collections import OrderedDict
from typing import Callable

import numpy as np
import pandas as pd

from .data import LOCAL_TZ, history_before, load_competition_fixtures
from .europe import REGULAR_ROUND

log = logging.getLogger("analisis_model.ratings")

FEW_SEASON_MATCHES = 5  # menos partidos en la temporada = few_matches
HISTORY_STEP_DAYS = 7
RATINGS_CACHE_SIZE = 256
POINTS_CACHE_SIZE = 4000
MAX_HISTORY_TEAMS = 2

# medida → True si más alto es mejor
RANKED = {
    "elo": True,
    "attack": True,
    "defense": False,  # defensa > 0 = recibe más goles que el promedio
    "xg_for_home": True,
    "xg_against_home": False,
    "xg_for_away": True,
    "xg_against_away": False,
}

DEFINITIONS = {
    "elo": {
        "title": "Elo",
        "text": ("Puntuación de fuerza general del equipo. Sube al ganar y baja al perder, más cuando el resultado "
                 "sorprende (ganarle a un equipo fuerte suma más que ganarle a uno débil) y más con goleadas. 1500 es "
                 "el promedio; 100 puntos de diferencia equivalen, más o menos, a que el más fuerte saque 64 % de los "
                 "puntos en cancha neutral. Al empezar cada temporada todos se acercan un poco a 1500."),
    },
    "attack": {
        "title": "Ataque",
        "text": ("Cuántos goles anota el equipo comparado con un equipo promedio de la liga, según el modelo "
                 "Dixon-Coles. 0 es promedio; por encima de 0 anota más (0.20 ≈ 22 % más goles) y por debajo anota "
                 "menos. Pesa más lo reciente: un partido de hace un año cuenta la mitad que uno de esta semana, "
                 "aproximadamente."),
    },
    "defense": {
        "title": "Defensa",
        "text": ("Cuántos goles recibe el equipo comparado con un equipo promedio. 0 es promedio; aquí MÁS BAJO ES "
                 "MEJOR: −0.20 ≈ 18 % menos goles en contra y +0.20 ≈ 22 % más. Por eso la mejor defensa es la del "
                 "número más negativo."),
    },
    "expected_goals_vs_average": {
        "title": "Goles esperados contra un rival promedio",
        "text": ("Goles que el modelo espera que el equipo anote («a favor») y reciba («en contra») en un partido "
                 "contra un rival con el ataque y la defensa promedio de los equipos de la liga esta temporada, de "
                 "local y de visitante. Permite comparar a dos equipos en la misma escala, sin depender de contra "
                 "quién jueguen."),
    },
    "home_advantage": {
        "title": "Ventaja de local",
        "text": ("Cuánto ayuda jugar en casa. El modelo usa una sola ventaja para toda la liga, igual para todos los "
                 "equipos: en Dixon-Coles es un multiplicador de los goles del local (por ejemplo 1.25 = 25 % más "
                 "goles que en cancha neutral) y en Elo son puntos que se suman al local al calcular el resultado "
                 "esperado. Por eso la diferencia entre los goles esperados de local y de visitante de un equipo es "
                 "la misma proporción para todos."),
    },
    "rank": {
        "title": "Posición",
        "text": ("Lugar del equipo entre los de la liga en cada medida; 1 = mejor (más Elo, más ataque, defensa más "
                 "baja, más goles a favor, menos goles en contra). Los empates comparten lugar."),
    },
    "cutoff": {
        "title": "Fecha de corte",
        "text": ("Los números usan solo partidos jugados antes de esa fecha. Son los mismos con los que se predicen "
                 "los partidos de ese día."),
    },
}


class _Stopped(Exception):
    pass


class RatingsError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def today_local() -> pd.Timestamp:
    return pd.Timestamp.now(tz=LOCAL_TZ).tz_localize(None).normalize()


def _day(d) -> str | None:
    return None if d is None or pd.isna(d) else pd.Timestamp(d).strftime("%Y-%m-%d")


class _LRU:
    def __init__(self, size: int):
        self.size, self.d, self.lock = size, OrderedDict(), threading.Lock()

    def get(self, k):
        with self.lock:
            v = self.d.get(k)
            if v is not None:
                self.d.move_to_end(k)
            return v

    def put(self, k, v):
        with self.lock:
            self.d[k] = v
            self.d.move_to_end(k)
            while len(self.d) > self.size:
                self.d.popitem(last=False)


class RatingsService:
    """`predictors`: {liga: service.Predictor}, los mismos de /predictions.
    `fit(params, matches, date, season)` y `fingerprint(history)` son
    service.fit_day y service.history_fingerprint."""

    def __init__(self, predictors: dict, names: dict[int, str], fit: Callable, fingerprint: Callable,
                 fixtures_loader: Callable[[int], pd.DataFrame] = load_competition_fixtures,
                 today: Callable[[], pd.Timestamp] = today_local):
        self.predictors = predictors
        self.names = names
        self.fit = fit
        self.fingerprint = fingerprint
        self.fixtures_loader = fixtures_loader
        self.today = today
        self._ratings = _LRU(RATINGS_CACHE_SIZE)
        self._point_cache = _LRU(POINTS_CACHE_SIZE)
        self._fixtures = _LRU(32)
        self._locks = {lid: threading.RLock() for lid in predictors}
        self.status = {"state": "idle", "seconds": None, "leagues": {}, "error": None}
        self._stop = threading.Event()

    def stop(self) -> None:
        """Detiene el precálculo (al apagar el servicio)."""
        self._stop.set()

    # ------------------------------------------------------------- utilidades
    def _predictor(self, league: int):
        p = self.predictors.get(int(league))
        if p is None:
            supported = ", ".join(f"{self.names.get(l, l)} ({l})" for l in self.predictors)
            raise RatingsError(404, f"Liga {league} sin modelo. Ligas: {supported}.")
        return p

    def _all_fixtures(self, league: int) -> pd.DataFrame:
        """Partidos de la liga en cualquier estado (liga regular en Europa); se
        vuelven a leer una vez al día."""
        key = (league, self.today())
        fx = self._fixtures.get(key)
        if fx is None:
            fx = self.fixtures_loader(league)
            if self.predictors[league].regular_only:
                fx = fx[fx["round"].astype(str).str.match(REGULAR_ROUND)]
            fx = fx.reset_index(drop=True)
            self._fixtures.put(key, fx)
        return fx

    def season_at(self, league: int, date: pd.Timestamp) -> tuple[int, pd.DataFrame]:
        """(temporada actual en `date`, sus partidos)."""
        fx = self._all_fixtures(league)
        if fx.empty:
            raise RatingsError(404, f"No hay partidos de la liga {league} en la base.")
        starts = fx.groupby("season")["date"].min()
        started = starts[starts <= date]
        season = int(started.index.max()) if len(started) else int(starts.index.min())
        return season, fx[fx["season"] == season]

    @staticmethod
    def season_teams(fx: pd.DataFrame) -> pd.DataFrame:
        cols = {"home": ("home_id", "home_api_id", "home_name"), "away": ("away_id", "away_api_id", "away_name")}
        parts = [fx[list(c)].set_axis(["db_id", "team_id", "name"], axis=1) for c in cols.values()]
        t = pd.concat(parts).drop_duplicates("db_id").astype({"db_id": int, "team_id": int})
        return t.sort_values("name").reset_index(drop=True)

    # ---------------------------------------------------------------- cálculo
    def _table(self, day, history: pd.DataFrame, teams: pd.DataFrame, season: int, predictor) -> dict:
        """Ratings de `teams` con un día ya ajustado (FittedDay)."""
        dc, elo = day.dc, day.elo
        mu, home = dc.mu, dc.home_advantage
        ids = teams["db_id"].tolist()
        tp = np.array([dc.team_params(t) for t in ids])  # ataque, defensa, ventaja propia
        att, dfn, th = tp[:, 0], tp[:, 1], tp[:, 2]
        a_bar, d_bar, h_bar = att.mean(), dfn.mean(), th.mean()
        g = 0.5 * (th + h_bar)
        xg = {
            "xg_for_home": np.exp(mu + home + att + d_bar + g),
            "xg_against_home": np.exp(mu + a_bar + dfn - g),
            "xg_for_away": np.exp(mu + att + d_bar - g),
            "xg_against_away": np.exp(mu + home + a_bar + dfn + g),
        }
        elo_r = np.array([elo._rating_for(t) for t in ids])
        values = {"elo": elo_r, "attack": att, "defense": dfn, **xg}
        ranks = {k: pd.Series(v).rank(ascending=not hi, method="min").astype(int).to_numpy()
                 for k, v in values.items() for hi in [RANKED[k]]}

        cur = history[history["season"] == season]
        season_n = pd.concat([cur["home_id"], cur["away_id"]]).value_counts()
        prev = history[history["season"] == season - 1]
        prev_teams = set(prev["home_id"]) | set(prev["away_id"]) if len(prev) else None
        rows = []
        for i, t in enumerate(teams.itertuples(index=False)):
            n_hist = day.team_matches.get(int(t.db_id), 0)
            n_season = int(season_n.get(t.db_id, 0))
            rows.append({
                "team_id": int(t.team_id),
                "db_id": int(t.db_id),
                "name": t.name,
                "elo": float(elo_r[i]),
                "attack": float(att[i]),
                "defense": float(dfn[i]),
                "expected_goals": {
                    "home": {"for": float(xg["xg_for_home"][i]), "against": float(xg["xg_against_home"][i])},
                    "away": {"for": float(xg["xg_for_away"][i]), "against": float(xg["xg_against_away"][i])},
                },
                "ranks": {k: int(r[i]) for k, r in ranks.items()},
                "matches": {"history": n_hist, "season": n_season},
                "flags": {
                    # sin partidos en esta liga la temporada anterior (None si el historial no la tiene)
                    "newly_promoted": None if prev_teams is None else int(t.db_id) not in prev_teams,
                    "few_matches": n_season < FEW_SEASON_MATCHES,
                    # /predictions no predice a equipos con menos partidos previos (solo Liga MX)
                    "insufficient_history": n_hist < predictor.min_team_matches,
                },
            })
        single_home = dc.team_home_ridge is None and not elo.team_home_k
        return {
            "teams": rows,
            "league": {
                "history_matches": day.n_history,
                "last_match_date": _day(day.last_history_date),
                "season_matches_played": int(len(cur)),
                "home_advantage": {
                    "single_for_league": bool(single_home),
                    "dixon_coles_log": float(home),
                    "dixon_coles_multiplier": float(np.exp(home)),
                    "elo_points": float(elo.home_advantage),
                    "note": ("El modelo usa una sola ventaja de local para toda la liga; no hay ventaja propia por "
                             "equipo." if single_home else
                             "El modelo tiene además una ventaja de local propia por equipo."),
                },
                "dixon_coles": {"mu": float(mu), "home": float(home), "rho": float(dc.rho)},
                "averages": {
                    "elo": float(elo_r.mean()),
                    "attack": float(a_bar),
                    "defense": float(d_bar),
                    "model_goals_average_teams": {
                        "home": float(np.exp(mu + home + a_bar + d_bar + h_bar)),
                        "away": float(np.exp(mu + a_bar + d_bar - h_bar)),
                    },
                    "observed_season": {
                        "matches": int(len(cur)),
                        "home_goals": float(cur["home_goals"].mean()) if len(cur) else None,
                        "away_goals": float(cur["away_goals"].mean()) if len(cur) else None,
                    },
                },
                "thresholds": {"few_matches": FEW_SEASON_MATCHES, "min_team_matches": predictor.min_team_matches},
            },
        }

    def _league_head(self, league: int, season: int, date: pd.Timestamp, predictor) -> dict:
        return {
            "api_football_id": league,
            "name": self.names.get(league, str(league)),
            "season": season,
            "model_version": predictor.version,
            "cutoff_date": _day(date),
            "cutoff_rule": "Solo partidos jugados antes de esta fecha (fecha local de México).",
        }

    # ---------------------------------------------------------------- /ratings
    def ratings(self, league: int, date: pd.Timestamp | None = None) -> dict:
        p = self._predictor(league)
        date = (date or self.today()).normalize()
        with self._locks[int(league)]:
            matches = p.matches_loader()
            season, fx = self.season_at(league, date)
            fp = self.fingerprint(history_before(matches, date))
            key = (league, date, season, fp)
            hit = self._ratings.get(key)
            if hit is not None:
                return hit
            day = p.fitted_for(matches, date, season)  # el mismo ajuste (y caché) que /predictions
            t = self._table(day, history_before(matches, date), self.season_teams(fx), season, p)
            teams = sorted(t["teams"], key=lambda r: (r["ranks"]["elo"], r["name"]))
            out = {"league": {**self._league_head(league, season, date, p), **t["league"]},
                   "n_teams": len(teams), "teams": teams, "definitions": DEFINITIONS}
            self._ratings.put(key, out)
            return out

    # -------------------------------------------------------- /ratings/history
    def history_dates(self, fx: pd.DataFrame, today: pd.Timestamp) -> list[pd.Timestamp]:
        """Cada 7 días desde el primer partido de la temporada hasta hoy (o el día
        después del último partido), más ese último día."""
        start = fx["date"].min()
        end = min(today, fx["date"].max() + pd.Timedelta(days=1))
        if end < start:
            return [start]
        dates = list(pd.date_range(start, end, freq=f"{HISTORY_STEP_DAYS}D"))
        if dates[-1] != end:
            dates.append(end)
        return dates

    def _points(self, league: int, stoppable: bool = False) -> tuple[int, pd.DataFrame, list[dict]]:
        """Todos los puntos de la temporada actual (todos los equipos)."""
        p = self._predictor(league)
        today = self.today()
        with self._locks[int(league)]:
            matches = p.matches_loader()
            season, fx = self.season_at(league, today)
            teams = self.season_teams(fx)
            out = []
            for d in self.history_dates(fx, today):
                if stoppable and self._stop.is_set():
                    raise _Stopped
                hist = history_before(matches, d)
                key = (league, d, season, self.fingerprint(hist))
                pt = self._point_cache.get(key)
                if pt is None:
                    day = self.fit(p.params, matches, d, season)
                    pt = {"date": d, **self._table(day, hist, teams, season, p)}
                    self._point_cache.put(key, pt)
                out.append(pt)
            return season, teams, out

    def history(self, league: int, team_ids: list[int]) -> dict:
        p = self._predictor(league)
        if not 1 <= len(team_ids) <= MAX_HISTORY_TEAMS:
            raise RatingsError(422, f"team acepta uno o dos ids de API-Football separados por coma.")
        season, teams, points = self._points(league)
        known = dict(zip(teams["team_id"], teams["name"]))
        missing = [t for t in team_ids if t not in known]
        if missing:
            raise RatingsError(404, f"Equipos que no juegan la temporada {season} de "
                                    f"{self.names.get(league, league)}: {missing}.")
        out_teams = []
        for tid in team_ids:
            series = []
            for pt in points:
                r = next(r for r in pt["teams"] if r["team_id"] == tid)
                series.append({
                    "date": _day(pt["date"]),
                    "last_match_date": pt["league"]["last_match_date"],
                    "season_matches": r["matches"]["season"],
                    "elo": r["elo"], "attack": r["attack"], "defense": r["defense"],
                    "expected_goals": r["expected_goals"], "ranks": r["ranks"],
                })
            out_teams.append({"team_id": tid, "name": known[tid], "points": series})
        head = self._league_head(league, season, points[-1]["date"], p)
        return {
            "league": {**head, "frequency": f"cada {HISTORY_STEP_DAYS} días desde el primer partido de la temporada",
                       "point_rule": ("Cada punto usa solo partidos jugados antes de su fecha, con el mismo ajuste "
                                      "que /predictions."),
                       "n_points": len(points)},
            "teams": out_teams,
            "definitions": DEFINITIONS,
        }

    # ------------------------------------------------------------ precálculo
    def precompute(self) -> None:
        """Historia de la temporada actual y ratings de hoy de cada liga. Lo
        corre serve.py en segundo plano al arrancar."""
        t0 = time.perf_counter()
        self.status.update(state="running", error=None)
        try:
            for lid in self.predictors:
                t1 = time.perf_counter()
                _, _, pts = self._points(lid, stoppable=True)
                self.ratings(lid)
                self.status["leagues"][str(lid)] = {"points": len(pts), "seconds": round(time.perf_counter() - t1, 2)}
                log.info("Ratings de %s precalculados: %d puntos en %.1f s", self.names.get(lid, lid), len(pts),
                         time.perf_counter() - t1)
            self.status["state"] = "ready"
        except _Stopped:
            self.status["state"] = "stopped"
        except Exception as e:  # el servicio sigue; las rutas calculan al pedirlas
            log.exception("Falló el precálculo de ratings")
            self.status.update(state="error", error=f"{e.__class__.__name__}: {e}")
        self.status["seconds"] = round(time.perf_counter() - t0, 2)
        log.info("Precálculo de ratings: %s en %.1f s", self.status["state"], self.status["seconds"])
