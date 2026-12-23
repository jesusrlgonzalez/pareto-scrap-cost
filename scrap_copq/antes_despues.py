"""¿Bajó el scrap después de un cambio? Compara un antes y un después en una línea.

* Se comparan las mismas semanas a cada lado de la fecha del cambio; la semana del cambio cuenta desde ese día.
* El intervalo sale de un bootstrap por semanas completas: los días de una misma semana se parecen entre sí, y
  tratarlos como independientes daría una seguridad falsa.
* La diferencia se compara con las que la línea ya tenía en su historia, sin el cambio: se repite la misma cuenta en
  fechas anteriores. Si la línea solía moverse así, la mejora no está demostrada.
* Se muestra qué pasó en las demás líneas en las mismas fechas. Si también bajaron, la causa puede ser otra.

El resultado dice si el scrap cambió, no por qué: eso se confirma en piso.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SEMANAS, MIN_SEMANAS, NIVEL, REMUESTREOS, SEMILLA = 8, 4, 0.90, 4000, 7
MIN_FECHAS, MAX_PARECIDAS = 8, 0.10    # fechas anteriores necesarias y proporción tolerada de movimientos iguales o mayores


def _bloques(df: pd.DataFrame, inicio: pd.Timestamp) -> pd.DataFrame:
    """Suma piezas por bloques de 7 días contados desde ``inicio``."""
    return df.groupby((df["fecha"] - inicio).dt.days // 7)[["piezas_scrap", "piezas_producidas"]].sum()


def _tasas(b: pd.DataFrame, rng: np.random.Generator) -> np.ndarray:
    i = rng.integers(0, len(b), size=(REMUESTREOS, len(b)))
    x, n = b["piezas_scrap"].to_numpy(float), b["piezas_producidas"].to_numpy(float)
    return x[i].sum(axis=1) / n[i].sum(axis=1)


def _tasa(b: pd.DataFrame) -> float:
    return float(b["piezas_scrap"].sum() / b["piezas_producidas"].sum())


def _historia(prod: pd.DataFrame, cambio: pd.Timestamp, ventana: pd.Timedelta) -> np.ndarray:
    """La misma diferencia en fechas anteriores, con ventanas que terminan antes del cambio."""
    out, f = [], prod["fecha"].min() + ventana
    while f + ventana <= cambio:
        a = prod[(prod["fecha"] >= f - ventana) & (prod["fecha"] < f)]
        d = prod[(prod["fecha"] >= f) & (prod["fecha"] < f + ventana)]
        if len(a) and len(d):
            out.append(_tasa(d) - _tasa(a))
        f += pd.Timedelta(days=7)
    return np.array(out)


def comparar(prod: pd.DataFrame, linea: str, cambio, costo_unitario: pd.Series, semanas: int = SEMANAS) -> dict:
    """``costo_unitario``: pesos perdidos por cada pieza desechada, por producto."""
    cambio = pd.Timestamp(cambio).normalize()
    ventana = pd.Timedelta(days=7 * semanas)
    p = prod[(prod["fecha"] >= cambio - ventana) & (prod["fecha"] < cambio + ventana)]
    mia, resto = p[p["linea"] == linea], p[p["linea"] != linea]
    a = _bloques(mia[mia["fecha"] < cambio], cambio - ventana)
    d = _bloques(mia[mia["fecha"] >= cambio], cambio)
    if min(len(a), len(d)) < MIN_SEMANAS:
        return dict(ok=False, motivo=f"Hacen falta al menos {MIN_SEMANAS} semanas de {linea} antes y después del {cambio:%d/%m/%Y}; "
                                     f"hay {len(a)} y {len(d)}.")
    rng = np.random.default_rng(SEMILLA)
    boot = _tasas(d, rng) - _tasas(a, rng)
    lo, hi = (float(v) for v in np.quantile(boot, [(1 - NIVEL) / 2, (1 + NIVEL) / 2]))
    antes, despues = _tasa(a), _tasa(d)
    dif = despues - antes
    previas = _historia(prod[prod["linea"] == linea], cambio, ventana)
    parecidas = float((np.abs(previas) >= abs(dif)).mean()) if len(previas) >= MIN_FECHAS else None
    if lo <= 0 <= hi:
        veredicto = "no se distingue"
    elif parecidas is None:
        veredicto = "falta historia"
    elif parecidas > MAX_PARECIDAS:
        veredicto = "no demostrado"
    else:
        veredicto = "bajó" if hi < 0 else "subió"

    post = mia[mia["fecha"] >= cambio]
    unitario = float((post["producto"].map(costo_unitario) * post["piezas_producidas"]).sum() / post["piezas_producidas"].sum())
    pesos_semana = float(post["piezas_producidas"].sum()) * unitario / len(d)     # por punto de tasa, a la semana
    ra, rd = resto[resto["fecha"] < cambio], resto[resto["fecha"] >= cambio]
    otras = _tasa(rd) - _tasa(ra) if len(ra) and len(rd) else None
    return dict(ok=True, linea=linea, cambio=cambio, semanas_antes=len(a), semanas_despues=len(d), antes=antes, despues=despues,
                diferencia=dif, fechas_previas=len(previas), parecidas=parecidas, dif_lo=lo, dif_hi=hi, otras_lineas=otras,
                ahorro_semana=-dif * pesos_semana, ahorro_lo=-hi * pesos_semana, ahorro_hi=-lo * pesos_semana,
                veredicto=veredicto)


def explicar(r: dict) -> str:
    """El veredicto en una o dos frases, para quien decide."""
    puntos = f"{100 * r['diferencia']:+.2f} puntos (intervalo {NIVEL:.0%}: {100 * r['dif_lo']:+.2f} a {100 * r['dif_hi']:+.2f})"
    if r["veredicto"] == "no se distingue":
        return f"El scrap de {r['linea']} cambió {puntos}. El intervalo incluye el cero: con estos datos no se distingue de nada."
    if r["veredicto"] == "falta historia":
        return (f"El scrap de {r['linea']} cambió {puntos}, pero falta historia anterior para saber si la línea ya se movía así. "
                "No lo des por demostrado.")
    if r["veredicto"] == "no demostrado":
        return (f"El scrap de {r['linea']} cambió {puntos}. Parece un cambio, pero en {r['parecidas']:.0%} de {r['fechas_previas']} fechas "
                "anteriores, sin él, la línea se movió igual o más. No está demostrado.")
    pesos = abs(r["ahorro_semana"])
    lo, hi = sorted((abs(r["ahorro_lo"]), abs(r["ahorro_hi"])))
    return (f"El scrap de {r['linea']} {r['veredicto']}: {puntos}. Son unos ${pesos:,.0f} por semana {'menos' if r['veredicto'] == 'bajó' else 'más'} "
            f"(${lo:,.0f} a ${hi:,.0f}), y la línea casi nunca se había movido así antes. Confirma la causa en piso.")
