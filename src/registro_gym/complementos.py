"""Complementos: lo que se añade a veces a una comida, en cantidad que cambia.

Las tortillas del platillo, un refresco, pan: no siempre van y no siempre son
las mismas. Un complemento es una sola cosa con sus calorías y macros *por
su cantidad* («tortilla de maíz, 1 pieza, 60 kcal»), y el teléfono las escala
al elegir cuántas (3 tortillas son 180) sin preguntarle a nadie.

Añadirlo no crea nada aquí: se vuelve un renglón más del detalle de una
comida (`comidas.detalle`, con `complemento_id` y la hora en que se añadió,
`hecha`) y suma a sus calorías y macros; o una comida propia si se comió
aparte. Lo comido es lo que pasó: editar o borrar un complemento no toca las
comidas en las que ya se usó.

Como los platillos, el teléfono manda siempre la fila entera, y cada
operación es idempotente por id: es lo que hace segura la cola sin red.
"""

from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException

from . import db
from .entrada import datos_de, id_de, numero

router = APIRouter()

MACROS = ("proteina", "carbohidratos", "grasa")


def _campos(d: dict, *, nuevo: bool) -> dict:
    campos: dict = {}
    if nuevo or "nombre" in d:
        nombre = str(d.get("nombre") or "").strip()[:60]
        if not nombre:
            raise HTTPException(400, "el complemento necesita un nombre")
        campos["nombre"] = nombre
    if nuevo or "cantidad" in d:
        cantidad = numero(d.get("cantidad"), defecto=1.0)
        if cantidad <= 0:
            raise HTTPException(400, "la cantidad tiene que ser mayor que cero")
        campos["cantidad"] = cantidad
    if nuevo or "unidad" in d:
        campos["unidad"] = str(d.get("unidad") or "pieza").strip()[:20] or "pieza"
    if nuevo or "kcal" in d:
        kcal = numero(d.get("kcal"), tope=20000)
        if kcal is None:
            raise HTTPException(400, "faltan sus calorías")
        campos["kcal"] = kcal
    for m in MACROS:
        if nuevo or m in d:
            campos[m] = numero(d.get(m), defecto=0.0, tope=2000)
    if "orden" in d:
        campos["orden"] = numero(d["orden"], entero=True, defecto=0)
    return campos


def _fila(con, cid: str) -> dict | None:
    f = con.execute("SELECT * FROM complementos WHERE id = ?", (cid,)).fetchone()
    return dict(f) if f else None


def todos(con) -> list[dict]:
    return db.filas(con.execute("SELECT * FROM complementos ORDER BY orden, nombre COLLATE NOCASE"))


@router.post("/api/complementos")
def api_crear(datos: str = Form("{}")):
    d = datos_de(datos)
    cid = id_de(d.get("id"))
    with db.conexion() as con:
        existente = _fila(con, cid)
        if existente:
            return existente  # reenvío desde la cola: ya estaba
        campos = _campos(d, nuevo=True)
        campos.update(id=cid, creada=db.ahora(), actualizada=db.ahora())
        con.execute(f"INSERT INTO complementos ({', '.join(campos)}) VALUES ({', '.join('?' * len(campos))})",
                    tuple(campos.values()))
        return _fila(con, cid)


@router.put("/api/complementos/{cid}")
def api_editar(cid: str, datos: str = Form("{}")):
    cid = id_de(cid)
    d = datos_de(datos)
    with db.conexion() as con:
        if not _fila(con, cid):
            raise HTTPException(404, "ese complemento ya no existe")
        campos = _campos(d, nuevo=False)
        if campos:
            campos["actualizada"] = db.ahora()
            con.execute(f"UPDATE complementos SET {', '.join(f'{c} = ?' for c in campos)} WHERE id = ?",
                        (*campos.values(), cid))
        return _fila(con, cid)


@router.delete("/api/complementos/{cid}")
def api_borrar(cid: str):
    # Idempotente. Las comidas en las que se usó no se tocan: ya se comieron.
    with db.conexion() as con:
        con.execute("DELETE FROM complementos WHERE id = ?", (id_de(cid),))
    return {"ok": True}
