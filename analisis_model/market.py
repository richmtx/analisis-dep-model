"""Cuotas de football-data.co.uk (data/MEX.csv) y su relación con MySQL.

- `Date` viene como dd/mm/yyyy (notes.txt dice dd/mm/yy) y `Time` en hora del
  Reino Unido (UTC+1 en verano británico, UTC+0 en invierno); por eso un partido
  nocturno en México aparece con la fecha del día siguiente y se empareja con
  tolerancia de ±1 día.
- data/team_map.csv traduce cada nombre del CSV a `teams.id`. Nunca se adivina:
  un nombre que no esté en el mapa se reporta.
- Las probabilidades se obtienen con 1/cuota normalizado para que sumen 1.
"""
import logging
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .db import PROJECT_ROOT

log = logging.getLogger("analisis_model.teams")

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


HISTORICAL_ID_MIN = 900_000


def team_name_mismatches(tm: pd.DataFrame, db_teams: pd.DataFrame, path) -> list[dict]:
    """Compara los renglones de un mapa de equipos (columnas db_team_id, db_name,
    csv_name y opcionalmente league) con la tabla teams (id, name).

    La identidad es db_team_id, que nunca cambia: si un id no existe en teams,
    ValueError. El nombre sí puede cambiar (el backend lo actualiza al descargar
    otras competiciones de API-Football), así que un nombre distinto con el
    mismo id solo se devuelve en la lista, para avisar."""
    chk = tm.merge(db_teams[["id", "name"]], left_on="db_team_id", right_on="id", how="left")
    missing = chk[chk["id"].isna()]
    if len(missing):
        cols = [c for c in ("league", "csv_name", "db_team_id", "db_name") if c in missing]
        raise ValueError(f"{path}: ids que no existen en la tabla teams:\n" + missing[cols].to_string(index=False))
    bad = chk[chk["name"] != chk["db_name"]]
    return [
        {
            "map": f"{Path(path).parent.name}/{Path(path).name}",
            **({"league": r["league"]} if "league" in bad else {}),
            "csv_name": r["csv_name"],
            "db_team_id": int(r["db_team_id"]),
            "map_name": r["db_name"],
            "db_name": r["name"],
        }
        for _, r in bad.iterrows()
    ]


def warn_name_mismatches(mismatches: list[dict]) -> None:
    for m in mismatches:
        log.warning(
            "%s: el equipo %d se llama «%s» en el mapa y «%s» en la tabla teams; se usa el id (actualiza db_name).",
            m["map"], m["db_team_id"], m["map_name"], m["db_name"],
        )


def load_team_table(path=TEAM_MAP_FILE, db_teams: pd.DataFrame | None = None) -> pd.DataFrame:
    """data/team_map.csv completo y validado.

    - historical = 0: equipo de MySQL; db_team_id es teams.id.
    - historical = 1: equipo que ya no está en Liga MX (Chiapas, Veracruz…). Tiene
      un id propio ≥ 900000 que no existe en MySQL y nunca se fusiona con el
      equipo que heredó su lugar.
    - csv_seasons (opcional, separadas por «;»): el renglón solo vale en esas
      temporadas del CSV y tiene prioridad sobre el renglón sin temporadas del
      mismo nombre. Así «Atl. San Luis» de 2012/2013 (San Luis FC, desaparecido
      en 2013) no se confunde con el Atlético San Luis actual.

    Si se pasa `db_teams` (id, name), verifica que cada id de MySQL exista y que
    ningún id histórico exista en MySQL (si no, ValueError). Un nombre distinto
    con el mismo id solo es un aviso (ver team_name_mismatches)."""
    tm = pd.read_csv(path, encoding="utf-8", dtype={"csv_seasons": str})
    if "historical" not in tm:
        tm["historical"] = 0
    if "csv_seasons" not in tm:
        tm["csv_seasons"] = ""
    tm["historical"] = tm["historical"].fillna(0).astype(int)
    tm["csv_seasons"] = tm["csv_seasons"].fillna("").str.strip()
    tm["db_team_id"] = tm["db_team_id"].astype(int)
    if tm.duplicated(["csv_name", "csv_seasons"]).any() or tm["db_team_id"].duplicated().any():
        raise ValueError(f"{path} tiene nombres o ids repetidos.")
    hist, cur = tm[tm["historical"] == 1], tm[tm["historical"] == 0]
    if (hist["db_team_id"] < HISTORICAL_ID_MIN).any() or (cur["db_team_id"] >= HISTORICAL_ID_MIN).any():
        raise ValueError(f"{path}: los ids históricos deben ser ≥ {HISTORICAL_ID_MIN} y los de MySQL menores.")
    if db_teams is not None:
        warn_name_mismatches(team_name_mismatches(cur, db_teams, path))
        clash = hist[hist["db_team_id"].isin(db_teams["id"])]
        if len(clash):
            raise ValueError(f"{path}: ids históricos que ya existen en MySQL: {clash['db_team_id'].tolist()}")
    return tm.reset_index(drop=True)


def load_team_map(path=TEAM_MAP_FILE, db_teams: pd.DataFrame | None = None) -> dict[str, int]:
    """{nombre en el CSV: id} con los renglones sin restricción de temporada
    (los que valen para las temporadas actuales). Valida igual que load_team_table."""
    return current_team_map(load_team_table(path, db_teams))


def current_team_map(table: pd.DataFrame) -> dict[str, int]:
    """{nombre en el CSV: id} de un load_team_table, sin restricción de temporada."""
    tm = table[table["csv_seasons"] == ""]
    return dict(zip(tm["csv_name"], tm["db_team_id"].astype(int)))


def map_teams_by_season(odds: pd.DataFrame, table: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Como map_teams, pero respetando csv_seasons: un renglón con temporadas
    gana sobre el general en esas temporadas."""
    general = table[table["csv_seasons"] == ""]
    gmap = dict(zip(general["csv_name"], general["db_team_id"]))
    smap = {}
    for r in table[table["csv_seasons"] != ""].itertuples():
        for s in r.csv_seasons.split(";"):
            smap[(r.csv_name, s.strip())] = r.db_team_id

    def ids(col):
        return pd.Series(
            [smap.get((n, s), gmap.get(n)) for n, s in zip(odds[col], odds["Season"])], index=odds.index, dtype="float"
        )

    out = odds.assign(home_id=ids("Home"), away_id=ids("Away"))
    missing = sorted(set(odds.loc[out["home_id"].isna(), "Home"]) | set(odds.loc[out["away_id"].isna(), "Away"]))
    return out, missing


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


def pinnacle_for(pred: pd.DataFrame, odds: pd.DataFrame, index: "MarketIndex") -> pd.DataFrame:
    """Pinnacle al cierre sin margen para cada renglón de `pred` (fixture_id,
    home_id, away_id, date). Partidos del CSV (fixture_id < 0): las cuotas de su
    propio renglón. Partidos de MySQL: index.lookup (local, visitante, ±1 día).
    NaN si no hay cuotas."""
    out = np.full((len(pred), 3), np.nan)
    cols = list(PINNACLE_CLOSING)
    for j, r in enumerate(pred[["fixture_id", "home_id", "away_id", "date"]].itertuples(index=False)):
        if r.fixture_id < 0:
            q = odds.loc[-1 - int(r.fixture_id), cols].to_numpy(float)
            if not np.isnan(q).any():
                out[j] = remove_margin(q[None, :])[0][0]
        else:
            m = index.lookup(r.home_id, r.away_id, r.date)
            if m is not None:
                out[j] = (m["home"], m["draw"], m["away"])
    return pd.DataFrame(out, columns=["p_home", "p_draw", "p_away"], index=pred.index)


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
