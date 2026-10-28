"""Historial combinado: data/MEX.csv para las temporadas anteriores a MySQL y
MySQL desde su primera temporada (hoy 2022).

Reglas:
- MySQL es la fuente principal. Del CSV solo se toman partidos de temporadas
  anteriores a la primera temporada de MySQL **y** con fecha anterior al primer
  partido de MySQL, así que ningún partido aparece dos veces.
- Equipos: data/team_map.csv (ver market.load_team_table). Los que ya no están en
  Liga MX tienen un id histórico propio (≥ 900000).
- Marcador: HG/AG del CSV. En 2012/2013–2021/2022 las seis finales que se fueron
  a prórroga (C2013, C2014, A2015, A2016, A2019, A2021) traen el marcador de los
  90 minutos, igual que `fulltime_*` de MySQL. (En 2022/2023 el CSV sí trae la
  prórroga de la final, pero esa temporada viene de MySQL.)
- Fecha: `Time` del CSV está en hora del Reino Unido. Se convierte a hora de la
  Ciudad de México y su fecha es `date`, la misma regla de corte que MySQL. En
  2022–2024, donde hay ambas fuentes, esta conversión da la misma fecha que MySQL
  en el 99 % de los partidos; el resto son errores de ±1 día de la fuente.
- Fase: MySQL la trae en `round`. El CSV no, así que se infiere: en cada torneo
  (Apertura = junio a diciembre, Clausura = enero a mayo) cada equipo juega
  n_equipos − 1 partidos de fase regular; un partido en el que algún equipo ya
  pasó de ese número es de liguilla o repechaje. Se verificó contra `round` de
  MySQL en 2022–2024 (ver tests/test_history.py).
"""
import numpy as np
import pandas as pd

from .data import LIGA_MX_API_ID, LOCAL_TZ, load_matches, load_teams
from .market import TEAM_MAP_FILE, load_odds, load_team_table, map_teams_by_season

FIRST_HISTORY_SEASON = 2012  # 2012/2013, la primera del CSV
_REGULAR_ROUND = r" - \d+$"


def add_phase_from_round(df: pd.DataFrame) -> pd.DataFrame:
    """playoff = True en repechaje (reclasificación / play-offs) y liguilla."""
    df["playoff"] = ~df["round"].astype(str).str.contains(_REGULAR_ROUND, regex=True)
    return df


def tournament_of(dates: pd.Series) -> pd.Series:
    return pd.Series(np.where(dates.dt.month >= 6, "Apertura", "Clausura"), index=dates.index)


def infer_playoff(df: pd.DataFrame) -> pd.Series:
    """Infiere la fase sin usar `round` (para el CSV). `df` necesita season,
    date, kickoff_utc, home_id y away_id."""
    out = pd.Series(False, index=df.index)
    d = df.sort_values(["date", "kickoff_utc"], kind="stable")
    for _, g in d.groupby([d["season"], tournament_of(d["date"])], sort=False):
        n_regular = len(set(g["home_id"]) | set(g["away_id"])) - 1
        count: dict = {}
        for i, h, a in zip(g.index, g["home_id"], g["away_id"]):
            count[h] = count.get(h, 0) + 1
            count[a] = count.get(a, 0) + 1
            out[i] = count[h] > n_regular or count[a] > n_regular
    return out


def uk_to_local(csv_datetime: pd.Series) -> pd.Series:
    """Hora del Reino Unido (sin zona) → hora de la Ciudad de México (con zona).
    La hora repetida de fin de octubre se toma como horario de verano."""
    uk = csv_datetime.dt.tz_localize("Europe/London", ambiguous=True, nonexistent="shift_forward")
    return uk.dt.tz_convert(LOCAL_TZ)


def load_csv_history(
    before_season: int,
    before_date,
    odds: pd.DataFrame | None = None,
    team_table: pd.DataFrame | None = None,
    first_season: int = FIRST_HISTORY_SEASON,
) -> pd.DataFrame:
    """Partidos del CSV de temporadas [first_season, before_season) y con fecha
    local < before_date, con las mismas columnas que data.load_matches más
    `playoff` y `source` = 'csv'. fixture_id es negativo (−1 − renglón del CSV)
    para que nunca choque con un id de MySQL."""
    odds = load_odds() if odds is None else odds
    team_table = load_team_table(TEAM_MAP_FILE) if team_table is None else team_table
    df = odds.copy()
    df["season"] = df["Season"].str[:4].astype(int)
    df = df[(df["season"] >= first_season) & (df["season"] < before_season)]
    df, missing = map_teams_by_season(df, team_table)
    if missing:
        raise ValueError("Equipos del CSV que no están en data/team_map.csv: " + ", ".join(missing))
    local = uk_to_local(df["csv_datetime"])
    out = pd.DataFrame(
        {
            "fixture_id": -1 - df.index.to_numpy(),
            "api_fixture_id": pd.NA,
            "competition_api_id": LIGA_MX_API_ID,
            "season": df["season"].to_numpy(),
            "kickoff_utc": local.dt.tz_convert("UTC").to_numpy(),
            "kickoff_local": local.to_numpy(),
            "date": local.dt.tz_localize(None).dt.normalize().to_numpy(),
            "status": "FT",
            "home_id": df["home_id"].astype(int).to_numpy(),
            "home_api_id": pd.NA,
            "home_name": df["Home"].to_numpy(),
            "away_id": df["away_id"].astype(int).to_numpy(),
            "away_api_id": pd.NA,
            "away_name": df["Away"].to_numpy(),
            "home_goals": df["HG"].astype(int).to_numpy(),
            "away_goals": df["AG"].astype(int).to_numpy(),
        }
    )
    out = out[out["date"] < pd.Timestamp(before_date).normalize()].reset_index(drop=True)
    diff = out["home_goals"] - out["away_goals"]
    out["result"] = np.select([diff > 0, diff < 0], ["H", "A"], "D")
    out["playoff"] = infer_playoff(out)
    out["round"] = tournament_of(out["date"]) + np.where(out["playoff"], " - Liguilla (CSV)", " - Fase regular (CSV)")
    out["source"] = "csv"
    return out


def load_all_matches(
    mysql: pd.DataFrame | None = None,
    odds: pd.DataFrame | None = None,
    team_table: pd.DataFrame | None = None,
    first_season: int = FIRST_HISTORY_SEASON,
    validate_with_db: bool = True,
) -> pd.DataFrame:
    """MySQL (load_matches) + el CSV anterior a MySQL, ordenado por fecha.
    Columnas de load_matches más `playoff` y `source` ('mysql' o 'csv')."""
    mysql = load_matches() if mysql is None else mysql
    if team_table is None:
        team_table = load_team_table(TEAM_MAP_FILE, db_teams=load_teams() if validate_with_db else None)
    csv = load_csv_history(int(mysql["season"].min()), mysql["date"].min(), odds=odds, team_table=team_table,
                           first_season=first_season)
    return combine(mysql, csv)


def combine(mysql: pd.DataFrame, csv: pd.DataFrame) -> pd.DataFrame:
    """Une MySQL (load_matches) con el historial del CSV ya recortado."""
    my = add_phase_from_round(mysql.copy())
    my["source"] = "mysql"
    if len(csv) and len(my) and csv["date"].max() >= my["date"].min():
        raise ValueError("El historial del CSV se traslapa con MySQL.")
    cols = list(my.columns)
    allm = pd.concat([csv[cols], my], ignore_index=True)
    allm["kickoff_utc"] = pd.to_datetime(allm["kickoff_utc"], utc=True)
    return allm.sort_values(["date", "kickoff_utc", "fixture_id"], kind="stable").reset_index(drop=True)


class HistoryLoader:
    """Cargador para el servicio: MySQL en cada llamada (puede tener resultados
    nuevos) y el CSV una sola vez; el CSV se vuelve a recortar solo si cambia la
    primera temporada o el primer partido de MySQL."""

    def __init__(self, mysql_loader=load_matches, first_season: int = FIRST_HISTORY_SEASON, team_table=None, odds=None):
        self.mysql_loader = mysql_loader
        self.first_season = first_season
        self._team_table = team_table
        self._odds = odds
        self._key = None
        self._csv = None

    def __call__(self) -> pd.DataFrame:
        my = self.mysql_loader()
        key = (int(my["season"].min()), my["date"].min())
        if key != self._key:
            if self._odds is None:
                self._odds = load_odds()
            if self._team_table is None:
                self._team_table = load_team_table(TEAM_MAP_FILE)
            self._csv = load_csv_history(*key, odds=self._odds, team_table=self._team_table, first_season=self.first_season)
            self._key = key
        return combine(my, self._csv)
