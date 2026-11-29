"""Pruebas del servicio de predicciones. Leen MySQL (solo lectura), data/MEX.csv y
reports/predictions-2024.csv; se omiten si MySQL o el CSV de predicciones no
están disponibles. predictions-2024.csv lo escribe `run_evaluation.py final`."""
import json
import logging

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from analisis_model.config import PARAMS_FILE, model_version
from analisis_model.db import get_engine
from analisis_model.history import load_all_matches
from analisis_model.market import TEAM_MAP_FILE, load_team_map
from analisis_model.models import DixonColesModel, EloModel
from analisis_model.service import Predictor, create_app, load_params_file

PRED_FILE = PARAMS_FILE.parent / "predictions-2024.csv"
FINAL_2025 = 1375861  # Toluca - América, final del Clausura 2025
# El backtest arranca cada ajuste desde el del día anterior y el servicio desde
# cero; el optimizador converge al mismo punto con diferencias < 1e-4
# (0.01 puntos porcentuales).
TOL = 1e-4
# En la versión 2 el logit de Elo tiene 5 parámetros (con liguilla) y el mismo
# efecto llega a 1.4e-4 (0.014 puntos porcentuales).
TOL_V2 = 3e-4


def _db_available() -> bool:
    try:
        with get_engine().connect():
            return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _db_available(), reason="MySQL no disponible (revisa .env)")


@pytest.fixture(scope="module")
def matches() -> pd.DataFrame:
    return load_all_matches()


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app()) as c:
        yield c


def _busiest_day(matches: pd.DataFrame, season: int = 2024) -> pd.DataFrame:
    """Partidos del día de `season` con más partidos (para probar el corte del mismo día)."""
    s = matches[matches["season"] == season]
    day = s["date"].value_counts().idxmax()
    return s[s["date"] == day]


V2_FILE = PARAMS_FILE.parent / "params-v2.json"


def _picks(matches: pd.DataFrame) -> pd.DataFrame:
    """Primer partido de 2024, uno de mitad de temporada y la final."""
    s = matches[(matches["season"] == 2024) & (matches["source"] == "mysql")].sort_values("kickoff_utc")
    picks = pd.concat([s.iloc[[0, len(s) // 2]], s[s["api_fixture_id"] == FINAL_2025]])
    assert len(picks) == 3
    return picks


def _check_against(pred: pd.DataFrame, picks: pd.DataFrame, got: dict, pairs, tol: float = TOL) -> None:
    for m in picks.itertuples():
        p = got[int(m.api_fixture_id)]
        for model, key in pairs:
            row = pred[(pred["model"] == model) & (pred["fixture_id"] == m.fixture_id)].iloc[0]
            assert p[key]["home"] == pytest.approx(row["p_home"], abs=tol)
            assert p[key]["draw"] == pytest.approx(row["p_draw"], abs=tol)
            assert p[key]["away"] == pytest.approx(row["p_away"], abs=tol)
        assert p["intervals"] is None
        assert len(p["dixon_coles"]["top_scores"]) == 4


@pytest.mark.skipif(not PRED_FILE.exists(), reason="Falta reports/predictions-2024.csv (corre run_evaluation.py final)")
def test_probabilidades_coinciden_con_backtest(client, matches):
    """El servicio (reports/params.json) da lo mismo que la evaluación de 2024."""
    picks = _picks(matches)
    r = client.post("/predictions", json={"fixture_ids": picks["api_fixture_id"].tolist()})
    assert r.status_code == 200
    body = r.json()
    assert body["errors"] == []
    params = load_params_file()
    assert body["model_version"] == model_version(params)
    got = {p["fixture_id"]: p for p in body["predictions"]}
    if params.get("version") == 2:
        pairs = (("Elo", "elo"), ("Dixon-Coles", "dixon_coles"), ("Principal", "main"))
        tol = TOL_V2
    else:  # versión 1: solo MySQL, como antes
        pairs = (("Elo v1", "elo"), ("Dixon-Coles v1", "dixon_coles"))
        tol = TOL
        assert all("main" not in p and p["history"]["csv_matches"] == 0 for p in got.values())
    _check_against(pd.read_csv(PRED_FILE), picks, got, pairs, tol)


@pytest.mark.skipif(not (PRED_FILE.exists() and V2_FILE.exists()), reason="Falta params-v2.json o predictions-2024.csv")
def test_version_2_coincide_con_la_evaluacion_final(matches):
    """Con reports/params-v2.json el servicio usa MySQL + CSV, agrega `main` y da
    lo mismo que `run_evaluation.py final` (Elo, Dixon-Coles y Principal)."""
    params = json.loads(V2_FILE.read_text(encoding="utf-8"))
    picks = _picks(matches)
    out = Predictor(params, None).predict(picks["api_fixture_id"].tolist())
    assert out["errors"] == [] and out["model_version"] == params["model_version"]
    got = {p["fixture_id"]: p for p in out["predictions"]}
    _check_against(pd.read_csv(PRED_FILE), picks, got,
                   (("Elo", "elo"), ("Dixon-Coles", "dixon_coles"), ("Principal", "main")), TOL_V2)
    for p in got.values():
        assert p["history"]["csv_matches"] > 3000
        assert p["main"]["model"] == params["main"]["model"]
    assert got[FINAL_2025]["main"]["playoff"] is True  # la final es de liguilla


NEW_DC_FIELDS = {"score_matrix", "totals", "team_totals", "double_chance", "clean_sheet", "margin"}


def test_forma_de_la_respuesta_no_cambia(client):
    """Los campos que lee el backend (model-service.types.ts) siguen iguales;
    `main`, `history.csv_matches`, `response_schema_version`, los campos
    nuevos de `dixon_coles` y `extra_markets` son nuevos y opcionales."""
    body = client.post("/predictions", json={"fixture_ids": [FINAL_2025]}).json()
    assert set(body) == {"model_version", "response_schema_version", "predictions", "errors"}
    assert body["response_schema_version"] == 3
    p = body["predictions"][0]
    assert {"fixture_id", "kickoff_at", "status", "home_team", "away_team", "model_version", "history", "elo",
            "dixon_coles", "market", "intervals"} <= set(p)
    assert set(p) - {"fixture_id", "kickoff_at", "status", "home_team", "away_team", "model_version", "history",
                     "elo", "dixon_coles", "market", "intervals"} <= {"main", "extra_markets"}
    assert set(p["elo"]) == {"home", "draw", "away"}
    old_dc = {"home", "draw", "away", "expected_goals", "over_2_5", "btts", "top_scores"}
    assert old_dc <= set(p["dixon_coles"])
    assert set(p["dixon_coles"]) - old_dc == NEW_DC_FIELDS  # nuevos y opcionales (response_schema_version 2)
    assert set(p["dixon_coles"]["expected_goals"]) == {"home", "away"}
    assert all(set(s) == {"home", "away", "probability"} for s in p["dixon_coles"]["top_scores"])
    assert set(p["history"]) == {"cutoff_date", "matches", "last_match_date", "csv_matches"}
    assert set(p["market"]) == {"source", "home", "draw", "away", "margin", "odds"}
    assert len(p["model_version"]) <= 100
    if "main" in p:
        assert p["main"]["home"] + p["main"]["draw"] + p["main"]["away"] == pytest.approx(1)


@pytest.mark.parametrize("version", [1, 2])
def test_nunca_usa_partidos_del_mismo_dia_ni_posteriores(matches, monkeypatch, version):
    if version == 2 and not V2_FILE.exists():
        pytest.skip("Falta reports/params-v2.json")
    params = load_params_file() if version == 1 else json.loads(V2_FILE.read_text(encoding="utf-8"))
    hist = matches if version == 2 else matches[matches["source"] == "mysql"]
    day = _busiest_day(hist)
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
    base = Predictor(params, None, matches_loader=lambda: hist).predict([target])
    monkeypatch.undo()
    assert len(seen) == 2
    for h in seen:
        assert h["date"].max() < date
        assert not h["fixture_id"].isin(hist.loc[hist["date"] >= date, "fixture_id"]).any()

    # 2) Cambiar los resultados de ese día y de todos los posteriores no cambia nada.
    altered = hist.copy()
    later = altered["date"] >= date
    altered.loc[later, ["home_goals", "away_goals"]] = altered.loc[later, ["away_goals", "home_goals"]].to_numpy() + [3, 0]
    altered.loc[later, "result"] = "H"
    other = Predictor(params, None, matches_loader=lambda: altered).predict([target])
    a, b = base["predictions"][0], other["predictions"][0]
    for key in ("elo", "dixon_coles", "main"):
        if key in a:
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


def test_analisis_completo_coherente(client, matches):
    """Los campos nuevos de dixon_coles salen de la misma matriz: coinciden con
    home/draw/away, over_2_5 y btts que ya existían, y la cuadrícula + other suma 1."""
    picks = _picks(matches)
    body = client.post("/predictions", json={"fixture_ids": picks["api_fixture_id"].tolist()}).json()
    assert body["errors"] == [] and len(body["predictions"]) == 3
    for p in body["predictions"]:
        dc = p["dixon_coles"]
        grid = dc["score_matrix"]["probabilities"]
        assert len(grid) == 6 and all(len(r) == 6 for r in grid)
        cells = [(i, j, grid[i][j]) for i in range(6) for j in range(6)]
        assert sum(v for *_, v in cells) + dc["score_matrix"]["other"] == pytest.approx(1, abs=1e-12)
        # la cuadrícula llega a 5 goles; lo demás está en other
        assert sum(v for i, j, v in cells if i > j) == pytest.approx(dc["home"], abs=dc["score_matrix"]["other"] + 1e-12)
        assert dc["totals"]["over_2_5"] == pytest.approx(dc["over_2_5"], abs=1e-12)
        assert dc["margin"]["draw"] == pytest.approx(dc["draw"], abs=1e-12)
        assert dc["double_chance"]["home_or_draw"] == pytest.approx(dc["home"] + dc["draw"], abs=1e-12)
        assert dc["clean_sheet"]["home"] == pytest.approx(dc["team_totals"]["away"]["0"], abs=1e-12)
        assert p["elo"].keys() == {"home", "draw", "away"}
