"""Pruebas del historial combinado (MEX.csv + MySQL). Las que no necesitan
MySQL corren siempre; las demás se omiten si MySQL no está disponible."""
import json

import numpy as np
import pandas as pd
import pytest

from analisis_model.config import PARAMS_FILE, load_params
from analisis_model.db import get_engine
from analisis_model.evaluation import fit_as_of, walk_forward
from analisis_model.history import (
    HistoryLoader,
    add_phase_from_round,
    infer_playoff,
    load_all_matches,
    load_csv_history,
)
from analisis_model.market import HISTORICAL_ID_MIN, load_odds, load_team_table
from analisis_model.models import DixonColesModel, EloModel
from analisis_model.service import Predictor


def _db_available() -> bool:
    try:
        with get_engine().connect():
            return True
    except Exception:
        return False


needs_db = pytest.mark.skipif(not _db_available(), reason="MySQL no disponible (revisa .env)")
MYSQL_FIRST_DATE = pd.Timestamp("2022-07-01")


@pytest.fixture(scope="module")
def csv_hist() -> pd.DataFrame:
    return load_csv_history(2022, MYSQL_FIRST_DATE)


@pytest.fixture(scope="module")
def allm() -> pd.DataFrame:
    return load_all_matches()


# ------------------------------------------------------------------ sin MySQL
def test_csv_solo_antes_de_mysql(csv_hist):
    assert csv_hist["season"].between(2012, 2021).all()
    assert csv_hist["date"].max() < MYSQL_FIRST_DATE
    assert (csv_hist["fixture_id"] < 0).all() and csv_hist["fixture_id"].is_unique
    assert set(csv_hist["source"]) == {"csv"}
    assert len(csv_hist) == 3297  # 2012/2013–2021/2022


def test_equipos_historicos_con_id_propio(csv_hist):
    tm = load_team_table()
    hist = tm[tm["historical"] == 1]
    assert set(hist["csv_name"]) >= {"Chiapas", "Monarcas", "Veracruz", "Lobos BUAP", "Dorados de Sinaloa",
                                     "Leones Negros", "Atlante"}
    assert (hist["db_team_id"] >= HISTORICAL_ID_MIN).all()
    # sin fusiones: Monarcas ≠ Mazatlán, Lobos BUAP ≠ Juárez
    ids = dict(zip(tm["csv_name"] + "|" + tm["csv_seasons"], tm["db_team_id"]))
    assert ids["Monarcas|"] != ids["Mazatlan FC|"] and ids["Lobos BUAP|"] != ids["Juarez|"]
    # «Atl. San Luis» de 2012/2013 es San Luis FC (histórico); desde 2019/2020 es el Atlético San Luis de MySQL
    sl = csv_hist[(csv_hist["home_name"] == "Atl. San Luis")]
    assert set(sl.loc[sl["season"] == 2012, "home_id"]) == {ids["Atl. San Luis|2012/2013"]}
    assert set(sl.loc[sl["season"] >= 2019, "home_id"]) == {7}


def test_fase_inferida_tiene_liguillas_completas(csv_hist):
    # 2012–2018: 28 partidos de liguilla por temporada (2 × 14); 2019/2020 sin Clausura 2020 (COVID)
    po = csv_hist.groupby("season")["playoff"].sum()
    assert (po.loc[2012:2018] == 28).all() and po.loc[2019] == 14


def test_marcador_90_minutos_en_finales_con_prorroga(csv_hist):
    # Apertura 2015, vuelta: Pumas 3-0 Tigres a los 90' (4-1 tras la prórroga)
    f = csv_hist[(csv_hist["date"] == "2015-12-13") & (csv_hist["home_name"] == "UNAM Pumas")]
    assert (f["home_goals"].iloc[0], f["away_goals"].iloc[0]) == (3, 0)


def test_historial_del_csv_nunca_incluye_el_mismo_dia_ni_posteriores(csv_hist, monkeypatch):
    """Walk-forward sobre días de una temporada del CSV: cada ajuste ve solo
    partidos de días anteriores, y cambiar los resultados de ese día y de los
    posteriores no cambia ninguna predicción."""
    season = 2018
    days = sorted(csv_hist.loc[csv_hist["season"] == season, "date"].unique())[:6]
    matches = csv_hist[csv_hist["date"] <= days[-1]]

    seen = []
    for cls in (EloModel, DixonColesModel):
        original = cls.fit

        def spy(self, history, *a, _original=original, **kw):
            seen.append((kw.get("as_of"), history))
            return _original(self, history, *a, **kw)

        monkeypatch.setattr(cls, "fit", spy)
    preds = {name: walk_forward(matches, mk(), season) for name, mk in
             (("elo", lambda: EloModel(k=20, newcomer_offset=100)), ("dc", lambda: DixonColesModel(xi=0.002, ridge=10)))}
    monkeypatch.undo()
    assert len(seen) == 2 * len(days)
    for as_of, h in seen:
        assert h["date"].max() < as_of
        later = matches.loc[matches["date"] >= as_of, "fixture_id"]
        assert not h["fixture_id"].isin(later).any()

    for day in days[1:]:
        altered = matches.copy()
        later = altered["date"] >= day
        altered.loc[later, ["home_goals", "away_goals"]] = altered.loc[later, ["away_goals", "home_goals"]].to_numpy() + [4, 0]
        altered.loc[later, "result"] = "H"
        for name, mk in (("elo", lambda: EloModel(k=20, newcomer_offset=100)), ("dc", lambda: DixonColesModel(xi=0.002, ridge=10))):
            a = walk_forward(altered, mk(), season)
            b = preds[name]
            mask = (b["date"] <= day).to_numpy()  # el día alterado y los anteriores
            assert np.allclose(a.loc[mask, ["p_home", "p_draw", "p_away"]], b.loc[mask, ["p_home", "p_draw", "p_away"]], atol=1e-9)


def test_elo_incremental_igual_a_desde_cero(csv_hist):
    days = sorted(csv_hist.loc[csv_hist["season"] == 2017, "date"].unique())[:5]
    inc = EloModel(k=20, newcomer_offset=100, team_home_k=2, use_phase=True)
    for d in days:
        fresh = EloModel(k=20, newcomer_offset=100, team_home_k=2, use_phase=True)
        fit_as_of(inc, csv_hist, d, 2017)
        fit_as_of(fresh, csv_hist, d, 2017)
        assert inc.ratings == pytest.approx(fresh.ratings, abs=1e-9)
        assert inc.team_home == pytest.approx(fresh.team_home, abs=1e-9)


# ------------------------------------------------------------------ con MySQL
@needs_db
def test_sin_partidos_duplicados(allm):
    my, csv = allm[allm["source"] == "mysql"], allm[allm["source"] == "csv"]
    assert csv["season"].max() < my["season"].min()
    assert csv["date"].max() < my["date"].min()
    assert allm["fixture_id"].is_unique
    # ningún partido (local, visitante, fecha) aparece en las dos fuentes
    key = ["home_id", "away_id", "date"]
    assert csv[key].merge(my[key], on=key).empty
    # los ids históricos no existen en MySQL
    assert not set(my["home_id"]) & set(csv.loc[csv["home_id"] >= HISTORICAL_ID_MIN, "home_id"])


@needs_db
def test_fase_inferida_igual_a_round_de_mysql(allm):
    my = add_phase_from_round(allm[allm["source"] == "mysql"].copy())
    assert (infer_playoff(my) == my["playoff"]).all()


@needs_db
def test_servicio_usa_csv_solo_antes_del_dia(allm, monkeypatch):
    """El servicio (HistoryLoader real) ajusta con el CSV solo hasta antes del
    día del partido, también en el primer día de MySQL."""
    my = allm[allm["source"] == "mysql"]
    first_day = my[my["date"] == my["date"].min()]
    targets = [int(first_day["api_fixture_id"].iloc[0]), int(my["api_fixture_id"].iloc[-1])]
    seen = []
    for cls in (EloModel, DixonColesModel):
        original = cls.fit

        def spy(self, history, *a, _original=original, **kw):
            seen.append((kw.get("as_of"), history))
            return _original(self, history, *a, **kw)

        monkeypatch.setattr(cls, "fit", spy)
    v2 = PARAMS_FILE.parent / "params-v2.json"
    params = json.loads(v2.read_text(encoding="utf-8")) if v2.exists() else load_params()
    out = Predictor(params, None, matches_loader=HistoryLoader()).predict(targets)
    monkeypatch.undo()
    assert len(out["predictions"]) == 2 and out["errors"] == []
    assert len(seen) == 4
    for as_of, h in seen:
        csv = h[h["source"] == "csv"]
        assert len(csv) > 3000
        assert csv["date"].max() < as_of and h["date"].max() < as_of
        assert csv["season"].max() < 2022
    for p in out["predictions"]:
        assert p["history"]["csv_matches"] > 3000
