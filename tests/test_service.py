"""Pruebas del servicio de predicciones. Leen MySQL (solo lectura) y
reports/predictions-2024.csv; se omiten si alguno no está disponible."""
import logging

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from analisis_model.config import PARAMS_FILE
from analisis_model.data import load_matches
from analisis_model.db import get_engine
from analisis_model.market import TEAM_MAP_FILE, load_team_map
from analisis_model.models import DixonColesModel, EloModel
from analisis_model.service import Predictor, create_app, load_params_file

PRED_FILE = PARAMS_FILE.parent / "predictions-2024.csv"
FINAL_2025 = 1375861  # Toluca - América, final del Clausura 2025
# El backtest arranca cada ajuste desde el del día anterior y el servicio desde
# cero; el optimizador converge al mismo punto con diferencias < 1e-4
# (0.01 puntos porcentuales).
TOL = 1e-4


def _db_available() -> bool:
    try:
        with get_engine().connect():
            return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _db_available(), reason="MySQL no disponible (revisa .env)")


@pytest.fixture(scope="module")
def matches() -> pd.DataFrame:
    return load_matches()


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app()) as c:
        yield c


def _busiest_day(matches: pd.DataFrame, season: int = 2024) -> pd.DataFrame:
    """Partidos del día de `season` con más partidos (para probar el corte del mismo día)."""
    s = matches[matches["season"] == season]
    day = s["date"].value_counts().idxmax()
    return s[s["date"] == day]


@pytest.mark.skipif(not PRED_FILE.exists(), reason="Falta reports/predictions-2024.csv (corre run_backtest.py)")
def test_probabilidades_coinciden_con_backtest(client, matches):
    s = matches[matches["season"] == 2024].sort_values("kickoff_utc")
    # primer partido de la temporada, uno de mitad y la final
    picks = s.iloc[[0, len(s) // 2]]
    picks = pd.concat([picks, s[s["api_fixture_id"] == FINAL_2025]])
    assert len(picks) == 3

    r = client.post("/predictions", json={"fixture_ids": picks["api_fixture_id"].tolist()})
    assert r.status_code == 200
    body = r.json()
    assert body["errors"] == []
    got = {p["fixture_id"]: p for p in body["predictions"]}

    pred = pd.read_csv(PRED_FILE)
    for m in picks.itertuples():
        p = got[int(m.api_fixture_id)]
        for model, key in (("Elo", "elo"), ("Dixon-Coles", "dixon_coles")):
            row = pred[(pred["model"] == model) & (pred["fixture_id"] == m.fixture_id)].iloc[0]
            assert p[key]["home"] == pytest.approx(row["p_home"], abs=TOL)
            assert p[key]["draw"] == pytest.approx(row["p_draw"], abs=TOL)
            assert p[key]["away"] == pytest.approx(row["p_away"], abs=TOL)
        assert p["intervals"] is None
        assert len(p["dixon_coles"]["top_scores"]) == 4


def test_nunca_usa_partidos_del_mismo_dia_ni_posteriores(matches, monkeypatch):
    day = _busiest_day(matches)
    date = day["date"].iloc[0]
    target = int(day["api_fixture_id"].iloc[0])

    # 1) Espía: el historial que recibe cada modelo termina antes del día.
    seen = []
    for cls in (EloModel, DixonColesModel):
        original = cls.fit

        def spy(self, history, *a, _original=original, **kw):
            seen.append(history)
            return _original(self, history, *a, **kw)

        monkeypatch.setattr(cls, "fit", spy)
    params = load_params_file()
    base = Predictor(params, None, matches_loader=lambda: matches).predict([target])
    monkeypatch.undo()
    assert len(seen) == 2
    for h in seen:
        assert h["date"].max() < date
        assert not h["fixture_id"].isin(matches.loc[matches["date"] >= date, "fixture_id"]).any()

    # 2) Cambiar los resultados de ese día y de todos los posteriores no cambia nada.
    altered = matches.copy()
    later = altered["date"] >= date
    altered.loc[later, ["home_goals", "away_goals"]] = altered.loc[later, ["away_goals", "home_goals"]].to_numpy() + [3, 0]
    altered.loc[later, "result"] = "H"
    other = Predictor(params, None, matches_loader=lambda: altered).predict([target])
    a, b = base["predictions"][0], other["predictions"][0]
    for key in ("elo", "dixon_coles"):
        for o in ("home", "draw", "away"):
            assert a[key][o] == b[key][o]


def test_mismo_dia_ajusta_una_sola_vez(matches):
    day = _busiest_day(matches)
    p = Predictor(load_params_file(), None, matches_loader=lambda: matches)
    out = p.predict(day["api_fixture_id"].tolist())
    assert len(out["predictions"]) == len(day) > 1
    assert len(p._cache) == 1


def test_id_inexistente_va_a_errors(client):
    r = client.post("/predictions", json={"fixture_ids": [999999999, FINAL_2025]})
    assert r.status_code == 200
    body = r.json()
    assert [e["fixture_id"] for e in body["errors"]] == [999999999]
    assert body["errors"][0]["code"] == "not_found"
    assert [p["fixture_id"] for p in body["predictions"]] == [FINAL_2025]


def test_maximo_50_ids(client):
    r = client.post("/predictions", json={"fixture_ids": list(range(1, 52))})
    assert r.status_code == 422


def test_health(client):
    body = client.get("/health").json()
    assert body["database"]["ok"] is True
    assert body["params"]["loaded"] is True
    assert body["model_version"]


def test_equipo_sin_mapa_se_ignora_y_da_market_null(matches, tmp_path, caplog):
    """Sin Toluca en el mapa el servicio arranca igual, avisa en el log, lo
    muestra en /health y sus partidos devuelven market: null."""
    tm = pd.read_csv(TEAM_MAP_FILE)
    partial = tmp_path / "team_map.csv"
    tm[tm["csv_name"] != "Toluca"].to_csv(partial, index=False)

    toluca_id = int(tm.loc[tm["csv_name"] == "Toluca", "db_team_id"].iloc[0])
    s = matches[matches["season"] == 2024]
    sin_toluca = int(s[(s["home_id"] != toluca_id) & (s["away_id"] != toluca_id)]["api_fixture_id"].iloc[-1])

    with caplog.at_level(logging.WARNING, logger="analisis_model.service"):
        with TestClient(create_app(team_map_path=partial)) as c:
            health = c.get("/health").json()
            body = c.post("/predictions", json={"fixture_ids": [FINAL_2025, sin_toluca]}).json()

    assert any("Toluca" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    assert "Toluca" in health["market"]["unmapped_teams"]
    assert health["market"]["ignored_rows_unmapped_team"] > 0
    assert body["errors"] == []
    got = {p["fixture_id"]: p for p in body["predictions"]}
    assert got[FINAL_2025]["market"] is None
    assert got[FINAL_2025]["elo"]["home"] > 0  # el resto de la predicción sigue igual
    assert got[sin_toluca]["market"] is not None


def test_compare_market_se_detiene_si_falta_un_equipo():
    import compare_market

    csv = compare_market.load_csv()
    team_map = {k: v for k, v in load_team_map().items() if k != "Toluca"}
    with pytest.raises(SystemExit):
        compare_market.pair_matches(csv, pd.DataFrame(), team_map)
