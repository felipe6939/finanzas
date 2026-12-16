"""Cuadre de cuentas: saldo real frente al de la app, hasta que la diferencia quede en 0."""
import sqlite3

import pytest

from finanzas.services import cuadre, movimientos, saldos
from finanzas.services.errores import ErrorValidacion
from tests.conftest import id_categoria, id_cuenta
from tests.test_web import web  # noqa: F401  (fixture)


def _mov(con, cuenta, tipo, valor, fecha="2026-11-17", cat="Mercado"):
    movimientos.crear(con, movimientos.DatosMovimiento(
        tipo=tipo, fecha=fecha, valor=valor, descripcion="x", cuenta_id=id_cuenta(con, cuenta),
        categoria_id=id_categoria(con, cat, tipo)))


def _cuenta(e, nombre):
    return next(c for c in e["cuentas"] if c["nombre"] == nombre)


def test_cuadre_hasta_que_la_diferencia_queda_en_cero(con):
    _mov(con, "Nequi", "ingreso", 1_000_000, cat="Salario")
    nequi, efectivo = id_cuenta(con, "Nequi"), id_cuenta(con, "Efectivo")
    cuadre.empezar(con, "2026-11-20", {nequi: 880_000, efectivo: 50_000, id_cuenta(con, "BBVA"): None})
    e = cuadre.estado(con)
    assert _cuenta(e, "Nequi")["diferencia"] == -120_000      # faltan salidas
    assert _cuenta(e, "Efectivo")["diferencia"] == 50_000     # faltan entradas
    assert _cuenta(e, "BBVA")["real"] is None                 # en blanco: no entra
    assert e["diferencia"] == -70_000 and not e["cuadrado"] and e["pendientes"] == 2

    _mov(con, "Nequi", "gasto", 70_000, fecha="2026-11-18")
    saldos.transferir(con, "2026-11-19", 50_000, nequi, efectivo, "cajero")
    _mov(con, "Nequi", "gasto", 30_000, fecha="2026-11-25")   # programado: después del cuadre, no cuenta
    e = cuadre.estado(con)
    assert e["cuadrado"] and e["diferencia"] == 0 and e["real"] == e["app"] == 930_000
    assert len(cuadre.registrado_durante(con, e)) == 3

    assert cuadre.terminar(con)["cuadrado"]
    assert cuadre.estado(con) is None
    assert cuadre.ultimos(con)[0]["diferencia_final"] == 0


def test_corregir_fecha_y_cancelar(con):
    nequi = id_cuenta(con, "Nequi")
    _mov(con, "Nequi", "ingreso", 100_000, fecha="2026-11-19", cat="Salario")
    cuadre.empezar(con, "2026-11-18", {nequi: 0})
    assert cuadre.estado(con)["cuadrado"]                     # el ingreso del 19 aún no cuenta
    cuadre.cambiar_fecha(con, "2026-11-20")
    assert cuadre.estado(con)["diferencia"] == -100_000
    cuadre.corregir(con, nequi, 100_000)
    cuadre.corregir(con, id_cuenta(con, "BBVA"), -5_000)      # agrega una cuenta; acepta negativos
    e = cuadre.estado(con)
    assert _cuenta(e, "Nequi")["diferencia"] == 0 and _cuenta(e, "BBVA")["diferencia"] == -5_000
    with pytest.raises(ErrorValidacion, match="abierto"):
        cuadre.empezar(con, "2026-11-20", {nequi: 1})
    cuadre.cancelar(con)
    assert cuadre.estado(con) is None and cuadre.ultimos(con) == []
    cuadre.empezar(con, "2026-11-20", {nequi: 1})              # ya se puede abrir otro


@pytest.mark.parametrize("fecha,reales,error", [
    ("2026-11-21", {1: 0}, "futura"),
    ("2026-11-01", {1: 0}, "anterior al inicio"),
    ("2026-11-20", {1: None}, "al menos una cuenta"),
    ("basura", {1: 0}, "no es válida"),
])
def test_validaciones(con, fecha, reales, error):
    with pytest.raises(ErrorValidacion) as e:
        cuadre.empezar(con, fecha, reales)
    assert error in " ".join(e.value.errores)


def test_solo_un_cuadre_abierto_en_la_base(con):
    cuadre.empezar(con, "2026-11-20", {id_cuenta(con, "Nequi"): 0})
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO cuadres (fecha) VALUES ('2026-11-20')")


def test_web_cuadre(web):
    r = web.get("/cuentas?vista=cuadre")
    assert r.status_code == 200 and "Empezar un cuadre" in r.text
    r = web.post("/cuentas/cuadre-empezar", data={"vista": "cuadre", "fecha": "2026-11-20",
                                                  "real_1": "-45.000", "real_4": "0", "real_2": ""})
    assert "Cuadre empezado" in r.text and "falta registrar dinero que salió" in r.text
    r = web.post("/movimientos/rapido", data={"texto": "45.000 almuerzo nequi", "fecha": "2026-11-19",
                                              "volver": "/cuentas?vista=cuadre"})
    assert "Registrado: Almuerzo" in r.text and "Cuadrado ✓" in r.text and "Registrado en este cuadre" in r.text
    r = web.post("/cuentas/cuadre-corregir", data={"vista": "cuadre", "cuenta": "4", "real": "20.000"})
    assert "Saldo real actualizado" in r.text and "+$ 20.000" in r.text
    r = web.post("/cuentas/cuadre-terminar", data={"vista": "cuadre"})
    assert "Cuadre terminado con una diferencia de +$ 20.000" in r.text and "Cuadres anteriores" in r.text
    r = web.post("/cuentas/cuadre-empezar", data={"vista": "cuadre", "fecha": "2026-11-20"})
    assert "al menos una cuenta" in r.text
