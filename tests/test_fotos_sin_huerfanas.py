"""Reenviar desde la cola una máquina o una comida con foto no deja copias.

La cola del teléfono reenvía una operación entera si no supo si llegó (la red
se cortó a mitad de la respuesta). La segunda vez el id ya existe y no se
crea nada, pero la foto se guardaba otra vez con un nombre nuevo: una copia
huérfana por reintento, que nadie ve y que llena el disco.
"""

from __future__ import annotations

import uuid

from conftest import JPEG, datos

def _fotos(casa):
    return sorted(p.name for p in (casa / "fotos").glob("*"))


def test_reenviar_una_maquina_con_foto_no_guarda_la_foto_otra_vez(cliente, casa):
    mid = str(uuid.uuid4())
    for _ in range(3):
        r = cliente.post("/api/maquinas", data=datos({"id": mid, "nombre": "Prensa"}),
                         files={"foto": ("x.jpg", JPEG, "image/jpeg")})
        assert r.status_code == 200
    assert _fotos(casa) == [r.json()["foto"]]


def test_reenviar_la_edicion_de_una_maquina_con_foto_no_deja_copias(cliente, casa):
    mid = str(uuid.uuid4())
    cliente.post("/api/maquinas", data=datos({"id": mid, "nombre": "Prensa"}))
    for _ in range(3):
        r = cliente.put(f"/api/maquinas/{mid}", data=datos({}), files={"foto": ("x.jpg", JPEG, "image/jpeg")})
        assert r.status_code == 200
    assert _fotos(casa) == [r.json()["foto"]]


def test_reenviar_la_edicion_de_una_comida_con_foto_no_deja_copias(cliente, casa):
    cid = str(uuid.uuid4())
    cliente.post("/api/comidas", data=datos({"id": cid, "fecha": "2026-12-01", "descripcion": "x",
                                             "estado": "manual", "kcal": 100}))
    for _ in range(3):
        r = cliente.put(f"/api/comidas/{cid}", data=datos({}), files={"foto": ("x.jpg", JPEG, "image/jpeg")})
        assert r.status_code == 200
    assert _fotos(casa) == [r.json()["foto"]]
