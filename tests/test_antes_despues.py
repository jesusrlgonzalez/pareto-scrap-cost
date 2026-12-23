"""Antes y después de un cambio: detecta una mejora real y no celebra los vaivenes de la línea."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scrap_copq import antes_despues as ad, intake

FECHAS = pd.date_range("2025-07-01", "2025-11-05", freq="7D")


@pytest.fixture(scope="module")
def planta():
    data, _ = intake.validate(intake.read_workbook(intake.example_with_errors()))
    cat = data["catalog"].set_index("producto")
    return data["prod"], cat["costo_material_mxn"] + cat["costo_conversion_mxn"]


def _mejorar(prod, linea, fecha, factor=0.6):
    out = prod.copy()
    k = (out["linea"] == linea) & (out["fecha"] >= fecha)
    out.loc[k, "piezas_scrap"] = np.round(out.loc[k, "piezas_scrap"] * factor)
    return out


def test_rarely_claims_an_improvement_nobody_made(planta):
    prod, costo = planta
    v = [ad.comparar(prod, li, f, costo)["veredicto"] for li in ("L1", "L2", "L3") for f in FECHAS]
    assert len(v) == 57 and v.count("bajó") <= 1


def test_detects_a_real_improvement_most_of_the_time(planta):
    prod, costo = planta
    v = [ad.comparar(_mejorar(prod, li, f), li, f, costo)["veredicto"] for li in ("L1", "L2", "L3") for f in FECHAS]
    assert v.count("bajó") >= 50


def test_readme_example_is_the_one_the_demo_shows(planta):
    prod, costo = planta
    r = ad.comparar(prod, "L3", "2025-10-06", costo)
    assert r["dif_hi"] < 0 and r["veredicto"] == "no demostrado"        # la comparación simple sí diría «bajó»
    readme = (Path(__file__).resolve().parents[1] / "README.es.md").read_text(encoding="utf-8")
    assert f"de {r['antes']:.2%} a {r['despues']:.2%}".replace("%", " %") in readme
    assert f"en {r['parecidas']:.0%} de {r['fechas_previas']} fechas".replace("%", " %") in readme


def test_saving_is_scrap_avoided_at_cost(planta):
    prod, costo = planta
    f = pd.Timestamp("2025-10-06")
    r = ad.comparar(_mejorar(prod, "L1", f), "L1", f, costo)
    post = prod[(prod["linea"] == "L1") & (prod["fecha"] >= f) & (prod["fecha"] < f + pd.Timedelta(weeks=8))]
    unitario = np.average(post["producto"].map(costo), weights=post["piezas_producidas"])
    assert r["ahorro_semana"] * r["semanas_despues"] == pytest.approx(-r["diferencia"] * post["piezas_producidas"].sum() * unitario)
    assert r["ahorro_lo"] < r["ahorro_semana"] < r["ahorro_hi"]


def test_short_windows_and_missing_history_are_said(planta):
    prod, costo = planta
    assert not ad.comparar(prod, "L1", "2025-01-15", costo)["ok"]
    f = pd.Timestamp("2025-03-10")
    r = ad.comparar(_mejorar(prod, "L1", f, 0.3), "L1", f, costo)
    assert r["veredicto"] == "falta historia" and "No lo des por demostrado" in ad.explicar(r)
