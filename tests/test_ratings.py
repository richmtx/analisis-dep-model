"""Pruebas de GET /ratings y GET /ratings/history. Leen MySQL (solo lectura); se
omiten si no está disponible, salvo las de validación de parámetros."""
import math

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from analisis_model.data import history_before, load_competition_fixtures, load_teams
from analisis_model.db import get_engine
from analisis_model.europe import LEAGUES, REGULAR_ROUND
from analisis_model.service import create_app, fit_day

LEAGUE_IDS = (262, *LEAGUES)


def _db_available() -> bool:
    try:
        with get_engine().connect():
            return True
    except Exception:
        return False


needs_db = pytest.mark.skipif(not _db_available(), reason="MySQL no disponible (revisa .env)")


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app(precompute_ratings=False)) as c:
        yield c


# ------------------------------------------------------------- validación
def test_bad_params(client):
    assert client.get("/ratings", params={"league": 999}).status_code == 404
    assert client.get("/ratings", params={"league": 262, "date": "06/12/2026"}).status_code == 422
    assert client.get("/ratings/history", params={"league": 262, "team": "abc"}).status_code == 422
    assert client.get("/ratings/history", params={"league": 262, "team": "1,2,3"}).status_code == 422


# ------------------------------------------------- equipos de cada liga
@needs_db
@pytest.mark.parametrize("league", LEAGUE_IDS)
def test_all_season_teams_with_db_ids(client, league):
    r = client.get("/ratings", params={"league": league})
    assert r.status_code == 200
    body = r.json()
    season = body["league"]["season"]
    fx = load_competition_fixtures(league)
    fx = fx[fx["season"] == season]
    if league != 262:
        fx = fx[fx["round"].astype(str).str.match(REGULAR_ROUND)]
    expected = set(fx["home_id"]) | set(fx["away_id"])
    teams = body["teams"]
    assert {t["db_id"] for t in teams} == expected
    assert body["n_teams"] == len(teams) == len(expected)
    api = load_teams().set_index("id")["api_football_id"]
    for t in teams:
        assert t["team_id"] == int(api[t["db_id"]])  # id de API-Football, como /predictions
        assert set(t["ranks"]) == {"elo", "attack", "defense", "xg_for_home", "xg_against_home", "xg_for_away",
                                   "xg_against_away"}
        for rank in t["ranks"].values():
            assert 1 <= rank <= len(teams)
        x = t["expected_goals"]
        assert x["home"]["for"] > x["away"]["for"] and x["home"]["against"] < x["away"]["against"]
    best_attack = max(teams, key=lambda t: t["attack"])
    assert best_attack["ranks"]["attack"] == 1
    assert min(teams, key=lambda t: t["defense"])["ranks"]["defense"] == 1
    lg = body["league"]
    assert lg["home_advantage"]["single_for_league"] is True
    assert lg["model_version"] and lg["cutoff_date"] and body["definitions"]["elo"]["text"]


# ------------------------------------------------ igual que /predictions
def _match_day(league: int) -> tuple[pd.Timestamp, list[int]]:
    """Un día con partidos de la temporada (el primero desde hoy; si no hay,
    el último jugado)."""
    fx = load_competition_fixtures(league)
    if league != 262:
        fx = fx[fx["round"].astype(str).str.match(REGULAR_ROUND)]
    today = pd.Timestamp.now(tz="America/Mexico_City").tz_localize(None).normalize()
    future = fx[fx["date"] >= today]
    day = future["date"].min() if len(future) else fx["date"].max()
    return day, fx.loc[fx["date"] == day, "api_fixture_id"].astype(int).tolist()


@needs_db
@pytest.mark.parametrize("league", LEAGUE_IDS)
def test_same_as_predictions(client, league):
    day, ids = _match_day(league)
    body = client.get("/ratings", params={"league": league, "date": day.strftime("%Y-%m-%d")}).json()
    by_db = {t["db_id"]: t for t in body["teams"]}
    dc = body["league"]["dixon_coles"]
    pred = client.post("/predictions", json={"fixture_ids": ids[:50]}).json()
    assert pred["predictions"], pred["errors"]
    for p in pred["predictions"]:
        h, a = by_db[p["home_team"]["id"]], by_db[p["away_team"]["id"]]
        assert h["team_id"] == p["home_team"]["api_football_id"]
        lam = math.exp(dc["mu"] + dc["home"] + h["attack"] + a["defense"])
        nu = math.exp(dc["mu"] + a["attack"] + h["defense"])
        assert lam == pytest.approx(p["dixon_coles"]["expected_goals"]["home"], rel=1e-12)
        assert nu == pytest.approx(p["dixon_coles"]["expected_goals"]["away"], rel=1e-12)
        assert p["model_version"] == body["league"]["model_version"]
    # Elo: el mismo ajuste que /predictions usó para ese día
    predictor = client.app.state.predictors[league]
    fitted = predictor.fitted_for(predictor.matches_loader(), day, body["league"]["season"])
    for t in body["teams"]:
        assert t["elo"] == fitted.elo._rating_for(t["db_id"])


# --------------------------------------------- historia sin datos futuros
@needs_db
@pytest.mark.parametrize("league", (262, 39))
def test_history_point_uses_only_past(client, league):
    svc = client.app.state.ratings
    season, teams, points = svc._points(league)
    assert len(points) >= 3
    pt = points[len(points) // 2]
    d = pt["date"]
    assert pd.Timestamp(pt["league"]["last_match_date"]) < d
    p = client.app.state.predictors[league]
    matches = p.matches_loader()
    # Cambiar todo lo que pasó desde el día D (marcadores al revés y un partido
    # inventado) no debe mover el punto de la fecha D.
    future = matches["date"] >= d
    assert future.any()
    fake = matches.copy()
    fake.loc[future, ["home_goals", "away_goals"]] = fake.loc[future, ["away_goals", "home_goals"]].to_numpy() + 3
    extra = fake[future].iloc[[0]].assign(fixture_id=-999, home_goals=9, away_goals=0)
    fake = pd.concat([fake, extra], ignore_index=True)
    again = svc._table(fit_day(p.params, fake, d, season), history_before(fake, d), teams, season, p)
    for a, b in zip(pt["teams"], again["teams"]):
        assert a["team_id"] == b["team_id"]
        assert a["elo"] == b["elo"]
        assert a["attack"] == pytest.approx(b["attack"], abs=1e-12)
        assert a["defense"] == pytest.approx(b["defense"], abs=1e-12)
    # y con los futuros sí cambia el último punto (la prueba no es trivial)
    last = points[-1]
    moved = svc._table(fit_day(p.params, fake, last["date"], season), history_before(fake, last["date"]), teams,
                       season, p)
    assert any(x["elo"] != y["elo"] for x, y in zip(last["teams"], moved["teams"])) or d == last["date"]


@needs_db
def test_history_endpoint(client):
    teams = client.get("/ratings", params={"league": 262}).json()["teams"]
    ids = [teams[0]["team_id"], teams[1]["team_id"]]
    r = client.get("/ratings/history", params={"league": 262, "team": f"{ids[0]},{ids[1]}"})
    assert r.status_code == 200
    body = r.json()
    assert [t["team_id"] for t in body["teams"]] == ids
    dates = [p["date"] for p in body["teams"][0]["points"]]
    assert dates == sorted(dates) and len(dates) == body["league"]["n_points"]
    for t in body["teams"]:
        for pnt in t["points"]:
            if pnt["last_match_date"] is not None:
                assert pnt["last_match_date"] < pnt["date"]
    # el último punto es /ratings de hoy
    today = {t["team_id"]: t for t in teams}
    for t in body["teams"]:
        assert t["points"][-1]["elo"] == today[t["team_id"]]["elo"]
        assert t["points"][-1]["attack"] == today[t["team_id"]]["attack"]
    assert client.get("/ratings/history", params={"league": 262, "team": "123456789"}).status_code == 404
