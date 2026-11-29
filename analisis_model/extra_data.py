"""Partidos con estadísticas por equipo (mercados adicionales), solo lectura de MySQL.

Tablas del backend (analisis-dep-api/src):
- fixtures: marcador final (fulltime_*), al medio tiempo (halftime_*), árbitro
  (referee) y details_fetched_at (cuándo se descargaron las estadísticas
  definitivas; las de la tarea en vivo pueden ser parciales).
- fixture_team_stats: un renglón por equipo y partido (corners, shots_on_goal,
  yellow_cards, red_cards, …). Se une por team_id = home_team_id / away_team_id.

Reglas:
- Seis ligas, cada una por separado: Liga MX (262) y las cinco europeas.
  Temporadas desde 2022.
- Partidos terminados (FT, AET o PEN). En las ligas europeas solo liga regular
  (europe.split_regular: sin promoción ni desempate), igual que hoy. En Liga MX
  se usan todos los partidos, igual que el modelo actual (liguilla incluida).
- has_stats: estadísticas definitivas de ambos equipos (details_fetched_at no
  nulo, los dos renglones con córners, tiros a puerta y tarjetas) y no vacías
  (un renglón con 0 tiros, 0 pases y 0 faltas es un dato que la API no trajo).
  Los modelos de córners, tiros a puerta y tarjetas solo usan y evalúan partidos
  con has_stats. Los de primer tiempo usan todos los que tienen marcador al
  medio tiempo.
- Tarjetas = amarillas + rojas (cada roja cuenta como una tarjeta más).
"""
import re

import numpy as np
import pandas as pd
from sqlalchemy import bindparam, text

from .data import FINISHED_STATUSES, LIGA_MX_API_ID, _add_local_dates
from .db import get_engine
from .europe import LEAGUES, split_regular
from .history import add_phase_from_round

EXTRA_LEAGUES = {LIGA_MX_API_ID: "Liga MX", **{k: v["name"] for k, v in LEAGUES.items()}}
FIRST_SEASON = 2022
STATS = ("corners", "sot", "cards")

_SQL = text(
    """
    SELECT f.id              AS fixture_id,
           f.api_football_id AS api_fixture_id,
           c.api_football_id AS competition_api_id,
           s.year            AS season,
           f.round           AS round,
           f.kickoff_at      AS kickoff_utc,
           f.status_short    AS status,
           f.home_team_id    AS home_id,
           f.away_team_id    AS away_id,
           f.referee         AS referee_raw,
           f.fulltime_home   AS home_goals,
           f.fulltime_away   AS away_goals,
           f.halftime_home   AS ht_home,
           f.halftime_away   AS ht_away,
           f.details_fetched_at AS details_fetched_at,
           h.corners AS corners_h, a.corners AS corners_a,
           h.shots_on_goal AS sot_h, a.shots_on_goal AS sot_a,
           h.yellow_cards AS yellow_h, a.yellow_cards AS yellow_a,
           h.red_cards AS red_h, a.red_cards AS red_a,
           h.shots_total AS shots_h, a.shots_total AS shots_a,
           h.passes_total AS passes_h, a.passes_total AS passes_a,
           h.fouls AS fouls_h, a.fouls AS fouls_a
    FROM fixtures f
    JOIN seasons s      ON s.id = f.season_id
    JOIN competitions c ON c.id = f.competition_id
    LEFT JOIN fixture_team_stats h ON h.fixture_id = f.id AND h.team_id = f.home_team_id
    LEFT JOIN fixture_team_stats a ON a.fixture_id = f.id AND a.team_id = f.away_team_id
    WHERE c.api_football_id = :lid
      AND s.year >= :first_season
      AND f.status_short IN ('FT', 'AET', 'PEN')
    ORDER BY f.kickoff_at, f.id
    """
)
assert set(FINISHED_STATUSES) == {"FT", "AET", "PEN"}


def normalize_referee(name) -> str | None:
    """'Michael Oliver, England' → 'michael oliver'. Vacío → None."""
    if name is None or (isinstance(name, float) and np.isnan(name)):
        return None
    s = re.sub(r"\s+", " ", str(name).split(",")[0]).strip().lower()
    return s or None


def _empty_row(df: pd.DataFrame, side: str) -> pd.Series:
    return (df[f"shots_{side}"].fillna(0) == 0) & (df[f"passes_{side}"].fillna(0) == 0) & (df[f"fouls_{side}"].fillna(0) == 0)


def add_extra_columns(df: pd.DataFrame) -> pd.DataFrame:
    """referee, cards_h/a, has_stats y has_ht (también sirve para datos de prueba)."""
    df = df.copy()
    df["referee"] = df["referee_raw"].map(normalize_referee) if "referee_raw" in df else None
    for side in ("h", "a"):
        df[f"cards_{side}"] = df[f"yellow_{side}"] + df[f"red_{side}"]
    need = [f"{s}_{side}" for s in STATS for side in ("h", "a")]
    has = df[need].notna().all(axis=1)
    if "details_fetched_at" in df:
        has &= df["details_fetched_at"].notna()
    if {"shots_h", "passes_h", "fouls_h"} <= set(df.columns):
        has &= ~(_empty_row(df, "h") | _empty_row(df, "a"))
    df["has_stats"] = has
    df["has_ht"] = df["ht_home"].notna() & df["ht_away"].notna()
    for c in need:
        df[c] = df[c].fillna(-1).astype(int)  # -1 solo en partidos sin has_stats, que no se usan
    for c in ("ht_home", "ht_away"):
        df[c] = df[c].fillna(-1).astype(int)
    return df


def load_extra_matches(league_api_id: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(partidos usables de la liga, partidos excluidos por ronda). Los usables
    traen date (fecha local de México, la regla de corte de siempre), playoff,
    has_stats, has_ht y los conteos por equipo."""
    lid = int(league_api_id)
    if lid not in EXTRA_LEAGUES:
        raise ValueError(f"Liga {lid} sin mercados adicionales.")
    with get_engine().connect() as conn:
        df = pd.read_sql(_SQL, conn, params={"lid": lid, "first_season": FIRST_SEASON})
    df = df.dropna(subset=["home_goals", "away_goals"]).copy()
    df["home_goals"] = df["home_goals"].astype(int)
    df["away_goals"] = df["away_goals"].astype(int)
    _add_local_dates(df)
    if lid == LIGA_MX_API_ID:
        excluded = df.iloc[0:0]
        df = add_phase_from_round(df)
    else:
        df, excluded = split_regular(df)
        df["playoff"] = False
    return add_extra_columns(df).reset_index(drop=True), excluded.reset_index(drop=True)


_REFEREES_SQL = text("SELECT api_football_id, referee FROM fixtures WHERE api_football_id IN :ids").bindparams(
    bindparam("ids", expanding=True))


def load_referees(api_fixture_ids: list[int]) -> dict[int, str | None]:
    """{id de API-Football: árbitro normalizado o None} (casi siempre None antes del partido)."""
    if not api_fixture_ids:
        return {}
    with get_engine().connect() as conn:
        df = pd.read_sql(_REFEREES_SQL, conn, params={"ids": [int(i) for i in api_fixture_ids]})
    return {int(r.api_football_id): normalize_referee(r.referee) for r in df.itertuples()}
