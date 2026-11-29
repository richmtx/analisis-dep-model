"""Mercados adicionales (córners, tiros a puerta, tarjetas y primer tiempo).

La mayoría usa una liga sintética (no necesita MySQL). Las del final leen MySQL
(solo lectura) y se omiten si no está disponible."""
import json
import logging

import numpy as np
import pandas as pd
import pytest

from analisis_model.extra_data import add_extra_columns, normalize_referee
from analisis_model.extra_markets import (
    MARKETS,
    approval,
    build_engine,
    calibration,
    evaluate_market,
    market_model_version,
    market_view,
    reference_view,
    walk_forward_extra,
)
from analisis_model.models.counts import MAX_SIZE, TeamCountModel, count_pmf, fit_size, over_probs

EU_DC = {"xi": 0.002, "ridge": 5.0, "newcomer_prior": 0.2}

# un motor de cada modelo nuevo
ENGINES = {
    "córners": {"kind": "count", "stat": "corners", "xi": 0.002, "ridge": 10.0},
    "tiros a puerta": {"kind": "count", "stat": "sot", "xi": 0.002, "ridge": 10.0},
    "tarjetas sin árbitro": {"kind": "count", "stat": "cards", "xi": 0.002, "ridge": 20.0},
    "tarjetas con árbitro": {"kind": "count", "stat": "cards", "xi": 0.002, "ridge": 20.0, "ref_ridge": 20.0},
    "primer tiempo: Dixon-Coles al descanso": {"kind": "ht_dc", "xi": 0.002, "ridge": 5.0},
    "primer tiempo: Dixon-Coles actual × fracción": {"kind": "ft_scaled", "dc": EU_DC},
}


# ------------------------------------------------------------ liga sintética
def synthetic_league(seed: int = 3, seasons=(2022, 2023), n_teams: int = 10) -> pd.DataFrame:
    """Dos temporadas a doble vuelta, dos partidos por día. Cada equipo tiene su
    propia tendencia de córners, tiros a puerta y tarjetas; cada árbitro, la suya."""
    rng = np.random.default_rng(seed)
    teams = list(range(1, n_teams + 1))
    gen = dict(zip(teams, rng.normal(0, 0.25, n_teams)))
    con = dict(zip(teams, rng.normal(0, 0.2, n_teams)))
    cardy = dict(zip(teams, rng.normal(0, 0.2, n_teams)))
    refs = [f"Árbitro {i}" for i in range(6)]
    ref_eff = dict(zip(refs, rng.normal(0, 0.3, len(refs))))
    rows, day, fid = [], pd.Timestamp("2022-08-01"), 1
    for season in seasons:
        pairs = [(h, a) for h in teams for a in teams if h != a]
        rng.shuffle(pairs)
        for k, (h, a) in enumerate(pairs):
            ref = refs[rng.integers(len(refs))]
            lh, la = np.exp(1.65 + 0.1 + gen[h] + con[a]), np.exp(1.6 + gen[a] + con[h])
            ch, ca = np.exp(0.7 + cardy[h] + ref_eff[ref]), np.exp(0.75 + cardy[a] + ref_eff[ref])
            g1, g2 = rng.poisson(1.5), rng.poisson(1.1)
            rows.append({
                "fixture_id": fid, "api_fixture_id": 10_000 + fid, "season": season, "round": "Regular Season - 1",
                "date": day, "home_id": h, "away_id": a, "referee_raw": ref,
                "home_goals": g1, "away_goals": g2,
                "ht_home": rng.binomial(g1, 0.45), "ht_away": rng.binomial(g2, 0.45),
                "details_fetched_at": day,
                "corners_h": rng.negative_binomial(8, 8 / (8 + lh)), "corners_a": rng.negative_binomial(8, 8 / (8 + la)),
                "sot_h": rng.poisson(lh * 0.9), "sot_a": rng.poisson(la * 0.9),
                "yellow_h": rng.poisson(ch), "yellow_a": rng.poisson(ca),
                "red_h": int(rng.random() < 0.05), "red_a": int(rng.random() < 0.05),
                "shots_h": 10, "shots_a": 9, "passes_h": 400, "passes_a": 380, "fouls_h": 11, "fouls_a": 12,
                "playoff": False,
            })
            fid += 1
            if k % 2 == 1:
                day += pd.Timedelta(days=1)
        day += pd.Timedelta(days=60)
    return add_extra_columns(pd.DataFrame(rows))


@pytest.fixture(scope="module")
def league() -> pd.DataFrame:
    return synthetic_league()


def _alter_from(df: pd.DataFrame, date) -> pd.DataFrame:
    """Cambia todos los resultados y estadísticas del día `date` en adelante, y
    los árbitros de los días posteriores (el árbitro del propio partido es un
    dato de antes del partido, no un resultado)."""
    out = df.copy()
    later = out["date"] >= date
    for c in ("corners_h", "corners_a", "sot_h", "sot_a", "cards_h", "cards_a", "ht_home", "ht_away",
              "home_goals", "away_goals"):
        out.loc[later, c] = out.loc[later, c] * 3 + 4
    out.loc[out["date"] > date, "referee"] = "otro árbitro"
    return out


# --------------------------------------------- regla de corte, cada modelo
@pytest.mark.parametrize("name", list(ENGINES))
def test_nunca_usa_partidos_del_mismo_dia_ni_posteriores(league, name):
    """Cada modelo nuevo: (1) cada ajuste ve solo partidos de días anteriores al
    del partido; (2) cambiar los resultados de ese día y de todos los
    posteriores no cambia ninguna predicción hasta ese día."""
    spec = ENGINES[name]
    eng = build_engine(spec)
    seen = []
    original_fit = eng.fit

    def spy(history, as_of):
        seen.append((pd.Timestamp(as_of), history["date"].max(), len(history)))
        return original_fit(history, as_of)

    eng.fit = spy
    base = walk_forward_extra(league, eng, 2023)
    assert len(base) > 0 and len(seen) == base["date"].nunique()
    assert all(last < as_of for as_of, last, _ in seen)
    assert (pd.to_datetime(base["last_history_date"]) < pd.to_datetime(base["date"])).all()

    dates = sorted(base["date"].unique())
    cut = dates[len(dates) // 2]
    altered = walk_forward_extra(_alter_from(league, cut), build_engine(spec), 2023)
    upto = base["date"] <= cut
    pcols = [c for c in base.columns if c.startswith(("mu_", "size_", "phi_", "ht_p", "ht_g", "ht_mean"))]
    assert pcols
    pd.testing.assert_frame_equal(base.loc[upto, pcols].reset_index(drop=True),
                                  altered.loc[altered["date"] <= cut, pcols].reset_index(drop=True))
    # y después del corte sí cambia (la prueba detectaría una fuga)
    assert not np.allclose(base.loc[~upto, pcols[0]], altered.loc[altered["date"] > cut, pcols[0]])


@pytest.mark.parametrize("market", list(MARKETS))
def test_referencia_solo_con_partidos_anteriores(league, market):
    kind = MARKETS[market]["kind"]
    spec = ENGINES["primer tiempo: Dixon-Coles al descanso"] if kind.startswith("ht") else ENGINES["córners"]
    if kind in ("total", "team"):
        spec = {**spec, "stat": MARKETS[market]["stat"]}
    pred = walk_forward_extra(league, build_engine(spec), 2023)
    dates = sorted(pred["date"].unique())
    cut = dates[len(dates) // 2]
    a = reference_view(market, league, pred)
    b = reference_view(market, _alter_from(league, cut), pred)  # mismas filas a predecir
    upto = (pred["date"] <= cut).to_numpy()
    np.testing.assert_array_equal(a["p"][upto], b["p"][upto])
    # la referencia del primer día de la temporada es la frecuencia de toda la temporada anterior
    first = (pred["date"] == dates[0]).to_numpy()
    prev = league[league["season"] == 2022]
    if kind == "total":
        tot = prev[f"{MARKETS[market]['stat']}_h"] + prev[f"{MARKETS[market]['stat']}_a"]
        l0 = MARKETS[market]["lines"][0]
        assert a["p"][first, 0][0] == pytest.approx(((tot > l0).sum() + 0.5) / (len(tot) + 1))


# ------------------------------------------------------- modelo de conteos
def test_conteos_recupera_tendencias_y_sobredispersion(league):
    m = TeamCountModel("corners", xi=0.0, ridge=2.0).fit(league)
    # en la liga sintética los córners por equipo son binomial negativa con r = 8
    assert 4 < m.size_team < 20
    assert m.dispersion_team > 1.1
    # los tiros a puerta son Poisson: sin sobredispersión
    s = TeamCountModel("sot", xi=0.0, ridge=2.0).fit(league)
    assert s.size_team > 50 or s.size_team == MAX_SIZE
    # el ajuste reproduce el promedio de la liga
    mh, ma = m.means(league["home_id"], league["away_id"])
    assert (mh.mean() + ma.mean()) == pytest.approx((league["corners_h"] + league["corners_a"]).mean(), rel=0.05)


def test_encogimiento_hacia_el_promedio(league):
    weak = TeamCountModel("corners", xi=0.0, ridge=1.0).fit(league).team_effects()
    strong = TeamCountModel("corners", xi=0.0, ridge=1000.0).fit(league).team_effects()
    assert strong["gen"].abs().max() < weak["gen"].abs().max() / 5
    # equipo sin partidos = promedio de la liga (efectos 0)
    m = TeamCountModel("corners", xi=0.0, ridge=10.0).fit(league)
    mh, ma = m.means([999], [998])
    mu, home = m.params[0], m.params[1]
    assert mh[0] == pytest.approx(np.exp(mu + home)) and ma[0] == pytest.approx(np.exp(mu))


def test_arbitro_desconocido_es_neutral(league):
    m = TeamCountModel("cards", xi=0.0, ridge=10.0, ref_ridge=5.0).fit(league)
    assert len(m.refs) == 6
    base = m.means([1], [2], [None])
    assert m.means([1], [2], ["nadie"])[0][0] == pytest.approx(base[0][0])
    assert m.means([1], [2], [m.refs[0]])[0][0] != pytest.approx(base[0][0])


def test_distribucion_y_lineas():
    pmf = count_pmf([10.0, 4.0], 5.0, 30)
    assert pmf.sum(axis=1) == pytest.approx([1, 1])
    po = count_pmf([10.0], MAX_SIZE, 30)
    assert po[0, :5] == pytest.approx(count_pmf([10.0], None, 30)[0, :5])
    over = over_probs(pmf, (7.5, 9.5))
    assert over[0, 0] == pytest.approx(pmf[0, 8:].sum()) and over[0, 1] == pytest.approx(pmf[0, 10:].sum())
    # media de la binomial negativa = media pedida (la cola se agrupa en la última casilla)
    # (la última casilla es «30 o más»: contada como 30 da una cota inferior muy cercana)
    assert (pmf[0] * np.arange(31)).sum() == pytest.approx(10.0, abs=0.1)
    assert fit_size(np.full(500, 3.0), np.full(500, 3.0), np.ones(500)) == MAX_SIZE


def test_vista_del_mercado_coherente(league):
    pred = walk_forward_extra(league, build_engine(ENGINES["córners"]), 2023)
    for market in ("corners_total", "corners_team"):
        for fam in ("poisson", "negbin"):
            v = market_view(market, pred, fam)
            lines = MARKETS[market]["lines"]
            n_lines = len(lines) * (2 if MARKETS[market]["kind"] == "team" else 1)
            assert v["p"].shape == v["y"].shape == (len(pred), n_lines)
            # más líneas = menos probabilidad de pasarlas
            assert (np.diff(v["p"][:, :len(lines)], axis=1) < 0).all()
    ht = walk_forward_extra(league, build_engine(ENGINES["primer tiempo: Dixon-Coles al descanso"]), 2023)
    v = market_view("first_half_result", ht)
    assert v["p"].sum(axis=1) == pytest.approx(np.ones(len(ht)))
    g = market_view("first_half_goals", ht)
    p0 = ht["ht_g0"].to_numpy()
    assert g["p"][:, 0] == pytest.approx(1 - p0)


# ----------------------------------------------------------- regla
def _metrics(low, high, dist=(-0.02, -0.01), line_low=-0.01, gap=0.0):
    cal = [{"bin": "40 %–50 %", "n": 200, "p_mean": 0.45, "freq": 0.45 + gap,
            "gap": gap, "z": gap / np.sqrt(0.45 * 0.55 / 200)}]
    return {"ll_diff": {"mean": (low + high) / 2, "low": low, "high": high},
            "dist": {"diff": {"mean": 0, "low": dist[0], "high": dist[1]}} if dist else None,
            "lines": [{"line": "over_9_5", "diff": {"mean": 0, "low": line_low, "high": 0.01}}],
            "calibration": cal}


def test_regla_de_aprobacion():
    assert approval("corners_total", _metrics(-0.02, -0.001))["approved"]
    assert not approval("corners_total", _metrics(-0.02, 0.001))["approved"]  # IC toca el 0
    assert not approval("corners_total", _metrics(-0.02, -0.01, dist=(-0.01, 0.002)))["approved"]
    assert not approval("corners_total", _metrics(-0.02, -0.01, line_low=0.001))["approved"]
    r = approval("corners_total", _metrics(-0.02, -0.01, gap=0.12))
    assert not r["approved"] and "calibración" in r["reasons"][0]
    assert approval("first_half_result", _metrics(-0.02, -0.01, dist=None))["approved"]


def test_calibracion_por_rangos():
    p = np.array([0.05, 0.15, 0.15, 0.95])
    y = np.array([0.0, 1.0, 0.0, 1.0])
    cal = calibration(p[:, None], y[:, None])
    assert [r["n"] for r in cal] == [1, 2, 0, 0, 0, 0, 0, 0, 0, 1]
    assert cal[1]["freq"] == 0.5


def test_model_version_unico_por_liga_y_mercado():
    c = {"spec": {"kind": "count", "stat": "corners", "xi": 0.002, "ridge": 10.0}, "family": "negbin"}
    v1, v2 = market_model_version("corners_total", 39, c), market_model_version("corners_total", 140, c)
    assert v1 != v2 and v1.startswith("mk1-crn-tot-l39-nb") and len(v1) <= 100
    assert market_model_version("cards_total_referee", 39, {"spec": {**c["spec"], "ref_ridge": 20.0},
                                                            "family": "poisson"}).endswith("ref20_t2023-2024")


def test_normaliza_arbitro():
    assert normalize_referee("Michael Oliver, England") == "michael oliver"
    assert normalize_referee("  M.  Oliver ") == "m. oliver"
    assert normalize_referee(None) is None and normalize_referee("") is None


def test_evaluacion_contra_referencia_es_pareada(league):
    pred = walk_forward_extra(league, build_engine(ENGINES["córners"]), 2023)
    mv = market_view("corners_team", pred, "negbin")
    rv = reference_view("corners_team", league, pred)
    m = evaluate_market("corners_team", mv, rv, n_boot=200)
    assert m["n"] == len(pred)
    assert m["ll_diff"]["mean"] == pytest.approx(m["ll_model"] - m["ll_ref"])
    assert m["ll_diff"]["low"] <= m["ll_diff"]["mean"] <= m["ll_diff"]["high"]


# ------------------------------------------------------------------ MySQL
def _db_available() -> bool:
    try:
        from analisis_model.db import get_engine

        with get_engine().connect():
            return True
    except Exception:
        return False


needs_db = pytest.mark.skipif(not _db_available(), reason="MySQL no disponible (revisa .env)")


@needs_db
@pytest.mark.parametrize("lid", [262, 39, 140, 135, 78, 61])
def test_datos_reales(lid):
    from analisis_model.extra_data import load_extra_matches

    m, excluded = load_extra_matches(lid)
    assert m["season"].min() >= 2022
    assert set(m["status"]) <= {"FT", "AET", "PEN"}
    if lid != 262:
        assert m["round"].str.match(r"^Regular Season - \d+$").all()
    s = m[m["has_stats"]]
    assert (s[["corners_h", "corners_a", "sot_h", "sot_a", "cards_h", "cards_a"]] >= 0).all().all()
    # cada roja cuenta como una tarjeta más
    assert (s["cards_h"] == s["yellow_h"] + s["red_h"]).all()
    assert s["has_stats"].mean() > 0.95
    if lid == 262:
        assert not m.loc[m["fixture_id"] == 292, "has_stats"].any()  # estadísticas vacías de la API


@needs_db
def test_datos_reales_con_corte_sin_fugas():
    """Liga real (Ligue 1 2024): ningún motor nuevo cambia sus predicciones hasta
    un día si se alteran los partidos de ese día en adelante."""
    from analisis_model.extra_data import load_extra_matches

    m, _ = load_extra_matches(61)
    m = m[m["season"] <= 2024]
    for name in ("córners", "tarjetas con árbitro", "primer tiempo: Dixon-Coles actual × fracción"):
        spec = ENGINES[name]
        target = m[m["season"] == 2024]
        cut = sorted(target["date"].unique())[20]
        small = m[m["date"] <= cut]  # solo hasta el día del corte, para que sea rápido
        a = walk_forward_extra(small, build_engine(spec), 2024)
        b = walk_forward_extra(_alter_from(small, cut), build_engine(spec), 2024)
        cols = [c for c in a.columns if c.startswith(("mu_", "ht_p"))]
        pd.testing.assert_frame_equal(a[cols], b[cols])
        assert (pd.to_datetime(a["last_history_date"]) < pd.to_datetime(a["date"])).all()


# ------------------------------------------------------------- servicio
def _approved_file(tmp_path, approve: dict[int, list[str]]):
    """Archivo de aprobados de prueba: los mercados de `approve` aprobados, el resto no."""
    leagues = {}
    for lid in (262, 39, 140, 135, 78, 61):
        mk = {}
        for market in MARKETS:
            kind = MARKETS[market]["kind"]
            if kind in ("total", "team"):
                spec = {"kind": "count", "stat": MARKETS[market]["stat"], "xi": 0.002, "ridge": 10.0}
                if MARKETS[market].get("referee"):
                    spec["ref_ridge"] = 20.0
                choice = {"spec": spec, "family": "negbin"}
            elif market == "first_half_result":
                choice = {"spec": {"kind": "ht_dc", "xi": 0.002, "ridge": 5.0}, "family": None}
            else:
                choice = {"spec": {"kind": "ft_scaled", "dc": EU_DC}, "family": None}
            mk[market] = {"approved": market in approve.get(lid, []), "reasons": [],
                          "model_version": market_model_version(market, lid, choice), **choice}
        leagues[str(lid)] = {"name": str(lid), "markets": mk}
    path = tmp_path / "aprobados.json"
    path.write_text(json.dumps({"test_season": 2025, "tuned_on_seasons": [2023, 2024], "leagues": leagues}),
                    encoding="utf-8")
    return path


def _fixture_2025(lid: int) -> int:
    from analisis_model.extra_data import load_extra_matches

    m, _ = load_extra_matches(lid)
    s = m[(m["season"] == 2025) & m["has_stats"]].sort_values("date")
    return int(s.iloc[len(s) // 2]["api_fixture_id"])


@needs_db
def test_servicio_extra_markets_solo_aprobados(tmp_path):
    from fastapi.testclient import TestClient

    from analisis_model.service import create_app

    path = _approved_file(tmp_path, {39: ["corners_total", "corners_team", "cards_total", "first_half_result",
                                          "first_half_goals"]})
    pl, lmx = _fixture_2025(39), _fixture_2025(262)
    with TestClient(create_app(extra_markets_path=path)) as c:
        body = c.post("/predictions", json={"fixture_ids": [pl, lmx]}).json()
        health = c.get("/health").json()
    assert body["response_schema_version"] == 3 and body["errors"] == []
    got = {p["fixture_id"]: p for p in body["predictions"]}
    em = got[pl]["extra_markets"]
    assert set(em) == {"corners", "cards", "first_half"}  # sin tiros a puerta: no aprobados
    assert set(em["corners"]) == {"total", "home", "away"}
    tot = em["corners"]["total"]
    assert set(tot) == {"model_version", "expected", "distribution", "distribution_max", "lines"}
    assert sum(tot["distribution"]) == pytest.approx(1)
    assert set(tot["lines"]) == {f"{s}_{x}_5" for s in ("over", "under") for x in range(7, 13)}
    assert tot["lines"]["over_9_5"] + tot["lines"]["under_9_5"] == pytest.approx(1)
    assert tot["model_version"].startswith("mk1-crn-tot-l39-")
    assert set(em["corners"]["home"]["lines"]) == {f"{s}_{x}_5" for s in ("over", "under") for x in range(3, 7)}
    assert em["cards"]["total"]["referee_used"] is False  # el árbitro con árbitro no está aprobado
    assert set(em["cards"]["total"]["lines"]) == {f"{s}_{x}_5" for s in ("over", "under") for x in range(2, 7)}
    fh = em["first_half"]
    assert fh["result"]["home"] + fh["result"]["draw"] + fh["result"]["away"] == pytest.approx(1)
    assert set(fh["goals"]["lines"]) == {"over_0_5", "under_0_5", "over_1_5", "under_1_5"}
    assert got[lmx]["extra_markets"] == {}  # Liga MX: nada aprobado en este archivo
    h = {l["api_football_id"]: l for l in health["extra_markets"]["leagues"]}
    assert health["extra_markets"]["loaded"] is True
    assert h[39]["approved"] == sorted(["corners_total", "corners_team", "cards_total", "first_half_result",
                                        "first_half_goals"])
    assert h[262]["approved"] == []


@needs_db
def test_servicio_sin_archivo_no_trae_extra_markets(tmp_path):
    from fastapi.testclient import TestClient

    from analisis_model.service import create_app

    with TestClient(create_app(extra_markets_path=tmp_path / "no-existe.json")) as c:
        body = c.post("/predictions", json={"fixture_ids": [_fixture_2025(39)]}).json()
        health = c.get("/health").json()
    assert "extra_markets" not in body["predictions"][0]
    assert health["extra_markets"]["loaded"] is False


@needs_db
def test_servicio_extra_markets_sin_fugas(tmp_path):
    """El servicio ajusta los mercados adicionales con días anteriores: alterar
    las estadísticas del día del partido y posteriores no cambia nada."""
    from fastapi.testclient import TestClient

    from analisis_model.extra_data import load_extra_matches
    from analisis_model.service import create_app

    path = _approved_file(tmp_path, {39: list(MARKETS)})
    fid = _fixture_2025(39)
    real = {39: load_extra_matches(39)[0]}
    date = real[39].loc[real[39]["api_fixture_id"] == fid, "date"].iloc[0]
    altered = {39: _alter_from(real[39], date)}
    outs = []
    for data in (real, altered):
        with TestClient(create_app(extra_markets_path=path, extra_loader=lambda lid, d=data: d[lid])) as c:
            outs.append(c.post("/predictions", json={"fixture_ids": [fid]}).json()["predictions"][0]["extra_markets"])
    assert outs[0] == outs[1]
    assert set(outs[0]) == {"corners", "shots_on_target", "cards", "first_half"}


@needs_db
def test_servicio_coincide_con_la_evaluacion_final():
    """Con el archivo real de aprobados: lo que devuelve el servicio para
    partidos de 2025 es lo mismo que predijo la evaluación final."""
    from fastapi.testclient import TestClient

    from analisis_model.extra_markets import APPROVED_FILE
    from analisis_model.service import create_app

    pred_file = APPROVED_FILE.parent / "mercados-predicciones-2025.csv"
    if not (APPROVED_FILE.exists() and pred_file.exists()):
        pytest.skip("Falta la evaluación final (python run_mercados.py todo)")
    approved = json.loads(APPROVED_FILE.read_text(encoding="utf-8"))
    pred = pd.read_csv(pred_file)
    checked = 0
    with TestClient(create_app()) as c:
        for lid, entry in approved["leagues"].items():
            ok = [k for k, v in entry["markets"].items() if v["approved"]]
            # los partidos de 2025 ya tienen árbitro: si la variante con árbitro está aprobada,
            # el servicio debe usarla en lugar de la de sin árbitro
            if "cards_total_referee" in ok:
                ok = [k for k in ok if k != "cards_total"]
            if not ok:
                continue
            fids = pred[(pred["league"] == int(lid)) & pred["market"].isin(ok)]["fixture_id"].drop_duplicates()
            fids = fids.sample(3, random_state=1).tolist()
            from analisis_model.extra_data import load_extra_matches

            m = load_extra_matches(int(lid))[0].set_index("fixture_id")
            api = [int(m.loc[f, "api_fixture_id"]) for f in fids]
            body = c.post("/predictions", json={"fixture_ids": api}).json()
            got = {p["fixture_id"]: p.get("extra_markets", {}) for p in body["predictions"]}
            for f, a in zip(fids, api):
                em = got[a]
                for market in ok:
                    rows = pred[(pred["league"] == int(lid)) & (pred["market"] == market) & (pred["fixture_id"] == f)]
                    for r in rows.itertuples():
                        if market == "first_half_result":
                            v = em["first_half"]["result"][r.line]
                        else:
                            group = {"corners": "corners", "sot": "shots_on_target", "cards": "cards"}.get(
                                MARKETS[market].get("stat"), "first_half")
                            if market == "first_half_goals":
                                leaf = em["first_half"]["goals"]
                                key = r.line
                            elif MARKETS[market]["kind"] == "team":
                                side, _, rest = r.line.partition("_")
                                leaf, key = em[group][side], rest
                            else:
                                leaf, key = em[group]["total"], r.line
                            v = leaf["lines"][key]
                            if group == "cards":
                                assert leaf["referee_used"] is (market == "cards_total_referee")
                        # el servicio arranca cada ajuste desde cero y la evaluación desde el día
                        # anterior; el optimizador converge al mismo punto con diferencias pequeñas
                        assert v == pytest.approx(r.p_model, abs=2e-3), (lid, market, r.line)
                        checked += 1
    if checked == 0:
        pytest.skip("Ningún mercado aprobado")
    logging.getLogger(__name__).info("comparadas %d probabilidades", checked)
