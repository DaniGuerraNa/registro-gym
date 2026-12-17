"""Dónde viven los datos y en qué puertos escucha la app.

Todo se lee en el momento (no al importar) para que los tests puedan apuntar
`REGISTRO_GYM_HOME` a una carpeta temporal sin recargar módulos.
"""

from __future__ import annotations

import os
from pathlib import Path

# 🔴 Fija y sin opción para cambiarla: la app se publica al teléfono con
# `tailscale serve`, que llega por loopback. Escuchar en 0.0.0.0 abriría el
# registro (y las llamadas al modelo, que gastan la suscripción) a la red local.
# Vale para los dos sockets, el de casa y el de fuera (`puerta.py`).
HOST = "127.0.0.1"
PUERTO_POR_OMISION = 8790

HOSTS_LOCALES = ("127.0.0.1", "localhost", "::1")


def puerto() -> int:
    return int(os.environ.get("REGISTRO_GYM_PUERTO", PUERTO_POR_OMISION))


def casa() -> Path:
    """La carpeta de datos: base, fotos, respaldos. Se crea si no existe."""
    ruta = Path(os.environ.get("REGISTRO_GYM_HOME") or Path.home() / ".local/share/registro-gym")
    ruta.mkdir(parents=True, exist_ok=True)
    return ruta


def ruta_base() -> Path:
    return casa() / "registro.db"


def carpeta_fotos() -> Path:
    d = casa() / "fotos"
    d.mkdir(exist_ok=True)
    return d


def carpeta_planes() -> Path:
    """Los originales de los planes confirmados (PDF, foto o texto), tal cual."""
    d = casa() / "planes"
    d.mkdir(exist_ok=True)
    return d


def carpeta_planes_leidos() -> Path:
    """Los originales leídos y aún sin confirmar: aparte, porque son datos de
    salud que no deben quedarse si no se confirman (`plan.py`)."""
    d = carpeta_planes() / "pendientes"
    d.mkdir(exist_ok=True)
    return d


def carpeta_respaldos() -> Path:
    d = casa() / "respaldos"
    d.mkdir(exist_ok=True)
    return d


def hosts_txt_retirado() -> Path:
    """La lista propia de nombres de antes (0.4): ya no se lee. Quién entra desde
    fuera lo decide el hub (`puerta.py`); si queda el archivo, se avisa al
    arrancar para que nadie crea que sigue mandando."""
    return casa() / "hosts.txt"


def puerto_fuera() -> int | None:
    """El socket para el teléfono, el que se publica en la red privada.

    Sin variable no hay socket de fuera (la copia de desarrollo no lo abre).
    🔴 Nunca el mismo que el de casa: ése no pregunta por el aparato.
    """
    crudo = os.environ.get("REGISTRO_GYM_PUERTO_FUERA", "").strip()
    if not crudo or crudo == "0":
        return None
    n = int(crudo)
    if not 1 <= n <= 65535 or n == puerto():
        raise ValueError(f"REGISTRO_GYM_PUERTO_FUERA={crudo!r} no es un puerto distinto del {puerto()}")
    return n


def puerto_hub() -> int:
    """El hub de esta máquina, al que se le pregunta por el aparato: el mismo
    `HUB_PORT` que usa el hub, o `REGISTRO_GYM_HUB_PUERTO` para las pruebas."""
    return int(os.environ.get("REGISTRO_GYM_HUB_PUERTO") or os.environ.get("HUB_PORT") or 8787)


def hub_home() -> Path:
    """La carpeta de datos del hub, de la que sólo se leen sus colores."""
    return Path(os.environ.get("HUB_HOME") or Path.home() / ".local/share/hub")


def tope_estimacion() -> int:
    """Segundos máximos que se espera al modelo antes de rendirse."""
    return int(os.environ.get("REGISTRO_GYM_TOPE_ESTIMACION", 90))


def tope_asistente() -> int:
    """Segundos máximos que se espera al asistente: lleva más contexto que una
    estimación (máquinas, rutinas, sesiones, la conversación)."""
    return int(os.environ.get("REGISTRO_GYM_TOPE_ASISTENTE", 90))


def tope_peticion() -> int:
    """Bytes máximos de una petición. El teléfono reduce las fotos a ~300 KB
    antes de subirlas; esto sólo existe para que un envío roto o ajeno no
    llene el disco ni la memoria."""
    return int(os.environ.get("REGISTRO_GYM_TOPE_PETICION", 64 * 1024 * 1024))


def modelo() -> str:
    return os.environ.get("REGISTRO_GYM_MODELO", "sonnet")
