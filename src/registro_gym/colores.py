"""Los colores: los del hub, leídos de su carpeta, y servidos desde aquí.

El hub exporta su catálogo de juegos de colores (`HUB_HOME/colores/juegos.css`,
un bloque `[data-colores="<clave>"]` por juego con sus tokens: `--lienzo`,
`--superficie`, `--texto`, `--acento`…) y el que eligió quien lo usa
(`HUB_HOME/colores/elegido.json`, `{"juego": "pizarra"}`). La app los lee en
su servidor —nunca el teléfono de la carpeta del hub— y los sirve en su
propio origen (`/colores.css`), así que el teléfono los guarda con la cáscara
y se ven también sin red. Si el hub no los ha exportado (no está, o es de antes),
se usa la copia de Pizarra que trae la app.

Cada aparato elige en Ajustes: «Los del hub» (de fábrica, el juego que eligió
el hub), uno del catálogo, o «Claro», que es de la app (el hub sólo tiene
juegos oscuros). Lo elegido vive en el teléfono (`localStorage`), no aquí.

Los tokens propios de la app (`--marca`, `--aviso-*`, la sombra de lo que
flota) se escriben en `app.css` en función de los del hub: ni un color suelto.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import Response

from . import config

router = APIRouter()

COPIA = Path(__file__).parent / "static" / "colores-pizarra.css"
DE_FABRICA = "pizarra"
#: Un catálogo de colores no pasa de unas decenas de KB: más es un archivo que no es éste.
TOPE = 256 * 1024
_JUEGO = re.compile(r'\[data-colores="([a-z0-9][a-z0-9-]{0,30})"\]')
#: «Claro» es de la app; un juego del hub con esa clave no lo pisa.
PROPIOS = ("claro",)


def _carpeta() -> Path:
    return config.hub_home() / "colores"


def hoja() -> str:
    """La hoja de juegos del hub si se lee y tiene al menos un juego; si no, la copia."""
    try:
        archivo = _carpeta() / "juegos.css"
        if archivo.stat().st_size <= TOPE:
            texto = archivo.read_text(encoding="utf-8")
            if _JUEGO.search(texto):
                return texto
    except (OSError, UnicodeDecodeError):
        pass
    return COPIA.read_text(encoding="utf-8")


def juegos(texto: str | None = None) -> list[str]:
    """Las claves de los juegos de la hoja, en su orden y sin repetir."""
    vistas = dict.fromkeys(_JUEGO.findall(texto if texto is not None else hoja()))
    return [c for c in vistas if c not in PROPIOS]


def elegido(claves: list[str] | None = None) -> str:
    """El juego que eligió el hub, si está en la hoja; si no, Pizarra (o el primero)."""
    claves = claves if claves is not None else juegos()
    try:
        d = json.loads((_carpeta() / "elegido.json").read_text(encoding="utf-8"))
        if isinstance(d, dict) and d.get("juego") in claves:
            return d["juego"]
    except (OSError, ValueError):
        pass
    return DE_FABRICA if DE_FABRICA in claves or not claves else claves[0]


def para_el_telefono() -> dict:
    """Lo que el teléfono necesita para pintar Ajustes y «Los del hub»."""
    claves = juegos()
    return {"hub": elegido(claves), "juegos": [{"clave": c, "nombre": c.replace("-", " ").capitalize()}
                                               for c in claves]}


@router.get("/colores.css")
def colores_css():
    # Se revalida siempre, como la página: si el hub cambia de juego, el
    # teléfono lo recoge la próxima vez que abre con red.
    return Response(hoja(), media_type="text/css; charset=utf-8", headers={"Cache-Control": "no-cache"})
