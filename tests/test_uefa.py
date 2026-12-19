"""Pruebas del estudio de competiciones europeas (run_uefa.py). Con datos
simulados, no necesitan MySQL; la última repite la del corte con datos reales."""
import itertools
import json
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

import run_uefa
from analisis_model import uefa
from analisis_model.config import PARAMS_EUROPE_FILE
from analisis_model.db import get_engine
from analisis_model.models import DixonColesModel

DC = {"xi": 0.003, "ridge": 5.0, "newcomer_prior": 0.4}
KINDS = ["naive", "freq", "ajuste", "conjunto", "elo"]
TRUE_S = dict(zip(uefa.LEAGUE_IDS, (0.35, 0.10, 0.0, -0.10, -0.35)))
P = ["p_home", "p_draw", "p_away"]


def simulate(seasons, n_teams=8, n_euro=80, seed=1):
    """Cinco ligas con fuerza conocida (TRUE_S): liga regular ida y vuelta y
    `n_euro` partidos europeos por temporada."""
    rng = np.random.default_rng(seed)
    team = {lg: [100 * k + i for i in range(n_teams)] for k, lg in enumerate(uefa.LEAGUE_IDS)}
    att = {t: rng.normal(0, 0.2) for v in team.values() for t in v}
    dfn = {t: rng.normal(0, 0.2) for t in att}
    rows = []

    def add(s, date, h, a, lh, la, comp, rnd, neutral=False):
        g, e = TRUE_S[lh] - TRUE_S[la], 0.125 if neutral else 0.25
        x = rng.poisson(np.exp(0.15 + e + att[h] + dfn[a] + g))
        y = rng.poisson(np.exp(0.15 + (e if neutral else 0) + att[a] + dfn[h] - g))
        rows.append(dict(fixture_id=len(rows) + 1, season=s, date=date, kickoff_utc=date, round=rnd, status="FT",
                         home_id=h, away_id=a, home_name=str(h), away_name=str(a), home_goals=x, away_goals=y,
                         competition_api_id=comp))

    for s in seasons:
        start = pd.Timestamp(f"{s}-08-05")
        for lg, ts in team.items():
            pairs = list(itertools.permutations(ts, 2))
            for i, j in enumerate(rng.permutation(len(pairs))):
                h, a = pairs[j]
                add(s, start + pd.Timedelta(days=int(i * 280 / len(pairs))), h, a, lg, lg, lg, f"Regular Season - {i % 34 + 1}")
        for i in range(n_euro):
            last = i == n_euro - 1
            lh, la = rng.choice(uefa.LEAGUE_IDS, 2, replace=False)
            day = start + pd.Timedelta(days=290 if last else int(40 + (i // 4) * 4 * 230 / n_euro))
            add(s, day, int(rng.choice(team[lh])), int(rng.choice(team[la])), int(lh), int(la), 2,
                "Final" if last else "League Stage - 1", last)
    df = pd.DataFrame(rows)
    return uefa.load_uefa(loader=lambda c: df[df["competition_api_id"] == c].reset_index(drop=True))


def with_ratings(dom, euro):
    euro = euro.reset_index(drop=True)
    return pd.concat([euro, uefa.league_ratings(dom, euro, DC)], axis=1)


@pytest.fixture(scope="module")
def sim():
    dom, eu = simulate((2022, 2023))
    return dom, uefa.ours_finished(eu)


def spec(kind):
    return {"kind": kind, "params": run_uefa.A_PRIORI.get(kind, {})}


# --------------------------------------------------------------------- corte
def scramble(df, mask):
    """Cambia por completo los marcadores de `mask` (goleadas al azar)."""
    out, rng = df.copy(), np.random.default_rng(9)
    for c in ("home_goals", "away_goals"):
        out.loc[mask, c] = rng.integers(0, 9, int(mask.sum()))
    return uefa.add_result(out)


def check_cut(dom, euro, specs, season):
    """Cambiar los resultados del día D y posteriores no mueve ninguna
    predicción hasta D incluido; cambiar los anteriores sí la mueve. `specs`:
    nombres de enfoque (valores del piloto) o especificaciones completas."""
    days = np.sort(euro.loc[euro["season"] == season, "date"].unique())
    D = pd.Timestamp(days[len(days) // 2])
    base = with_ratings(dom, euro)
    future = with_ratings(scramble(dom, dom["date"] >= D), scramble(euro, euro["date"] >= D))
    past = with_ratings(scramble(dom, dom["date"] < D), scramble(euro, euro["date"] < D))
    for sp in specs:
        sp = spec(sp) if isinstance(sp, str) else sp
        kind = sp["kind"]
        a = uefa.walk_forward(sp, dom, base, season)
        b = uefa.walk_forward(sp, scramble(dom, dom["date"] >= D), future, season)
        c = uefa.walk_forward(sp, scramble(dom, dom["date"] < D), past, season)
        upto, on = a["date"] <= D, a["date"] == D
        assert on.any() and (a["date"] > D).any()
        np.testing.assert_array_equal(a.loc[upto, P], b.loc[upto, P], err_msg=kind)
        assert not np.allclose(a.loc[on, P], c.loc[on, P], atol=1e-3), kind


def test_cada_prediccion_usa_solo_dias_anteriores(sim):
    check_cut(*sim, KINDS, 2023)


def chosen_spec():
    if not run_uefa.SELECTION_FILE.exists():
        pytest.skip("Todavía no existe reports/europa-seleccion.json")
    sel = json.loads(run_uefa.SELECTION_FILE.read_text(encoding="utf-8"))
    return {"kind": sel["kind"], "params": sel["params"]}


def test_enfoque_elegido_usa_solo_dias_anteriores(sim):
    """El enfoque y los parámetros de europa-seleccion.json, más la referencia
    ingenua y la de frecuencia contra las que se compara en la prueba final."""
    check_cut(*sim, [chosen_spec(), {"kind": "naive"}, {"kind": "freq"}], 2023)


# ------------------------------------------------------------------- modelos
def test_probabilidades_suman_uno(sim):
    dom, euro = sim
    e = with_ratings(dom, euro)
    for kind in KINDS:
        p = uefa.walk_forward(spec(kind), dom, e, 2023)[P].to_numpy()
        assert (p > 0).all() and np.allclose(p.sum(axis=1), 1)


def test_final_en_cancha_neutral_es_simetrica(sim):
    """En la final, intercambiar local y visitante solo intercambia las
    probabilidades; en un partido normal no."""
    dom, euro = sim
    e = with_ratings(dom, euro)
    last = e.index[(e["season"] == 2023) & e["neutral"]][0]
    sw = euro.copy()
    for c in ("id", "league", "name"):
        sw.loc[last, [f"home_{c}", f"away_{c}"]] = euro.loc[last, [f"away_{c}", f"home_{c}"]].to_numpy()
    for neutral in (True, False):
        a, b = euro.copy(), sw.copy()
        a.loc[last, "neutral"] = b.loc[last, "neutral"] = neutral
        a, b = with_ratings(dom, a), with_ratings(dom, b)
        for kind in KINDS:
            pa = uefa.walk_forward(spec(kind), dom, a, 2023)[P].iloc[-1].to_numpy()
            pb = uefa.walk_forward(spec(kind), dom, b, 2023)[P].iloc[-1].to_numpy()
            assert np.allclose(pa, pb[::-1], atol=1e-6) == neutral, (kind, neutral)


def test_recupera_la_fuerza_de_las_ligas():
    dom, eu = simulate((2022, 2023, 2024), n_euro=250)
    e = with_ratings(dom, uefa.ours_finished(eu))
    end = e["date"].max() + pd.Timedelta(days=1)
    r = run_uefa.league_strength(dom, e, run_uefa.A_PRIORI, end)
    got = {x["league"]: x for x in r["rows"]}
    for lg, s in TRUE_S.items():
        assert abs(got[lg]["s"] - s) < 0.15 and abs(got[lg]["joint"] - s) < 0.15
    assert got[39]["elo"] > got[61]["elo"]
    m = run_uefa.evaluate(dom, e, [spec(k) for k in run_uefa.GRIDS], [2024], 1)[0]["models"]
    assert all(m[k]["vs_naive"]["log_loss"]["high"] < 0 for k in run_uefa.GRIDS)


def test_conjunto_con_una_liga_es_el_dixon_coles_de_siempre(sim):
    """Sin partidos europeos y con una liga, el modelo conjunto da lo mismo que
    DixonColesModel: verifica gradiente, pesos, ridge y ascendidos."""
    d = sim[0][sim[0]["league"] == 39].reset_index(drop=True)
    d = d[~((d["season"] == 2022) & ((d["home_id"] == 0) | (d["away_id"] == 0)))]  # 0 es «ascendido» en 2023
    end = d["date"].max() + pd.Timedelta(days=1)
    ref = DixonColesModel(**DC).fit(d, as_of=end)
    day = pd.DataFrame({"home_id": [0, 3], "away_id": [1, 5], "home_league": 39, "away_league": 39, "neutral": False})
    got = uefa.JointDixonColes(**DC).fit(d, sim[1].iloc[:0], end).predict(day)
    for r, g in zip(day.itertuples(), got):
        p = ref.predict(r.home_id, r.away_id)
        assert np.allclose(g, [p["p_home"], p["p_draw"], p["p_away"]], atol=2e-3)


def test_fases():
    for r, ph in {"3rd Qualifying Round": "previas", "Preliminary Round": "previas", "Play-offs": "previas",
                  "Playoff round": "previas", "Group A - 3": "grupos", "Group Stage - 1": "grupos",
                  "League Stage - 8": "grupos", "Knockout Round Play-offs": "eliminatorias",
                  "Round of 32": "eliminatorias", "Semi-finals": "eliminatorias", "Final": "eliminatorias"}.items():
        assert uefa.phase_of(r) == ph
    with pytest.raises(ValueError):
        uefa.phase_of("Ronda nueva")


# ------------------------------------------------------------------ protocolo
EXTRAS = {"stats": set(), "odds": [], "euro_odds": [], "odds_endpoints": [], "odds_last": None}
SMALL = {"ajuste": {"mode": ["unica"], "xi": [0.0], "ridge": [5.0, 60.0]},
         "conjunto": {"league_ridge": [20.0]}, "elo": {"k_league": [0.0, 10.0]}}


@pytest.fixture
def files(tmp_path, monkeypatch):
    """Archivos del estudio en una carpeta temporal y una rejilla pequeña."""
    for name in ("SELECTION_FILE", "FINAL_FILE", "SEEN_FILE", "OUT_JSON", "OUT_MD"):
        monkeypatch.setattr(run_uefa, name, tmp_path / getattr(run_uefa, name).name)
    monkeypatch.setattr(run_uefa, "REPORTS", tmp_path)
    monkeypatch.setattr(run_uefa, "GRIDS", SMALL)
    monkeypatch.setattr(run_uefa, "EXPECTED_MAIN", {(2, s): 110 for s in range(2022, 2026)})
    return tmp_path


@pytest.fixture(scope="module")
def sim5():
    """2022/23 a 2026/27 simuladas; 2026/27 con partidos «del piloto»."""
    dom, eu = simulate((2022, 2023, 2024, 2025, 2026), n_euro=110, seed=3)
    return dom, eu


def spy_on(monkeypatch):
    calls = []
    real = run_uefa.walk_forward

    def spy(s, d, e, y):
        calls.append((s["kind"], y, int(e["season"].max()), int(d["season"].max())))
        return real(s, d, e, y)

    monkeypatch.setattr(run_uefa, "walk_forward", spy)
    return calls


def pilot_n(eu):
    return len(run_uefa.seen_matches(eu))


def test_prueba_final_se_niega_sin_seleccion(files, sim5, monkeypatch):
    calls = spy_on(monkeypatch)
    with pytest.raises(SystemExit, match="europa-seleccion.json"):
        run_uefa.study(*sim5, EXTRAS, DC, 1, prueba_final=True)
    with pytest.raises(SystemExit, match="europa-seleccion.json"):
        run_uefa.run_final(*sim5, 1, False)
    assert not calls and not run_uefa.FINAL_FILE.exists()


def test_seleccion_se_guarda_antes_y_la_prueba_final_corre_una_vez(files, sim5, monkeypatch):
    from uefa_report import build_report

    dom, eu = sim5
    monkeypatch.setattr(run_uefa, "PILOT_N", pilot_n(eu))
    calls = spy_on(monkeypatch)
    order = []
    real_final = run_uefa.final_test
    monkeypatch.setattr(run_uefa, "final_test", lambda *a: (order.append(run_uefa.SELECTION_FILE.exists()), real_final(*a))[1])
    r = run_uefa.study(dom, eu, EXTRAS, DC, 1)
    assert order == [True]  # la selección ya estaba en disco cuando empezó la prueba final
    first = next(i for i, c in enumerate(calls) if c[1] == 2025)
    assert {c[1] for c in calls[:first]} == {2023, 2024} and all(c[2] <= 2024 and c[3] <= 2024 for c in calls[:first])
    final_calls = calls[first:]
    sel = json.loads(run_uefa.SELECTION_FILE.read_text(encoding="utf-8"))
    assert {c[0] for c in final_calls} == {sel["kind"], "naive", "freq"}  # solo el elegido y las referencias
    assert all(c[1] == 2025 and c[2] <= 2025 and c[3] <= 2025 for c in final_calls)
    assert not any(c[1] == 2026 or c[2] == 2026 for c in calls)  # 2026/27 nunca entra a un modelo
    fin = json.loads(run_uefa.FINAL_FILE.read_text(encoding="utf-8"))
    assert fin["selection"]["hash"] == sel["hash"] and fin["selection"]["params"] == sel["params"]
    assert len(fin["predictions"]) == fin["n"] and {"modelo_p_home", "ingenua_p_home", "frecuencia_p_home"} <= set(fin["predictions"][0])
    assert fin["decision"]["decision"] in ("PASA", "REPRUEBA", "NO CONCLUYE")
    assert "Decisión" in build_report(json.loads(json.dumps(r, default=run_uefa._json_default)))

    # segunda corrida: ni selección ni prueba final
    calls.clear()
    again = run_uefa.study(dom, eu, EXTRAS, DC, 1)
    assert not [c for c in calls if c[1] in (2023, 2024, 2025)] and again["final"]["created_at"] == fin["created_at"]
    with pytest.raises(SystemExit, match="repetir-prueba-final"):
        run_uefa.study(dom, eu, EXTRAS, DC, 1, prueba_final=True)
    assert not calls
    # repetirla exige la opción explícita y deja constancia
    run_uefa.study(dom, eu, EXTRAS, DC, 1, repetir=True)
    assert json.loads(run_uefa.FINAL_FILE.read_text(encoding="utf-8"))["repeated_from"] == fin["created_at"]


def test_prueba_final_rechaza_parametros_alterados(files, sim5, monkeypatch):
    dom, eu = sim5
    monkeypatch.setattr(run_uefa, "PILOT_N", pilot_n(eu))
    run_uefa.study(dom, eu, EXTRAS, DC, 1, seleccion=True)
    assert run_uefa.SELECTION_FILE.exists() and not run_uefa.FINAL_FILE.exists()
    sel = json.loads(run_uefa.SELECTION_FILE.read_text(encoding="utf-8"))
    sel["params"] = {**sel["params"], "zzz": 1}
    run_uefa.SELECTION_FILE.write_text(json.dumps(sel), encoding="utf-8")
    with pytest.raises(SystemExit, match="hash"):
        run_uefa.study(dom, eu, EXTRAS, DC, 1, prueba_final=True)
    assert not run_uefa.FINAL_FILE.exists()


def test_partidos_vistos_no_se_reescriben(files, sim5, monkeypatch):
    dom, eu = sim5
    n = pilot_n(eu)
    monkeypatch.setattr(run_uefa, "PILOT_N", n + 1)
    with pytest.raises(SystemExit, match="esperaba"):
        run_uefa.record_seen(eu, None)
    monkeypatch.setattr(run_uefa, "PILOT_N", n)
    first = run_uefa.record_seen(eu, {"n": n})
    assert first["n"] == n and len(first["fixture_ids"]) == n
    assert run_uefa.record_seen(eu, None)["created_at"] == first["created_at"]
    assert run_uefa.model_data(dom, eu, DC)["season"].max() == 2025  # 2026/27 no entra a los modelos


def test_regla_de_decision():
    def m(low, high, ok=True):
        return {"vs_naive": {"log_loss": {"mean": (low + high) / 2, "low": low, "high": high}},
                "vs_freq": {"log_loss": {"high": -1}}, "calibration_ok": ok, "n": 113}
    assert run_uefa.decision(m(-0.05, -0.01))["decision"] == "PASA"
    assert run_uefa.decision(m(-0.05, -0.01, ok=False))["decision"] == "NO CONCLUYE"
    assert run_uefa.decision(m(0.01, 0.05))["decision"] == "REPRUEBA"
    assert run_uefa.decision(m(-0.05, 0.02))["decision"] == "NO CONCLUYE"


def test_el_servicio_no_usa_el_estudio():
    code = "import sys, analisis_model.service; sys.exit(any('uefa' in m for m in sys.modules))"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


# ---------------------------------------------------------------- datos reales
def _db() -> bool:
    try:
        with get_engine().connect():
            return True
    except Exception:
        return False


@pytest.mark.skipif(not _db(), reason="MySQL no disponible (revisa .env)")
def test_corte_con_datos_reales():
    """En 2024/25, temporada de selección: no se predice ningún partido de
    2026/27 (los vistos por el piloto y los nuevos quedan fuera)."""
    dom, eu = uefa.load_uefa()
    dc = json.loads(PARAMS_EUROPE_FILE.read_text(encoding="utf-8"))["dixon_coles"]
    assert dc == DC
    euro = uefa.ours_finished(eu)
    euro = euro[euro["season"] <= 2024].reset_index(drop=True)
    specs = KINDS + ([chosen_spec()] if run_uefa.SELECTION_FILE.exists() else [])
    check_cut(dom[dom["season"] <= 2024].reset_index(drop=True), euro, specs, 2024)
