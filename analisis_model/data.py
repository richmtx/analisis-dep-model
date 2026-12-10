"""Carga de partidos y equipos desde MySQL (tablas del proyecto analisis-dep-api)."""
import pandas as pd
from sqlalchemy import bindparam, text

from .db import get_engine

FINISHED_STATUSES = ("FT", "AET", "PEN")
LOCAL_TZ = "America/Mexico_City"
LIGA_MX_API_ID = 262

_FIXTURE_COLUMNS = """
    SELECT f.id              AS fixture_id,
           f.api_football_id AS api_fixture_id,
           c.api_football_id AS competition_api_id,
           s.year            AS season,
           f.round           AS round,
           f.kickoff_at      AS kickoff_utc,
           f.status_short    AS status,
           f.home_team_id    AS home_id,
           th.api_football_id AS home_api_id,
           th.name           AS home_name,
           f.away_team_id    AS away_id,
           ta.api_football_id AS away_api_id,
           ta.name           AS away_name,
           f.fulltime_home   AS home_goals,
           f.fulltime_away   AS away_goals
    FROM fixtures f
    JOIN seasons s       ON s.id = f.season_id
    JOIN competitions c  ON c.id = f.competition_id
    JOIN teams th        ON th.id = f.home_team_id
    JOIN teams ta        ON ta.id = f.away_team_id
"""

_MATCHES_SQL = text(
    _FIXTURE_COLUMNS
    + """
    WHERE f.status_short IN :statuses
      AND (:competition IS NULL OR c.api_football_id = :competition)
    ORDER BY f.kickoff_at, f.id
    """
).bindparams(bindparam("statuses", expanding=True))

_FIXTURES_BY_API_ID_SQL = text(
    _FIXTURE_COLUMNS + " WHERE f.api_football_id IN :ids ORDER BY f.kickoff_at, f.id"
).bindparams(bindparam("ids", expanding=True))


def _add_local_dates(df: pd.DataFrame) -> pd.DataFrame:
    """kickoff_utc (UTC), kickoff_local y date: fecha local de México sin hora,
    que es la que define el corte del historial."""
    df["kickoff_utc"] = pd.to_datetime(df["kickoff_utc"]).dt.tz_localize("UTC")
    df["kickoff_local"] = df["kickoff_utc"].dt.tz_convert(LOCAL_TZ)
    df["date"] = df["kickoff_local"].dt.tz_localize(None).dt.normalize()
    return df


def load_matches(competition_api_id: int | None = LIGA_MX_API_ID) -> pd.DataFrame:
    """Partidos terminados (FT, AET o PEN), ordenados por fecha.

    Los goles son el marcador del tiempo regular (fulltime_*): un partido que se
    definió en penales cuenta como empate, sin importar quién ganó la tanda.

    Columnas: fixture_id, api_fixture_id, season, round, kickoff_utc,
    kickoff_local, date (fecha local de México), status, home_id, home_name,
    away_id, away_name, home_goals, away_goals, result ('H', 'D' o 'A').
    """
    with get_engine().connect() as conn:
        df = pd.read_sql(
            _MATCHES_SQL, conn, params={"statuses": list(FINISHED_STATUSES), "competition": competition_api_id}
        )
    df = df.dropna(subset=["home_goals", "away_goals"]).copy()
    df["home_goals"] = df["home_goals"].astype(int)
    df["away_goals"] = df["away_goals"].astype(int)
    _add_local_dates(df)
    diff = df["home_goals"] - df["away_goals"]
    df["result"] = "D"
    df.loc[diff > 0, "result"] = "H"
    df.loc[diff < 0, "result"] = "A"
    return df.reset_index(drop=True)


def load_fixtures(api_fixture_ids: list[int]) -> pd.DataFrame:
    """Partidos con esos ids de API-Football, en cualquier estado (también los
    que no se han jugado). Mismas columnas que load_matches, sin `result`."""
    if not api_fixture_ids:
        return pd.DataFrame()
    with get_engine().connect() as conn:
        df = pd.read_sql(_FIXTURES_BY_API_ID_SQL, conn, params={"ids": [int(i) for i in api_fixture_ids]})
    return _add_local_dates(df)


_FIXTURES_BY_COMPETITION_SQL = text(
    _FIXTURE_COLUMNS + " WHERE c.api_football_id = :competition ORDER BY f.kickoff_at, f.id"
)


def load_competition_fixtures(competition_api_id: int) -> pd.DataFrame:
    """Todos los partidos de una competición, en cualquier estado (también los
    que no se han jugado). Mismas columnas que load_fixtures."""
    with get_engine().connect() as conn:
        df = pd.read_sql(_FIXTURES_BY_COMPETITION_SQL, conn, params={"competition": int(competition_api_id)})
    return _add_local_dates(df)


_STANDINGS_SQL = text("""
    SELECT st.fetched_at, st.`groups`
    FROM standings st
    JOIN competitions c ON c.id = st.competition_id
    JOIN seasons s      ON s.id = st.season_id
    WHERE c.api_football_id = :competition AND s.year = :season
""")


def load_standings(competition_api_id: int, season: int) -> dict | None:
    """Tabla de posiciones guardada por el backend (tabla `standings`, la última
    descargada de API-Football) de esa liga y temporada: {"fetched_at" (UTC,
    sin zona), "groups": [{"name", "rows": [{rank, teamApiId, teamName, points,
    goalsDiff, all: {played, win, draw, lose, goalsFor, goalsAgainst}, …}]}]}.
    None si el backend no la ha guardado."""
    import json

    with get_engine().connect() as conn:
        row = conn.execute(_STANDINGS_SQL, {"competition": int(competition_api_id), "season": int(season)}).first()
    if row is None:
        return None
    groups = row.groups if isinstance(row.groups, list) else json.loads(row.groups)
    return {"fetched_at": pd.Timestamp(row.fetched_at), "groups": groups}


def load_teams() -> pd.DataFrame:
    with get_engine().connect() as conn:
        return pd.read_sql(text("SELECT id, api_football_id, name FROM teams ORDER BY name"), conn)


def history_before(matches: pd.DataFrame, date) -> pd.DataFrame:
    """Partidos jugados antes de `date` (fecha local; se excluye el mismo día)."""
    return matches[matches["date"] < pd.Timestamp(date).normalize()]
