"""Pruebas de la página «Escenarios» (simulación de temporada, escenarios y
partido hipotético). Las de lógica usan una liga sintética; las marcadas
needs_db leen MySQL (solo lectura) y se omiten si no está disponible."""
import json
import time
from itertools import permutations

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from analisis_model.config import PARAMS_EUROPE_FILE
from analisis_model.data import load_competition_fixtures, load_standings
from analisis_model.db import get_engine
from analisis_model.europe import LEAGUES, REGULAR_ROUND, load_league
from analisis_model.models import DixonColesModel, EloModel
from analisis_model.scenarios import (
    Playoff,
    apply_playoffs,
    as_of_cut,
    backtest_point,
    build_setup,
    compare_with_stored,
    current_table,
    cut_date,
    dc_neutral,
    elo_neutral,
    load_zones,
    playoff_probabilities,
    position_probabilities,
    rank_positions,
    simulate,
    summarize,
)
from analisis_model.service import create_app


def _db_available() -> bool:
    try:
        with get_engine().connect():
            return True
    except Exception:
        return False


needs_db = pytest.mark.skipif(not _db_available(), reason="MySQL no disponible (revisa .env)")
PL_CRITERIA = ["points", "goal_difference", "goals_for", "h2h_points", "h2h_away_goals"]
LALIGA_CRITERIA = ["points", "h2h_points", "h2h_goal_difference", "goal_difference", "goals_for"]
N = 2000  # simulaciones en las pruebas sintéticas


# ------------------------------------------------------------ liga sintética
def synthetic_league(n_teams: int = 6, played_rounds: int = 6, seed: int = 1) -> tuple[pd.DataFrame, DixonColesModel]:
    """Doble vuelta entre n_teams equipos; las primeras `played_rounds`
    jornadas jugadas con marcadores al azar. Dixon-Coles ajustado con ellas."""
    rng = np.random.default_rng(seed)
    teams = list(range(1, n_teams + 1))
    pairs = list(permutations(teams, 2))
    rng.shuffle(pairs)
    per_round = n_teams // 2
    rows = []
    start = pd.Timestamp("2026-08-01")
    for k, (h, a) in enumerate(pairs):
        rnd = k // per_round + 1
        date = start + pd.Timedelta(days=7 * (rnd - 1))
        played = rnd <= played_rounds
        rows.append({
            "api_fixture_id": 1000 + k, "round": f"Regular Season - {rnd}", "season": 2026, "date": date,
            "kickoff_utc": pd.Timestamp(date, tz="UTC") + pd.Timedelta(hours=k % per_round),
            "status": "FT" if played else "NS",
            "home_id": h, "home_api_id": 100 + h, "home_name": f"Equipo {h}",
            "away_id": a, "away_api_id": 100 + a, "away_name": f"Equipo {a}",
            "home_goals": float(rng.poisson(1.5)) if played else np.nan,
            "away_goals": float(rng.poisson(1.1)) if played else np.nan,
        })
    fx = pd.DataFrame(rows)
    hist = fx[fx["status"] == "FT"].assign(home_goals=lambda d: d["home_goals"].astype(int),
                                           away_goals=lambda d: d["away_goals"].astype(int))
    dc = DixonColesModel(xi=0.003, ridge=5.0).fit(hist, as_of=fx["date"].max())
    return fx, dc


@pytest.fixture(scope="module")
def synth():
    fx, dc = synthetic_league()
    return fx, dc, build_setup(1, 2026, fx, dc, PL_CRITERIA)


ZONES = [{"key": "champion", "positions": [1]}, {"key": "top2", "positions": [1, 2]},
         {"key": "bottom", "positions": [6]}]


# ------------------------------------------------------------------ sumas
def test_probabilidades_suman_100(synth):
    _, _, setup = synth
    res = simulate(setup, N, seed=3)
    probs = position_probabilities(res, setup.n)
    assert np.allclose(probs.sum(axis=1), 1, atol=1e-12)  # cada equipo, entre todas las posiciones
    assert np.allclose(probs.sum(axis=0), 1, atol=1e-12)  # cada posición, entre todos los equipos
    out = summarize(setup, res, ZONES)
    assert out["checks"]["ok"]
    for t in out["teams"]:
        assert abs(sum(t["positions"]) - 1) < 1e-12
        assert t["title"] == t["zones"]["champion"] == t["positions"][0]
        assert t["expected_points"]["p10"] <= t["expected_points"]["mean"] <= t["expected_points"]["p90"]
        assert t["expected_points"]["p10"] >= t["current"]["points"]


def test_puntos_simulados_coherentes(synth):
    """Sin partidos pendientes todo es la tabla actual (probabilidad 1)."""
    fx, dc, _ = synth
    done = fx.copy()
    done["status"] = "FT"
    rng = np.random.default_rng(9)
    done["home_goals"] = done["home_goals"].fillna(pd.Series(rng.poisson(1.4, len(done)), index=done.index))
    done["away_goals"] = done["away_goals"].fillna(pd.Series(rng.poisson(1.1, len(done)), index=done.index))
    s = build_setup(1, 2026, done, dc, PL_CRITERIA)
    res = simulate(s, 50, seed=1)
    probs = position_probabilities(res, s.n)
    table = current_table(s)
    key = [(r["points"], r["goal_difference"], r["goals_for"]) for r in table]
    for r in table:
        i = list(s.team_db).index(r["db_id"])
        assert (res.points[:, i] == r["points"]).all()
        if key.count((r["points"], r["goal_difference"], r["goals_for"])) == 1:  # sin empate total (sorteo)
            assert probs[i, r["position"] - 1] == 1.0


# ---------------------------------------------------------- reproducible
def test_reproducible_con_la_semilla(synth):
    _, _, setup = synth
    a, b = simulate(setup, N, seed=11, keep_goals=True), simulate(setup, N, seed=11, keep_goals=True)
    assert np.array_equal(a.positions, b.positions) and np.array_equal(a.points, b.points)
    assert np.array_equal(a.home_goals, b.home_goals)
    c = simulate(setup, N, seed=12)
    assert not np.array_equal(a.positions, c.positions)


# --------------------------------------------------- resultados fijados
def test_resultados_fijados_se_respetan(synth):
    _, _, setup = synth
    fixed = {0: ("score", 3, 1), 1: ("result", "draw"), 2: ("result", "away"), 3: ("result", "home")}
    res = simulate(setup, N, seed=5, fixed=fixed, keep_goals=True)
    hg, ag = res.home_goals, res.away_goals
    assert ((hg[:, 0] == 3) & (ag[:, 0] == 1)).all()
    assert (hg[:, 1] == ag[:, 1]).all()
    assert (hg[:, 2] < ag[:, 2]).all()
    assert (hg[:, 3] > ag[:, 3]).all()
    base = simulate(setup, N, seed=5, keep_goals=True)
    # misma semilla: los partidos no fijados salen idénticos a la base
    free = [m for m in range(len(setup.pending)) if m not in fixed]
    assert np.array_equal(base.home_goals[:, free], hg[:, free])
    assert np.array_equal(base.away_goals[:, free], ag[:, free])


def test_resultado_fijado_cambia_al_ganador(synth):
    """Fijar una victoria del local sube sus probabilidades y baja las del visitante."""
    _, _, setup = synth
    m = 0
    h, a = int(setup.pending["h"].iloc[m]), int(setup.pending["a"].iloc[m])
    base = simulate(setup, N, seed=8)
    win = simulate(setup, N, seed=8, fixed={m: ("score", 4, 0)})
    assert win.points[:, h].mean() > base.points[:, h].mean()
    assert win.points[:, a].mean() < base.points[:, a].mean()


# ------------------------------------------------------------- desempates
def _stats(points, gd, gf, away=None):
    return {"points": np.array([points]), "goal_difference": np.array([gd]), "goals_for": np.array([gf]),
            "away_goals_for": np.array([away if away is not None else [0] * len(points)]), "wins": np.zeros((1, len(points)))}


def _h2h(T, results):
    """results: [(local, visitante, goles local, goles visitante)]."""
    h2h = {k: np.zeros((1, T, T), np.int16) for k in ("h2h_points", "h2h_goal_difference", "h2h_goals_for", "h2h_away_goals")}
    for i, j, x, y in results:
        h2h["h2h_points"][0, i, j] += 3 if x > y else 1 if x == y else 0
        h2h["h2h_points"][0, j, i] += 3 if y > x else 1 if x == y else 0
        h2h["h2h_goal_difference"][0, i, j] += x - y
        h2h["h2h_goal_difference"][0, j, i] += y - x
        h2h["h2h_goals_for"][0, i, j] += x
        h2h["h2h_goals_for"][0, j, i] += y
        h2h["h2h_away_goals"][0, j, i] += y
    return h2h


def test_desempates_premier_y_laliga():
    # equipos 0 y 1 empatados a 50 puntos; 0 tiene mejor diferencia, 1 ganó los dos partidos entre ellos
    st = _stats([50, 50, 40], [10, 5, 0], [30, 30, 20])
    h2h = _h2h(3, [(0, 1, 0, 1), (1, 0, 2, 0)])
    noise = np.zeros((1, 3))
    assert list(rank_positions(st, h2h, PL_CRITERIA, noise)[0]) == [0, 1, 2]  # Premier: diferencia de goles
    assert list(rank_positions(st, h2h, LALIGA_CRITERIA, noise)[0]) == [1, 0, 2]  # LaLiga: enfrentamiento directo
    # a media temporada (solo un partido entre ellos) LaLiga usa la diferencia de goles
    pairs = np.array([[0, 1, 1], [1, 0, 1], [1, 1, 0]])
    sched = np.full((3, 3), 2) - 2 * np.eye(3, dtype=int)
    h2h1 = _h2h(3, [(1, 0, 2, 0)])
    pos = rank_positions(st, h2h1, LALIGA_CRITERIA, noise, pairs=pairs, scheduled=sched)[0]
    assert list(pos) == [0, 1, 2]


def test_desempate_h2h_solo_entre_los_empatados():
    # tres empatados en puntos; el h2h no cuenta partidos contra el equipo 3 (que tiene otros puntos)
    st = _stats([10, 10, 10, 5], [0, 0, 0, 0], [5, 5, 5, 5])
    h2h = _h2h(4, [(0, 1, 1, 0), (1, 2, 1, 0), (2, 0, 1, 0), (3, 2, 0, 5), (2, 3, 5, 0)])
    pos = rank_positions(st, h2h, LALIGA_CRITERIA, np.array([[0.3, 0.2, 0.1, 0.0]]))[0]
    # entre 0, 1 y 2 cada uno tiene 3 puntos y diferencia 0: decide el sorteo (menor ruido = mejor)
    assert list(pos) == [2, 1, 0, 3]


# ------------------------------------------------------------ cancha neutral
def test_cancha_neutral_simetrica(synth):
    fx, dc, _ = synth
    lam, nu, m = dc_neutral(dc, 1, 2)
    lam2, nu2, m2 = dc_neutral(dc, 2, 1)
    assert lam == pytest.approx(nu2) and nu == pytest.approx(lam2)
    assert np.allclose(m, m2.T)
    lam_s, nu_s, _ = dc_neutral(dc, 3, 3)  # mismo equipo: sin ventaja
    assert lam_s == pytest.approx(nu_s)
    hist = fx[fx["status"] == "FT"].assign(result=lambda d: np.where(d["home_goals"] > d["away_goals"], "H",
                                           np.where(d["home_goals"] < d["away_goals"], "A", "D")))
    elo = EloModel(k=20, home_advantage=30, burn_in=0).fit(hist, season=2026)
    elo.logit = (-0.9, 0.4, 1.3, 0.0, 0.0)  # umbrales asimétricos, como los aprendidos con ventaja de local
    e, e2 = elo_neutral(elo, 1, 2), elo_neutral(elo, 2, 1)
    assert e["p_home"] == pytest.approx(e2["p_away"]) and e["p_draw"] == pytest.approx(e2["p_draw"])
    same = elo_neutral(elo, 4, 4)
    assert same["p_home"] == pytest.approx(same["p_away"])


# -------------------------------------------------------- backtest sin fugas
def test_backtest_solo_usa_datos_anteriores_al_corte(synth, monkeypatch):
    fx, _, _ = synth
    full = fx.copy()
    rng = np.random.default_rng(4)
    full["status"] = "FT"
    full["home_goals"] = full["home_goals"].fillna(pd.Series(rng.poisson(1.4, len(full)), index=full.index))
    full["away_goals"] = full["away_goals"].fillna(pd.Series(rng.poisson(1.1, len(full)), index=full.index))
    hist = full.assign(home_goals=full["home_goals"].astype(int), away_goals=full["away_goals"].astype(int),
                       playoff=False, source="mysql")
    seen = []
    orig = DixonColesModel.fit

    def spy(self, history, *a, **kw):
        seen.append(history["date"].max())
        return orig(self, history, *a, **kw)

    monkeypatch.setattr(DixonColesModel, "fit", spy)
    params = {"xi": 0.003, "ridge": 5.0}
    out = backtest_point(1, 2026, full, hist, params, PL_CRITERIA, round_n=4, n_sims=500, seed=2)
    cut = cut_date(full, 4)
    assert out["cut"] == cut and seen and max(seen) < cut
    assert out["history_last_date"] < cut
    assert (out["setup"].played.shape[0]) == (full["date"] < cut).sum()
    # cambiar los resultados posteriores al corte no cambia nada de la simulación
    later = full["date"] >= cut
    full2, hist2 = full.copy(), hist.copy()
    full2.loc[later, ["home_goals", "away_goals"]] = [7.0, 0.0]
    hist2.loc[later.to_numpy(), ["home_goals", "away_goals"]] = [7, 0]
    out2 = backtest_point(1, 2026, full2, hist2, params, PL_CRITERIA, round_n=4, n_sims=500, seed=2)
    assert np.array_equal(out["probs"], out2["probs"])
    assert as_of_cut(full, cut).loc[later, "home_goals"].isna().all()


# ------------------------------------------------------------ zonas
def test_zonas_validas():
    z = load_zones()
    for lid in LEAGUES:
        cfg = z["leagues"][str(lid)]
        assert cfg["enabled"] and cfg["verificado"] == "2026-12-18" and "verificar" not in cfg
        assert cfg["plazas_para"] == "2027/28"
        zones = {x["key"]: x for x in cfg["zones"]}
        assert {"champion", "champions_league", "europa_league", "conference_league", "relegation"} <= set(zones)
        assert "European Performance Spots" in zones["champions_league"]["nota"]
        ucl = zones["champions_league"]["positions"] + zones.get("champions_league_qualifying", {}).get("positions", [])
        assert ucl == [1, 2, 3, 4]
        assert zones["europa_league"]["positions"] == [5] and zones["conference_league"]["positions"] == [6]
        n = cfg["teams"]
        if n == 20:
            assert zones["relegation"]["positions"] == [18, 19, 20] and "relegation_playoff" not in zones
        else:
            assert n == 18 and zones["relegation_playoff"]["positions"] == [16]
            assert zones["relegation"]["positions"] == [17, 18]
    l1 = {x["key"]: x for x in z["leagues"]["61"]["zones"]}
    assert l1["champions_league"]["positions"] == [1, 2, 3]
    assert l1["champions_league_qualifying"] == {**l1["champions_league_qualifying"], "positions": [4],
                                                 "label": "Champions (previa)"}
    sa = z["leagues"]["135"]["spareggi"]
    assert [(x["key"], x["positions"], x["legs"]) for x in sa] == [("title", [1, 2], 1), ("relegation", [17, 18], 2)]
    assert all("spareggi" not in z["leagues"][str(l)] for l in LEAGUES if l != 135)
    mx = z["leagues"]["262"]
    assert mx["enabled"] is False and "Clausura 2027" in mx["disabled_message"]
    assert {x["key"] for x in mx["zones"]} == {"champion", "liguilla", "play_in"}


def test_zonas_rechaza_spareggio_invalido(tmp_path):
    cfg = json.loads(load_zones.__defaults__[0].read_text(encoding="utf-8"))
    cfg["leagues"]["135"]["spareggi"][1]["positions"] = [17, 19]
    bad = tmp_path / "zonas.json"
    bad.write_text(json.dumps(cfg), encoding="utf-8")
    with pytest.raises(ValueError, match="spareggio"):
        load_zones(bad)


# ------------------------------------------------------------ spareggio (Serie A)
def test_probabilidades_del_spareggio(synth):
    _, dc, setup = synth
    one = playoff_probabilities(dc, setup.team_db, 1)
    two = playoff_probabilities(dc, setup.team_db, 2)
    i, j = 0, 3
    m = dc.score_matrix(int(setup.team_db[i]), int(setup.team_db[j]))
    assert one[i, j] == pytest.approx(np.tril(m, -1).sum() + 0.5 * np.trace(m))  # i de local; empate: penales 50 %
    # ida y vuelta, a mano: ida en casa de j, vuelta en casa de i
    m1 = dc.score_matrix(int(setup.team_db[j]), int(setup.team_db[i]))
    g = m.shape[0]
    win = tie = 0.0
    for a in range(g):
        for b in range(g):
            for c in range(g):
                for d in range(g):
                    agg = (b + c) - (a + d)  # goles de i en la ida (b) y en la vuelta (c) menos los de j
                    p = m1[a, b] * m[c, d]
                    win += p * (agg > 0)
                    tie += p * (agg == 0)
    assert two[i, j] == pytest.approx(win + 0.5 * tie)
    assert np.all((one > 0) & (one < 1)) and np.all((two > 0) & (two < 1))
    # partido único: la ventaja de local favorece al mejor clasificado (le va mejor que con los papeles cambiados)
    assert one[i, j] + one[j, i] > 1
    # ida y vuelta: cada uno es local una vez y no hay tiempo extra, así que ser local en la vuelta no cambia nada
    off = ~np.eye(setup.n, dtype=bool)
    assert np.allclose((two + two.T)[off], 1)


def test_spareggio_solo_con_empate_en_puntos():
    T = 4
    pos = np.array([[0, 1, 2, 3], [0, 1, 2, 3], [1, 0, 2, 3]])
    points = np.array([[50, 50, 40, 30], [51, 50, 40, 30], [50, 50, 40, 30]])
    p = np.full((T, T), 0.6)
    sp = [Playoff("title", "Título", 0, 1, p)]
    u = np.array([[0.7], [0.99], [0.1]])
    out, info = apply_playoffs(pos, points, sp, u)
    assert list(out[0]) == [1, 0, 2, 3]  # empatados y u ≥ 0.6: gana el de abajo
    assert list(out[1]) == [0, 1, 2, 3]  # sin empate en puntos: no hay spareggio
    assert list(out[2]) == [1, 0, 2, 3]  # empatados y u < 0.6: gana el mejor clasificado (el equipo 1)
    assert info["title"]["played"] == pytest.approx(2 / 3) and info["title"]["better_won"] == pytest.approx(0.5)


def test_spareggio_tres_empatados_juegan_los_de_la_frontera():
    # descenso entre el 2.º y el 3.º de 4 (0 = primero): tres empatados en 30 puntos; la classifica avulsa ya
    # los ordenó 0, 1, 2 → juegan los equipos en los lugares 1 y 2; el del lugar 0 se salva sin jugar
    st = _stats([30, 30, 30, 20], [0, 0, 0, 0], [5, 5, 5, 5])
    h2h = _h2h(4, [(0, 1, 2, 0), (1, 2, 1, 0), (2, 0, 1, 1)])
    crit = ["points", "h2h_points", "h2h_goal_difference", "goal_difference", "goals_for"]
    pos = rank_positions(st, h2h, crit, np.zeros((1, 4)))
    assert list(pos[0]) == [0, 1, 2, 3]
    sp = [Playoff("relegation", "Descenso", 1, 2, np.full((4, 4), 0.5))]
    out, info = apply_playoffs(pos, st["points"], sp, np.array([[0.9]]))
    assert list(out[0]) == [0, 2, 1, 3] and info["relegation"]["played"] == 1


def test_simulacion_con_spareggi(synth):
    fx, dc, base_setup = synth
    sp = [{"key": "title", "positions": [1, 2], "legs": 1}, {"key": "relegation", "positions": [5, 6], "legs": 2}]
    setup = build_setup(1, 2026, fx, dc, PL_CRITERIA, spareggi=sp)
    assert [(x.upper, x.legs) for x in setup.playoffs] == [(0, 1), (4, 2)]
    base = simulate(base_setup, N, seed=3)
    res = simulate(setup, N, seed=3)
    assert not base.playoffs and set(res.playoffs) == {"title", "relegation"}
    probs = position_probabilities(res, setup.n)
    assert np.allclose(probs.sum(axis=1), 1) and np.allclose(probs.sum(axis=0), 1)
    assert np.array_equal(res.points, base.points)  # los mismos partidos simulados
    diff = res.positions != base.positions
    rows = diff.any(axis=1)
    assert rows.any()  # en algunas simulaciones el spareggio cambia al ganador
    # solo cambian lugares de las fronteras, y solo entre equipos empatados en puntos
    assert set(np.unique(base.positions[diff])) <= {0, 1, 4, 5}
    for s in np.flatnonzero(rows)[:200]:
        moved = np.flatnonzero(diff[s])
        assert len(moved) in (2, 4) and len(set(res.points[s, moved])) <= 2
        for k in moved:  # cada equipo que se movió cambió de lugar con su vecino, con los mismos puntos
            partner = moved[np.abs(base.positions[s, moved] - base.positions[s, k]) == 1]
            assert any(res.points[s, k] == res.points[s, q] for q in partner)
    played = (base.points[np.arange(N), np.argsort(base.positions, 1)[:, 0]]
              == base.points[np.arange(N), np.argsort(base.positions, 1)[:, 1]]).mean()
    assert res.playoffs["title"]["played"] == pytest.approx(played)
    # reproducible
    again = simulate(setup, N, seed=3)
    assert np.array_equal(again.positions, res.positions)


def test_sin_modelo_no_hay_spareggio(synth):
    fx, _, _ = synth
    setup = build_setup(1, 2026, fx, None, PL_CRITERIA, spareggi=[{"key": "title", "positions": [1, 2], "legs": 1}])
    assert setup.playoffs == []


# =================================================================== MySQL
@pytest.fixture(scope="module")
def client():
    with TestClient(create_app(precompute_ratings=False, precompute_simulations=False)) as c:
        yield c


@needs_db
@pytest.mark.parametrize("league", list(LEAGUES))
def test_tabla_calculada_coincide_con_la_guardada(client, league):
    body = client.get("/simulation", params={"league": league}).json()
    check = body["table_check"]
    assert check["stored_available"]
    stored = load_standings(league, body["league"]["season"])
    rows = {int(r["teamApiId"]): r for r in stored["groups"][0]["rows"]}
    timing = [m for m in check["mismatches"] if m["stored"] and m["computed"]
              and m["stored"]["played"] != m["computed"]["played"]]
    for t in body["teams"]:
        r = rows[t["team_id"]]
        if r["all"]["played"] != t["current"]["played"]:
            continue  # tabla descargada en otro momento: se explica en table_check
        c = t["current"]
        assert (c["win"], c["draw"], c["lose"], c["goals_for"], c["goals_against"], c["points"]) == (
            r["all"]["win"], r["all"]["draw"], r["all"]["lose"], r["all"]["goalsFor"], r["all"]["goalsAgainst"],
            r["points"]), t["name"]
    if not timing:
        assert check["matches"], check["mismatches"]


@needs_db
def test_simulacion_premier(client):
    t0 = time.perf_counter()
    r = client.get("/simulation", params={"league": 39})
    assert r.status_code == 200
    body = r.json()
    assert body["league"]["seconds"]["simulation"] < 3
    assert body["method"]["simulations"] == 10_000 and body["method"]["fixed_ratings"] is True
    assert body["checks"]["ok"]
    T = body["league"]["n_teams"]
    probs = np.array([t["positions"] for t in body["teams"]])
    assert probs.shape == (T, T)
    assert np.allclose(probs.sum(axis=1), 1) and np.allclose(probs.sum(axis=0), 1)
    assert len(body["pending_fixtures"]) == body["league"]["pending_matches"]
    assert {"simulation", "zone_probability", "expected_points", "fixed_ratings", "neutral_venue"} <= set(
        body["definitions"])
    assert body["validation"]["available"]
    # en caché: el mismo resultado
    again = client.get("/simulation", params={"league": 39}).json()
    assert again["teams"] == body["teams"]
    assert time.perf_counter() - t0 < 30


@needs_db
def test_escenario_premier(client):
    base = client.get("/simulation", params={"league": 39}).json()
    f = base["pending_fixtures"][0]
    g = base["pending_fixtures"][1]
    body = client.post("/simulation", json={"league": 39, "fixed_results": [
        {"fixture_id": f["fixture_id"], "home_goals": 0, "away_goals": 3},
        {"fixture_id": g["fixture_id"], "result": "home"}]}).json()
    sc = body["scenario"]
    assert sc["all_simulations_respect_fixed_results"] is True
    assert [x["fixture_id"] for x in sc["fixed_results"]] == [f["fixture_id"], g["fixture_id"]]
    assert body["checks"]["ok"]
    by = {t["team_id"]: t for t in body["teams"]}
    away = by[f["away_team"]["team_id"]]
    assert away["delta_vs_base"]["expected_points"] > 0  # le fijamos una victoria
    bb = {t["team_id"]: t for t in base["teams"]}
    for tid, t in by.items():
        assert t["delta_vs_base"]["title_pp"] == pytest.approx(100 * (t["title"] - bb[tid]["title"]))
    # errores claros
    bad = client.post("/simulation", json={"league": 39, "fixed_results": [{"fixture_id": 1}]})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "invalid_fixed_results"
    played = load_competition_fixtures(39)
    pid = int(played[(played["season"] == base["league"]["season"]) & (played["status"] == "FT")]
              ["api_fixture_id"].iloc[0])
    bad = client.post("/simulation", json={"league": 39, "fixed_results": [{"fixture_id": pid, "result": "home"}]})
    assert bad.status_code == 422 and "ya se jugó" in bad.json()["detail"]["message"]


@needs_db
def test_liga_mx_no_disponible(client):
    for r in (client.get("/simulation", params={"league": 262}),
              client.post("/simulation", json={"league": 262, "fixed_results": []}),
              client.post("/hypothetical", json={"league": 262, "home_team_id": 1, "away_team_id": 2})):
        assert r.status_code == 409
        assert r.json()["detail"] == {"code": "league_disabled",
                                      "message": "No disponible: se habilitará en el Clausura 2027."}
    assert client.get("/simulation", params={"league": 999}).status_code == 404


@needs_db
def test_hipotetico_neutral_simetrico(client):
    teams = client.get("/simulation", params={"league": 39}).json()["teams"]
    a, b = teams[0]["team_id"], teams[-1]["team_id"]
    ab = client.post("/hypothetical", json={"league": 39, "home_team_id": a, "away_team_id": b,
                                            "venue": "neutral"}).json()
    ba = client.post("/hypothetical", json={"league": 39, "home_team_id": b, "away_team_id": a,
                                            "venue": "neutral"}).json()
    for model in ("elo", "dixon_coles"):
        assert ab[model]["home"] == pytest.approx(ba[model]["away"], abs=1e-12)
        assert ab[model]["draw"] == pytest.approx(ba[model]["draw"], abs=1e-12)
    d1, d2 = ab["dixon_coles"], ba["dixon_coles"]
    assert d1["expected_goals"]["home"] == pytest.approx(d2["expected_goals"]["away"])
    assert np.allclose(np.array(d1["score_matrix"]["probabilities"]), np.array(d2["score_matrix"]["probabilities"]).T)
    assert d1["clean_sheet"]["home"] == pytest.approx(d2["clean_sheet"]["away"])
    x1, x2 = ab["extra_markets"], ba["extra_markets"]
    for group in ("corners", "shots_on_target"):
        if group in x1 and "home" in x1[group]:
            assert x1[group]["home"]["expected"] == pytest.approx(x2[group]["away"]["expected"])
    if "first_half" in x1:
        assert x1["first_half"]["result"]["home"] == pytest.approx(x2["first_half"]["result"]["away"])
    assert ab["neutral_method"]["validated"] is False


@needs_db
def test_hipotetico_de_local_igual_que_el_modelo_del_dia(client):
    """venue=home: las mismas probabilidades que /predictions daría hoy."""
    teams = client.get("/simulation", params={"league": 140}).json()["teams"]
    a, b = teams[0], teams[1]
    h = client.post("/hypothetical", json={"league": 140, "home_team_id": a["team_id"], "away_team_id": b["team_id"],
                                           "venue": "home"}).json()
    app = client.app
    p = app.state.predictors[140]
    today = app.state.scenarios.today().normalize()
    day = p.fitted_for(p.matches_loader(), today, h["league"]["season"])
    d = day.dc.predict(a["db_id"], b["db_id"], markets=True)
    e = day.elo.predict(a["db_id"], b["db_id"])
    assert h["dixon_coles"]["home"] == pytest.approx(d["p_home"])
    assert h["dixon_coles"]["totals"] == pytest.approx(d["markets"]["totals"])
    assert h["elo"]["home"] == pytest.approx(e["p_home"])
    bad = client.post("/hypothetical", json={"league": 140, "home_team_id": a["team_id"], "away_team_id": 999999})
    assert bad.status_code == 404
    same = client.post("/hypothetical", json={"league": 140, "home_team_id": a["team_id"],
                                              "away_team_id": a["team_id"]})
    assert same.status_code == 422


@needs_db
def test_reproducible_en_el_servicio(client):
    s = client.app.state.scenarios
    a = s.simulation(78)["teams"]
    s._cache = type(s._cache)(8)  # sin caché: se vuelve a simular
    b = s.simulation(78)["teams"]
    assert a == b


@needs_db
def test_simulacion_serie_a_con_spareggi(client):
    body = client.get("/simulation", params={"league": 135}).json()
    assert body["checks"]["ok"]
    z = body["zones"]
    assert z["verify"] is False and z["verified_on"] == "2026-12-18" and z["for_competitions"] == "2027/28"
    sp = body["method"]["tiebreakers"]["spareggi"]
    assert [(x["key"], x["legs"]) for x in sp] == [("title", 1), ("relegation", 2)]
    for x in sp:
        assert 0 <= x["played"] <= 1
        assert x["better_ranked_won"] is None or 0 <= x["better_ranked_won"] <= 1
    pl = client.get("/simulation", params={"league": 39}).json()
    assert pl["method"]["tiebreakers"]["spareggi"] == [] and pl["zones"]["verified_on"] == "2026-12-18"
    l1 = client.get("/simulation", params={"league": 61}).json()
    keys = {x["key"]: x["positions"] for x in l1["zones"]["items"]}
    assert keys["champions_league"] == [1, 2, 3] and keys["champions_league_qualifying"] == [4]
    t = l1["teams"][0]
    assert "champions_league_qualifying" in t["zones"]
