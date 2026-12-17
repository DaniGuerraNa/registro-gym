"""Ajustes: los objetivos del día, el descanso entre series y lo que buscas
al entrenar (lo lee el asistente).

Los objetivos empiezan vacíos a propósito: una barra contra un objetivo que
nadie eligió (2000 kcal «porque sí») es una cifra que no se puede defender, y
se aprende a ignorarla.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Form, HTTPException

from . import db
from .entrada import datos_de, numero

router = APIRouter()

# clave → (es entero, valor por omisión, tope)
CLAVES = {
    "objetivo_kcal": (True, None, 10000),
    "objetivo_proteina": (True, None, 1000),
    "objetivo_carbohidratos": (True, None, 2000),
    "objetivo_grasa": (True, None, 1000),
    "descanso": (True, 90, 1800),
}

# Texto libre → tope de caracteres. `objetivo_entreno` es lo que el asistente
# sabe de para qué entrenas («hipertrofia; vengo de fuerza»): es de quien la
# usa y no va escrito en el código, que lo usan otras personas.
TEXTOS = {
    "objetivo_entreno": 300,
}


def leer(con) -> dict:
    guardados = {f["clave"]: json.loads(f["valor"])
                 for f in db.filas(con.execute("SELECT clave, valor FROM ajustes"))}
    valores = {clave: guardados.get(clave, defecto) for clave, (_, defecto, _) in CLAVES.items()}
    valores.update({clave: guardados.get(clave) for clave in TEXTOS})
    return valores


@router.get("/api/ajustes")
def api_leer():
    with db.conexion() as con:
        return leer(con)


@router.put("/api/ajustes")
def api_guardar(datos: str = Form("{}")):
    d = datos_de(datos)
    desconocidas = set(d) - set(CLAVES) - set(TEXTOS)
    if desconocidas:
        raise HTTPException(400, f"ajuste desconocido: {', '.join(sorted(desconocidas))}")
    with db.conexion() as con:
        for clave, valor in d.items():
            if clave in TEXTOS:
                valor = " ".join(str(valor or "").split())[:TEXTOS[clave]] or None
            else:
                entero, defecto, tope = CLAVES[clave]
                valor = numero(valor, entero=entero, tope=tope)
                if valor is None or valor == 0:
                    valor = defecto
            con.execute("INSERT INTO ajustes (clave, valor) VALUES (?, ?) "
                        "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
                        (clave, json.dumps(valor)))
        return leer(con)
