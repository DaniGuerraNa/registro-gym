"""Arranca la app: `uv run registro-gym` o `python -m registro_gym`.

Uno o dos sockets en 127.0.0.1 (`puerta.py`): el de casa siempre, y el de
fuera si `REGISTRO_GYM_PUERTO_FUERA` lo pide. Es un solo servidor con los dos:
la app sabe por cuál llegó cada petición por el socket que la aceptó.
"""

from __future__ import annotations

import logging
import socket

import uvicorn

from . import config, puerta

log = logging.getLogger("registro_gym")


def _escuchar(puerto: int) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    # 🔴 El host no es configurable a propósito (ver config.HOST).
    s.bind((config.HOST, puerto))
    s.listen(128)
    s.set_inheritable(True)
    return s


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if config.hosts_txt_retirado().exists():
        log.warning("%s ya no se lee: desde fuera entra sólo un aparato dado de alta en el hub. "
                    "Se puede borrar.", config.hosts_txt_retirado())
    sockets = [_escuchar(config.puerto())]
    fuera = config.puerto_fuera()
    if fuera is not None:
        # 🔴 Que no se pueda abrir (el puerto lo usa otro programa) no tumba la
        # app: el de casa sigue, se dice por qué y /api/salud deja de anunciarlo,
        # para que el hub no enlace a algo que no es esto.
        try:
            sockets.append(_escuchar(fuera))
            puerta.abierto_fuera = fuera
            log.info("para otros aparatos: 127.0.0.1:%d, sólo con un aparato dado de alta en el hub (puerto %d)",
                     fuera, config.puerto_hub())
        except OSError as exc:
            log.error("no pude abrir el puerto para otros aparatos (%d): %s. Sigo sólo en esta máquina.",
                      fuera, exc)
    # `proxy_headers=False`: nada de lo que decide la puerta se fía de
    # cabeceras X-Forwarded-* que pone quien llama.
    servidor = uvicorn.Server(uvicorn.Config("registro_gym.web:app", host=config.HOST, port=config.puerto(),
                                             proxy_headers=False, log_level="info"))
    servidor.run(sockets=sockets)


if __name__ == "__main__":
    main()
