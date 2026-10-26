"""Carga de partidos y equipos desde MySQL (tablas del proyecto analisis-dep-api)."""
import pandas as pd
from sqlalchemy import bindparam, text

from .db import get_engine

FINISHED_STATUSES = ("FT", "AET", "PEN")
LOCAL_TZ = "America/Mexico_City"

_MATCHES_SQL = text(
    """
    SELECT f.id            AS fixture_id,
           s.year          AS season,
           f.round         AS round,
           f.kickoff_at    AS kickoff_utc,
           f.status_short  AS status,
           f.home_team_id  AS home_id,
           th.name         AS home_name,
           f.away_team_id  AS away_id,
           ta.name         AS away_name,
           f.fulltime_home AS home_goals,
           f.fulltime_away AS away_goals
    FROM fixtures f
    JOIN seasons s       ON s.id = f.season_id
    JOIN competitions c  ON c.id = f.competition_id
    JOIN teams th        ON th.id = f.home_team_id
    JOIN teams ta        ON ta.id = f.away_team_id
    WHERE f.status_short IN :statuses
      AND (:competition IS NULL OR c.api_football_id = :competition)
    ORDER BY f.kickoff_at, f.id
    """
).bindparams(bindparam("statuses", expanding=True))


def load_matches(competition_api_id: int | None = 262) -> pd.DataFrame:
    """Partidos terminados (FT, AET o PEN), ordenados por fecha.

    Los goles son el marcador del tiempo regular (fulltime_*): un partido que se
    definió en penales cuenta como empate, sin importar quién ganó la tanda.

    Columnas: fixture_id, season, round, kickoff_utc, kickoff_local, date (fecha
    local de México), status, home_id, home_name, away_id, away_name,
    home_goals, away_goals, result ('H', 'D' o 'A').
    """
    with get_engine().connect() as conn:
        df = pd.read_sql(
            _MATCHES_SQL, conn, params={"statuses": list(FINISHED_STATUSES), "competition": competition_api_id}
        )
    df = df.dropna(subset=["home_goals", "away_goals"]).copy()
    df["home_goals"] = df["home_goals"].astype(int)
    df["away_goals"] = df["away_goals"].astype(int)
    df["kickoff_utc"] = pd.to_datetime(df["kickoff_utc"]).dt.tz_localize("UTC")
    df["kickoff_local"] = df["kickoff_utc"].dt.tz_convert(LOCAL_TZ)
    df["date"] = df["kickoff_local"].dt.tz_localize(None).dt.normalize()
    diff = df["home_goals"] - df["away_goals"]
    df["result"] = "D"
    df.loc[diff > 0, "result"] = "H"
    df.loc[diff < 0, "result"] = "A"
    return df.reset_index(drop=True)


def load_teams() -> pd.DataFrame:
    with get_engine().connect() as conn:
        return pd.read_sql(text("SELECT id, api_football_id, name FROM teams ORDER BY name"), conn)


def history_before(matches: pd.DataFrame, date) -> pd.DataFrame:
    """Partidos jugados antes de `date` (fecha local; se excluye el mismo día)."""
    return matches[matches["date"] < pd.Timestamp(date).normalize()]
