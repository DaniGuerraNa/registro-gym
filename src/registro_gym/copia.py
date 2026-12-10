"""La copia diaria de la base.

La base es lo único que no se puede rehacer (ver `db.py`), así que se copia
sola: al arrancar y luego cada hora se mira si ya hay copia de hoy, y si no, se
hace con la API de respaldo de SQLite —que copia una foto coherente aunque haya
escrituras a la vez, cosa que un `cp` no garantiza con WAL—. Se guardan las
`CONSERVAR` últimas.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

from . import config

CONSERVAR = 14


def copia_de_hoy(hoy: date | None = None) -> Path | None:
    """Hace la copia del día si falta. Devuelve la ruta nueva, o None si ya había."""
    hoy = hoy or date.today()
    origen = config.ruta_base()
    if not origen.exists():
        return None
    destino = config.carpeta_respaldos() / f"registro-{hoy.isoformat()}.db"
    if destino.exists():
        return None
    temporal = destino.with_suffix(".tmp")
    fuente = sqlite3.connect(origen)
    try:
        copia = sqlite3.connect(temporal)
        try:
            fuente.backup(copia)
        finally:
            copia.close()
    finally:
        fuente.close()
    # Renombrar al final: una copia a medias nunca lleva el nombre de una buena.
    temporal.replace(destino)
    _podar()
    return destino


def _podar() -> None:
    copias = sorted(config.carpeta_respaldos().glob("registro-*.db"))
    for vieja in copias[:-CONSERVAR]:
        vieja.unlink(missing_ok=True)


def ultima() -> str | None:
    copias = sorted(config.carpeta_respaldos().glob("registro-*.db"))
    return copias[-1].stem.removeprefix("registro-") if copias else None
