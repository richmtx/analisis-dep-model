"""Pruebas de las ligas europeas y de que Liga MX no cambió. Las que no
necesitan MySQL corren siempre; las demás se omiten si MySQL no está disponible."""
import json
import re
import logging
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from analisis_model.config import PARAMS_EUROPE_FILE
from analisis_model.data import LIGA_MX_API_ID, load_matches, load_teams
from analisis_model.db import get_engine
from analisis_model.market import TEAM_MAP_FILE, current_team_map, load_team_table, team_name_mismatches
from analisis_model.europe import (
    EUROPE_TEAM_MAP_FILE,
    LEAGUES,
    SEASON_DIRS,
    UnmappedTeamError,
    load_europe_team_table,
    load_league,
    load_league_odds,
    map_league_teams,
    team_map_for,
)
from analisis_model.models import BaseRateModel, DixonColesModel, EloModel
from analisis_model.service import LeagueRouter, Predictor, create_app, europe_predictor, load_params_file

GOLDEN = Path(__file__).parent / "data" / "ligamx_golden.json"
EUROPE_PRED = PARAMS_EUROPE_FILE.parent / "europe-predictions-2024.csv"
# Partidos que no son de liga regular en MySQL (promoción y desempate), temporadas 2022–2024.
EXCLUDED = {39: 0, 140: 0, 135: 1, 78: 6, 61: 4}
TOL = 1e-4  # la evaluación arranca Dixon-Coles desde el ajuste del día anterior; el servicio, desde cero


def _db_available() -> bool:
    try:
        with get_engine().connect():
            return True
    except Exception:
        return False


needs_db = pytest.mark.skipif(not _db_available(), reason="MySQL no disponible (revisa .env)")
needs_params = pytest.mark.skipif(not PARAMS_EUROPE_FILE.exists(), reason="Falta reports/params-europe.json")


@pytest.fixture(scope="module")
def eu_params() -> dict:
    return json.loads(PARAMS_EUROPE_FILE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def leagues() -> dict:
    """{liga: (liga regular, excluidos)} de MySQL."""
    return {lid: load_league(lid) for lid in LEAGUES}


# --------------------------------------------------------- mapa de equipos
@pytest.mark.parametrize("lid", list(LEAGUES))
def test_mapa_cubre_todos_los_equipos_de_los_csv(lid):
    table = load_europe_team_table()
    odds = load_league_odds(lid)
    assert set(odds["season"]) == set(SEASON_DIRS)
    mapped = map_league_teams(odds, team_map_for(table, lid), lid)  # lanza si falta un nombre
    assert mapped[["home_id", "away_id"]].notna().all().all()


def test_nombre_sin_mapa_detiene():
    table = load_europe_team_table()
    tm = {k: v for k, v in team_map_for(table, 39).items() if k != "Arsenal"}
    with pytest.raises(UnmappedTeamError, match="Arsenal"):
        map_league_teams(load_league_odds(39), tm, 39)


HERTHA_ID = 104


def _teams_from(table: pd.DataFrame) -> pd.DataFrame:
    """Tabla teams falsa (id, name) con los nombres del mapa."""
    return pd.DataFrame({"id": table["db_team_id"], "name": table["db_name"]})


@pytest.mark.parametrize("which", ["europe", "ligamx"])
def test_nombre_distinto_con_mismo_id_solo_avisa(which, caplog):
    """El backend renombró un equipo (Hertha Berlin → Hertha BSC): el id sigue
    existiendo, así que el mapa se carga, se avisa en el log y la función de
    validación lo devuelve en la lista."""
    if which == "europe":
        path, table = EUROPE_TEAM_MAP_FILE, load_europe_team_table()
        loader = load_europe_team_table
    else:
        path, table = TEAM_MAP_FILE, load_team_table()
        table = table[table["historical"] == 0]
        loader = load_team_table
    teams = _teams_from(table)
    tid = HERTHA_ID if which == "europe" else int(teams["id"].iloc[0])
    old = teams.loc[teams["id"] == tid, "name"].iloc[0]
    teams.loc[teams["id"] == tid, "name"] = "Nombre Nuevo FC"

    with caplog.at_level(logging.WARNING, logger="analisis_model.teams"):
        loaded = loader(path, db_teams=teams)  # no lanza
    assert len(loaded) >= len(table)
    assert any("Nombre Nuevo FC" in r.getMessage() for r in caplog.records)
    mism = team_name_mismatches(table, teams, path)
    assert [(m["db_team_id"], m["map_name"], m["db_name"]) for m in mism] == [(tid, old, "Nombre Nuevo FC")]


@pytest.mark.parametrize("which", ["europe", "ligamx"])
def test_id_inexistente_en_teams_detiene(which):
    if which == "europe":
        path, table, loader = EUROPE_TEAM_MAP_FILE, load_europe_team_table(), load_europe_team_table
    else:
        path, loader = TEAM_MAP_FILE, load_team_table
        table = load_team_table()
        table = table[table["historical"] == 0]
    teams = _teams_from(table)
    gone = int(teams["id"].iloc[0])
    with pytest.raises(ValueError, match="no existen en la tabla teams"):
        loader(path, db_teams=teams[teams["id"] != gone])


@needs_db
@needs_params
def test_servicio_arranca_con_nombre_viejo_en_el_mapa(tmp_path, caplog):
    """Caso real: el mapa dice «Hertha Berlin» y teams dice otra cosa. El
    servicio arranca, avisa en el log, lo lista en /health y la Bundesliga
    conserva su mercado (el mapa se usa por id)."""
    tm = pd.read_csv(EUROPE_TEAM_MAP_FILE)
    db_name = load_teams().set_index("id").loc[HERTHA_ID, "name"]
    tm.loc[tm["db_team_id"] == HERTHA_ID, "db_name"] = "Hertha Berlin"
    assert db_name != "Hertha Berlin"
    stale = tmp_path / "team_map.csv"
    tm.to_csv(stale, index=False)

    with caplog.at_level(logging.WARNING, logger="analisis_model.teams"):
        with TestClient(create_app(europe_team_map_path=stale)) as c:
            health = c.get("/health").json()

    assert any("Hertha Berlin" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    hertha = [m for m in health["team_name_mismatches"] if m["db_team_id"] == HERTHA_ID]
    assert [{k: v for k, v in m.items() if k != "map"} for m in hertha] == [
        {"league": "Bundesliga", "csv_name": "Hertha", "db_team_id": HERTHA_ID,
         "map_name": "Hertha Berlin", "db_name": db_name}]
    assert health["europe"]["market"]["team_name_mismatches"] == hertha
    assert health["europe"]["market"]["leagues"]["78"]["error"] is None
    bundesliga = [l for l in health["supported_leagues"] if l["api_football_id"] == 78][0]
    assert bundesliga["market"] is True


@needs_db
def test_mapas_reales_coinciden_con_teams():
    """Los mapas del repositorio están al día con la tabla teams."""
    teams = load_teams()
    cur = load_team_table()
    assert team_name_mismatches(cur[cur["historical"] == 0], teams, TEAM_MAP_FILE) == []
    assert team_name_mismatches(load_europe_team_table(), teams, EUROPE_TEAM_MAP_FILE) == []


def _eval_seasons(df: pd.DataFrame) -> pd.DataFrame:
    """Solo las temporadas de la evaluación (2022–2024); MySQL ya tiene más."""
    return df[df["season"].isin(SEASON_DIRS)]


@needs_db
def test_mapa_cubre_todos_los_equipos_de_mysql(leagues):
    """En las temporadas de la evaluación (2022–2024), cada liga tiene los
    mismos equipos en MySQL y en sus CSV, y todos están en el mapa. El mapa
    puede tener además ascendidos de temporadas posteriores."""
    table = load_europe_team_table(db_teams=load_teams())  # valida que los ids existan en teams
    for lid, (reg, _) in leagues.items():
        reg = _eval_seasons(reg)
        assert set(reg["season"]) == set(SEASON_DIRS)
        ids = set(reg["home_id"]) | set(reg["away_id"])
        csv_ids = set(map_league_teams(load_league_odds(lid), team_map_for(table, lid), lid)[["home_id", "away_id"]]
                      .stack())
        assert ids == csv_ids, LEAGUES[lid]["name"]  # mismos equipos en MySQL y en los CSV de 2022–2024
        assert ids <= set(table.loc[table["league_api_id"] == lid, "db_team_id"]), LEAGUES[lid]["name"]


@needs_db
@pytest.mark.parametrize("lid", [LIGA_MX_API_ID, *LEAGUES])
def test_mapa_cubre_la_temporada_actual(lid):
    """Cada equipo de la temporada más reciente de MySQL tiene renglón en su
    mapa (data/europe/team_map.csv o, para Liga MX, data/team_map.csv). Detecta
    a tiempo un ascendido que falte: sin renglón, sus partidos no tienen mercado."""
    if lid == LIGA_MX_API_ID:
        matches = load_matches()
        mapped = set(current_team_map(load_team_table()).values())
        name = "Liga MX"
    else:
        matches = load_league(lid)[0]
        mapped = set(team_map_for(load_europe_team_table(), lid).values())
        name = LEAGUES[lid]["name"]
    season = int(matches["season"].max())
    cur = matches[matches["season"] == season]
    teams = {**dict(zip(cur["home_id"], cur["home_name"])), **dict(zip(cur["away_id"], cur["away_name"]))}
    missing = sorted(f"{teams[i]} ({i})" for i in set(teams) - mapped)
    assert not missing, f"{name} {season}: equipos sin renglón en el mapa: {', '.join(missing)}"


# ------------------------------------------------ promoción y desempate
@needs_db
def test_partidos_excluidos_por_ronda(leagues):
    for lid, (reg, excl) in leagues.items():
        reg, excl = _eval_seasons(reg), _eval_seasons(excl)
        assert len(excl) == EXCLUDED[lid], LEAGUES[lid]["name"]
        assert reg["round"].str.match(r"^Regular Season - \d+$").all()
        assert not excl["round"].str.startswith("Regular Season").any()
        assert not reg["fixture_id"].isin(excl["fixture_id"]).any()
        assert not reg["playoff"].any()


@needs_db
@needs_params
@pytest.mark.parametrize("lid", [78, 61, 135])
def test_promocion_y_desempate_no_entran_al_entrenamiento(leagues, eu_params, monkeypatch, lid):
    """El historial que reciben Elo y Dixon-Coles (servicio) no trae ningún
    partido excluido, aunque se pida un partido posterior a todos ellos; y
    pedir un partido de promoción/desempate da unsupported_competition."""
    reg, excl = leagues[lid]
    target = reg.sort_values("kickoff_utc").tail(1)  # último partido de 2024/25
    assert (excl["date"] < target["date"].iloc[0]).any()  # hay excluidos anteriores que podrían colarse
    seen = []
    for cls in (EloModel, DixonColesModel):
        original = cls.fit

        def spy(self, history, *a, _original=original, **kw):
            seen.append(history)
            return _original(self, history, *a, **kw)

        monkeypatch.setattr(cls, "fit", spy)
    p = europe_predictor(lid, eu_params, None)
    out = p.predict([int(target["api_fixture_id"].iloc[0])])
    monkeypatch.undo()
    assert out["errors"] == [] and len(seen) == 2
    for h in seen:
        assert not h["fixture_id"].isin(excl["fixture_id"]).any()
        assert h["round"].str.match(r"^Regular Season - \d+$").all()
    out = p.predict([int(i) for i in excl["api_fixture_id"]])
    assert out["predictions"] == []
    assert {e["code"] for e in out["errors"]} == {"unsupported_competition"}


@needs_db
def test_evaluacion_excluye_promocion(leagues):
    """walk_forward sobre el historial de liga regular no predice partidos excluidos."""
    from analisis_model.evaluation import walk_forward

    reg, excl = leagues[78]
    pred = walk_forward(reg[reg["season"] <= 2023], BaseRateModel(), 2023)
    assert len(pred) == 306 and not pred["fixture_id"].isin(excl["fixture_id"]).any()


# ------------------------------------------------ sin partidos del mismo día
@needs_db
@needs_params
@pytest.mark.parametrize("lid", list(LEAGUES))
def test_nunca_usa_partidos_del_mismo_dia_ni_posteriores(leagues, eu_params, monkeypatch, lid):
    hist = leagues[lid][0]
    s = hist[hist["season"] == 2024]
    date = s["date"].value_counts().idxmax()  # el día de 2024/25 con más partidos
    day = s[s["date"] == date]
    targets = [int(i) for i in day["api_fixture_id"]]

    seen = []
    for cls in (EloModel, DixonColesModel):
        original = cls.fit

        def spy(self, history, *a, _original=original, **kw):
            seen.append(history)
            return _original(self, history, *a, **kw)

        monkeypatch.setattr(cls, "fit", spy)
    base = europe_predictor(lid, eu_params, None, matches_loader=lambda: hist).predict(targets)
    monkeypatch.undo()
    assert base["errors"] == [] and len(base["predictions"]) == len(day) > 1
    assert len(seen) == 2  # mismo día: un solo ajuste
    for h in seen:
        assert h["date"].max() < date
        assert not h["fixture_id"].isin(hist.loc[hist["date"] >= date, "fixture_id"]).any()
        assert set(h["fixture_id"]) <= set(hist["fixture_id"])  # solo partidos de esta liga

    # cambiar los resultados de ese día y de todos los posteriores no cambia nada
    altered = hist.copy()
    later = altered["date"] >= date
    altered.loc[later, ["home_goals", "away_goals"]] = altered.loc[later, ["away_goals", "home_goals"]].to_numpy() + [3, 0]
    altered.loc[later, "result"] = "H"
    other = europe_predictor(lid, eu_params, None, matches_loader=lambda: altered).predict(targets)
    for a, b in zip(base["predictions"], other["predictions"]):
        for key in ("elo", "dixon_coles"):
            for o in ("home", "draw", "away"):
                assert a[key][o] == b[key][o]


@needs_db
@needs_params
def test_otra_liga_no_influye(leagues, eu_params):
    """Agregar partidos de otra liga al cargador de una liga no es lo que hace
    el servicio: cada predictor lee solo su liga."""
    p = europe_predictor(39, eu_params, None)
    m = p.matches_loader()
    assert set(m["competition_api_id"]) == {39}


# ----------------------------------------------- servicio y evaluación
@needs_db
@needs_params
@pytest.mark.skipif(not EUROPE_PRED.exists(), reason="Falta reports/europe-predictions-2024.csv (run_europe.py final)")
def test_servicio_coincide_con_la_evaluacion(eu_params):
    pred = pd.read_csv(EUROPE_PRED)
    with TestClient(create_app()) as c:
        for lid in LEAGUES:
            g = pred[pred["league"] == lid].sort_values("date")
            picks = g.iloc[[0, len(g) // 2, len(g) - 1]]
            # api_fixture_id: se busca en MySQL
            reg = load_league(lid)[0].set_index("fixture_id")
            ids = [int(reg.loc[f, "api_fixture_id"]) for f in picks["fixture_id"]]
            body = c.post("/predictions", json={"fixture_ids": ids}).json()
            assert body["errors"] == []
            for (_, r), p in zip(picks.iterrows(), body["predictions"]):
                assert p["model_version"] == eu_params["model_versions"][str(lid)]
                assert p["model_version"].startswith(f"eu{lid}-")
                for model, key in (("Elo", "elo"), ("Dixon-Coles", "dixon_coles")):
                    for c_, o in (("p_home", "home"), ("p_draw", "draw"), ("p_away", "away")):
                        assert p[key][o] == pytest.approx(r[f"{model}|{c_}"], abs=TOL)
                assert p["market"]["source"] == "pinnacle_closing"
                assert p["market"]["home"] == pytest.approx(r["pin_home"])
                assert p["history"]["csv_matches"] == 0


@needs_db
@needs_params
def test_health_lista_las_ligas():
    with TestClient(create_app()) as c:
        body = c.get("/health").json()
    ids = [x["api_football_id"] for x in body["supported_leagues"]]
    assert ids == [262, 39, 140, 135, 78, 61]
    versions = [x["model_version"] for x in body["supported_leagues"]]
    assert len(set(versions)) == 6 and all(len(v) <= 100 for v in versions)
    assert all(x["market"] for x in body["supported_leagues"])
    assert body["europe"]["params_loaded"] is True


def test_otras_ligas_siguen_sin_soporte():
    """Un partido de otra competición (p. ej. Champions League, 2) responde
    unsupported_competition; ni siquiera se lee el historial."""
    fake = pd.DataFrame([{
        "api_fixture_id": 555, "competition_api_id": 2, "round": "Group Stage - 1",
    }])

    class Boom:
        version = "x"

        def predict_found(self, *_):
            raise AssertionError("no debía llamarse")

    router = LeagueRouter({262: Boom(), 39: Boom()}, fixtures_loader=lambda ids: fake, version="v")
    out = router.predict([555, 777])
    assert out["predictions"] == []
    assert [(e["fixture_id"], e["code"]) for e in out["errors"]] == [(555, "unsupported_competition"),
                                                                      (777, "not_found")]
    assert "Premier League (39)" in out["errors"][0]["message"]


# ------------------------------------------------------- Liga MX no cambia
@needs_db
@pytest.mark.skipif(not GOLDEN.exists(), reason="Falta tests/data/ligamx_golden.json")
def test_liga_mx_no_cambia():
    """Respuesta de Liga MX igual a la que daba el servicio antes de agregar las
    ligas europeas (tests/data/ligamx_golden.json): mismos model_version,
    campos y probabilidades."""
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    with TestClient(create_app()) as c:
        body = c.post("/predictions", json={"fixture_ids": golden["fixture_ids"]}).json()
        health = c.get("/health").json()
    assert body["model_version"] == golden["model_version"]
    assert health["model_version"] == golden["health_model_version"]
    assert body["errors"] == golden["response"]["errors"] == []

    # response_schema_version 2: campos nuevos y opcionales dentro de dixon_coles;
    # 3: extra_markets (mercados adicionales aprobados) en cada predicción
    assert body["response_schema_version"] == 3
    new_dc = {"score_matrix", "totals", "team_totals", "double_chance", "clean_sheet", "margin"}

    def same(a, b, path=""):
        if isinstance(a, dict):
            extra = set(a) - set(b)
            allowed = (path.endswith(".dixon_coles") and extra == new_dc) or (
                re.fullmatch(r"\[\d+\]", path) is not None and extra <= {"extra_markets"})
            assert set(b) <= set(a) and (not extra or allowed), path
            for k in b:
                same(a[k], b[k], f"{path}.{k}")
        elif isinstance(a, list):
            assert len(a) == len(b), path
            for i, (x, y) in enumerate(zip(a, b)):
                same(x, y, f"{path}[{i}]")
        elif isinstance(a, float):
            assert a == pytest.approx(b, abs=1e-12), path
        else:
            assert a == b, path

    same(body["predictions"], golden["response"]["predictions"])


@needs_db
def test_liga_mx_predictor_por_defecto_igual():
    """El Predictor de Liga MX conserva sus reglas: competición 262, mínimo de
    partidos por equipo y versión de reports/params.json."""
    from analisis_model.config import MIN_TEAM_MATCHES, model_version

    params = load_params_file()
    p = Predictor(params, None)
    assert p.competition_api_id == 262 and p.min_team_matches == MIN_TEAM_MATCHES and not p.regular_only
    assert p.version == model_version(params)
