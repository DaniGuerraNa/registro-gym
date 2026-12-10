"""Cardio (minutos, distancia, calorías) y rutinas (las máquinas de un día, en orden).

Y que la base que ya existe en la máquina, creada con la versión anterior, se
ponga al día sola al arrancar sin perder nada: no se puede borrar para
«empezar limpio», porque lo que tiene no se rehace de ningún sitio.
"""

from __future__ import annotations

import json
import sqlite3
import uuid

from conftest import datos
from registro_gym import db, gym

# El esquema de series y máquinas tal como lo creó la primera versión.
ESQUEMA_V1 = """
CREATE TABLE maquinas (
    id TEXT PRIMARY KEY, nombre TEXT NOT NULL, grupo TEXT NOT NULL DEFAULT '', notas TEXT NOT NULL DEFAULT '',
    foto TEXT, unidad TEXT NOT NULL DEFAULT 'kg', incremento REAL NOT NULL DEFAULT 2.5, peso_inicial REAL,
    reps_inicial INTEGER, series_inicial INTEGER, descanso INTEGER, archivada INTEGER NOT NULL DEFAULT 0,
    creada TEXT NOT NULL, actualizada TEXT NOT NULL);
CREATE TABLE series (
    id TEXT PRIMARY KEY, maquina_id TEXT NOT NULL REFERENCES maquinas(id), fecha TEXT NOT NULL,
    hecha TEXT NOT NULL, peso REAL NOT NULL DEFAULT 0, reps INTEGER NOT NULL, notas TEXT NOT NULL DEFAULT '',
    creada TEXT NOT NULL);
CREATE TABLE comidas (id TEXT PRIMARY KEY, fecha TEXT NOT NULL, hecha TEXT NOT NULL,
    momento TEXT NOT NULL DEFAULT '', descripcion TEXT NOT NULL DEFAULT '', foto TEXT,
    estado TEXT NOT NULL DEFAULT 'estimada', kcal REAL, kcal_min REAL, kcal_max REAL, proteina REAL,
    carbohidratos REAL, grasa REAL, detalle TEXT NOT NULL DEFAULT '[]', supuestos TEXT NOT NULL DEFAULT '',
    creada TEXT NOT NULL, actualizada TEXT NOT NULL);
CREATE TABLE ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
"""


def nuevo_id() -> str:
    return str(uuid.uuid4())


def maquina(cliente, nombre="Caminadora", **campos) -> dict:
    r = cliente.post("/api/maquinas", data=datos({"id": nuevo_id(), "nombre": nombre, **campos}))
    assert r.status_code == 200, r.text
    return r.json()


# ── La base que ya existía ───────────────────────────────────────────────────

def test_una_base_de_la_version_anterior_se_pone_al_dia_sola_sin_perder_nada(casa):
    con = sqlite3.connect(casa / "registro.db")
    con.executescript(ESQUEMA_V1)
    con.execute("INSERT INTO maquinas (id, nombre, creada, actualizada) VALUES ('m1', 'Prensa', 'x', 'x')")
    con.execute("INSERT INTO series (id, maquina_id, fecha, hecha, peso, reps, creada) "
                "VALUES ('s1', 'm1', '2026-11-01', 'x', 120, 10, 'x')")
    con.commit()
    con.close()

    db.iniciar()
    db.iniciar()          # arrancar dos veces no vuelve a migrar ni falla

    con = sqlite3.connect(casa / "registro.db")
    columnas = {f[1] for f in con.execute("PRAGMA table_info(series)")}
    assert {"minutos", "distancia", "kcal"} <= columnas
    assert con.execute("SELECT peso, reps, minutos FROM series WHERE id = 's1'").fetchone() == (120, 10, None)
    assert con.execute("SELECT COUNT(*) FROM rutinas").fetchone() == (0,)
    con.close()


def test_la_app_arranca_sobre_una_base_antigua_y_registra_cardio_en_ella(casa):
    con = sqlite3.connect(casa / "registro.db")
    con.executescript(ESQUEMA_V1)
    con.close()
    from fastapi.testclient import TestClient

    from registro_gym.web import app
    with TestClient(app, base_url="http://127.0.0.1:8790", headers={"Origin": "http://127.0.0.1:8790"}) as c:
        m = maquina(c, unidad="cardio")
        r = c.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": m["id"], "fecha": "2026-11-06",
                                              "minutos": 30, "distancia": 4.2}))
        assert r.status_code == 200, r.text


# ── Cardio ───────────────────────────────────────────────────────────────────

def test_el_cardio_se_registra_en_minutos_con_distancia_y_calorias_opcionales(cliente):
    m = maquina(cliente, unidad="cardio")
    assert m["incremento"] == 5
    r = cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": m["id"], "fecha": "2026-11-06",
                                                 "minutos": 25, "distancia": "3,8", "kcal": 240}))
    assert r.status_code == 200, r.text
    s = r.json()
    assert (s["minutos"], s["distancia"], s["kcal"], s["peso"], s["reps"]) == (25, 3.8, 240, 0, 0)
    sin_extras = cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": m["id"],
                                                          "fecha": "2026-11-06", "minutos": 10})).json()
    assert (sin_extras["distancia"], sin_extras["kcal"]) == (None, None)


def test_un_cardio_sin_minutos_se_rechaza_y_una_serie_de_fuerza_sigue_pidiendo_repeticiones(cliente):
    cardio = maquina(cliente, unidad="cardio")
    fuerza = maquina(cliente, "Prensa")
    sin_minutos = cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": cardio["id"],
                                                           "fecha": "2026-11-06", "distancia": 3}))
    assert sin_minutos.status_code == 400
    assert "minutos" in sin_minutos.json()["detail"]
    sin_reps = cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": fuerza["id"],
                                                        "fecha": "2026-11-06", "minutos": 30}))
    assert sin_reps.status_code == 400


def test_la_ultima_vez_de_un_cardio_trae_sus_minutos_y_su_distancia(cliente):
    m = maquina(cliente, unidad="cardio")
    cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": m["id"], "fecha": "2026-11-03",
                                            "minutos": 30, "distancia": 5, "kcal": 300}))
    e = cliente.get("/api/estado?hoy=2026-11-06").json()
    caminadora = e["maquinas"][0]
    assert caminadora["ultima"] == {"fecha": "2026-11-03", "series": [
        {"peso": 0, "reps": 0, "minutos": 30, "distancia": 5, "kcal": 300}]}
    assert caminadora["marca"]["minutos_max"] == 30 and caminadora["marca"]["distancia_max"] == 5


def test_el_resumen_de_la_semana_no_cuenta_el_cardio_como_series_y_suma_sus_minutos(cliente):
    cardio = maquina(cliente, unidad="cardio")
    fuerza = maquina(cliente, "Prensa")
    cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": cardio["id"], "fecha": "2026-11-05",
                                            "minutos": 20}))
    cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": fuerza["id"], "fecha": "2026-11-05",
                                            "peso": 100, "reps": 10}))
    s = cliente.get("/api/estado?hoy=2026-11-06").json()["semana"]
    assert (s["sesiones"], s["series"], s["cardio_min"]) == (1, 1, 20)


def test_el_historial_de_un_cardio_da_minutos_y_distancia_por_dia(cliente):
    m = maquina(cliente, unidad="cardio")
    for fecha, minutos, km in (("2026-11-01", 20, 3), ("2026-11-04", 30, 4.5)):
        cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": m["id"], "fecha": fecha,
                                                "minutos": minutos, "distancia": km}))
    h = cliente.get(f"/api/maquinas/{m['id']}/historial").json()
    assert [(p["fecha"], p["minutos"], p["distancia"]) for p in h["puntos"]] == \
        [("2026-11-01", 20, 3), ("2026-11-04", 30, 4.5)]
    assert h["marcas"]["minutos"] == {"valor": 30, "fecha": "2026-11-04"}
    assert h["marcas"]["distancia"] == {"valor": 4.5, "fecha": "2026-11-04"}


def test_la_lista_pegada_reconoce_el_cardio_y_aparta_los_minutos_del_nombre():
    caminadora, bici, remo = gym.leer_lista("Caminadora 20 min\nBicicleta estática\nRemo sentado 50 kg")
    assert (caminadora["nombre"], caminadora["grupo"], caminadora["unidad"], caminadora["notas"]) == \
        ("Caminadora", "cardio", "cardio", "20 min")
    assert (bici["grupo"], bici["unidad"]) == ("cardio", "cardio")
    assert (remo["grupo"], remo["unidad"]) == ("espalda", "kg")


# ── Rutinas ──────────────────────────────────────────────────────────────────

def test_una_rutina_guarda_sus_maquinas_en_orden_y_sale_en_el_estado(cliente):
    a, b, c = (maquina(cliente, n) for n in ("Prensa", "Curl femoral", "Extensiones"))
    rid = nuevo_id()
    r = cliente.post("/api/rutinas", data=datos({"id": rid, "nombre": "Pierna",
                                                  "maquinas": [c["id"], a["id"], b["id"]]}))
    assert r.status_code == 200, r.text
    rutinas = cliente.get("/api/estado?hoy=2026-11-06").json()["rutinas"]
    assert [(x["nombre"], x["maquinas"]) for x in rutinas] == [("Pierna", [c["id"], a["id"], b["id"]])]


def test_crear_la_misma_rutina_dos_veces_desde_la_cola_no_la_duplica(cliente):
    a = maquina(cliente, "Prensa")
    rid = nuevo_id()
    for _ in range(2):
        cliente.post("/api/rutinas", data=datos({"id": rid, "nombre": "Pierna", "maquinas": [a["id"]]}))
    assert len(cliente.get("/api/estado?hoy=2026-11-06").json()["rutinas"]) == 1


def test_editar_una_rutina_cambia_nombre_y_orden_y_borrarla_dos_veces_no_es_error(cliente):
    a, b = maquina(cliente, "Press banca"), maquina(cliente, "Fondos")
    rid = nuevo_id()
    cliente.post("/api/rutinas", data=datos({"id": rid, "nombre": "Pecho", "maquinas": [a["id"]]}))
    r = cliente.put(f"/api/rutinas/{rid}", data=datos({"nombre": "Pecho y tríceps", "maquinas": [b["id"], a["id"]]}))
    assert (r.json()["nombre"], r.json()["maquinas"]) == ("Pecho y tríceps", [b["id"], a["id"]])
    assert cliente.delete(f"/api/rutinas/{rid}").status_code == 200
    assert cliente.delete(f"/api/rutinas/{rid}").status_code == 200
    assert cliente.get("/api/estado?hoy=2026-11-06").json()["rutinas"] == []


def test_una_rutina_sin_nombre_se_rechaza_y_las_maquinas_que_no_existen_se_quitan(cliente):
    a = maquina(cliente, "Prensa")
    assert cliente.post("/api/rutinas", data=datos({"id": nuevo_id(), "nombre": " ", "maquinas": []})).status_code == 400
    r = cliente.post("/api/rutinas", data=datos({"id": nuevo_id(), "nombre": "Pierna",
                                                  "maquinas": [a["id"], nuevo_id(), a["id"]]}))
    assert r.json()["maquinas"] == [a["id"]]
    assert cliente.post("/api/rutinas", data=datos({"id": nuevo_id(), "nombre": "x",
                                                     "maquinas": ["1; DROP TABLE"]})).status_code == 400


def test_editar_una_rutina_que_no_existe_da_404_para_que_la_cola_la_aparte(cliente):
    assert cliente.put(f"/api/rutinas/{nuevo_id()}", data=datos({"nombre": "x"})).status_code == 404


def test_las_rutinas_viajan_en_la_descarga_de_todos_los_datos(cliente):
    a = maquina(cliente, "Prensa")
    cliente.post("/api/rutinas", data=datos({"id": nuevo_id(), "nombre": "Pierna", "maquinas": [a["id"]]}))
    exportado = cliente.get("/api/exportar").json()
    assert [r["nombre"] for r in exportado["rutinas"]] == ["Pierna"]
    assert json.loads(exportado["rutinas"][0]["maquinas"]) == [a["id"]]
