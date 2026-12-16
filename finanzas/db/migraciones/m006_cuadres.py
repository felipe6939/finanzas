"""Cuadre de cuentas: comparar el saldo real de cada cuenta con el que calcula la app.

- cuadres: un cuadre con la fecha a la que corresponden los saldos reales. Solo puede haber
  uno abierto (sin `cerrado_en` ni `eliminado_en`). Al terminarlo queda guardada la
  diferencia total que quedaba (`diferencia_final`, 0 = cuadró).
- cuadres_saldos: el saldo real que el usuario escribió para cada cuenta.

No crea movimientos: el usuario registra lo que falta hasta que la diferencia llegue a 0.
"""

ESQUEMA = """
CREATE TABLE cuadres (
    id               INTEGER PRIMARY KEY,
    fecha            TEXT NOT NULL CHECK (fecha GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]-[0-3][0-9]'),
    creado_en        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime')),
    cerrado_en       TEXT,
    diferencia_final INTEGER,
    eliminado_en     TEXT,
    -- Lo último registrado al abrirlo: lo posterior es «registrado en este cuadre».
    ultimo_movimiento_id     INTEGER NOT NULL DEFAULT 0,
    ultima_transferencia_id  INTEGER NOT NULL DEFAULT 0,
    CHECK (cerrado_en IS NULL OR diferencia_final IS NOT NULL)
);
CREATE UNIQUE INDEX ux_cuadre_abierto ON cuadres((1))
    WHERE cerrado_en IS NULL AND eliminado_en IS NULL;

CREATE TABLE cuadres_saldos (
    cuadre_id INTEGER NOT NULL REFERENCES cuadres(id),
    cuenta_id INTEGER NOT NULL REFERENCES cuentas(id),
    saldo     INTEGER NOT NULL,
    PRIMARY KEY (cuadre_id, cuenta_id)
);

CREATE TRIGGER tr_cuadres_no_borrar
BEFORE DELETE ON cuadres
WHEN COALESCE((SELECT valor FROM configuracion WHERE clave = 'permitir_borrado_fisico'), '0') <> '1'
BEGIN
    SELECT RAISE(ABORT, 'No se borra fisicamente: use la eliminacion logica.');
END;
"""


def aplicar(con, ejecutar_script) -> None:
    ejecutar_script(con, ESQUEMA)
