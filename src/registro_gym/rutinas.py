"""Rutinas: las máquinas de un día, en el orden en que se hacen.

Al llegar al gimnasio se toca «Pierna» y se va máquina por máquina, cada una
con lo de la última vez. La rutina sólo guarda qué máquinas y en qué orden: lo
que se hizo sigue siendo lo registrado en `series`, como siempre, así que no
hay sesión que abrir ni que cerrar.

Las máquinas van en una lista JSON dentro de la fila y no en una tabla aparte:
el teléfono siempre manda la lista entera (reordenar es reescribirla), y eso
hace idempotente cada operación de la cola sin red.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Form, HTTPException

from . import db
from .entrada import datos_de, id_de, numero

router = APIRouter()

MAX_MAQUINAS = 60


def _maquinas(con, valor) -> str:
    if not isinstance(valor, list):
        raise HTTPException(400, "la lista de máquinas no es una lista")
    ids: list[str] = []
    for v in valor[:MAX_MAQUINAS]:
        mid = id_de(v)
        if mid not in ids:
            ids.append(mid)
    # Una máquina que ya no existe (o que nunca llegó) se quita sin más: la
    # rutina sigue sirviendo con las demás.
    existentes = {f[0] for f in con.execute(
        f"SELECT id FROM maquinas WHERE id IN ({', '.join('?' * len(ids))})", ids)} if ids else set()
    return json.dumps([m for m in ids if m in existentes])


def _campos(con, d: dict, *, nueva: bool) -> dict:
    campos: dict = {}
    if nueva or "nombre" in d:
        nombre = str(d.get("nombre") or "").strip()[:60]
        if not nombre:
            raise HTTPException(400, "la rutina necesita un nombre")
        campos["nombre"] = nombre
    if nueva or "maquinas" in d:
        campos["maquinas"] = _maquinas(con, d.get("maquinas") or [])
    if "orden" in d:
        campos["orden"] = numero(d["orden"], entero=True, defecto=0)
    return campos


def _salida(f) -> dict:
    r = dict(f)
    try:
        r["maquinas"] = json.loads(r.get("maquinas") or "[]")
    except ValueError:
        r["maquinas"] = []
    return r


def _fila(con, rid: str) -> dict | None:
    f = con.execute("SELECT * FROM rutinas WHERE id = ?", (rid,)).fetchone()
    return _salida(f) if f else None


def todas(con) -> list[dict]:
    return [_salida(f) for f in con.execute("SELECT * FROM rutinas ORDER BY orden, nombre COLLATE NOCASE")]


@router.post("/api/rutinas")
def api_crear(datos: str = Form("{}")):
    d = datos_de(datos)
    rid = id_de(d.get("id"))
    with db.conexion() as con:
        existente = _fila(con, rid)
        if existente:
            return existente  # reenvío desde la cola: ya estaba
        campos = _campos(con, d, nueva=True)
        campos.update(id=rid, creada=db.ahora(), actualizada=db.ahora())
        con.execute(f"INSERT INTO rutinas ({', '.join(campos)}) VALUES ({', '.join('?' * len(campos))})",
                    tuple(campos.values()))
        return _fila(con, rid)


@router.put("/api/rutinas/{rid}")
def api_editar(rid: str, datos: str = Form("{}")):
    rid = id_de(rid)
    d = datos_de(datos)
    with db.conexion() as con:
        if not _fila(con, rid):
            raise HTTPException(404, "esa rutina ya no existe")
        campos = _campos(con, d, nueva=False)
        if campos:
            campos["actualizada"] = db.ahora()
            con.execute(f"UPDATE rutinas SET {', '.join(f'{c} = ?' for c in campos)} WHERE id = ?",
                        (*campos.values(), rid))
        return _fila(con, rid)


@router.delete("/api/rutinas/{rid}")
def api_borrar(rid: str):
    # Idempotente, como borrar una serie: lo que ya no está, ya está borrado.
    # Las series hechas siguiendo la rutina no se tocan: son de las máquinas.
    with db.conexion() as con:
        con.execute("DELETE FROM rutinas WHERE id = ?", (id_de(rid),))
    return {"ok": True}
