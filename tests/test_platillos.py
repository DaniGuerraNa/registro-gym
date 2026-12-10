"""Platillos: lo que se come casi igual, pesado una vez y registrado de un toque.

Un platillo es una lista de ingredientes, cada uno con su cantidad, su unidad
y sus calorías y macros *por esa cantidad* (las que se pesaron o corrigieron).
Registrarlo es guardar una comida normal con esos números: el platillo no se
toca al ajustar una comida, y una comida no cambia si después se edita el
platillo.

Y el historial: los días anteriores, con lo comido y lo entrenado.
"""

from __future__ import annotations

import sqlite3
import uuid

from conftest import datos
from registro_gym import db

HOY = "2026-11-06"


def nuevo_id() -> str:
    return str(uuid.uuid4())


# Lo que se pesó una vez: su desayuno de casi todos los días.
DESAYUNO = [
    {"nombre": "Huevo con chorizo", "cantidad": 1, "unidad": "porción", "kcal": 310, "proteina": 18,
     "carbohidratos": 2, "grasa": 25},
    {"nombre": "Tortilla de maíz", "cantidad": 2, "unidad": "pieza", "kcal": 104, "proteina": 2.8,
     "carbohidratos": 21.4, "grasa": 1.4},
    {"nombre": "Frijoles de la olla", "cantidad": 120, "unidad": "g", "kcal": 132, "proteina": 8.4,
     "carbohidratos": 23, "grasa": 0.6, "kcal_min": 110, "kcal_max": 160},
]


def crear(cliente, **campos) -> dict:
    d = {"id": nuevo_id(), "nombre": "Desayuno de siempre", "ingredientes": DESAYUNO, **campos}
    r = cliente.post("/api/platillos", data=datos(d))
    assert r.status_code == 200, r.text
    return r.json()


def estado(cliente, hoy: str = HOY) -> dict:
    return cliente.get(f"/api/estado?hoy={hoy}").json()


# ── Crear, editar, borrar ────────────────────────────────────────────────────

def test_un_platillo_se_guarda_con_sus_ingredientes_y_sus_totales_y_sale_en_el_estado(cliente):
    p = crear(cliente)
    assert [i["nombre"] for i in p["ingredientes"]] == ["Huevo con chorizo", "Tortilla de maíz", "Frijoles de la olla"]
    tortilla = p["ingredientes"][1]
    assert (tortilla["cantidad"], tortilla["unidad"], tortilla["kcal"]) == (2, "pieza", 104)
    # Lo pesado no tiene margen; los frijoles traen el suyo y es el único del total.
    assert (p["kcal"], p["kcal_min"], p["kcal_max"]) == (546, 524, 574)
    assert (p["proteina"], p["carbohidratos"], p["grasa"]) == (29.2, 46.4, 27)
    assert [x["id"] for x in estado(cliente)["platillos"]] == [p["id"]]


def test_crear_dos_veces_el_mismo_platillo_desde_la_cola_no_lo_duplica(cliente):
    pid = nuevo_id()
    crear(cliente, id=pid)
    otra = crear(cliente, id=pid, nombre="Otro nombre")
    assert otra["nombre"] == "Desayuno de siempre"
    assert len(estado(cliente)["platillos"]) == 1


def test_editar_un_platillo_reescribe_su_lista_entera(cliente):
    p = crear(cliente)
    tres = [dict(DESAYUNO[1], cantidad=3, kcal=156)]
    r = cliente.put(f"/api/platillos/{p['id']}", data=datos({"nombre": "Sólo tortillas", "ingredientes": tres}))
    assert r.status_code == 200, r.text
    assert (r.json()["nombre"], r.json()["kcal"], len(r.json()["ingredientes"])) == ("Sólo tortillas", 156, 1)
    assert cliente.put(f"/api/platillos/{nuevo_id()}", data=datos({"nombre": "x"})).status_code == 404


def test_borrar_un_platillo_es_idempotente_y_no_toca_lo_registrado_con_el(cliente):
    p = crear(cliente)
    cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": HOY, "descripcion": p["nombre"],
                                              "estado": "manual", "kcal": 546, "platillo_id": p["id"]}))
    assert cliente.delete(f"/api/platillos/{p['id']}").status_code == 200
    assert cliente.delete(f"/api/platillos/{p['id']}").status_code == 200
    e = estado(cliente)
    assert e["platillos"] == []
    assert e["comidas_hoy"][0]["kcal"] == 546


def test_un_platillo_sin_nombre_sin_ingredientes_o_con_una_cantidad_imposible_se_rechaza(cliente):
    assert cliente.post("/api/platillos", data=datos({"id": nuevo_id(), "nombre": " ", "ingredientes": DESAYUNO})).status_code == 400
    assert cliente.post("/api/platillos", data=datos({"id": nuevo_id(), "nombre": "x", "ingredientes": []})).status_code == 400
    for malo in ({"nombre": "", "cantidad": 1, "kcal": 1}, {"nombre": "Pan", "cantidad": 0, "kcal": 1},
                 {"nombre": "Pan", "cantidad": "dos", "kcal": 1}, {"nombre": "Pan", "cantidad": 1, "kcal": -5}):
        r = cliente.post("/api/platillos", data=datos({"id": nuevo_id(), "nombre": "x", "ingredientes": [malo]}))
        assert r.status_code == 400, malo
    assert estado(cliente)["platillos"] == []


def test_el_margen_de_un_ingrediente_siempre_contiene_sus_calorias(cliente):
    p = crear(cliente, ingredientes=[{"nombre": "Pan", "cantidad": 1, "unidad": "pieza", "kcal": 200,
                                      "kcal_min": 250, "kcal_max": 150}])
    i = p["ingredientes"][0]
    assert i["kcal_min"] <= i["kcal"] <= i["kcal_max"]
    # Sin margen dicho, lo pesado no tiene: mínimo y máximo son las calorías.
    p = crear(cliente, ingredientes=[{"nombre": "Pan", "cantidad": 1, "kcal": 200}])
    assert (p["ingredientes"][0]["kcal_min"], p["ingredientes"][0]["kcal_max"], p["ingredientes"][0]["unidad"]) == (200, 200, "porción")


# ── Registrar un platillo ────────────────────────────────────────────────────

def test_una_comida_registrada_desde_un_platillo_recuerda_cual_y_sus_cantidades(cliente):
    p = crear(cliente)
    detalle = [{"nombre": "Tortilla de maíz", "cantidad": "3 piezas", "num": 3, "unidad": "pieza", "kcal": 156,
                "proteina": 4.2, "carbohidratos": 32.1, "grasa": 2.1, "kcal_min": 156, "kcal_max": 156}]
    r = cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": HOY, "descripcion": p["nombre"],
                                                  "estado": "manual", "kcal": 156, "kcal_min": 156, "kcal_max": 156,
                                                  "platillo_id": p["id"], "detalle": detalle}))
    assert r.status_code == 200, r.text
    c = estado(cliente)["comidas_hoy"][0]
    assert c["platillo_id"] == p["id"]
    assert (c["detalle"][0]["num"], c["detalle"][0]["unidad"], c["detalle"][0]["kcal_max"]) == (3, "pieza", 156)
    # El platillo sigue como estaba: lo ajustado es de esa comida.
    assert estado(cliente)["platillos"][0]["kcal"] == 546


def test_lo_registrado_desde_un_platillo_no_se_repite_en_frecuentes_porque_ya_esta_arriba(cliente):
    p = crear(cliente)
    for fecha in ("2026-11-04", "2026-11-05"):
        cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": fecha, "descripcion": p["nombre"],
                                                  "estado": "manual", "kcal": 546, "platillo_id": p["id"]}))
    cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": "2026-11-05", "descripcion": "Licuado",
                                              "estado": "manual", "kcal": 300}))
    assert [f["descripcion"] for f in estado(cliente)["frecuentes"]] == ["Licuado"]
    # Si el platillo se borra, lo que se comió con él vuelve a ofrecerse.
    cliente.delete(f"/api/platillos/{p['id']}")
    assert [f["descripcion"] for f in estado(cliente)["frecuentes"]] == ["Desayuno de siempre", "Licuado"]


def test_un_platillo_id_que_no_es_un_id_se_rechaza(cliente):
    r = cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": HOY, "kcal": 1, "estado": "manual",
                                                  "platillo_id": "../../x"}))
    assert r.status_code == 400


# ── Historial ────────────────────────────────────────────────────────────────

def test_el_historial_trae_los_dias_anteriores_con_lo_comido_y_lo_entrenado(cliente):
    m = cliente.post("/api/maquinas", data=datos({"id": nuevo_id(), "nombre": "Prensa"})).json()
    c = cliente.post("/api/maquinas", data=datos({"id": nuevo_id(), "nombre": "Bici", "unidad": "cardio"})).json()
    for fecha, kcal in (("2026-11-04", 2000), ("2026-11-04", 300), ("2026-11-06", 500)):
        cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": fecha, "estado": "manual",
                                                  "kcal": kcal, "proteina": 10}))
    cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": "2026-11-04", "estado": "pendiente",
                                              "descripcion": "tacos"}))
    for fecha in ("2026-11-03", "2026-11-03", "2026-11-04"):
        cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": m["id"], "fecha": fecha,
                                                 "peso": 100, "reps": 10}))
    cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": c["id"], "fecha": "2026-11-03",
                                             "minutos": 20}))
    h = estado(cliente)["historial"]
    # Sin hoy (eso ya está arriba), del más reciente al más viejo, y sólo días con algo.
    assert [d["fecha"] for d in h] == ["2026-11-04", "2026-11-03"]
    d4, d3 = h
    assert (d4["kcal"], d4["proteina"], d4["comidas"], d4["pendientes"], d4["series"]) == (2300, 20, 3, 1, 1)
    assert (d3["kcal"], d3["comidas"], d3["series"], d3["cardio_min"], d3["maquinas"]) == (0, 0, 2, 20, 2)
    # Al tocar un día se ve su detalle, con la unidad de cada máquina para escribir bien sus series.
    dia = cliente.get("/api/dia/2026-11-03").json()
    assert sorted((s["maquina"], s["unidad"]) for s in dia["series"]) == [("Bici", "cardio"), ("Prensa", "kg"), ("Prensa", "kg")]


def test_el_historial_llega_hasta_dos_meses_atras(cliente):
    for fecha in ("2026-09-08", "2026-09-07"):
        cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": fecha, "estado": "manual", "kcal": 1}))
    assert [d["fecha"] for d in estado(cliente)["historial"]] == ["2026-09-08"]


def test_exportar_trae_tambien_los_platillos(cliente):
    crear(cliente)
    assert len(cliente.get("/api/exportar").json()["platillos"]) == 1


# ── La base que ya existe ────────────────────────────────────────────────────

ESQUEMA_V2 = """
CREATE TABLE maquinas (id TEXT PRIMARY KEY, nombre TEXT NOT NULL, grupo TEXT NOT NULL DEFAULT '',
    notas TEXT NOT NULL DEFAULT '', foto TEXT, unidad TEXT NOT NULL DEFAULT 'kg', incremento REAL NOT NULL DEFAULT 2.5,
    peso_inicial REAL, reps_inicial INTEGER, series_inicial INTEGER, descanso INTEGER,
    archivada INTEGER NOT NULL DEFAULT 0, creada TEXT NOT NULL, actualizada TEXT NOT NULL);
CREATE TABLE series (id TEXT PRIMARY KEY, maquina_id TEXT NOT NULL REFERENCES maquinas(id), fecha TEXT NOT NULL,
    hecha TEXT NOT NULL, peso REAL NOT NULL DEFAULT 0, reps INTEGER NOT NULL, notas TEXT NOT NULL DEFAULT '',
    creada TEXT NOT NULL, minutos REAL, distancia REAL, kcal REAL);
CREATE TABLE comidas (id TEXT PRIMARY KEY, fecha TEXT NOT NULL, hecha TEXT NOT NULL,
    momento TEXT NOT NULL DEFAULT '', descripcion TEXT NOT NULL DEFAULT '', foto TEXT,
    estado TEXT NOT NULL DEFAULT 'estimada', kcal REAL, kcal_min REAL, kcal_max REAL, proteina REAL,
    carbohidratos REAL, grasa REAL, detalle TEXT NOT NULL DEFAULT '[]', supuestos TEXT NOT NULL DEFAULT '',
    creada TEXT NOT NULL, actualizada TEXT NOT NULL);
CREATE TABLE ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE rutinas (id TEXT PRIMARY KEY, nombre TEXT NOT NULL, maquinas TEXT NOT NULL DEFAULT '[]',
    orden INTEGER NOT NULL DEFAULT 0, creada TEXT NOT NULL, actualizada TEXT NOT NULL);
"""


def test_la_base_de_la_version_anterior_gana_los_platillos_sola_sin_perder_nada(casa):
    con = sqlite3.connect(casa / "registro.db")
    con.executescript(ESQUEMA_V2)
    con.execute("INSERT INTO comidas (id, fecha, hecha, descripcion, kcal, creada, actualizada) "
                "VALUES ('c1', '2026-11-05', 'x', 'Avena', 380, 'x', 'x')")
    con.execute("INSERT INTO rutinas (id, nombre, creada, actualizada) VALUES ('r1', 'Pierna', 'x', 'x')")
    con.commit()
    con.close()

    db.iniciar()
    db.iniciar()          # arrancar dos veces no vuelve a migrar ni falla

    con = sqlite3.connect(casa / "registro.db")
    assert "platillo_id" in {f[1] for f in con.execute("PRAGMA table_info(comidas)")}
    assert con.execute("SELECT descripcion, kcal, platillo_id FROM comidas").fetchall() == [("Avena", 380, None)]
    assert con.execute("SELECT nombre FROM rutinas").fetchall() == [("Pierna",)]
    assert con.execute("SELECT COUNT(*) FROM platillos").fetchone() == (0,)
    assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    con.close()
