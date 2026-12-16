"""Cuadre de cuentas: el saldo real de cada cuenta frente al que calcula la app.

El usuario escribe cuánto tiene de verdad en cada cuenta (a una fecha, normalmente hoy).
La app compara con su saldo a esa fecha (`saldos.flujos` hasta ese día) y muestra la
diferencia; el usuario registra los movimientos que faltan hasta que quede en 0.
Diferencia = real − app: positiva → falta registrar entradas; negativa → faltan salidas.
El cuadre no inventa movimientos: solo compara.
"""
from __future__ import annotations

import sqlite3
from datetime import date

from ..core.fechas import hoy
from ..db.conexion import transaccion
from . import catalogos
from .errores import ErrorValidacion
from .saldos import _VACIO, flujos

_AHORA = "strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')"


def _fecha_valida(con: sqlite3.Connection, fecha: str) -> date:
    try:
        f = date.fromisoformat(fecha or "")
    except ValueError:
        raise ErrorValidacion("La fecha no es válida.") from None
    if f > hoy():
        raise ErrorValidacion("La fecha del cuadre no puede ser futura: es el día de los saldos reales.")
    if f < catalogos.fecha_inicio(con):
        raise ErrorValidacion("La fecha es anterior al inicio del sistema.")
    return f


def _abierto_id(con: sqlite3.Connection) -> int | None:
    f = con.execute("SELECT id FROM cuadres WHERE cerrado_en IS NULL AND eliminado_en IS NULL").fetchone()
    return f[0] if f else None


def empezar(con: sqlite3.Connection, fecha: str, reales: dict[int, int | None]) -> int:
    """Abre un cuadre con los saldos reales escritos (las cuentas en blanco no entran)."""
    f = _fecha_valida(con, fecha)
    if _abierto_id(con):
        raise ErrorValidacion("Ya tienes un cuadre abierto: termínalo o cancélalo primero.")
    valores = {cid: v for cid, v in reales.items() if v is not None}
    if not valores:
        raise ErrorValidacion("Escribe el saldo real de al menos una cuenta.")
    for cid in valores:
        if not catalogos.obtener_cuenta(con, cid):
            raise ErrorValidacion("Una de las cuentas no existe.")
    with transaccion(con):
        cuadre_id = con.execute(
            "INSERT INTO cuadres (fecha, ultimo_movimiento_id, ultima_transferencia_id) VALUES (?, "
            "(SELECT COALESCE(MAX(id), 0) FROM movimientos), (SELECT COALESCE(MAX(id), 0) FROM transferencias))",
            (f.isoformat(),)).lastrowid
        con.executemany("INSERT INTO cuadres_saldos (cuadre_id, cuenta_id, saldo) VALUES (?, ?, ?)",
                        [(cuadre_id, cid, v) for cid, v in valores.items()])
    return cuadre_id


def corregir(con: sqlite3.Connection, cuenta_id: int, saldo: int | None) -> None:
    """Cambia (o agrega) el saldo real de una cuenta en el cuadre abierto."""
    cuadre_id = _abierto_id(con)
    if not cuadre_id:
        raise ErrorValidacion("No hay un cuadre abierto.")
    if saldo is None:
        raise ErrorValidacion("Escribe el saldo real (puede ser 0).")
    if not catalogos.obtener_cuenta(con, cuenta_id):
        raise ErrorValidacion("La cuenta no existe.")
    with transaccion(con):
        con.execute("INSERT INTO cuadres_saldos (cuadre_id, cuenta_id, saldo) VALUES (?, ?, ?) "
                    "ON CONFLICT (cuadre_id, cuenta_id) DO UPDATE SET saldo = excluded.saldo",
                    (cuadre_id, cuenta_id, saldo))


def cambiar_fecha(con: sqlite3.Connection, fecha: str) -> None:
    cuadre_id = _abierto_id(con)
    if not cuadre_id:
        raise ErrorValidacion("No hay un cuadre abierto.")
    f = _fecha_valida(con, fecha)
    with transaccion(con):
        con.execute("UPDATE cuadres SET fecha = ? WHERE id = ?", (f.isoformat(), cuadre_id))


def estado(con: sqlite3.Connection, cuadre_id: int | None = None) -> dict | None:
    """El cuadre (por defecto el abierto) con la comparación cuenta por cuenta."""
    cuadre_id = cuadre_id or _abierto_id(con)
    if not cuadre_id:
        return None
    c = con.execute("SELECT * FROM cuadres WHERE id = ?", (cuadre_id,)).fetchone()
    reales = {f["cuenta_id"]: f["saldo"] for f in con.execute(
        "SELECT cuenta_id, saldo FROM cuadres_saldos WHERE cuadre_id = ?", (cuadre_id,))}
    al_dia = flujos(con, None, date.fromisoformat(c["fecha"]))
    cuentas = []
    for cu in catalogos.listar_cuentas(con):
        app = cu["saldo_inicial"] + al_dia.get(cu["id"], _VACIO)["neto"]
        real = reales.get(cu["id"])
        if real is None and not cu["activa"]:
            continue
        cuentas.append({"id": cu["id"], "nombre": cu["nombre"], "tipo": cu["tipo"], "app": app, "real": real,
                        "diferencia": None if real is None else real - app})
    incluidas = [x for x in cuentas if x["real"] is not None]
    diferencia = sum(x["diferencia"] for x in incluidas)
    return {
        "id": c["id"], "fecha": c["fecha"], "creado_en": c["creado_en"], "cerrado_en": c["cerrado_en"],
        "ultimo_movimiento_id": c["ultimo_movimiento_id"], "ultima_transferencia_id": c["ultima_transferencia_id"],
        "cuentas": cuentas, "real": sum(x["real"] for x in incluidas), "app": sum(x["app"] for x in incluidas),
        "diferencia": diferencia, "cuadrado": all(x["diferencia"] == 0 for x in incluidas),
        "pendientes": sum(1 for x in incluidas if x["diferencia"]),
    }


def registrado_durante(con: sqlite3.Connection, cuadre: dict) -> list[dict]:
    """Movimientos y transferencias registrados desde que se abrió el cuadre (los más recientes primero)."""
    filas = [dict(f) for f in con.execute(
        "SELECT m.id, m.tipo, m.fecha, m.valor, m.descripcion, c.nombre AS cuenta, m.creado_en "
        "FROM movimientos m JOIN cuentas c ON c.id = m.cuenta_id "
        "WHERE m.eliminado_en IS NULL AND m.id > ?", (cuadre["ultimo_movimiento_id"],))]
    filas += [dict(f) | {"tipo": "transferencia"} for f in con.execute(
        "SELECT t.id, t.fecha, t.valor, o.nombre || ' → ' || d.nombre AS descripcion, '' AS cuenta, "
        "replace(t.creado_en, 'T', ' ') AS creado_en FROM transferencias t "
        "JOIN cuentas o ON o.id = t.cuenta_origen_id JOIN cuentas d ON d.id = t.cuenta_destino_id "
        "WHERE t.eliminado_en IS NULL AND t.id > ?", (cuadre["ultima_transferencia_id"],))]
    return sorted(filas, key=lambda f: (f["creado_en"], f["id"]), reverse=True)


def terminar(con: sqlite3.Connection) -> dict:
    """Cierra el cuadre abierto guardando la diferencia que quedaba (0 = cuadró)."""
    e = estado(con)
    if not e:
        raise ErrorValidacion("No hay un cuadre abierto.")
    with transaccion(con):
        con.execute(f"UPDATE cuadres SET cerrado_en = {_AHORA}, diferencia_final = ? WHERE id = ?",
                    (e["diferencia"], e["id"]))
    return e


def cancelar(con: sqlite3.Connection) -> None:
    cuadre_id = _abierto_id(con)
    if not cuadre_id:
        raise ErrorValidacion("No hay un cuadre abierto.")
    with transaccion(con):
        con.execute(f"UPDATE cuadres SET eliminado_en = {_AHORA} WHERE id = ?", (cuadre_id,))


def ultimos(con: sqlite3.Connection, limite: int = 5) -> list[sqlite3.Row]:
    return con.execute("SELECT * FROM cuadres WHERE cerrado_en IS NOT NULL AND eliminado_en IS NULL "
                       "ORDER BY cerrado_en DESC, id DESC LIMIT ?", (limite,)).fetchall()
