"""Complementos: lo que se añade a veces a una comida y no siempre igual.

Las tortillas del platillo, un refresco: una sola cosa con sus calorías y
macros por su cantidad. Añadirlo es un renglón más del detalle de una comida
(con de qué complemento salió y la hora en que se añadió) o una comida
propia si se comió aparte. Lo comido no cambia si después se edita o se
borra el complemento.
"""

from __future__ import annotations

import json
import uuid

from conftest import datos

HOY = "2026-11-23"

TORTILLA = {"nombre": "Tortilla de maíz", "cantidad": 1, "unidad": "pieza", "kcal": 60,
            "proteina": 1.5, "carbohidratos": 12, "grasa": 0.7}


def nuevo_id() -> str:
    return str(uuid.uuid4())


def crear(cliente, **campos) -> dict:
    d = {"id": nuevo_id(), **TORTILLA, **campos}
    r = cliente.post("/api/complementos", data=datos(d))
    assert r.status_code == 200, r.text
    return r.json()


def estado(cliente, hoy: str = HOY) -> dict:
    return cliente.get(f"/api/estado?hoy={hoy}").json()


def test_un_complemento_se_guarda_con_su_cantidad_y_sus_calorias_y_sale_en_el_estado(cliente):
    c = crear(cliente)
    assert (c["nombre"], c["cantidad"], c["unidad"], c["kcal"], c["proteina"]) == ("Tortilla de maíz", 1, "pieza", 60, 1.5)
    assert [x["id"] for x in estado(cliente)["complementos"]] == [c["id"]]


def test_reenviar_la_creacion_desde_la_cola_no_lo_duplica(cliente):
    c = crear(cliente)
    otra = cliente.post("/api/complementos", data=datos({"id": c["id"], **TORTILLA, "kcal": 999}))
    assert otra.status_code == 200 and otra.json()["kcal"] == 60
    assert len(estado(cliente)["complementos"]) == 1


def test_sin_nombre_o_sin_calorias_o_con_cantidad_cero_no_se_guarda(cliente):
    for malo in ({"nombre": ""}, {"kcal": None}, {"cantidad": 0}):
        r = cliente.post("/api/complementos", data=datos({"id": nuevo_id(), **TORTILLA, **malo}))
        assert r.status_code == 400, malo
    assert estado(cliente)["complementos"] == []


def test_editar_cambia_lo_que_se_manda_y_borrar_es_idempotente(cliente):
    c = crear(cliente)
    r = cliente.put(f"/api/complementos/{c['id']}", data=datos({"kcal": 52, "nombre": "Tortilla chica"}))
    assert (r.json()["nombre"], r.json()["kcal"], r.json()["unidad"]) == ("Tortilla chica", 52, "pieza")
    assert cliente.delete(f"/api/complementos/{c['id']}").status_code == 200
    assert cliente.delete(f"/api/complementos/{c['id']}").status_code == 200
    assert estado(cliente)["complementos"] == []
    assert cliente.put(f"/api/complementos/{c['id']}", data=datos({"kcal": 1})).status_code == 404


def test_la_comida_guarda_de_que_complemento_salio_cada_renglon_y_a_que_hora_se_anadio(cliente):
    c = crear(cliente)
    cid = nuevo_id()
    renglon = {"nombre": "Tortilla de maíz", "cantidad": "3 piezas", "num": 3, "unidad": "pieza", "kcal": 180,
               "complemento_id": c["id"], "hecha": "2026-11-23T20:41:00.000Z"}
    cliente.post("/api/comidas", data=datos({
        "id": cid, "fecha": HOY, "descripcion": "Enchiladas", "estado": "manual", "kcal": 500,
        "detalle": [{"nombre": "Enchiladas", "cantidad": "1 porción", "kcal": 500}]}))
    r = cliente.put(f"/api/comidas/{cid}", data=datos({
        "kcal": 680, "detalle": [{"nombre": "Enchiladas", "cantidad": "1 porción", "kcal": 500}, renglon]}))
    assert r.status_code == 200, r.text
    detalle = r.json()["detalle"]
    assert "complemento_id" not in detalle[0]
    assert (detalle[1]["complemento_id"], detalle[1]["hecha"], detalle[1]["kcal"]) == (c["id"], "2026-11-23T20:41:00.000Z", 180)
    # Borrar el complemento no toca lo ya comido.
    cliente.delete(f"/api/complementos/{c['id']}")
    assert estado(cliente)["comidas_hoy"][0]["detalle"][1]["nombre"] == "Tortilla de maíz"


def test_un_complemento_comido_aparte_no_se_ofrece_otra_vez_en_repetir_de_un_toque(cliente):
    """Ya está arriba, a un toque, con su cantidad a elegir. Si se borra el
    complemento, vuelve a ofrecerse como cualquier comida."""
    c = crear(cliente)
    for dia in ("2026-11-20", "2026-11-21"):
        cliente.post("/api/comidas", data=datos({
            "id": nuevo_id(), "fecha": dia, "descripcion": "Tortilla de maíz (2 piezas)", "estado": "manual",
            "kcal": 120, "detalle": [{"nombre": "Tortilla de maíz", "cantidad": "2 piezas", "kcal": 120,
                                      "complemento_id": c["id"], "hecha": f"{dia}T15:00:00Z"}]}))
        cliente.post("/api/comidas", data=datos({
            "id": nuevo_id(), "fecha": dia, "descripcion": "Licuado", "estado": "manual", "kcal": 300}))
    assert [f["descripcion"] for f in estado(cliente)["frecuentes"]] == ["Licuado"]
    cliente.delete(f"/api/complementos/{c['id']}")
    assert {f["descripcion"] for f in estado(cliente)["frecuentes"]} == {"Licuado", "Tortilla de maíz (2 piezas)"}


def test_exportar_lleva_los_complementos(cliente):
    c = crear(cliente)
    todo = json.loads(cliente.get("/api/exportar").text)
    assert [x["id"] for x in todo["complementos"]] == [c["id"]]
