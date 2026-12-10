"""Servicio HTTP de predicciones para el backend (analisis-dep-api).

Solo escucha en 127.0.0.1 (ver serve.py) y solo lee MySQL. Cada predicción se
hace con modelos ajustados únicamente con partidos de días anteriores al del
partido (evaluation.fit_as_of, la misma regla de run_evaluation.py) y con los
parámetros de reports/params.json.

Versión de los parámetros (reports/params.json):
- Versión 1 (la vigente): historial solo de MySQL, Elo y Dixon-Coles como antes.
- Versión 2 (reports/params-v2.json, elegida por run_evaluation.py): historial
  MySQL + data/MEX.csv de las temporadas anteriores (history.HistoryLoader; el
  CSV nunca aporta partidos de temporadas que ya están en MySQL) y la respuesta
  trae además `main`, el modelo principal (ensamble de Elo y Dixon-Coles). Se
  activa copiando params-v2.json a params.json. No se activó porque perdió contra
  la versión 1 en la prueba final de 2024 (reports/mejoras.md).
En ambas, `elo`, `dixon_coles` y `market` tienen la misma forma.

Ligas europeas (Premier League 39, La Liga 140, Serie A 135, Bundesliga 78,
Ligue 1 61): parámetros de reports/params-europe.json (`run_europe.py`), un
predictor por liga con solo los partidos de liga regular de esa liga, su propio
`model_version` (eu<liga>-…) y el mercado de Pinnacle de data/europe/. La
respuesta tiene la misma forma; su `model_version` de arriba sigue siendo el de
Liga MX. Otras ligas responden unsupported_competition. Liga MX no cambió.

Mercados adicionales (response_schema_version 3): cada predicción trae
`extra_markets` con los mercados de córners, tiros a puerta, tarjetas y primer
tiempo APROBADOS para su liga en la prueba final 2025
(reports/mercados-aprobados.json, `run_mercados.py`). Un mercado no aprobado no
aparece. Sin ese archivo, no hay `extra_markets`. Nada de lo anterior cambió.

Desempeño del modelo: GET /performance devuelve reports/desempeno.json tal cual
(lo escribe `run_desempeno.py`), leído una vez al arrancar. Sin el archivo, la
ruta responde 503 con un mensaje claro y el resto del servicio sigue igual.

Fuerza de cada equipo (página «Comparativa»): GET /ratings y GET
/ratings/history (ver analisis_model/ratings.py). Salen de los mismos ajustes
de /predictions; no hay modelos ni parámetros nuevos.

Escenarios (página «Escenarios»): GET /simulation, POST /simulation y POST
/hypothetical (ver analisis_model/scenarios.py). Simulación Monte Carlo del
resto de la temporada con el mismo Dixon-Coles de /predictions (ratings de hoy
fijos) y partido hipotético entre dos equipos de la misma liga. Zonas y
desempates en config/zonas.json; resumen de la validación en
reports/escenarios-validacion.json (run_escenarios.py). Liga MX queda
desactivada hasta el Clausura 2027.

Los modelos ajustados se guardan en memoria por fecha de corte: pedir varios
partidos del mismo día ajusta Elo y Dixon-Coles una sola vez. La clave incluye
una huella del historial, así que si el backend carga nuevos resultados o
corrige uno, se vuelve a ajustar.
"""
import json
import logging
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Callable, Literal

import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from .combine import main_probabilities
from .config import MIN_TEAM_MATCHES, PARAMS_EUROPE_FILE, PARAMS_FILE, europe_model_version, model_version
from .data import LIGA_MX_API_ID, history_before, load_fixtures, load_matches, load_teams
from .db import get_engine
from .europe import (
    EUROPE_TEAM_MAP_FILE,
    LEAGUES,
    REGULAR_ROUND,
    EuropeMarketIndex,
    load_europe_team_table,
    load_league,
    load_league_odds,
    team_map_for,
)
from .evaluation import fit_as_of
from .extra_data import load_extra_matches, load_referees
from .extra_markets import APPROVED_FILE, ExtraMarkets, load_approved
from .history import HistoryLoader, add_phase_from_round
from .ratings import RatingsError, RatingsService
from .scenarios import (
    MAX_FIXED_GOALS,
    MAX_FIXED_RESULTS,
    VALIDATION_FILE,
    ZONES_FILE,
    ScenarioError,
    ScenarioService,
    load_validation,
    load_zones,
)
from .market import (
    ODDS_FILE,
    TEAM_MAP_FILE,
    MarketIndex,
    current_team_map,
    load_odds,
    load_team_table,
    team_name_mismatches,
)
from .models import DixonColesModel, EloModel

log = logging.getLogger("analisis_model.service")

MAX_FIXTURES_PER_CALL = 50
CACHE_SIZE = 64
TOP_SCORES = 4
# Versión de la forma de la respuesta (no del modelo). 2: dixon_coles trae además
# score_matrix, totals, team_totals, double_chance, clean_sheet y margin.
# 3: además extra_markets (mercados adicionales aprobados de la liga).
RESPONSE_SCHEMA_VERSION = 3
PERFORMANCE_FILE = PARAMS_FILE.parent / "desempeno.json"


# ------------------------------------------------------------------ predicción
@dataclass
class FittedDay:
    elo: EloModel
    dc: DixonColesModel
    n_history: int
    n_csv: int
    last_history_date: pd.Timestamp | None
    team_matches: dict[int, int]
    seconds: float


def fit_day(params: dict, matches: pd.DataFrame, date: pd.Timestamp, season: int) -> FittedDay:
    """Elo y Dixon-Coles nuevos ajustados solo con los partidos de días
    anteriores a `date` (evaluation.fit_as_of). Es el ajuste de /predictions;
    /ratings y /ratings/history usan esta misma función."""
    t0 = time.perf_counter()
    elo, history = fit_as_of(EloModel(**params["elo"]), matches, date, season)
    dc, _ = fit_as_of(DixonColesModel(**params["dixon_coles"]), matches, date, season)
    counts = pd.concat([history["home_id"], history["away_id"]]).value_counts()
    return FittedDay(
        elo=elo,
        dc=dc,
        n_history=len(history),
        n_csv=int((history["source"] == "csv").sum()) if "source" in history else 0,
        last_history_date=history["date"].max() if len(history) else None,
        team_matches={int(k): int(v) for k, v in counts.items()},
        seconds=time.perf_counter() - t0,
    )


def history_fingerprint(history: pd.DataFrame) -> int:
    """Huella del historial: cambia si se agrega o corrige cualquier partido."""
    return _history_fingerprint(history)


def _history_fingerprint(history: pd.DataFrame) -> int:
    cols = ["fixture_id", "home_id", "away_id", "home_goals", "away_goals", "date"]
    return int(pd.util.hash_pandas_object(history[cols], index=False).sum()) if len(history) else 0


class Predictor:
    """Ajusta (o reutiliza) los modelos por fecha de corte y arma la respuesta.
    `matches_loader` y `fixtures_loader` se pueden reemplazar en las pruebas."""

    def __init__(
        self,
        params: dict,
        market: MarketIndex | None,
        matches_loader: Callable[[], pd.DataFrame] | None = None,
        fixtures_loader: Callable[[list[int]], pd.DataFrame] = load_fixtures,
        cache_size: int = CACHE_SIZE,
        competition_api_id: int = LIGA_MX_API_ID,
        version: str | None = None,
        min_team_matches: int = MIN_TEAM_MATCHES,
        regular_only: bool = False,
        extra: ExtraMarkets | None = None,
        referee_loader: Callable[[list[int]], dict] = load_referees,
    ):
        """`matches_loader` devuelve el historial (columnas de load_matches más
        `playoff` y `source`). Por defecto: solo MySQL con parámetros versión 1,
        MySQL + MEX.csv con versión 2.

        Los argumentos de liga (por defecto, Liga MX como siempre) sirven para
        las ligas europeas (ver europe_predictor): competition_api_id, su
        model_version, el mínimo de partidos por equipo y `regular_only`
        (rechaza partidos de promoción o desempate)."""
        self.params = params
        self.version = version or model_version(params)
        self.competition_api_id = int(competition_api_id)
        self.min_team_matches = min_team_matches
        self.regular_only = regular_only
        self.extra = extra  # mercados adicionales aprobados de la liga (o None)
        self.referee_loader = referee_loader
        self.market = market
        self.main = params.get("main") if params.get("version") == 2 else None
        if matches_loader is None:
            matches_loader = HistoryLoader() if self.main is not None else mysql_only_loader
        self.matches_loader = matches_loader
        self.fixtures_loader = fixtures_loader
        self.cache_size = cache_size
        self._cache: OrderedDict = OrderedDict()
        self._lock = threading.Lock()
        self.min_history = EloModel(**params["elo"]).min_history

    def fitted_for(self, matches: pd.DataFrame, date: pd.Timestamp, season: int) -> FittedDay:
        """Modelos ajustados con los partidos anteriores a `date`; usa la caché si
        ya se ajustaron con exactamente el mismo historial."""
        history = history_before(matches, date)
        key = (date, season, _history_fingerprint(history))
        with self._lock:  # un solo ajuste a la vez; el segundo pedido del mismo día espera y reutiliza
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
                return hit
            day = fit_day(self.params, matches, date, season)
            log.info("Modelos ajustados para %s con %d partidos en %.2f s", date.date(), len(history), day.seconds)
            self._cache[key] = day
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
            return day

    def predict(self, api_fixture_ids: list[int]) -> dict:
        ids = list(dict.fromkeys(int(i) for i in api_fixture_ids))  # sin repetidos, en el mismo orden
        found = _found_fixtures(self.fixtures_loader, ids)
        predictions, errors = self.predict_found(ids, found)
        return {"model_version": self.version, "response_schema_version": RESPONSE_SCHEMA_VERSION,
                "predictions": predictions, "errors": errors}

    def predict_found(self, ids: list[int], found: dict) -> tuple[list[dict], list[dict]]:
        """Predicciones y errores de `ids` (partidos ya leídos en `found`)."""
        matches = self.matches_loader()
        extra_ctx = self._extra_context(ids, found)
        predictions, errors = [], []
        for fid in ids:
            f = found.get(fid)
            if f is None:
                errors.append(_error(fid, "not_found", "No existe un partido con ese id de API-Football en la base."))
                continue
            if int(f.competition_api_id) != self.competition_api_id:
                errors.append(_error(fid, "unsupported_competition", "Solo hay modelos para Liga MX."))
                continue
            if self.regular_only and not re.match(REGULAR_ROUND, str(f.round)):
                errors.append(_error(
                    fid, "unsupported_competition",
                    f"Solo se predice la liga regular; «{f.round}» (promoción o desempate) no se modela.",
                ))
                continue
            date = pd.Timestamp(f.date)
            n_before = int((matches["date"] < date).sum())
            if n_before < self.min_history:
                errors.append(_error(
                    fid, "insufficient_history",
                    f"Hay {n_before} partidos anteriores al {date.date()}; se necesitan al menos {self.min_history}.",
                ))
                continue
            try:
                day = self.fitted_for(matches, date, int(f.season))
            except Exception as e:  # un ajuste fallido no rompe los demás partidos
                log.exception("Falló el ajuste para %s", date.date())
                errors.append(_error(fid, "model_error", f"No se pudo ajustar el modelo: {e}"))
                continue
            short = {
                name: day.team_matches.get(int(tid), 0)
                for name, tid in ((f.home_name, f.home_id), (f.away_name, f.away_id))
                if day.team_matches.get(int(tid), 0) < self.min_team_matches
            }
            if short:
                detail = ", ".join(f"{n}: {c}" for n, c in short.items())
                errors.append(_error(
                    fid, "insufficient_history",
                    f"Equipos con menos de {self.min_team_matches} partidos antes del {date.date()} ({detail}).",
                ))
                continue
            predictions.append(self._prediction(f, day, extra_ctx))
        return predictions, errors

    def _extra_context(self, ids: list[int], found: dict) -> dict | None:
        """Estadísticas de la liga y árbitros de los partidos pedidos, leídos una
        vez por pedido. None si la liga no tiene mercados adicionales o si no se
        pudieron leer (la predicción sale igual, sin extra_markets)."""
        if self.extra is None:
            return None
        mine = [i for i in ids if i in found and int(found[i].competition_api_id) == self.competition_api_id]
        if not mine:
            return None
        try:
            return {
                "matches": self.extra.loader() if self.extra.markets else None,
                "referees": self.referee_loader(mine) if self.extra.markets else {},
            }
        except Exception:
            log.exception("No se pudieron leer las estadísticas para los mercados adicionales")
            return None

    def _prediction(self, f, day: FittedDay, extra_ctx: dict | None = None) -> dict:
        home_id, away_id = int(f.home_id), int(f.away_id)
        playoff = bool(f.playoff)
        e = day.elo.predict(home_id, away_id, playoff=playoff)
        d = day.dc.predict(home_id, away_id, top_scores=TOP_SCORES, playoff=playoff, markets=True)
        market = self.market.lookup(home_id, away_id, f.date) if self.market is not None else None
        out = {
            "fixture_id": int(f.api_fixture_id),
            "kickoff_at": pd.Timestamp(f.kickoff_utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "status": f.status,
            "home_team": {"id": home_id, "api_football_id": int(f.home_api_id), "name": f.home_name},
            "away_team": {"id": away_id, "api_football_id": int(f.away_api_id), "name": f.away_name},
            "model_version": self.version,
            "history": {
                "cutoff_date": pd.Timestamp(f.date).strftime("%Y-%m-%d"),
                "matches": day.n_history,
                "last_match_date": day.last_history_date.strftime("%Y-%m-%d") if day.last_history_date is not None else None,
                "csv_matches": day.n_csv,  # nuevo: cuántos partidos del historial vienen de MEX.csv
            },
            "elo": {"home": e["p_home"], "draw": e["p_draw"], "away": e["p_away"]},
            "dixon_coles": {
                "home": d["p_home"],
                "draw": d["p_draw"],
                "away": d["p_away"],
                "expected_goals": {"home": d["xg_home"], "away": d["xg_away"]},
                "over_2_5": d["p_over_2_5"],
                "btts": d["p_btts"],
                "top_scores": [{"home": h, "away": a, "probability": p} for h, a, p in d["top_scores"]],
                # nuevos y opcionales (response_schema_version 2), de la misma matriz de marcadores
                **d["markets"],
            },
            "market": market,
            "intervals": None,
        }
        if self.main is not None:
            # nuevo y opcional: modelo principal (ensamble de Elo y Dixon-Coles)
            out["main"] = {
                "model": self.main["model"],
                **main_probabilities(e, d, self.main),
                "weight_elo": self.main["weight_elo"],
                "calibrated": bool(self.main.get("calibration")),
                "playoff": playoff,
            }
        if extra_ctx is not None:
            # nuevo y opcional (response_schema_version 3): solo mercados aprobados de la liga
            try:
                out["extra_markets"] = self.extra.predict(
                    f, day.dc, referee=extra_ctx["referees"].get(int(f.api_fixture_id)), matches=extra_ctx["matches"])
            except Exception:
                log.exception("Falló extra_markets del partido %s", f.api_fixture_id)
        return out


def mysql_only_loader() -> pd.DataFrame:
    """Historial de la versión 1: solo MySQL (con `playoff` y `source`)."""
    m = add_phase_from_round(load_matches())
    m["source"] = "mysql"
    return m


def _error(fid: int, code: str, message: str) -> dict:
    return {"fixture_id": fid, "code": code, "message": message}


def _found_fixtures(fixtures_loader, ids: list[int]) -> dict:
    """{id de API-Football: renglón} de los partidos que existen en la base."""
    fixtures = fixtures_loader(ids)
    if not len(fixtures):
        return {}
    fixtures = add_phase_from_round(fixtures)
    return {int(r.api_fixture_id): r for r in fixtures.itertuples()}


# ------------------------------------------------------------ ligas europeas
def europe_predictor(
    league_api_id: int,
    params: dict,
    market: EuropeMarketIndex | None,
    matches_loader: Callable[[], pd.DataFrame] | None = None,
    fixtures_loader: Callable[[list[int]], pd.DataFrame] = load_fixtures,
) -> Predictor:
    """Predictor de una liga europea con reports/params-europe.json.

    - Historial: solo partidos de liga regular de ESA liga en MySQL
      (europe.load_league), así una liga no influye en otra y la promoción o el
      desempate nunca entran al entrenamiento.
    - Rechaza partidos que no son de liga regular (unsupported_competition).
    - Sin mínimo de partidos por equipo: un ascendido sin historial se predice
      con el arranque elegido en 2023/24 (Elo 1500 − newcomer_offset,
      Dixon-Coles con newcomer_prior), igual que en la evaluación.
    """
    lid = int(league_api_id)
    return Predictor(
        params,
        market,
        matches_loader=matches_loader or (lambda: load_league(lid)[0]),
        fixtures_loader=fixtures_loader,
        competition_api_id=lid,
        version=europe_model_version(lid, params),
        min_team_matches=0,
        regular_only=True,
    )


def supported_leagues_text(predictors: dict) -> str:
    names = {LIGA_MX_API_ID: "Liga MX", **{k: v["name"] for k, v in LEAGUES.items()}}
    return ", ".join(f"{names.get(k, k)} ({k})" for k in predictors)


class LeagueRouter:
    """Reparte los partidos de un pedido entre el predictor de cada liga.
    `model_version` de la respuesta sigue siendo el de Liga MX (lo que ya leía
    el backend); cada predicción trae el `model_version` de su liga."""

    def __init__(self, predictors: dict[int, Predictor], fixtures_loader=load_fixtures, version: str | None = None):
        self.predictors = predictors
        self.fixtures_loader = fixtures_loader
        lmx = predictors.get(LIGA_MX_API_ID)
        self.version = version or (lmx.version if lmx is not None else None)

    def predict(self, api_fixture_ids: list[int]) -> dict:
        ids = list(dict.fromkeys(int(i) for i in api_fixture_ids))
        found = _found_fixtures(self.fixtures_loader, ids)
        by_league: dict[int, list[int]] = {}
        out: dict[int, tuple[str, dict]] = {}
        for fid in ids:
            f = found.get(fid)
            if f is None:
                out[fid] = ("e", _error(fid, "not_found", "No existe un partido con ese id de API-Football en la base."))
            elif int(f.competition_api_id) in self.predictors:
                by_league.setdefault(int(f.competition_api_id), []).append(fid)
            else:
                out[fid] = ("e", _error(fid, "unsupported_competition",
                                        f"Solo hay modelos para {supported_leagues_text(self.predictors)}."))
        for lid, fids in by_league.items():
            preds, errs = self.predictors[lid].predict_found(fids, found)
            out.update({p["fixture_id"]: ("p", p) for p in preds})
            out.update({e["fixture_id"]: ("e", e) for e in errs})
        return {
            "model_version": self.version,
            "response_schema_version": RESPONSE_SCHEMA_VERSION,
            "predictions": [out[i][1] for i in ids if out[i][0] == "p"],
            "errors": [out[i][1] for i in ids if out[i][0] == "e"],
        }


def load_europe_params_file(path=PARAMS_EUROPE_FILE) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def build_europe_markets(team_map_path=EUROPE_TEAM_MAP_FILE) -> tuple[dict, dict]:
    """Pinnacle al cierre de data/europe/ para cada liga. Si un nombre del CSV
    no está en data/europe/team_map.csv esa liga queda sin mercado
    (market: null), con aviso en el log y en /health; no se adivina."""
    status = {"validated": False, "validation_error": None, "team_name_mismatches": [], "leagues": {}}
    try:
        db_teams = load_teams()
    except Exception as e:
        status["validation_error"] = f"MySQL no disponible al arrancar: {e.__class__.__name__}"
        db_teams = None
    # se detiene solo si un db_team_id no existe en teams; un nombre distinto es aviso
    table = load_europe_team_table(team_map_path, db_teams=db_teams)
    if db_teams is not None:
        status["validated"] = True
        status["team_name_mismatches"] = team_name_mismatches(table, db_teams, team_map_path)
    markets = {}
    for lid in LEAGUES:
        try:
            idx = EuropeMarketIndex(lid, load_league_odds(lid), team_map_for(table, lid))
        except Exception as e:  # p. ej. europe.UnmappedTeamError
            log.warning("Cuotas de %s no disponibles: %s", LEAGUES[lid]["name"], e)
            status["leagues"][str(lid)] = {"rows": 0, "rows_with_pinnacle_closing": 0, "error": str(e)}
            markets[lid] = None
            continue
        markets[lid] = idx
        status["leagues"][str(lid)] = {"rows": idx.n_rows, "rows_with_pinnacle_closing": len(idx.rows), "error": None}
    return markets, status


def extra_markets_health(approved: dict | None, predictors: dict) -> dict:
    leagues = []
    if approved is not None:
        for lid, entry in approved["leagues"].items():
            ok = {k: v["model_version"] for k, v in entry["markets"].items() if v.get("approved")}
            leagues.append({"api_football_id": int(lid), "name": entry["name"],
                            "served": int(lid) in predictors and predictors[int(lid)].extra is not None,
                            "approved": sorted(ok), "model_versions": ok})
    return {
        "loaded": approved is not None,
        "file": "reports/mercados-aprobados.json",
        "test_season": approved.get("test_season") if approved else None,
        "tuned_on_seasons": approved.get("tuned_on_seasons") if approved else None,
        "leagues": leagues,
    }


# ---------------------------------------------------------------- arranque
def load_params_file() -> dict | None:
    if not PARAMS_FILE.exists():
        return None
    return json.loads(PARAMS_FILE.read_text(encoding="utf-8"))


def build_market(odds_path=ODDS_FILE, team_map_path=TEAM_MAP_FILE) -> tuple[MarketIndex, dict]:
    """Carga MEX.csv y team_map.csv una vez. Si MySQL responde, valida que cada
    id del mapa exista en la tabla teams (si no, no arranca). Un nombre distinto
    con el mismo id solo se avisa en el log y en /health (team_name_mismatches).

    Los partidos del CSV con un equipo que no está en el mapa se ignoran (esos
    partidos devuelven market: null); los nombres faltantes se registran como
    aviso en el log y se muestran en /health. No se adivina ninguna equivalencia."""
    odds = load_odds(odds_path)
    status = {"validated": False, "validation_error": None, "team_name_mismatches": []}
    try:
        db_teams = load_teams()
    except Exception as e:  # MySQL caído al arrancar: se carga sin validar
        status["validation_error"] = f"MySQL no disponible al arrancar: {e.__class__.__name__}"
        table = load_team_table(team_map_path)
    else:
        table = load_team_table(team_map_path, db_teams=db_teams)
        status["validated"] = True
        current = table[table["historical"] == 0]
        status["team_name_mismatches"] = team_name_mismatches(current, db_teams, team_map_path)
    index = MarketIndex(odds, current_team_map(table))
    if index.unmapped_names:
        log.warning(
            "MEX.csv: %d partidos ignorados porque estos equipos no están en %s: %s. "
            "Esos partidos devuelven market: null. Por temporada: %s",
            index.ignored_rows, team_map_path.name, ", ".join(index.unmapped_names),
            "; ".join(f"{s}: {', '.join(n)}" for s, n in index.unmapped_by_season.items() if n),
        )
    status["rows"] = index.n_rows
    status["rows_with_pinnacle_closing"] = len(index.rows)
    status["ignored_rows_unmapped_team"] = index.ignored_rows
    status["unmapped_teams"] = index.unmapped_names
    status["unmapped_teams_by_season"] = {s: n for s, n in index.unmapped_by_season.items() if n}
    return index, status


def load_performance_file(path=PERFORMANCE_FILE) -> tuple[dict | None, str | None]:
    """(contenido de reports/desempeno.json, error). Sin archivo o con un JSON
    inválido devuelve (None, motivo) y el servicio arranca igual."""
    if not path.exists():
        return None, f"No existe {path.parent.name}/{path.name}; genéralo con: python run_desempeno.py"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError) as e:
        log.exception("No se pudo leer %s", path)
        return None, f"No se pudo leer {path.parent.name}/{path.name}: {e.__class__.__name__}"


class PredictionRequest(BaseModel):
    fixture_ids: list[int] = Field(min_length=1, max_length=MAX_FIXTURES_PER_CALL, description="Ids de API-Football")


class FixedResult(BaseModel):
    fixture_id: int = Field(description="Id de API-Football de un partido pendiente")
    result: Literal["home", "draw", "away"] | None = Field(None, description="Resultado (local, empate o visitante)")
    home_goals: int | None = Field(None, ge=0, le=MAX_FIXED_GOALS, description="Marcador exacto: goles del local")
    away_goals: int | None = Field(None, ge=0, le=MAX_FIXED_GOALS, description="Marcador exacto: goles del visitante")


class SimulationRequest(BaseModel):
    league: int
    fixed_results: list[FixedResult] = Field(default_factory=list, max_length=MAX_FIXED_RESULTS)


class HypotheticalRequest(BaseModel):
    league: int
    home_team_id: int = Field(description="Id de API-Football del primer equipo (el local si venue = home)")
    away_team_id: int = Field(description="Id de API-Football del segundo equipo")
    venue: Literal["home", "neutral"] = "home"


def create_app(
    matches_loader: Callable[[], pd.DataFrame] | None = None,
    fixtures_loader: Callable[[list[int]], pd.DataFrame] = load_fixtures,
    team_map_path=TEAM_MAP_FILE,
    europe_params_path=PARAMS_EUROPE_FILE,
    europe_team_map_path=EUROPE_TEAM_MAP_FILE,
    extra_markets_path=APPROVED_FILE,
    extra_loader: Callable[[int], pd.DataFrame] | None = None,
    performance_path=PERFORMANCE_FILE,
    precompute_ratings: bool = False,
    ratings_fixtures_loader: Callable[[int], pd.DataFrame] | None = None,
    zones_path=ZONES_FILE,
    validation_path=VALIDATION_FILE,
    precompute_simulations: bool = False,
    scenario_kwargs: dict | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        params = load_params_file()
        market, market_status = build_market(team_map_path=team_map_path)
        app.state.params = params
        app.state.market_status = market_status
        predictors: dict[int, Predictor] = {}
        if params is not None:
            predictors[LIGA_MX_API_ID] = Predictor(
                params, market, matches_loader=matches_loader, fixtures_loader=fixtures_loader)
        else:
            log.warning("No existe %s: Liga MX no tiene modelo.", PARAMS_FILE)

        eu_params = load_europe_params_file(europe_params_path)
        app.state.europe_params = eu_params
        app.state.europe_market_status = None
        if eu_params is not None:
            eu_markets, app.state.europe_market_status = build_europe_markets(europe_team_map_path)
            for lid in LEAGUES:
                predictors[lid] = europe_predictor(lid, eu_params, eu_markets[lid], fixtures_loader=fixtures_loader)
        else:
            log.warning("No existe %s: las ligas europeas responderán unsupported_competition.", europe_params_path)
        approved = load_approved(extra_markets_path)
        app.state.extra_approved = approved
        if approved is None:
            log.warning("No existe %s: sin mercados adicionales.", extra_markets_path)
        else:
            loader = extra_loader or (lambda lid: load_extra_matches(lid)[0])
            for lid, p in predictors.items():
                entry = approved["leagues"].get(str(lid))
                if entry is not None:
                    p.extra = ExtraMarkets(lid, entry, loader=lambda lid=lid: loader(lid))
        app.state.predictors = predictors
        app.state.performance, app.state.performance_error = load_performance_file(performance_path)
        names = {LIGA_MX_API_ID: "Liga MX", **{k: v["name"] for k, v in LEAGUES.items()}}
        kw = {"fixtures_loader": ratings_fixtures_loader} if ratings_fixtures_loader is not None else {}
        app.state.ratings = RatingsService(predictors, names, fit_day, history_fingerprint, **kw)
        if precompute_ratings and predictors:
            # la historia de la temporada actual se calcula en segundo plano; el servicio ya responde
            worker = threading.Thread(target=app.state.ratings.precompute, name="ratings-precompute", daemon=True)
            worker.start()
        else:
            worker = None
        validation, validation_error = load_validation(validation_path)
        if validation is None:
            log.warning("%s /simulation responderá sin resumen de validación.", validation_error)
        app.state.scenarios = ScenarioService(predictors, names, zones=load_zones(zones_path), validation=validation,
                                              validation_error=validation_error, fingerprint=history_fingerprint,
                                              **(scenario_kwargs or {}))
        if precompute_simulations and predictors:
            # simulación base de hoy de cada liga, en segundo plano (después de que el servicio ya responde)
            sim_worker = threading.Thread(target=app.state.scenarios.precompute, name="simulation-precompute",
                                          daemon=True)
            sim_worker.start()
        else:
            sim_worker = None
        if app.state.performance is None:
            log.warning("%s GET /performance responderá 503.", app.state.performance_error)
        app.state.predictor = LeagueRouter(predictors, fixtures_loader) if predictors else None
        if not predictors:
            log.warning("Sin parámetros: /predictions responderá 503.")
        yield
        app.state.ratings.stop()
        app.state.scenarios.stop()
        for w in (worker, sim_worker):
            if w is not None:
                w.join(timeout=10)

    app = FastAPI(title="analisis-dep-model", version="1.0", lifespan=lifespan)

    @app.get("/health")
    def health(request: Request):
        db = {"ok": True, "error": None}
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as e:
            db = {"ok": False, "error": e.__class__.__name__}
        params = request.app.state.params
        eu = request.app.state.europe_params
        ok = db["ok"] and params is not None
        names = {LIGA_MX_API_ID: "Liga MX", **{k: v["name"] for k, v in LEAGUES.items()}}
        eu_status = request.app.state.europe_market_status
        mismatches = (request.app.state.market_status.get("team_name_mismatches", [])
                      + (eu_status.get("team_name_mismatches", []) if eu_status else []))
        return {
            "status": "ok" if ok else "degraded",
            "database": db,
            "params": {
                "loaded": params is not None,
                "file": "reports/params.json",
                "tuned_on_season": params.get("tuned_on_season") if params else None,
                "tuned_on_seasons": params.get("tuned_on_seasons") if params else None,
            },
            "model_version": model_version(params) if params else None,  # Liga MX (lo que lee el backend)
            "main_model": params.get("main") if params and params.get("version") == 2 else None,
            "market": request.app.state.market_status,
            # nuevo: equipos de los mapas (Liga MX y Europa) cuyo db_name ya no es el
            # nombre de la tabla teams; se usan por id, pero hay que actualizar el mapa
            "team_name_mismatches": mismatches,
            # nuevo: ligas con modelo y la versión de cada una
            "supported_leagues": [
                {"api_football_id": lid, "name": names.get(lid, str(lid)), "model_version": p.version,
                 "market": p.market is not None}
                for lid, p in request.app.state.predictors.items()
            ],
            # nuevo: mercados adicionales aprobados por liga (los únicos que devuelve extra_markets)
            "extra_markets": extra_markets_health(request.app.state.extra_approved, request.app.state.predictors),
            # nuevo: precálculo de /ratings/history (idle, running, ready o error)
            "ratings": request.app.state.ratings.status,
            # nuevo: página «Escenarios» (GET/POST /simulation, POST /hypothetical)
            "simulation": {
                **request.app.state.scenarios.status,
                "enabled_leagues": request.app.state.scenarios.enabled_leagues(),
                "zones_file": "config/zonas.json",
                "validation": {"loaded": request.app.state.scenarios.validation is not None,
                               "file": "reports/escenarios-validacion.json",
                               "generated_at": (request.app.state.scenarios.validation or {}).get("generated"),
                               "error": request.app.state.scenarios.validation_error},
            },
            # nuevo: datos de la página «Desempeño del modelo» (GET /performance)
            "performance": {
                "loaded": request.app.state.performance is not None,
                "file": "reports/desempeno.json",
                "generated_at": (request.app.state.performance or {}).get("generado"),
                "error": request.app.state.performance_error,
            },
            "europe": {
                "params_loaded": eu is not None,
                "file": "reports/params-europe.json",
                "tuned_on_season": eu.get("tuned_on_season") if eu else None,
                "market": request.app.state.europe_market_status,
            },
        }

    def _ratings_call(fn):
        try:
            return fn()
        except RatingsError as e:
            raise HTTPException(e.status, e.message) from e
        except Exception as e:
            log.exception("Error en ratings")
            raise HTTPException(503, f"No se pudo leer MySQL o calcular los ratings: {e.__class__.__name__}") from e

    @app.get("/ratings")
    def ratings(request: Request, league: int, date: str | None = None):
        """Fuerza de cada equipo de la temporada actual de la liga con los partidos
        anteriores a `date` (YYYY-MM-DD, por defecto hoy en México)."""
        d = None
        if date is not None:
            try:
                d = pd.Timestamp(datetime.strptime(date, "%Y-%m-%d"))
            except ValueError:
                raise HTTPException(422, "date debe tener la forma YYYY-MM-DD.") from None
        return _ratings_call(lambda: request.app.state.ratings.ratings(league, d))

    @app.get("/ratings/history")
    def ratings_history(request: Request, league: int, team: str):
        """Evolución semanal en la temporada actual de uno o dos equipos (ids de
        API-Football separados por coma)."""
        try:
            ids = [int(x) for x in team.split(",") if x.strip()]
        except ValueError:
            raise HTTPException(422, "team acepta uno o dos ids de API-Football separados por coma.") from None
        return _ratings_call(lambda: request.app.state.ratings.history(league, ids))

    def _scenario_call(fn):
        try:
            return fn()
        except ScenarioError as e:
            raise HTTPException(e.status, {"code": e.code, "message": e.message}) from e
        except Exception as e:
            log.exception("Error en escenarios")
            raise HTTPException(503, {"code": "unavailable",
                                      "message": f"No se pudo leer MySQL o simular: {e.__class__.__name__}"}) from e

    @app.get("/simulation")
    def simulation(request: Request, league: int):
        """Simulación base del resto de la temporada (10,000 simulaciones, ratings
        de hoy fijos), en caché por liga y día."""
        return _scenario_call(lambda: request.app.state.scenarios.simulation(league))

    @app.post("/simulation")
    def simulation_scenario(body: SimulationRequest, request: Request):
        """Escenario «¿y si…?»: resultados fijados de partidos pendientes, misma
        semilla que la base y diferencia contra la base por equipo."""
        fixed = [f.model_dump() for f in body.fixed_results]
        if not fixed:
            return _scenario_call(lambda: request.app.state.scenarios.simulation(body.league))
        return _scenario_call(lambda: request.app.state.scenarios.scenario(body.league, fixed))

    @app.post("/hypothetical")
    def hypothetical(body: HypotheticalRequest, request: Request):
        """Partido hipotético entre dos equipos de la misma liga, de local o en
        cancha neutral, con los ratings de hoy."""
        return _scenario_call(lambda: request.app.state.scenarios.hypothetical(
            body.league, body.home_team_id, body.away_team_id, body.venue))

    @app.get("/performance")
    def performance(request: Request):
        """reports/desempeno.json tal cual (run_desempeno.py), leído al arrancar."""
        data = request.app.state.performance
        if data is None:
            raise HTTPException(503, request.app.state.performance_error)
        return data

    @app.post("/predictions")
    def predictions(body: PredictionRequest, request: Request):
        predictor: LeagueRouter | None = request.app.state.predictor
        if predictor is None:
            raise HTTPException(503, "No se cargó reports/params.json; corre run_backtest.py.")
        try:
            return predictor.predict(body.fixture_ids)
        except Exception as e:
            log.exception("Error al predecir")
            raise HTTPException(503, f"No se pudo leer MySQL o predecir: {e.__class__.__name__}") from e

    return app


# serve.py: la historia de /ratings/history se precalcula en segundo plano al arrancar
app = create_app(precompute_ratings=True, precompute_simulations=True)
