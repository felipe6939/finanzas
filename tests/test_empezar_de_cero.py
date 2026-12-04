"""«Empezar de cero»: la base queda como recién instalada, con la fecha de inicio indicada."""
import sqlite3

from finanzas import demo
from finanzas.db.migrar import migrar
from finanzas.services import catalogos, saldos
from tests.conftest import id_cuenta
from tests.test_cuentas import _mov
from tests.test_web import web  # noqa: F401  (fixture)

_TABLAS = ("movimientos", "transferencias", "prestamos", "abonos_prestamo", "gastos_fijos",
           "gastos_fijos_registros", "metas_ahorro", "reglas_clasificacion", "lotes_importacion")


def _contar(con):
    return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in _TABLAS}


def test_empezar_de_cero_deja_la_base_como_nueva(con):
    limpia = sqlite3.connect(":memory:")
    migrar(limpia, respaldar=False)
    esperado = {t: limpia.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in _TABLAS}
    cuentas_base = limpia.execute("SELECT nombre, saldo_inicial FROM cuentas ORDER BY id").fetchall()

    _mov(con, "Nequi", "gasto", 45_000)
    saldos.transferir(con, "2026-11-18", 10_000, id_cuenta(con, "Nequi"), id_cuenta(con, "Efectivo"))
    catalogos.guardar_meta(con, None, "Viaje", 1_000_000, None)
    catalogos.guardar_cuenta(con, None, "Daviplata", "billetera", "", 50_000)

    r = demo.empezar_de_cero(con, "2026-12-01")
    assert r["movimientos_borrados"] == 1
    assert _contar(con) == esperado
    assert [tuple(f) for f in con.execute("SELECT nombre, saldo_inicial FROM cuentas ORDER BY id")] \
        == [tuple(f) for f in cuentas_base]
    assert catalogos.fecha_inicio(con).isoformat() == "2026-12-01"
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    _mov(con, "Nequi", "gasto", 20_000, fecha="2026-12-02")  # se puede seguir registrando


def test_web_empezar_de_cero_pide_confirmacion(web):
    web.post("/movimientos/rapido", data={"texto": "45.000 almuerzo", "fecha": "2026-11-17"})
    r = web.post("/configuracion/empezar-de-cero", data={"empezar_desde": "2026-12-01", "confirmar": "no"})
    assert "escribe BORRAR" in r.text
    assert "Empezar de cero" in web.get("/configuracion").text
    r = web.post("/configuracion/empezar-de-cero", data={"empezar_desde": "2026-12-01", "confirmar": "borrar"})
    assert "se borró todo" in r.text
