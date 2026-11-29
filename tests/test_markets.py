"""Mercados derivados de Dixon-Coles (match_markets). No usan MySQL: el modelo
se ajusta con una liga sintética."""
import numpy as np
import pandas as pd
import pytest

from analisis_model.models import DixonColesModel
from analisis_model.models.dixon_coles import TOTAL_LINES, match_markets

EXACT = 1e-12


@pytest.fixture(scope="module")
def model() -> DixonColesModel:
    rng = np.random.default_rng(7)
    teams = list(range(1, 11))
    strength = dict(zip(teams, np.linspace(-0.4, 0.4, len(teams))))
    rows, day = [], pd.Timestamp("2023-01-01")
    for r in range(4):
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                lam = np.exp(0.25 + 0.3 + strength[h] - strength[a])
                nu = np.exp(0.25 + strength[a] - strength[h])
                rows.append({"home_id": h, "away_id": a, "home_goals": rng.poisson(lam), "away_goals": rng.poisson(nu),
                             "date": day, "season": 2023, "playoff": 0})
                day = day + pd.Timedelta(days=1)
    return DixonColesModel().fit(pd.DataFrame(rows))


PAIRS = [(10, 1), (1, 10), (5, 6), (3, 3)]


@pytest.mark.parametrize("home,away", PAIRS)
def test_predict_sin_markets_no_cambia(model, home, away):
    """Sin markets=True la salida es la de siempre, y con markets=True las claves
    anteriores tienen exactamente los mismos valores."""
    base = model.predict(home, away)
    full = model.predict(home, away, markets=True)
    assert "markets" not in base
    assert {k: v for k, v in full.items() if k != "markets"} == base


@pytest.mark.parametrize("home,away", PAIRS)
def test_cuadricula_mas_other_suma_1(model, home, away):
    mk = model.predict(home, away, markets=True)["markets"]["score_matrix"]
    grid = np.array(mk["probabilities"])
    assert mk["max_goals"] == 5 and grid.shape == (6, 6)
    assert (grid >= 0).all() and mk["other"] >= 0
    assert grid.sum() + mk["other"] == pytest.approx(1, abs=EXACT)
    # other = marcadores con 6 o más goles de algún equipo en la matriz completa
    m = model.score_matrix(home, away)
    assert mk["other"] == pytest.approx(m[6:, :].sum() + m[:6, 6:].sum(), abs=EXACT)
    assert np.allclose(grid, m[:6, :6], rtol=0, atol=EXACT)


@pytest.mark.parametrize("home,away", PAIRS)
def test_derivados_coinciden_con_lo_existente(model, home, away):
    d = model.predict(home, away, markets=True)
    mk, m = d["markets"], model.score_matrix(home, away)
    grid = np.array(mk["score_matrix"]["probabilities"])

    # 1X2 desde la matriz completa; desde la cuadrícula 6×6 solo falta lo de other
    assert np.tril(m, -1).sum() == pytest.approx(d["p_home"], abs=EXACT)
    assert np.tril(grid, -1).sum() <= d["p_home"] + EXACT
    assert d["p_home"] - np.tril(grid, -1).sum() <= mk["score_matrix"]["other"] + EXACT
    assert np.trace(grid) <= d["p_draw"] + EXACT

    # totales: over 2.5 igual al existente; over + under = 1 en cada línea
    assert mk["totals"]["over_2_5"] == pytest.approx(d["p_over_2_5"], abs=EXACT)
    for line in TOTAL_LINES:
        k = str(line).replace(".", "_")
        assert mk["totals"][f"over_{k}"] + mk["totals"][f"under_{k}"] == pytest.approx(1, abs=EXACT)
    assert mk["totals"]["under_0_5"] == pytest.approx(m[0, 0], abs=EXACT)
    overs = [mk["totals"][f"over_{str(x).replace('.', '_')}"] for x in TOTAL_LINES]
    assert overs == sorted(overs, reverse=True)

    # doble oportunidad
    dc = mk["double_chance"]
    assert dc["home_or_draw"] == pytest.approx(d["p_home"] + d["p_draw"], abs=EXACT)
    assert dc["home_or_away"] == pytest.approx(d["p_home"] + d["p_away"], abs=EXACT)
    assert dc["draw_or_away"] == pytest.approx(d["p_draw"] + d["p_away"], abs=EXACT)

    # margen: suma 1, empate = p_draw, local por 1/2/3+ = p_home, visitante = p_away
    mg = mk["margin"]
    assert sum(mg.values()) == pytest.approx(1, abs=EXACT)
    assert mg["draw"] == pytest.approx(d["p_draw"], abs=EXACT)
    assert mg["home_1"] + mg["home_2"] + mg["home_3_plus"] == pytest.approx(d["p_home"], abs=EXACT)
    assert mg["away_1"] + mg["away_2"] + mg["away_3_plus"] == pytest.approx(d["p_away"], abs=EXACT)

    # goles por equipo: suman 1, su media coincide con los goles esperados y
    # «0 goles» es la portería a cero del rival
    tt, cs = mk["team_totals"], mk["clean_sheet"]
    for side in ("home", "away"):
        assert sum(tt[side].values()) == pytest.approx(1, abs=EXACT)
    assert cs["home"] == pytest.approx(tt["away"]["0"], abs=EXACT)
    assert cs["away"] == pytest.approx(tt["home"]["0"], abs=EXACT)
    assert cs["home"] == pytest.approx(m[:, 0].sum(), abs=EXACT)
    # BTTS = 1 − P(local 0) − P(visitante 0) + P(0-0)
    assert 1 - tt["home"]["0"] - tt["away"]["0"] + m[0, 0] == pytest.approx(d["p_btts"], abs=EXACT)


def test_match_markets_con_matriz_conocida():
    """Matriz pequeña hecha a mano: cada mercado es la suma de las celdas correctas."""
    m = np.zeros((8, 8))
    m[0, 0], m[1, 0], m[2, 1], m[0, 3], m[6, 0], m[1, 7] = 0.1, 0.2, 0.3, 0.15, 0.05, 0.2
    mk = match_markets(m)
    assert mk["score_matrix"]["other"] == pytest.approx(0.25)
    assert mk["totals"]["over_2_5"] == pytest.approx(0.3 + 0.15 + 0.05 + 0.2)
    assert mk["totals"]["under_1_5"] == pytest.approx(0.3)
    assert mk["team_totals"]["home"] == pytest.approx({"0": 0.25, "1": 0.4, "2": 0.3, "3_plus": 0.05})
    assert mk["clean_sheet"] == pytest.approx({"home": 0.35, "away": 0.25})
    assert mk["margin"] == pytest.approx({"away_3_plus": 0.35, "away_2": 0, "away_1": 0, "draw": 0.1,
                                          "home_1": 0.5, "home_2": 0, "home_3_plus": 0.05})
    assert mk["double_chance"]["home_or_draw"] == pytest.approx(0.65)
