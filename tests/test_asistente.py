"""El asistente, el calentamiento y cómo se hace cada máquina (0.6), en el servidor.

Lo que se prueba es lo que no se puede dejar al modelo: que lo que propone con
ids inventados o cifras absurdas se descarta sin romper la respuesta, que
preguntar dos veces lo mismo no pregunta dos veces, que nada cambia solo, que
el calentamiento no ensucia la última vez ni las marcas, y que una base de la
0.5.1 abre con la app nueva sin perder nada.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date, timedelta
from pathlib import Path

from conftest import datos, llamadas_al_doble

HOY = date.today().isoformat()
HACE_3 = (date.today() - timedelta(days=3)).isoformat()
AYER = (date.today() - timedelta(days=1)).isoformat()
HACE_5 = (date.today() - timedelta(days=5)).isoformat()


def nuevo_id() -> str:
    return str(uuid.uuid4())


def crear_maquina(cliente, nombre="Prensa", **campos) -> str:
    mid = nuevo_id()
    r = cliente.post("/api/maquinas", data=datos({"id": mid, "nombre": nombre, **campos}))
    assert r.status_code == 200, r.text
    return mid


def serie(cliente, mid, fecha, peso, reps, calentamiento=False):
    r = cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": mid, "fecha": fecha,
                                                 "peso": peso, "reps": reps, "calentamiento": calentamiento}))
    assert r.status_code == 200, r.text
    return r.json()


def crear_rutina(cliente, nombre, maquinas) -> str:
    rid = nuevo_id()
    r = cliente.post("/api/rutinas", data=datos({"id": rid, "nombre": nombre, "maquinas": maquinas}))
    assert r.status_code == 200, r.text
    return rid


def preguntar(cliente, texto="comí dos tacos de pastor y un refresco", mid=None, **extra):
    return cliente.post("/api/asistente/mensajes", data=datos(
        {"id": mid or nuevo_id(), "texto": texto, "fecha": HOY, "hora": "15:10", **extra}))


def llamadas_al_asistente(casa: Path) -> list[dict]:
    return [l for l in llamadas_al_doble(casa) if "propuestas" in l["args"][l["args"].index("--json-schema") + 1]]


# ── La base de la 0.5.1 ──────────────────────────────────────────────────────

def test_una_base_de_la_0_5_1_arranca_con_el_codigo_nuevo_y_gana_las_columnas_sin_perder_nada(casa):
    esquema = (Path(__file__).with_name("esquema_0_5_1.sql")).read_text()
    vieja = sqlite3.connect(casa / "registro.db")
    vieja.executescript(esquema)
    mid = nuevo_id()
    vieja.execute("INSERT INTO maquinas (id, nombre, unidad, incremento, descanso, creada, actualizada) "
                  "VALUES (?, 'Prensa vieja', 'kg', 5, 100, '2026-12-01', '2026-12-01')", (mid,))
    vieja.execute("INSERT INTO series (id, maquina_id, fecha, hecha, peso, reps, creada) "
                  "VALUES (?, ?, ?, ?, 120, 10, ?)", (nuevo_id(), mid, HACE_3, HACE_3, HACE_3))
    vieja.execute("INSERT INTO ajustes (clave, valor) VALUES ('objetivo_kcal', '2400')")
    vieja.commit()
    vieja.close()

    from fastapi.testclient import TestClient

    from conftest import ORIGEN
    from registro_gym.web import app
    with TestClient(app, base_url="http://127.0.0.1:8790", headers=ORIGEN) as cliente:
        e = cliente.get(f"/api/estado?hoy={HOY}").json()
        m = next(x for x in e["maquinas"] if x["id"] == mid)
        assert (m["nombre"], m["descanso"], m["tempo"], m["tipo"], m["calentamientos"]) == \
            ("Prensa vieja", 100, None, None, None)
        assert m["ultima"]["series"] == [{"peso": 120, "reps": 10}]
        assert e["ajustes"]["objetivo_kcal"] == 2400 and e["asistente"] == []
        # La serie vieja es de trabajo, y lo nuevo se guarda en la base vieja.
        assert serie(cliente, mid, HOY, 60, 10, calentamiento=True)["calentamiento"] == 1
        r = cliente.put(f"/api/maquinas/{mid}", data=datos({"tempo": "3-1-1", "tipo": "compuesto"}))
        assert (r.json()["tempo"], r.json()["tipo"]) == ("3-1-1", "compuesto")
    con = sqlite3.connect(casa / "registro.db")
    assert con.execute("SELECT calentamiento FROM series WHERE peso = 120").fetchone() == (0,)
    assert con.execute("SELECT COUNT(*) FROM asistente_mensajes").fetchone() == (0,)


# ── Cómo se hace cada máquina ────────────────────────────────────────────────

def test_la_ficha_de_una_maquina_guarda_ritmo_tipo_y_calentamientos_y_rechaza_lo_que_no_vale(cliente):
    mid = crear_maquina(cliente, tempo=" 3 - 1 - 1 ", tipo="aislamiento", calentamientos=1)
    m = next(x for x in cliente.get("/api/maquinas").json() if x["id"] == mid)
    assert (m["tempo"], m["tipo"], m["calentamientos"]) == ("3-1-1", "aislamiento", 1)
    for malo in ({"tempo": "lento"}, {"tempo": "3-1-30"}, {"tipo": "mixto"}, {"calentamientos": 7}):
        assert cliente.put(f"/api/maquinas/{mid}", data=datos(malo)).status_code == 400, malo
    # Vacío es «sin indicar» / «automático».
    r = cliente.put(f"/api/maquinas/{mid}", data=datos({"tempo": "", "tipo": "", "calentamientos": ""})).json()
    assert (r["tempo"], r["tipo"], r["calentamientos"]) == (None, None, None)


# ── El calentamiento ─────────────────────────────────────────────────────────

def test_las_series_de_calentamiento_no_cuentan_en_la_ultima_vez_las_marcas_ni_el_progreso(cliente):
    mid = crear_maquina(cliente, "Sentadilla")
    for peso, reps, cal in ((40, 10, True), (70, 5, True), (100, 8, False), (100, 7, False)):
        serie(cliente, mid, HACE_3, peso, reps, calentamiento=cal)
    # Un día con sólo calentamiento (se fue antes): no es «la última vez».
    serie(cliente, mid, AYER, 50, 10, calentamiento=True)
    e = cliente.get(f"/api/estado?hoy={HOY}").json()
    m = next(x for x in e["maquinas"] if x["id"] == mid)
    assert m["ultima"] == {"fecha": HACE_3, "series": [{"peso": 100, "reps": 8}, {"peso": 100, "reps": 7}]}
    assert m["marca"]["sesiones"] == 1 and m["marca"]["peso_max"] == 100
    h = cliente.get(f"/api/maquinas/{mid}/historial").json()
    assert [p["series"] for p in h["puntos"]] == [2]
    assert h["marcas"]["reps_max"]["peso"] == 100
    dia = next(d for d in e["historial"] if d["fecha"] == HACE_3)
    assert dia["series"] == 2
    assert e["semana"]["series"] == 2
    # El detalle del día sí las enseña, marcadas: lo hecho se ve.
    detalle = cliente.get(f"/api/dia/{HACE_3}").json()["series"]
    assert [s["calentamiento"] for s in detalle] == [1, 1, 0, 0]


def test_el_cardio_no_admite_series_de_calentamiento(cliente):
    bici = crear_maquina(cliente, "Bici", unidad="cardio")
    r = cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": bici, "fecha": HOY,
                                                 "minutos": 10, "calentamiento": True}))
    assert r.json()["calentamiento"] == 0


# ── El asistente ─────────────────────────────────────────────────────────────

def test_el_asistente_contesta_y_propone_una_cosa_de_cada_tipo_ya_validada(cliente):
    prensa = crear_maquina(cliente, "Prensa", grupo="piernas")
    femoral = crear_maquina(cliente, "Femoral", grupo="piernas")
    rid = crear_rutina(cliente, "Pierna", [femoral, prensa])
    r = preguntar(cliente)
    assert r.status_code == 200, r.text
    pregunta, respuesta = r.json()["pregunta"], r.json()["respuesta"]
    assert (pregunta["rol"], respuesta["rol"], respuesta["responde_a"]) == ("yo", "claude", pregunta["id"])
    assert respuesta["texto"].startswith("Recibido: comí dos tacos")
    comida, rutina, maquina = respuesta["propuestas"]
    assert comida["tipo"] == "comida" and comida["kcal"] == 520 and comida["fecha"] == HOY
    assert comida["hora"] == "14:30" and uuid.UUID(comida["comida_id"])
    assert (rutina["rutina_id"], rutina["maquinas"], rutina["nombres"]) == (rid, [prensa, femoral], ["Prensa", "Femoral"])
    assert rutina["antes"] == {"nombre": "Pierna", "nombres": ["Femoral", "Prensa"]}
    assert rutina["nombre"] == "Pierna hipertrofia"
    assert maquina["maquina_id"] in (prensa, femoral)
    assert maquina["cambios"] == {"descanso": 120, "tempo": "3-1-1", "tipo": "compuesto", "calentamientos": 2}
    assert maquina["antes"] == {"descanso": None, "tempo": None, "tipo": None, "calentamientos": None}
    assert {p["estado"] for p in respuesta["propuestas"]} == {"pendiente"}
    # 🔴 Proponer no cambia nada: ni la rutina, ni la máquina, ni la comida.
    e = cliente.get(f"/api/estado?hoy={HOY}").json()
    assert e["rutinas"][0]["maquinas"] == [femoral, prensa] and e["comidas_hoy"] == []
    assert all(m["descanso"] is None and m["tempo"] is None for m in e["maquinas"])
    assert [m["rol"] for m in e["asistente"]] == ["yo", "claude"]


def test_lo_que_propone_con_ids_inventados_o_cifras_absurdas_se_descarta_sin_romper_la_respuesta(cliente, monkeypatch):
    crear_maquina(cliente, "Prensa")
    monkeypatch.setenv("DOBLE_MODO", "inventa")
    r = preguntar(cliente, "¿qué cambio?")
    assert r.status_code == 200, r.text
    # Sólo queda la comida buena, sin la hora imposible.
    (unica,) = r.json()["respuesta"]["propuestas"]
    assert (unica["tipo"], unica["descripcion"], unica["hora"]) == ("comida", "Un plátano", None)
    assert r.json()["respuesta"]["texto"].startswith("Recibido")


def test_una_rutina_nueva_sale_con_su_id_y_sin_maquinas_archivadas(cliente):
    from registro_gym import asistente, db
    a = crear_maquina(cliente, "Remo")
    b = crear_maquina(cliente, "Jalón", archivada=False)
    cliente.put(f"/api/maquinas/{b}", data=datos({"archivada": True}))
    with db.conexion() as con:
        (p,) = asistente.validar(con, [{"tipo": "rutina", "motivo": "m", "rutina_id": None, "nombre": "Espalda",
                                        "maquinas": [b, a, a]}], HOY)
        assert (p["maquinas"], p["nombres"], p["antes"]) == ([a], ["Remo"], None)
        assert uuid.UUID(p["nueva_id"])
        # Cambiar sólo el nombre de una que ya existe conserva sus máquinas,
        # también la archivada (como al editarla a mano).
        rid = crear_rutina(cliente, "Tirón", [a, b])
        (q,) = asistente.validar(con, [{"tipo": "rutina", "motivo": "m", "rutina_id": rid, "nombre": "Tirón pesado"}],
                                 HOY)
        assert (q["nombre"], q["maquinas"], q["nombres"]) == ("Tirón pesado", [a, b], ["Remo"])
        # Lo que no cambia nada no es una propuesta.
        assert asistente.validar(con, [{"tipo": "rutina", "motivo": "m", "rutina_id": rid, "maquinas": [a]}], HOY) == []


def test_una_propuesta_de_maquina_sin_nada_que_cambie_o_sobre_un_cardio_se_descarta(cliente):
    from registro_gym import asistente, db
    mid = crear_maquina(cliente, "Curl", descanso=90)
    bici = crear_maquina(cliente, "Bici", unidad="cardio")
    with db.conexion() as con:
        assert asistente.validar(con, [{"tipo": "maquina", "motivo": "m", "maquina_id": mid, "descanso": 90}], HOY) == []
        assert asistente.validar(con, [{"tipo": "maquina", "motivo": "m", "maquina_id": bici, "descanso": 60}], HOY) == []
        (p,) = asistente.validar(con, [{"tipo": "maquina", "motivo": "m", "maquina_id": mid, "descanso": 75,
                                        "calentamientos": 1.5, "notas": "agarre supino"}], HOY)
        assert p["cambios"] == {"descanso": 75, "notas": "agarre supino"}


def test_reenviar_la_misma_pregunta_devuelve_la_respuesta_guardada_sin_preguntar_otra_vez(cliente, casa):
    mid = nuevo_id()
    primera = preguntar(cliente, mid=mid).json()
    segunda = preguntar(cliente, mid=mid).json()
    assert segunda["respuesta"]["id"] == primera["respuesta"]["id"]
    assert len(llamadas_al_asistente(casa)) == 1
    assert len(cliente.get("/api/asistente/mensajes").json()) == 2


def test_si_el_modelo_falla_la_pregunta_no_se_queda_y_se_puede_volver_a_enviar(cliente, casa, monkeypatch):
    mid = nuevo_id()
    monkeypatch.setenv("DOBLE_MODO", "error")
    r = preguntar(cliente, mid=mid)
    assert r.status_code == 502 and "No pude contestar" in r.json()["detail"]
    assert cliente.get("/api/asistente/mensajes").json() == []
    monkeypatch.setenv("DOBLE_MODO", "normal")
    assert preguntar(cliente, mid=mid).status_code == 200


def test_preguntar_y_marcar_una_propuesta_exigen_el_origen_de_la_pagina(cliente):
    otro = {"Origin": "https://otra.example"}
    r = cliente.post("/api/asistente/mensajes", headers=otro, data=datos(
        {"id": nuevo_id(), "texto": "hola", "fecha": HOY}))
    assert r.status_code == 403
    respuesta = preguntar(cliente).json()["respuesta"]
    r = cliente.put(f"/api/asistente/mensajes/{respuesta['id']}/propuestas/0", headers=otro,
                    data=datos({"estado": "aplicada"}))
    assert r.status_code == 403


def test_marcar_una_propuesta_es_idempotente_y_lo_aplicado_se_queda_aplicado(cliente):
    respuesta = preguntar(cliente).json()["respuesta"]
    ruta = f"/api/asistente/mensajes/{respuesta['id']}/propuestas/0"
    for _ in range(2):
        assert cliente.put(ruta, data=datos({"estado": "aplicada"})).json()["propuestas"][0]["estado"] == "aplicada"
    assert cliente.put(ruta, data=datos({"estado": "descartada"})).json()["propuestas"][0]["estado"] == "aplicada"
    assert cliente.put(ruta, data=datos({"estado": "borrada"})).status_code == 400
    assert cliente.put(f"/api/asistente/mensajes/{respuesta['id']}/propuestas/9",
                       data=datos({"estado": "aplicada"})).status_code == 404
    # Una pregunta no tiene propuestas que marcar.
    pregunta = cliente.get("/api/asistente/mensajes").json()[0]
    assert cliente.put(f"/api/asistente/mensajes/{pregunta['id']}/propuestas/0",
                       data=datos({"estado": "aplicada"})).status_code == 404


def test_al_modelo_le_llega_lo_que_sabe_la_app_compacto_y_sin_calentamientos(cliente, casa):
    mid = crear_maquina(cliente, "Press banca", grupo="pecho", tempo="2-0-1", tipo="compuesto")
    serie(cliente, mid, HACE_5, 20, 10, calentamiento=True)
    serie(cliente, mid, HACE_5, 60, 10)
    serie(cliente, mid, HACE_5, 60, 9)
    crear_rutina(cliente, "Pecho", [mid])
    cliente.put("/api/ajustes", data=datos({"objetivo_entreno": "  Hipertrofia;  vengo de fuerza ",
                                            "objetivo_proteina": 160}))
    cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": HOY, "descripcion": "Avena",
                                             "estado": "manual", "kcal": 350, "proteina": 12}))
    preguntar(cliente, "primera pregunta")
    preguntar(cliente, "¿cuánto descanso en press banca?")
    llamada = llamadas_al_asistente(casa)[-1]
    args = llamada["args"]
    assert "--tools" in args and args[args.index("--tools") + 1] == ""
    sistema = args[args.index("--system-prompt") + 1]
    assert "nunca cambias nada" in sistema.lower() or "tú no cambias nada" in sistema.lower()
    mensaje = json.loads(llamada["entrada"].splitlines()[0])["message"]["content"][-1]["text"]
    ctx = json.loads(mensaje)
    assert ctx["objetivo_entreno"] == "Hipertrofia; vengo de fuerza"
    assert ctx["mensaje"] == "¿cuánto descanso en press banca?"
    (maquina,) = ctx["maquinas"]
    assert (maquina["tempo"], maquina["tipo"], maquina["grupo"]) == ("2-0-1", "compuesto", "pecho")
    assert ctx["ultimas_sesiones"][mid] == [{"fecha": HACE_5, "series": "60 kg × 10, 9", "mejor": "60 kg × 10"}]
    assert ctx["rutinas"] == [{"id": ctx["rutinas"][0]["id"], "nombre": "Pecho",
                               "maquinas": [{"id": mid, "nombre": "Press banca"}]}]
    assert ctx["comido_hoy"][0]["que"] == "Avena" and ctx["objetivos"]["proteina"] == 160
    # La conversación de antes, sin la pregunta de ahora (ésa va en `mensaje`).
    assert [m["rol"] for m in ctx["conversacion"]] == ["yo", "claude"]
    assert ctx["conversacion"][0]["texto"] == "primera pregunta"


def test_el_objetivo_de_entreno_es_texto_y_vacio_vuelve_a_no_dicho(cliente):
    r = cliente.put("/api/ajustes", data=datos({"objetivo_entreno": "x" * 500}))
    assert len(r.json()["objetivo_entreno"]) == 300
    assert cliente.put("/api/ajustes", data=datos({"objetivo_entreno": "  "})).json()["objetivo_entreno"] is None
