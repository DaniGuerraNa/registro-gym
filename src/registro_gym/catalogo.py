"""El catálogo genérico de máquinas y ejercicios, del que cada quien elige los suyos.

Todo en un archivo, `catalogo/maquinas.json`: por entrada, su nombre, grupo y
unidad, y su imagen con de dónde viene (`origen`: `ia`, generada para este
catálogo, o `libre`, de un banco de imágenes con licencia libre), su licencia
(de una lista cerrada, `LICENCIAS`), su autor y su fuente. Los créditos
(`catalogo/CREDITOS.md` y la lista de Ajustes) salen de ese mismo archivo, y una
prueba cruza las imágenes de la carpeta con las entradas: ni una imagen sin
crédito ni un crédito sin imagen.

Elegir una entrada copia sus datos a la tabla `maquinas` (con `catalogo_id`) y
su imagen a `fotos/`: a partir de ahí es una máquina como cualquier otra, que
se renombra o se archiva sin tocar el catálogo, y que no cambia si el catálogo
cambia. Las imágenes del catálogo no llevan metadatos (EXIF, XMP): lo
comprueba una prueba.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from . import fotos

router = APIRouter()

CARPETA = Path(__file__).parent / "catalogo"
IMAGENES = CARPETA / "imagenes"

#: Lista cerrada: clave → (cómo se dice, dónde se lee). Una imagen con otra
#: licencia no entra en el catálogo.
LICENCIAS: dict[str, tuple[str, str | None]] = {
    "CC0-1.0": ("CC0 1.0 (dominio público)", "https://creativecommons.org/publicdomain/zero/1.0/deed.es"),
    "dominio-publico": ("Dominio público", None),
    "CC-BY-2.0": ("CC BY 2.0", "https://creativecommons.org/licenses/by/2.0/deed.es"),
    "CC-BY-3.0": ("CC BY 3.0", "https://creativecommons.org/licenses/by/3.0/deed.es"),
    "CC-BY-4.0": ("CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/deed.es"),
    "CC-BY-SA-2.0": ("CC BY-SA 2.0", "https://creativecommons.org/licenses/by-sa/2.0/deed.es"),
    "CC-BY-SA-3.0": ("CC BY-SA 3.0", "https://creativecommons.org/licenses/by-sa/3.0/deed.es"),
    "CC-BY-SA-4.0": ("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/deed.es"),
}
ORIGENES = ("ia", "libre")
GRUPOS = ("pecho", "espalda", "piernas", "glúteos", "hombros", "bíceps", "tríceps", "core", "pantorrillas",
          "antebrazo", "cardio")
UNIDADES = ("kg", "lb", "placa", "corporal", "cardio")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")
_IMAGEN = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}\.jpg$")
CAMPOS = ("id", "nombre", "grupo", "unidad", "imagen", "origen", "licencia", "autor", "fuente")


class CatalogoInvalido(ValueError):
    """`maquinas.json` trae algo que no se acepta: se dice en voz alta, no se salta."""


def validar(entradas: list) -> list[dict]:
    vistos: set[str] = set()
    for e in entradas:
        if not isinstance(e, dict) or set(e) != set(CAMPOS):
            raise CatalogoInvalido(f"entrada con campos distintos de {CAMPOS}: {e!r}")
        if not _ID.match(e["id"]) or e["id"] in vistos:
            raise CatalogoInvalido(f"id no válido o repetido: {e['id']!r}")
        vistos.add(e["id"])
        if e["grupo"] not in GRUPOS or e["unidad"] not in UNIDADES:
            raise CatalogoInvalido(f"{e['id']}: grupo o unidad fuera de la lista")
        if e["origen"] not in ORIGENES or e["licencia"] not in LICENCIAS:
            raise CatalogoInvalido(f"{e['id']}: origen o licencia fuera de la lista")
        if not _IMAGEN.match(e["imagen"]) or not all(str(e[c]).strip() for c in ("nombre", "autor", "fuente")):
            raise CatalogoInvalido(f"{e['id']}: imagen, autor o fuente vacíos o mal formados")
    return entradas


@functools.cache
def entradas() -> tuple[dict, ...]:
    return tuple(validar(json.loads((CARPETA / "maquinas.json").read_text(encoding="utf-8"))))


@functools.cache
def _huellas() -> dict[str, str]:
    """El nombre que tendrá cada imagen al copiarse a `fotos/` (su huella,
    `fotos.guardar`): el teléfono lo pone ya al elegir, también sin red."""
    return {e["id"]: f"{hashlib.sha256((IMAGENES / e['imagen']).read_bytes()).hexdigest()[:32]}.jpg"
            for e in entradas()}


def por_id(catalogo_id: str) -> dict | None:
    return next((e for e in entradas() if e["id"] == catalogo_id), None)


def copiar_foto(entrada: dict) -> str:
    """Su imagen, copiada a `fotos/` como una foto más (con su huella por nombre)."""
    return fotos.guardar((IMAGENES / entrada["imagen"]).read_bytes())


def campos_de_maquina(catalogo_id) -> dict:
    """Lo que se copia a la máquina al elegir una entrada: nombre, grupo, unidad y foto."""
    e = por_id(str(catalogo_id or ""))
    if e is None:
        raise HTTPException(400, "esa máquina no está en el catálogo")
    return {"nombre": e["nombre"], "grupo": e["grupo"], "unidad": e["unidad"], "catalogo_id": e["id"],
            "foto": copiar_foto(e)}


def credito(e: dict) -> str:
    nombre, _ = LICENCIAS[e["licencia"]]
    return f"{e['autor']} · {nombre}"


def para_el_telefono() -> list[dict]:
    return [{"id": e["id"], "nombre": e["nombre"], "grupo": e["grupo"], "unidad": e["unidad"],
             "imagen": f"/catalogo/imagenes/{e['imagen']}", "foto": _huellas()[e["id"]], "origen": e["origen"],
             "credito": credito(e), "licencia_url": LICENCIAS[e["licencia"]][1], "fuente": e["fuente"]}
            for e in entradas()]


def creditos() -> str:
    """`catalogo/CREDITOS.md`, generado de `maquinas.json` (`scripts/creditos.py`)."""
    lineas = ["# Créditos de las imágenes del catálogo", "",
              "Generado de `maquinas.json` con `uv run python scripts/creditos.py`: no se edita a mano.", "",
              "| Imagen | Ejercicio | Origen | Autor | Licencia | Fuente |", "|---|---|---|---|---|---|"]
    for e in entradas():
        nombre, url = LICENCIAS[e["licencia"]]
        licencia = f"[{nombre}]({url})" if url else nombre
        fuente = f"[enlace]({e['fuente']})" if e["fuente"].startswith("https://") else e["fuente"]
        origen = "generada con IA" if e["origen"] == "ia" else "banco de imágenes libre"
        lineas.append(f"| `{e['imagen']}` | {e['nombre']} | {origen} | {e['autor']} | {licencia} | {fuente} |")
    # No todas son BY-SA: cada una conserva la suya, la de su fila (CC BY,
    # CC BY-SA, dominio público…).
    lineas += ["", "Las imágenes de origen libre se reducen de tamaño y se guardan sin metadatos; cada una "
               "conserva su licencia, la de su fila, también en esa copia. Las generadas con IA se "
               "publican como CC0 1.0.", ""]
    return "\n".join(lineas)


@router.get("/api/catalogo")
def api_catalogo():
    return para_el_telefono()


@router.get("/catalogo/imagenes/{nombre}")
def imagen(nombre: str):
    # Sólo las del catálogo, por su nombre exacto: ni `../` ni nada más.
    if nombre not in {e["imagen"] for e in entradas()}:
        raise HTTPException(404)
    return FileResponse(IMAGENES / nombre, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})
