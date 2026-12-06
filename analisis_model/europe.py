"""Cinco ligas europeas: partidos de MySQL, cuotas de data/europe/ y mapa de equipos.

- Ligas (id de API-Football): Premier League 39, La Liga 140, Serie A 135,
  Bundesliga 78 y Ligue 1 61. Cada liga se modela por separado: su historial
  solo tiene partidos de esa liga, así que un equipo de una liga nunca influye
  en las predicciones de otra.
- Temporadas: 2022 (2022/23), 2023 (2023/24) y 2024 (2024/25), igual que
  `seasons.year` de MySQL.
- Solo liga regular: un partido cuya ronda no es "Regular Season - N"
  (promoción contra equipos de segunda división en Bundesliga y Ligue 1,
  desempate por el descenso en Serie A 2022) se excluye del entrenamiento, de
  la evaluación y del servicio.
- Cuotas: data/europe/<2223|2324|2425>/<E0|SP1|I1|D1|F1>.csv de
  football-data.co.uk. Las columnas de equipos y goles se llaman HomeTeam,
  AwayTeam, FTHG y FTAG (en MEX.csv: Home, Away, HG, AG); las de cuotas son las
  mismas (PSCH/PSCD/PSCA, AvgCH/AvgCD/AvgCA). `Date` es dd/mm/yyyy y `Time` es
  hora del Reino Unido, igual que en MEX.csv: convertida a UTC coincide con
  kickoff_at de MySQL (ver `timezone_check`).
- data/europe/team_map.csv traduce cada nombre del CSV (por liga) a teams.id.
  Un nombre que no esté en el mapa detiene el proceso; nunca se adivina.
"""
import numpy as np
import pandas as pd

from .data import LOCAL_TZ, load_matches
from .market import (
    AVERAGE_CLOSING,
    DATA_DIR,
    PINNACLE_CLOSING,
    nearest_by_date,
    remove_margin,
    team_name_mismatches,
    warn_name_mismatches,
)

EUROPE_DIR = DATA_DIR / "europe"
EUROPE_TEAM_MAP_FILE = EUROPE_DIR / "team_map.csv"

LEAGUES = {
    39: {"name": "Premier League", "code": "E0"},
    140: {"name": "La Liga", "code": "SP1"},
    135: {"name": "Serie A", "code": "I1"},
    78: {"name": "Bundesliga", "code": "D1"},
    61: {"name": "Ligue 1", "code": "F1"},
}
SEASON_DIRS = {2022: "2223", 2023: "2324", 2024: "2425"}
REGULAR_ROUND = r"^Regular Season - \d+$"


class UnmappedTeamError(ValueError):
    """Un nombre del CSV no está en data/europe/team_map.csv."""


def league_name(league_api_id: int) -> str:
    return LEAGUES[int(league_api_id)]["name"]


# ------------------------------------------------------------------- MySQL
def split_regular(matches: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(liga regular, excluidos). Excluidos = ronda distinta de "Regular Season - N"."""
    regular = matches["round"].astype(str).str.match(REGULAR_ROUND)
    return matches[regular].reset_index(drop=True), matches[~regular].reset_index(drop=True)


def prepare(matches: pd.DataFrame) -> pd.DataFrame:
    """Columnas que esperan los modelos y el servicio: playoff (siempre False,
    porque solo quedan partidos de liga regular) y source."""
    out = matches.copy()
    out["playoff"] = False
    out["source"] = "mysql"
    return out


def load_league(league_api_id: int, loader=load_matches) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Partidos terminados de la liga en MySQL: (liga regular lista para los
    modelos, partidos excluidos por su ronda)."""
    if int(league_api_id) not in LEAGUES:
        raise ValueError(f"Liga {league_api_id} no soportada.")
    regular, excluded = split_regular(loader(int(league_api_id)))
    return prepare(regular), excluded


# --------------------------------------------------------------- mapa de equipos
def load_europe_team_table(path=EUROPE_TEAM_MAP_FILE, db_teams: pd.DataFrame | None = None) -> pd.DataFrame:
    """data/europe/team_map.csv validado: (liga, nombre) únicos, cada id en una
    sola liga y, si se pasa `db_teams` (id, name), cada id existe en MySQL
    (si no, ValueError). Un nombre distinto con el mismo id solo es un aviso
    en el log (ver market.team_name_mismatches)."""
    tm = pd.read_csv(path, encoding="utf-8")
    need = {"league_api_id", "league", "csv_name", "db_team_id", "db_name"}
    if not need <= set(tm.columns):
        raise ValueError(f"{path} debe tener las columnas {sorted(need)}.")
    tm["league_api_id"] = tm["league_api_id"].astype(int)
    tm["db_team_id"] = tm["db_team_id"].astype(int)
    if tm.duplicated(["league_api_id", "csv_name"]).any() or tm["db_team_id"].duplicated().any():
        raise ValueError(f"{path} tiene nombres o ids repetidos.")
    unknown = set(tm["league_api_id"]) - set(LEAGUES)
    if unknown:
        raise ValueError(f"{path} tiene ligas desconocidas: {sorted(unknown)}")
    if db_teams is not None:
        warn_name_mismatches(team_name_mismatches(tm, db_teams, path))
    return tm


def team_map_for(table: pd.DataFrame, league_api_id: int) -> dict[str, int]:
    t = table[table["league_api_id"] == int(league_api_id)]
    return dict(zip(t["csv_name"], t["db_team_id"].astype(int)))


# ------------------------------------------------------------------- cuotas
def load_league_odds(league_api_id: int, seasons=tuple(SEASON_DIRS), base_dir=EUROPE_DIR,
                     season_dirs: dict | None = None) -> pd.DataFrame:
    """Los CSV de la liga en esas temporadas, con `season` (año de MySQL),
    csv_date, csv_datetime (hora del Reino Unido, sin zona), kickoff_utc y
    date (fecha local de México, la misma regla de corte que MySQL).

    `season_dirs` (opcional) reemplaza SEASON_DIRS; run_desempeno.py lo usa
    para leer 2025/26 (data/europe/2526) sin cambiar lo que carga el servicio."""
    code = LEAGUES[int(league_api_id)]["code"]
    dirs = SEASON_DIRS if season_dirs is None else season_dirs
    parts = []
    for s in seasons:
        df = pd.read_csv(base_dir / dirs[s] / f"{code}.csv", encoding="utf-8-sig")
        df = df.loc[:, ~df.columns.str.startswith("Unnamed")].dropna(subset=["HomeTeam", "AwayTeam"])
        df["season"] = int(s)
        parts.append(df)
    df = pd.concat(parts, ignore_index=True)
    df["csv_date"] = pd.to_datetime(df["Date"], format="%d/%m/%Y")
    df["csv_datetime"] = pd.to_datetime(df["Date"] + " " + df["Time"], format="%d/%m/%Y %H:%M")
    uk = df["csv_datetime"].dt.tz_localize("Europe/London", ambiguous=True, nonexistent="shift_forward")
    df["kickoff_utc"] = uk.dt.tz_convert("UTC")
    df["date"] = uk.dt.tz_convert(LOCAL_TZ).dt.tz_localize(None).dt.normalize()
    return df


def map_league_teams(odds: pd.DataFrame, team_map: dict[str, int], league_api_id: int) -> pd.DataFrame:
    """Agrega home_id y away_id. Si falta un nombre, lanza UnmappedTeamError."""
    names = set(odds["HomeTeam"]) | set(odds["AwayTeam"])
    missing = sorted(names - set(team_map))
    if missing:
        raise UnmappedTeamError(
            f"{league_name(league_api_id)}: equipos del CSV que no están en data/europe/team_map.csv: "
            + ", ".join(missing)
        )
    return odds.assign(home_id=odds["HomeTeam"].map(team_map).astype(int),
                       away_id=odds["AwayTeam"].map(team_map).astype(int))


def pair_with_mysql(odds: pd.DataFrame, matches: pd.DataFrame) -> pd.DataFrame:
    """Une cada partido de liga regular de MySQL con su renglón del CSV por
    (temporada, local, visitante), que en liga regular es único. Devuelve
    `matches` más las probabilidades sin margen de Pinnacle (pin_*) y del
    promedio (avg_*) al cierre, el margen y csv_gap_hours (hora del CSV en UTC
    − kickoff_at de MySQL). Los partidos sin renglón quedan con NaN."""
    key = ["season", "home_id", "away_id"]
    if odds.duplicated(key).any():
        raise ValueError("El CSV tiene partidos repetidos (temporada, local, visitante).")
    o = odds[key + ["kickoff_utc", *PINNACLE_CLOSING, *AVERAGE_CLOSING]].rename(columns={"kickoff_utc": "csv_kickoff_utc"})
    out = matches.merge(o, on=key, how="left", validate="one_to_one")
    for prefix, cols in (("pin", PINNACLE_CLOSING), ("avg", AVERAGE_CLOSING)):
        q = out[list(cols)].to_numpy(float)
        ok = ~np.isnan(q).any(axis=1) & (q > 1).all(axis=1)
        p = np.full((len(out), 3), np.nan)
        m = np.full(len(out), np.nan)
        if ok.any():
            p[ok], m[ok] = remove_margin(q[ok])
        out[[f"{prefix}_home", f"{prefix}_draw", f"{prefix}_away"]] = p
        out[f"{prefix}_margin"] = m
    out["csv_gap_hours"] = (out["csv_kickoff_utc"] - pd.to_datetime(out["kickoff_utc"], utc=True)).dt.total_seconds() / 3600
    return out


def timezone_check(odds: pd.DataFrame, matches: pd.DataFrame) -> dict:
    """Diferencia entre la hora del CSV (leída como hora del Reino Unido y
    pasada a UTC) y kickoff_at de MySQL, en partidos emparejados."""
    key = ["season", "home_id", "away_id"]
    pr = pair_with_mysql(odds, matches).merge(
        odds[key + ["date"]].rename(columns={"date": "csv_local_date"}), on=key, how="left")
    has = pr["csv_gap_hours"].notna()
    gap = pr.loc[has, "csv_gap_hours"]
    return {
        "n": int(has.sum()),
        "exact": int((gap == 0).sum()),
        "within_1h": int((gap.abs() <= 1).sum()),
        "max_abs_hours": float(gap.abs().max()) if len(gap) else None,
        "same_local_date": int((pr.loc[has, "csv_local_date"] == pr.loc[has, "date"]).sum()),
    }


class EuropeMarketIndex:
    """Pinnacle al cierre sin margen por partido de una liga, para el servicio.
    Busca por (local, visitante) y fecha local de México con ±1 día, igual que
    market.MarketIndex de Liga MX."""

    def __init__(self, league_api_id: int, odds: pd.DataFrame, team_map: dict[str, int]):
        mapped = map_league_teams(odds, team_map, league_api_id)
        cols = list(PINNACLE_CLOSING)
        usable = mapped.dropna(subset=cols).copy()
        probs, margin = remove_margin(usable[cols].to_numpy(float))
        usable[["p_home", "p_draw", "p_away"]] = probs
        usable["margin"] = margin
        self.league_api_id = int(league_api_id)
        self.n_rows = len(odds)
        self.rows = usable
        self._by_pair = {k: g for k, g in usable.groupby(["home_id", "away_id"])}

    def lookup(self, home_id: int, away_id: int, date) -> dict | None:
        cand = self._by_pair.get((int(home_id), int(away_id)))
        if cand is None:
            return None
        i = nearest_by_date(cand, date, "date")
        if i is None:
            return None
        r = cand.loc[i]
        return {
            "source": "pinnacle_closing",
            "home": float(r["p_home"]),
            "draw": float(r["p_draw"]),
            "away": float(r["p_away"]),
            "margin": float(r["margin"]),
            "odds": {"home": float(r["PSCH"]), "draw": float(r["PSCD"]), "away": float(r["PSCA"])},
        }
