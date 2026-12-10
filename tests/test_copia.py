"""La copia diaria: la base es lo único que no se puede rehacer."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from registro_gym import config, copia, db


def test_la_copia_del_dia_se_hace_una_vez_y_se_puede_abrir(casa):
    db.iniciar()
    with db.conexion() as con:
        con.execute("INSERT INTO ajustes VALUES ('descanso', '120')")
    hoy = date(2026, 11, 6)
    hecha = copia.copia_de_hoy(hoy)
    assert hecha and hecha.name == "registro-2026-11-06.db"
    assert copia.copia_de_hoy(hoy) is None
    assert sqlite3.connect(hecha).execute("SELECT valor FROM ajustes").fetchone() == ("120",)
    assert copia.ultima() == "2026-11-06"


def test_se_conservan_solo_las_ultimas_catorce(casa):
    db.iniciar()
    inicio = date(2026, 10, 1)
    for i in range(20):
        copia.copia_de_hoy(inicio + timedelta(days=i))
    copias = sorted(p.name for p in config.carpeta_respaldos().glob("registro-*.db"))
    assert len(copias) == copia.CONSERVAR
    assert copias[0] == "registro-2026-10-07.db"


def test_sin_base_todavia_no_hay_nada_que_copiar(casa):
    assert copia.copia_de_hoy(date(2026, 11, 6)) is None
