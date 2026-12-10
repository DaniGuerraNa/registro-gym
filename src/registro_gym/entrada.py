"""Cómo se lee lo que manda el teléfono, igual en todos los endpoints.

Todo lo que cambia algo llega como formulario multipart con un campo `datos`
(JSON) y, a veces, una `foto`. Una sola forma para todo es lo que deja a la
cola sin red del teléfono reenviar cualquier operación sin saber de qué es.
"""

from __future__ import annotations

import json
import math
import re
import uuid

from fastapi import HTTPException, UploadFile

from . import fotos

_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def datos_de(datos: str) -> dict:
    try:
        d = json.loads(datos or "{}")
    except ValueError:
        raise HTTPException(400, "datos ilegibles")
    if not isinstance(d, dict):
        raise HTTPException(400, "datos ilegibles")
    return d


def id_de(valor) -> str:
    """Los ids los genera el teléfono; se aceptan sólo con forma de UUID."""
    try:
        return str(uuid.UUID(str(valor)))
    except (ValueError, TypeError):
        raise HTTPException(400, "id no válido")


def numero(valor, *, entero=False, defecto=None, tope=10000):
    if valor in (None, ""):
        return defecto
    try:
        n = float(str(valor).replace(",", "."))
    except ValueError:
        raise HTTPException(400, f"«{valor}» no es un número")
    if not math.isfinite(n) or n < 0 or n > tope:
        raise HTTPException(400, f"«{valor}» está fuera de rango")
    return int(round(n)) if entero else n


def fecha(valor) -> str:
    if not isinstance(valor, str) or not _FECHA.match(valor):
        raise HTTPException(400, "fecha no válida (AAAA-MM-DD)")
    return valor


def foto_existente(nombre) -> str | None:
    """Una foto ya subida (al estimar, o al leer fotos en lote) se referencia
    por su nombre en vez de subirla otra vez."""
    if not nombre:
        return None
    try:
        ruta = fotos.ruta(str(nombre))
    except fotos.FotoInvalida:
        raise HTTPException(400, "foto no válida")
    if not ruta.exists():
        raise HTTPException(400, "esa foto no existe")
    return str(nombre)


async def foto_subida(foto: UploadFile | None) -> str | None:
    if foto is None:
        return None
    try:
        # Se lee un byte más que el tope para saber que lo pasa sin cargar en
        # memoria una subida entera de varios GB.
        return fotos.guardar(await foto.read(fotos.TOPE_BYTES + 1))
    except fotos.FotoInvalida as exc:
        raise HTTPException(400, str(exc))
