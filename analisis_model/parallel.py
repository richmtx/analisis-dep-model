"""Walk-forward de muchas configuraciones y temporadas en paralelo.

Una configuración es {"kind": "elo" | "dc" | "base", "params": {...}}. Cada par
(configuración, temporada) es independiente: arranca con un modelo nuevo y lo
reajusta antes de cada día de esa temporada solo con partidos de días anteriores
(evaluation.walk_forward).
"""
import json
import os
from concurrent.futures import ProcessPoolExecutor

import pandas as pd

from .evaluation import walk_forward
from .models import BaseRateModel, DixonColesModel, EloModel

_MATCHES: pd.DataFrame | None = None


def build(spec: dict):
    kind, params = spec["kind"], spec.get("params", {})
    if kind == "elo":
        return EloModel(**params)
    if kind == "dc":
        return DixonColesModel(**params)
    if kind == "base":
        return BaseRateModel(**params)
    raise ValueError(kind)


def spec_key(spec: dict) -> str:
    return json.dumps(spec, sort_keys=True)


def _init(matches: pd.DataFrame) -> None:
    global _MATCHES
    _MATCHES = matches


def _task(args):
    i, spec, season = args
    return i, season, walk_forward(_MATCHES, build(spec), season)


def run_specs(matches: pd.DataFrame, specs: list[dict], seasons, workers: int | None = None) -> list[pd.DataFrame]:
    """Predicciones walk-forward de cada configuración en `seasons` (una tabla
    por configuración, en el mismo orden de `specs`)."""
    seasons = list(seasons)
    tasks = [(i, s, season) for i, s in enumerate(specs) for season in seasons]
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    parts: dict[int, dict] = {i: {} for i in range(len(specs))}
    if workers == 1:
        _init(matches)
        results = map(_task, tasks)
        for i, season, df in results:
            parts[i][season] = df
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(matches,)) as ex:
            for i, season, df in ex.map(_task, tasks, chunksize=1):
                parts[i][season] = df
    return [pd.concat([parts[i][s].assign(season=s) for s in seasons], ignore_index=True) for i in range(len(specs))]


# ------------------------------------------------- varias ligas por separado
_LEAGUES: dict | None = None


def _init_leagues(matches_by_league: dict) -> None:
    global _LEAGUES
    _LEAGUES = matches_by_league


def _league_task(args):
    key, league, spec, season = args
    return key, walk_forward(_LEAGUES[league], build(spec), season).assign(league=league, season=season)


def run_league_tasks(matches_by_league: dict, tasks: list[tuple], workers: int | None = None) -> dict:
    """Walk-forward de cada tarea (clave, liga, configuración, temporada) con
    el historial de ESA liga solamente (`matches_by_league[liga]`), así que una
    liga nunca influye en otra. Devuelve {clave: predicciones}."""
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    if workers == 1:
        _init_leagues(matches_by_league)
        return dict(map(_league_task, tasks))
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_leagues, initargs=(matches_by_league,)) as ex:
        return dict(ex.map(_league_task, tasks, chunksize=1))
