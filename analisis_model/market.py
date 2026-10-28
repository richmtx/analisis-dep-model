"""Cuotas de football-data.co.uk (data/MEX.csv) y su relación con MySQL.

- `Date` viene como dd/mm/yyyy (notes.txt dice dd/mm/yy) y `Time` en hora del
  Reino Unido (UTC+1 en verano británico, UTC+0 en invierno); por eso un partido
  nocturno en México aparece con la fecha del día siguiente y se empareja con
  tolerancia de ±1 día.
- data/team_map.csv traduce cada nombre del CSV a `teams.id`. Nunca se adivina:
  un nombre que no esté en el mapa se reporta.
- Las probabilidades se obtienen con 1/cuota normalizado para que sumen 1.
"""
from datetime import timedelta

import numpy as np
import pandas as pd

from .db import PROJECT_ROOT

DATA_DIR = PROJECT_ROOT / "data"
ODDS_FILE = DATA_DIR / "MEX.csv"
TEAM_MAP_FILE = DATA_DIR / "team_map.csv"
DATE_TOLERANCE = timedelta(days=1)
PINNACLE_CLOSING = ("PSCH", "PSCD", "PSCA")
AVERAGE_CLOSING = ("AvgCH", "AvgCD", "AvgCA")


def load_odds(path=ODDS_FILE) -> pd.DataFrame:
    """Todo el CSV, con csv_date (fecha del CSV) y csv_datetime (hora del Reino Unido)."""
    df = pd.read_csv(path, encoding="utf-8-sig")
    df = df.loc[:, ~df.columns.str.startswith("Unnamed")].copy()
    df["csv_date"] = pd.to_datetime(df["Date"], format="%d/%m/%Y")
    df["csv_datetime"] = pd.to_datetime(df["Date"] + " " + df["Time"], format="%d/%m/%Y %H:%M")
    return df


def season_label(year: int) -> str:
    """Temporada de MySQL (2024) → temporada del CSV ('2024/2025')."""
    return f"{year}/{year + 1}"


def load_team_map(path=TEAM_MAP_FILE, db_teams: pd.DataFrame | None = None) -> dict[str, int]:
    """{nombre en el CSV: teams.id}. Si se pasa `db_teams` (id, name), verifica
    que cada id exista y tenga el nombre anotado en el mapa."""
    tm = pd.read_csv(path, encoding="utf-8")
    if tm["csv_name"].duplicated().any() or tm["db_team_id"].duplicated().any():
        raise ValueError(f"{path} tiene nombres o ids repetidos.")
    if db_teams is not None:
        chk = tm.merge(db_teams, left_on="db_team_id", right_on="id", how="left")
        bad = chk[chk["name"] != chk["db_name"]]
        if len(bad):
            raise ValueError(
                f"{path} no coincide con la tabla teams:\n"
                + bad[["csv_name", "db_team_id", "db_name", "name"]].to_string(index=False)
            )
    return dict(zip(tm["csv_name"], tm["db_team_id"].astype(int)))


def map_teams(odds: pd.DataFrame, team_map: dict[str, int]) -> tuple[pd.DataFrame, list[str]]:
    """Agrega home_id y away_id (NaN si el nombre no está en el mapa) y
    devuelve también la lista de nombres sin mapear."""
    names = sorted(set(odds["Home"]) | set(odds["Away"]))
    missing = [n for n in names if n not in team_map]
    out = odds.assign(home_id=odds["Home"].map(team_map), away_id=odds["Away"].map(team_map))
    return out, missing


def remove_margin(odds: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Cuotas decimales (n×3) → probabilidades sin margen (n×3) y margen (n)."""
    inv = 1 / np.asarray(odds, dtype=float)
    total = inv.sum(axis=1)
    return inv / total[:, None], total - 1


def nearest_by_date(cand: pd.DataFrame, date, date_col: str):
    """Índice de la fila de `cand` con fecha más cercana a `date` si está a
    ±1 día o menos; None si no hay ninguna. `cand` ya viene filtrado por local
    y visitante."""
    if cand.empty:
        return None
    gap = (cand[date_col] - pd.Timestamp(date)).abs()
    gap = gap[gap <= DATE_TOLERANCE]
    return None if gap.empty else gap.idxmin()


class MarketIndex:
    """Probabilidades de Pinnacle al cierre por partido, para buscar rápido.
    Se construye una vez (al arrancar el servicio). Los partidos con un equipo
    que no está en el mapa se ignoran y quedan listados en `unmapped_names`."""

    def __init__(self, odds: pd.DataFrame, team_map: dict[str, int]):
        mapped, self.unmapped_names = map_teams(odds, team_map)
        cols = list(PINNACLE_CLOSING)
        usable = mapped.dropna(subset=["home_id", "away_id", *cols]).copy()
        probs, margin = remove_margin(usable[cols].to_numpy())
        usable[["p_home", "p_draw", "p_away"]] = probs
        usable["margin"] = margin
        usable["home_id"] = usable["home_id"].astype(int)
        usable["away_id"] = usable["away_id"].astype(int)
        self.rows = usable
        self.n_rows = len(odds)
        # partidos ignorados: algún equipo no está en el mapa (devuelven market: null)
        self.ignored_rows = int((mapped["home_id"].isna() | mapped["away_id"].isna()).sum())
        self.unmapped_by_season = {
            s: sorted((set(g["Home"]) | set(g["Away"])) - set(team_map)) for s, g in odds.groupby("Season")
        }
        self._by_pair = {k: g for k, g in usable.groupby(["home_id", "away_id"])}

    def lookup(self, home_id: int, away_id: int, date) -> dict | None:
        """Pinnacle al cierre sin margen para ese local, visitante y fecha local
        de México (±1 día), o None si el partido no está en el CSV."""
        cand = self._by_pair.get((int(home_id), int(away_id)))
        if cand is None:
            return None
        i = nearest_by_date(cand, date, "csv_date")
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
