"""Las fotos: de máquinas y de comidas, en `fotos/` de la carpeta de datos.

El teléfono las reduce antes de subirlas (lado mayor 1600 px, JPEG), así que
aquí llegan pequeñas; el tope sólo protege de un error. Se comprueba que sean
imagen por sus primeros bytes —no por la extensión ni por el `Content-Type`,
que los pone quien envía— y el nombre lo decide el servidor, nunca el cliente.

El nombre sale del contenido (su huella SHA-256): la misma foto se guarda una
sola vez. La cola del teléfono reenvía una operación entera cuando no supo si
llegó, y con un nombre al azar cada reintento dejaba otra copia huérfana.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from . import config

TOPE_BYTES = 15 * 1024 * 1024

# Los nombres que genera `guardar`: con esto basta para no servir nada que no
# sea una foto (ni `../`, ni la base).
NOMBRE_VALIDO = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")

router = APIRouter()


class FotoInvalida(ValueError):
    pass


def tipo_de(datos: bytes) -> str | None:
    if datos.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if datos.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "webp"
    return None


def media_type(extension: str) -> str:
    return {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[extension]


def guardar(datos: bytes) -> str:
    """Guarda la foto y devuelve su nombre de archivo."""
    if not datos:
        raise FotoInvalida("la foto llegó vacía")
    if len(datos) > TOPE_BYTES:
        raise FotoInvalida("la foto pasa de 15 MB")
    extension = tipo_de(datos)
    if extension is None:
        raise FotoInvalida("eso no parece una foto (JPEG, PNG o WebP)")
    nombre = f"{hashlib.sha256(datos).hexdigest()[:32]}.{extension}"
    destino = config.carpeta_fotos() / nombre
    if not destino.exists():
        # Renombrar al final: una foto a medias nunca lleva el nombre de una buena,
        # y como el nombre es la huella, una a medias pasaría por buena para siempre.
        temporal = destino.with_suffix(".tmp")
        temporal.write_bytes(datos)
        temporal.replace(destino)
    return nombre


def ruta(nombre: str) -> Path:
    if not NOMBRE_VALIDO.match(nombre or ""):
        raise FotoInvalida("nombre de foto no válido")
    return config.carpeta_fotos() / nombre


@router.get("/fotos/{nombre}")
def servir(nombre: str):
    try:
        archivo = ruta(nombre)
    except FotoInvalida:
        raise HTTPException(404)
    if not archivo.exists():
        raise HTTPException(404)
    # Una foto no cambia nunca (el nombre es su huella): se cachea
    # para que el catálogo se vea en el gimnasio aunque no haya red.
    return FileResponse(archivo, headers={"Cache-Control": "public, max-age=31536000, immutable"})
