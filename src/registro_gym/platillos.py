"""Platillos: lo que se come casi igual, pesado una vez y registrado de un toque.

«Desayuno de siempre»: huevo con chorizo, dos tortillas, una porción de
frijoles. Cada ingrediente lleva su cantidad, su unidad y sus calorías y
macros *por esa cantidad*, que quien la usa mete a mano porque los pesó (o parte
de una estimación y la corrige). El teléfono escala esos números al cambiar
una cantidad —3 tortillas en vez de 2— sin preguntarle a nadie.

Registrar un platillo es guardar una comida normal (`comidas`, con su
`platillo_id`): lo que se ajusta al registrarlo es de esa comida, y el
platillo sólo cambia si se edita a propósito.

Los ingredientes van en una lista JSON dentro de la fila, como las máquinas de
una rutina: el teléfono manda siempre la lista entera, y eso hace idempotente
cada operación de la cola sin red.

El margen: cada ingrediente lleva su mínimo y su máximo. Lo pesado no tiene
(mínimo = máximo = sus calorías); lo que viene de una estimación conserva el
de la estimación. El rango del platillo es la suma de los de sus ingredientes,
así que se recalcula sin modelo al cambiar una cantidad.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Form, HTTPException

from . import db
from .entrada import datos_de, id_de, numero

router = APIRouter()

MACROS = ("proteina", "carbohidratos", "grasa")
MAX_INGREDIENTES = 40


def _ingrediente(it) -> dict:
    if not isinstance(it, dict):
        raise HTTPException(400, "un ingrediente no se entiende")
    nombre = str(it.get("nombre") or "").strip()[:80]
    if not nombre:
        raise HTTPException(400, "cada ingrediente necesita un nombre")
    cantidad = numero(it.get("cantidad"), defecto=1.0)
    if cantidad <= 0:
        raise HTTPException(400, f"la cantidad de «{nombre}» tiene que ser mayor que cero")
    kcal = numero(it.get("kcal"), defecto=0.0, tope=20000)
    minimo = numero(it.get("kcal_min"), defecto=kcal, tope=20000)
    maximo = numero(it.get("kcal_max"), defecto=kcal, tope=20000)
    return {
        "nombre": nombre,
        "cantidad": cantidad,
        "unidad": str(it.get("unidad") or "porción").strip()[:20] or "porción",
        "kcal": kcal,
        **{m: numero(it.get(m), defecto=0.0, tope=2000) for m in MACROS},
        # Un margen que no contiene a las calorías es un error, no una opinión.
        "kcal_min": min(minimo, kcal),
        "kcal_max": max(maximo, kcal),
    }


def _ingredientes(valor) -> str:
    if not isinstance(valor, list):
        raise HTTPException(400, "los ingredientes no son una lista")
    lista = [_ingrediente(it) for it in valor[:MAX_INGREDIENTES]]
    if not lista:
        raise HTTPException(400, "el platillo necesita al menos un ingrediente")
    return json.dumps(lista, ensure_ascii=False)


def _campos(d: dict, *, nuevo: bool) -> dict:
    campos: dict = {}
    if nuevo or "nombre" in d:
        nombre = str(d.get("nombre") or "").strip()[:60]
        if not nombre:
            raise HTTPException(400, "el platillo necesita un nombre")
        campos["nombre"] = nombre
    if nuevo or "ingredientes" in d:
        campos["ingredientes"] = _ingredientes(d.get("ingredientes"))
    if "orden" in d:
        campos["orden"] = numero(d["orden"], entero=True, defecto=0)
    return campos


def totales(ingredientes: list[dict]) -> dict:
    """La misma suma que hace el teléfono (Nucleo.totalPlatillo)."""
    t = {"kcal": round(sum(i["kcal"] for i in ingredientes)),
         "kcal_min": round(sum(i["kcal_min"] for i in ingredientes)),
         "kcal_max": round(sum(i["kcal_max"] for i in ingredientes))}
    for m in MACROS:
        t[m] = round(sum(i[m] for i in ingredientes), 1)
    return t


def _salida(f) -> dict:
    p = dict(f)
    try:
        p["ingredientes"] = json.loads(p.get("ingredientes") or "[]")
    except ValueError:
        p["ingredientes"] = []
    p.update(totales(p["ingredientes"]))
    return p


def _fila(con, pid: str) -> dict | None:
    f = con.execute("SELECT * FROM platillos WHERE id = ?", (pid,)).fetchone()
    return _salida(f) if f else None


def todos(con) -> list[dict]:
    return [_salida(f) for f in con.execute("SELECT * FROM platillos ORDER BY orden, nombre COLLATE NOCASE")]


@router.post("/api/platillos")
def api_crear(datos: str = Form("{}")):
    d = datos_de(datos)
    pid = id_de(d.get("id"))
    with db.conexion() as con:
        existente = _fila(con, pid)
        if existente:
            return existente  # reenvío desde la cola: ya estaba
        campos = _campos(d, nuevo=True)
        campos.update(id=pid, creada=db.ahora(), actualizada=db.ahora())
        con.execute(f"INSERT INTO platillos ({', '.join(campos)}) VALUES ({', '.join('?' * len(campos))})",
                    tuple(campos.values()))
        return _fila(con, pid)


@router.put("/api/platillos/{pid}")
def api_editar(pid: str, datos: str = Form("{}")):
    pid = id_de(pid)
    d = datos_de(datos)
    with db.conexion() as con:
        if not _fila(con, pid):
            raise HTTPException(404, "ese platillo ya no existe")
        campos = _campos(d, nuevo=False)
        if campos:
            campos["actualizada"] = db.ahora()
            con.execute(f"UPDATE platillos SET {', '.join(f'{c} = ?' for c in campos)} WHERE id = ?",
                        (*campos.values(), pid))
        return _fila(con, pid)


@router.delete("/api/platillos/{pid}")
def api_borrar(pid: str):
    # Idempotente. Las comidas registradas con él no se tocan: ya se comieron.
    with db.conexion() as con:
        con.execute("DELETE FROM platillos WHERE id = ?", (id_de(pid),))
    return {"ok": True}
