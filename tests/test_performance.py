"""Pruebas de reports/desempeno.json (run_desempeno.py) y de GET /performance.

Las de forma del JSON se omiten si el archivo no existe. Las del endpoint no
necesitan MySQL: el servicio arranca igual sin base (solo no valida los mapas)."""
import json

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from analisis_model.service import PERFORMANCE_FILE, create_app
from run_desempeno import DISAGREEMENT_GROUPS, LEAGUE_IDS, SEASONS, disagreement_block

needs_file = pytest.mark.skipif(not PERFORMANCE_FILE.exists(), reason="Falta reports/desempeno.json (run_desempeno.py)")


@pytest.fixture(scope="module")
def perf() -> dict:
    return json.loads(PERFORMANCE_FILE.read_text(encoding="utf-8"))


# ------------------------------------------------------------ forma del JSON
@needs_file
def test_top_level_shape(perf):
    for k in ("generado", "temporadas", "prueba_final", "ligas", "uno_x_dos", "desacuerdo", "mercados_nuevos",
              "definiciones", "verificacion"):
        assert k in perf, k
    assert perf["temporadas"] == list(SEASONS)
    assert perf["prueba_final"] == 2025
    for k in ("log_loss", "brier", "calibracion", "intervalo_de_confianza", "desacuerdo"):
        assert perf["definiciones"][k]["texto"]
    assert perf["verificacion"]["coinciden"] == perf["verificacion"]["total"]


@needs_file
def test_1x2_shape(perf):
    ligas = perf["uno_x_dos"]["ligas"]
    assert set(ligas) == {str(l) for l in LEAGUE_IDS}
    for L in ligas.values():
        assert L["model_version"]
        assert [t["temporada"] for t in L["temporadas"]] == list(SEASONS)
        for t in L["temporadas"]:
            assert t["prueba_final"] == (t["temporada"] == 2025)
            assert t["partidos_con_mercado"] + t["excluidos"]["sin_momios_de_cierre"] == t["partidos"]
            for src in ("modelo", "mercado"):
                m = t[src]
                assert m["partidos"] == t["partidos_con_mercado"]
                assert 0 < m["log_loss"] < 2 and 0 < m["brier"] < 2 and 0 <= m["acierto"] <= 1
                cal = t["calibracion"][src]
                assert len(cal) == 10
                assert sum(r["casos"] for r in cal) == 3 * t["partidos_con_mercado"]
            d = t["diferencia"]["log_loss"]
            assert d["desde"] <= d["media"] <= d["hasta"]
            assert d["media"] == pytest.approx(t["modelo"]["log_loss"] - t["mercado"]["log_loss"])


@needs_file
def test_new_markets_shape(perf):
    mk = perf["mercados_nuevos"]
    assert mk["temporada"] == 2025 and mk["mercados"]
    for m in mk["mercados"]:
        assert set(m["ligas"]) == {str(l) for l in LEAGUE_IDS}
        for L in m["ligas"].values():
            assert isinstance(L["aprobado"], bool)
            d = L["log_loss"]["diferencia"]
            assert d["desde"] <= d["media"] <= d["hasta"]
            assert L["lineas"] and L["calibracion"]["modelo"]
    assert mk["aprobados"] == sum(L["aprobado"] for m in mk["mercados"] for L in m["ligas"].values())


# -------------------------------------------------------------- desacuerdo
@needs_file
def test_disagreement_groups_add_up(perf):
    """Los cuatro grupos suman todos los partidos con mercado de cada liga, y
    esos son los de la sección 1X2 de las mismas temporadas."""
    ligas_1x2 = perf["uno_x_dos"]["ligas"]
    for period in perf["desacuerdo"]["periodos"].values():
        total = 0
        for lid, B in period["ligas"].items():
            assert [g["id"] for g in B["grupos"]] == [g[0] for g in DISAGREEMENT_GROUPS]
            assert sum(g["partidos"] for g in B["grupos"]) == B["partidos"]
            assert sum(g["favorito_distinto"]["partidos"] for g in B["grupos"]) == B["favorito_distinto"]["partidos"]
            expected = sum(t["partidos_con_mercado"] for t in ligas_1x2[lid]["temporadas"]
                           if t["temporada"] in period["temporadas"])
            assert B["partidos"] == expected
            fd = B["favorito_distinto"]
            assert fd["tuvo_razon_modelo"] + fd["tuvo_razon_mercado"] + fd["ninguno"] == fd["partidos"]
            total += B["partidos"]
        assert period["total"]["partidos"] == total
        assert sum(g["partidos"] for g in period["total"]["grupos"]) == total


def test_disagreement_block_synthetic():
    """Bordes de los grupos [desde, hasta) y conteo del favorito distinto."""
    rows = [  # (modelo, mercado, resultado) → mayor diferencia en puntos
        ((0.50, 0.30, 0.20), (0.48, 0.30, 0.22), "H"),  # 2 → menos de 5
        ((0.50, 0.30, 0.20), (0.45, 0.30, 0.25), "H"),  # 5 → de 5 a 10
        ((0.50, 0.30, 0.20), (0.40, 0.30, 0.30), "A"),  # 10 → de 10 a 15
        ((0.30, 0.30, 0.40), (0.50, 0.30, 0.20), "H"),  # 20 → más de 15, favorito distinto, acierta el mercado
        ((0.45, 0.30, 0.25), (0.25, 0.30, 0.45), "D"),  # 20 → más de 15, favorito distinto, ninguno
        ((0.50, 0.30, 0.20), (np.nan, np.nan, np.nan), "H"),  # sin mercado: no cuenta
    ]
    df = pd.DataFrame({
        **{c: [r[0][i] for r in rows] for i, c in enumerate(("dc_home", "dc_draw", "dc_away"))},
        **{c: [r[1][i] for r in rows] for i, c in enumerate(("pin_home", "pin_draw", "pin_away"))},
        "result": [r[2] for r in rows],
    })
    b = disagreement_block(df)
    assert b["partidos"] == 5
    assert [g["partidos"] for g in b["grupos"]] == [1, 1, 1, 2]
    assert b["favorito_distinto"] == {"partidos": 2, "tuvo_razon_modelo": 0, "tuvo_razon_mercado": 1, "ninguno": 1}
    top = b["grupos"][3]
    assert top["acierto_modelo"] == 0 and top["acierto_mercado"] == 0.5


# ------------------------------------------------------------------ servicio
def test_endpoint_without_file(tmp_path):
    with TestClient(create_app(performance_path=tmp_path / "desempeno.json")) as c:
        r = c.get("/performance")
        assert r.status_code == 503
        assert "run_desempeno.py" in r.json()["detail"]
        h = c.get("/health")
        assert h.status_code == 200
        assert h.json()["performance"] == {"loaded": False, "file": "reports/desempeno.json", "generated_at": None,
                                           "error": h.json()["performance"]["error"]}
        assert h.json()["performance"]["error"]


def test_endpoint_with_invalid_file(tmp_path):
    p = tmp_path / "desempeno.json"
    p.write_text("{no es json", encoding="utf-8")
    with TestClient(create_app(performance_path=p)) as c:
        assert c.get("/performance").status_code == 503
        assert c.get("/health").json()["performance"]["loaded"] is False


def test_endpoint_returns_file_as_is(tmp_path):
    data = {"generado": "2026-12-06T10:00:00-06:00", "temporadas": [2023, 2024, 2025], "x": {"ñ": [1, 2.5, None]}}
    p = tmp_path / "desempeno.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with TestClient(create_app(performance_path=p)) as c:
        r = c.get("/performance")
        assert r.status_code == 200 and r.json() == data
        perf = c.get("/health").json()["performance"]
        assert perf["loaded"] is True and perf["generated_at"] == data["generado"] and perf["error"] is None
