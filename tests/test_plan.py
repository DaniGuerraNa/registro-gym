"""El plan del nutriólogo: leerlo, guardarlo, seguirlo y preguntar qué toca.

La app no genera ni cambia planes: el modelo transcribe y, en «qué como», sólo
elige entre las opciones del plan por su id.
"""

from __future__ import annotations

import json
import uuid

import pytest

from conftest import JPEG, datos, llamadas_al_doble

PDF = b"%PDF-1.4\n% plan de prueba\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"
LUNES = "2026-12-07"
MARTES = "2026-12-08"


def _leer(cliente, **kw):
    if "pdf" in kw:
        return cliente.post("/api/planes/leer", data=datos({}), files={"archivo": ("plan.pdf", kw["pdf"], "application/pdf")})
    if "foto" in kw:
        return cliente.post("/api/planes/leer", data=datos({}), files={"archivo": ("plan.jpg", kw["foto"], "image/jpeg")})
    return cliente.post("/api/planes/leer", data=datos({"texto": kw["texto"]}))


def _guardar(cliente, leido, pid=None):
    pid = pid or str(uuid.uuid4())
    r = cliente.post("/api/planes", data=datos({"id": pid, **leido}))
    assert r.status_code == 200, r.text
    return r.json()


def test_un_pdf_viaja_al_modelo_como_documento_y_el_original_se_guarda_tal_cual(cliente, casa):
    r = _leer(cliente, pdf=PDF)
    assert r.status_code == 200, r.text
    assert r.json()["nombre"] == "Plan de prueba (PDF)"
    entrada = json.loads(llamadas_al_doble(casa)[-1]["entrada"])
    bloques = entrada["message"]["content"]
    assert bloques[0]["type"] == "document" and bloques[0]["source"]["media_type"] == "application/pdf"
    assert (casa / "planes" / "pendientes" / r.json()["archivo"]).read_bytes() == PDF


def test_una_foto_del_plan_viaja_como_imagen_y_el_texto_pegado_como_texto(cliente, casa):
    assert _leer(cliente, foto=JPEG).json()["nombre"] == "Plan de prueba (foto)"
    r = _leer(cliente, texto="Desayuno: 2 huevos")
    assert r.json()["nombre"] == "Plan de prueba (texto)"
    assert (casa / "planes" / "pendientes" / r.json()["archivo"]).read_text() == "Desayuno: 2 huevos"


def test_algo_que_no_es_pdf_ni_foto_se_rechaza_sin_preguntar_al_modelo(cliente, casa):
    r = cliente.post("/api/planes/leer", data=datos({}), files={"archivo": ("x.pdf", b"#!/bin/sh", "application/pdf")})
    assert r.status_code == 400
    assert llamadas_al_doble(casa) == []


def test_lo_leido_se_limpia_sin_completar_nada(cliente):
    leido = _leer(cliente, texto="mi plan").json()
    titulos = [c["titulo"] for c in leido["comidas"]]
    assert "Vacío" not in titulos  # un tiempo sin opciones no se inventa
    colacion = next(c for c in leido["comidas"] if c["titulo"].startswith("Colación"))
    assert colacion["dias"] == [0, 2, 4]  # el 9 no es un día
    comida = next(c for c in leido["comidas"] if c["titulo"] == "Comida")
    assert comida["dias"] == list(range(7))  # sin días: todos
    assert leido["objetivos"] == {"kcal": 1800, "proteina": 130, "carbohidratos": None, "grasa": None}


def test_leer_no_guarda_el_plan_y_guardarlo_lo_deja_como_el_que_se_sigue(cliente):
    leido = _leer(cliente, texto="mi plan").json()
    assert cliente.get(f"/api/estado?hoy={LUNES}").json()["plan"] is None
    guardado = _guardar(cliente, leido)
    estado = cliente.get(f"/api/estado?hoy={LUNES}").json()
    assert estado["plan"]["id"] == guardado["id"] and estado["plan"]["activo"] == 1
    assert estado["plan"]["objetivo_kcal"] == 1800
    assert [o["texto"] for o in estado["plan"]["comidas"][0]["opciones"]] == ["2 huevos + 1 tortilla", "Avena con fruta"]


def test_reenviar_el_plan_desde_la_cola_no_lo_duplica_y_uno_nuevo_desplaza_al_anterior(cliente):
    leido = _leer(cliente, texto="mi plan").json()
    pid = str(uuid.uuid4())
    _guardar(cliente, leido, pid)
    _guardar(cliente, leido, pid)
    otro = _guardar(cliente, leido)
    planes = cliente.get(f"/api/estado?hoy={LUNES}").json()["planes"]
    assert len(planes) == 2
    assert [p["id"] for p in planes if p["activo"]] == [otro["id"]]


def test_marcar_una_opcion_es_una_comida_con_su_tiempo_y_su_opcion(cliente):
    plan = _guardar(cliente, _leer(cliente, texto="mi plan").json())
    tiempo = plan["comidas"][0]
    opcion = tiempo["opciones"][1]
    cid = str(uuid.uuid4())
    r = cliente.post("/api/comidas", data=datos({
        "id": cid, "fecha": LUNES, "momento": "desayuno", "descripcion": opcion["texto"], "estado": "estimada",
        "kcal": opcion["kcal"], "proteina": opcion["proteina"], "plan_comida_id": tiempo["id"],
        "plan_opcion_id": opcion["id"]}))
    assert r.status_code == 200
    assert (r.json()["plan_comida_id"], r.json()["plan_opcion_id"]) == (tiempo["id"], opcion["id"])
    # Lo comido del plan tiene su sección: no sale en «Repetir de un toque».
    assert cliente.get(f"/api/estado?hoy={MARTES}").json()["frecuentes"] == []


def test_una_opcion_que_no_es_de_ese_tiempo_se_rechaza(cliente):
    plan = _guardar(cliente, _leer(cliente, texto="mi plan").json())
    r = cliente.post("/api/comidas", data=datos({
        "id": str(uuid.uuid4()), "fecha": LUNES, "descripcion": "x", "estado": "manual", "kcal": 1,
        "plan_comida_id": plan["comidas"][0]["id"], "plan_opcion_id": plan["comidas"][1]["opciones"][0]["id"]}))
    assert r.status_code == 409


def test_borrar_un_plan_no_borra_lo_ya_comido_con_el(cliente):
    plan = _guardar(cliente, _leer(cliente, texto="mi plan").json())
    t = plan["comidas"][0]
    cliente.post("/api/comidas", data=datos({"id": str(uuid.uuid4()), "fecha": LUNES, "descripcion": "x",
                                             "estado": "manual", "kcal": 250, "plan_comida_id": t["id"],
                                             "plan_opcion_id": t["opciones"][0]["id"]}))
    assert cliente.delete(f"/api/planes/{plan['id']}").status_code == 200
    estado = cliente.get(f"/api/estado?hoy={LUNES}").json()
    assert estado["plan"] is None and len(estado["comidas_hoy"]) == 1


def test_el_original_se_puede_volver_a_ver(cliente):
    plan = _guardar(cliente, _leer(cliente, pdf=PDF).json())
    r = cliente.get(f"/api/planes/{plan['id']}/original")
    assert r.status_code == 200 and r.content == PDF and r.headers["content-type"] == "application/pdf"


def test_que_como_devuelve_opciones_del_plan_de_hoy(cliente):
    plan = _guardar(cliente, _leer(cliente, texto="mi plan").json())
    r = cliente.post("/api/plan/que-como", data=datos({"fecha": LUNES, "hora": "08:10"}))
    assert r.status_code == 200, r.text
    assert r.json()["opciones"][0]["id"] == plan["comidas"][0]["opciones"][0]["id"]
    assert r.json()["explicacion"]


def test_que_como_no_ofrece_lo_que_hoy_no_toca(cliente, casa):
    _guardar(cliente, _leer(cliente, texto="mi plan").json())
    cliente.post("/api/plan/que-como", data=datos({"fecha": MARTES, "hora": "11:00"}))
    contexto = json.loads(json.loads(llamadas_al_doble(casa)[-1]["entrada"])["message"]["content"][-1]["text"])
    assert "Colación (11:00)" not in [t["tiempo"] for t in contexto["plan_de_hoy"]]  # sólo lunes, miércoles, viernes


@pytest.mark.parametrize("modo", ["inventa"])
def test_que_como_rechaza_una_respuesta_que_no_son_opciones_del_plan(cliente, monkeypatch, modo):
    _guardar(cliente, _leer(cliente, texto="mi plan").json())
    monkeypatch.setenv("DOBLE_MODO", modo)
    r = cliente.post("/api/plan/que-como", data=datos({"fecha": LUNES, "hora": "08:10"}))
    assert r.status_code == 502


def test_que_como_descarta_el_id_inventado_y_se_queda_con_el_bueno(cliente, monkeypatch):
    plan = _guardar(cliente, _leer(cliente, texto="mi plan").json())
    monkeypatch.setenv("DOBLE_MODO", "mezcla")
    r = cliente.post("/api/plan/que-como", data=datos({"fecha": LUNES, "hora": "08:10"}))
    assert [o["id"] for o in r.json()["opciones"]] == [plan["comidas"][0]["opciones"][0]["id"]]


def test_que_como_sin_plan_lo_dice_sin_preguntar_al_modelo(cliente, casa):
    r = cliente.post("/api/plan/que-como", data=datos({"fecha": LUNES, "hora": "08:10"}))
    assert r.status_code == 409
    assert llamadas_al_doble(casa) == []


def test_la_base_de_la_04_gana_las_tablas_y_columnas_del_plan_al_arrancar(casa):
    import sqlite3

    from registro_gym import db
    con = sqlite3.connect(casa / "registro.db")
    con.executescript("""CREATE TABLE comidas (id TEXT PRIMARY KEY, fecha TEXT NOT NULL, hecha TEXT NOT NULL,
        momento TEXT NOT NULL DEFAULT '', descripcion TEXT NOT NULL DEFAULT '', foto TEXT,
        estado TEXT NOT NULL DEFAULT 'estimada', kcal REAL, kcal_min REAL, kcal_max REAL, proteina REAL,
        carbohidratos REAL, grasa REAL, detalle TEXT NOT NULL DEFAULT '[]', supuestos TEXT NOT NULL DEFAULT '',
        creada TEXT NOT NULL, actualizada TEXT NOT NULL, platillo_id TEXT);
        CREATE TABLE maquinas (id TEXT PRIMARY KEY, nombre TEXT NOT NULL, grupo TEXT NOT NULL DEFAULT '',
        notas TEXT NOT NULL DEFAULT '', foto TEXT, unidad TEXT NOT NULL DEFAULT 'kg', incremento REAL NOT NULL DEFAULT 2.5,
        peso_inicial REAL, reps_inicial INTEGER, series_inicial INTEGER, descanso INTEGER,
        archivada INTEGER NOT NULL DEFAULT 0, creada TEXT NOT NULL, actualizada TEXT NOT NULL);
        INSERT INTO maquinas (id, nombre, creada, actualizada) VALUES ('m', 'Prensa', 'x', 'x');""")
    con.close()
    db.iniciar()
    db.iniciar()
    con = sqlite3.connect(casa / "registro.db")
    columnas = {f[1] for f in con.execute("PRAGMA table_info(comidas)")}
    assert {"plan_comida_id", "plan_opcion_id"} <= columnas
    assert "catalogo_id" in {f[1] for f in con.execute("PRAGMA table_info(maquinas)")}
    assert con.execute("SELECT nombre FROM maquinas").fetchone()[0] == "Prensa"
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


# ── Los originales: datos de salud que no se quedan sin querer ─────────────


def test_lo_leido_y_no_confirmado_espera_aparte_y_no_entre_los_planes(cliente, casa):
    archivo = _leer(cliente, pdf=PDF).json()["archivo"]
    assert (casa / "planes" / "pendientes" / archivo).read_bytes() == PDF
    assert not (casa / "planes" / archivo).exists()


def test_confirmarlo_lo_pasa_a_los_planes_y_se_puede_volver_a_ver(cliente, casa):
    leido = _leer(cliente, pdf=PDF).json()
    plan = _guardar(cliente, leido)
    assert (casa / "planes" / leido["archivo"]).read_bytes() == PDF
    assert not (casa / "planes" / "pendientes" / leido["archivo"]).exists()
    assert cliente.get(f"/api/planes/{plan['id']}/original").content == PDF


def test_descartar_lo_leido_borra_su_original(cliente, casa):
    archivo = _leer(cliente, texto="mi plan de salud").json()["archivo"]
    r = cliente.delete(f"/api/planes/leidos/{archivo}")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert not (casa / "planes" / "pendientes" / archivo).exists()
    # Reenviado desde la cola, da lo mismo.
    assert cliente.delete(f"/api/planes/leidos/{archivo}").status_code == 200


def test_descartar_no_alcanza_a_un_plan_confirmado_ni_sale_de_su_carpeta(cliente, casa):
    leido = _leer(cliente, pdf=PDF).json()
    _guardar(cliente, leido)
    assert cliente.delete(f"/api/planes/leidos/{leido['archivo']}").status_code == 200
    assert (casa / "planes" / leido["archivo"]).exists()
    assert cliente.delete("/api/planes/leidos/..%2Fregistro.db").status_code in (400, 404)
    assert (casa / "registro.db").exists()


def test_si_leer_falla_el_original_no_se_queda(cliente, casa, monkeypatch):
    from registro_gym import estimador

    def falla(**kw):
        raise estimador.EstimacionFallida("sin modelo")
    monkeypatch.setattr(estimador, "leer_plan", falla)
    assert _leer(cliente, pdf=PDF).status_code == 502
    pendientes = casa / "planes" / "pendientes"
    assert not pendientes.exists() or list(pendientes.iterdir()) == []


def test_lo_leido_olvidado_mas_de_un_dia_se_barre(cliente, casa):
    import os
    import time
    viejo = _leer(cliente, texto="plan olvidado").json()["archivo"]
    ruta = casa / "planes" / "pendientes" / viejo
    hace_dos_dias = time.time() - 2 * 86400
    os.utime(ruta, (hace_dos_dias, hace_dos_dias))
    nuevo = _leer(cliente, texto="plan de hoy").json()["archivo"]
    assert not ruta.exists() and (casa / "planes" / "pendientes" / nuevo).exists()


def test_confirmar_cuando_su_original_ya_se_barrio_guarda_el_plan_sin_original(cliente, casa):
    """Desde la cola puede llegar tarde: apartarlo perdería el plan revisado."""
    leido = _leer(cliente, texto="mi plan").json()
    (casa / "planes" / "pendientes" / leido["archivo"]).unlink()
    plan = _guardar(cliente, leido)
    assert plan["archivo"] is None
    assert cliente.get(f"/api/planes/{plan['id']}/original").status_code == 404


def test_borrar_un_plan_borra_su_original(cliente, casa):
    leido = _leer(cliente, pdf=PDF).json()
    plan = _guardar(cliente, leido)
    assert cliente.delete(f"/api/planes/{plan['id']}").status_code == 200
    assert not (casa / "planes" / leido["archivo"]).exists()


def test_borrar_un_plan_no_borra_el_original_que_otro_plan_comparte(cliente, casa):
    leido = _leer(cliente, pdf=PDF).json()
    uno = _guardar(cliente, leido)
    _guardar(cliente, _leer(cliente, pdf=PDF).json())
    cliente.delete(f"/api/planes/{uno['id']}")
    assert (casa / "planes" / leido["archivo"]).exists()


def test_el_prompt_de_que_como_limita_la_explicacion_a_las_opciones_elegidas():
    """La explicación es texto de Claude y el servidor no la puede validar como
    los ids: lo único que la ata es el prompt."""
    from registro_gym import estimador
    s = estimador.SISTEMA_QUE_COMO
    assert "`explicacion` sólo explica las opciones que elegiste" in s
    assert "nunca nombres otra comida" in s


def test_sin_nada_que_proponer_la_explicacion_es_la_del_servidor_y_no_la_del_modelo(cliente):
    """Con `opciones` vacío no hay nada del plan que la explicación acompañe:
    lo que dijera el modelo podría ser una comida fuera del plan."""
    plan = _guardar(cliente, _leer(cliente, texto="mi plan").json())
    for t in plan["comidas"]:
        if 0 in t["dias"]:
            cliente.post("/api/comidas", data=datos({
                "id": str(uuid.uuid4()), "fecha": LUNES, "descripcion": "x", "estado": "manual", "kcal": 1,
                "plan_comida_id": t["id"], "plan_opcion_id": t["opciones"][0]["id"]}))
    r = cliente.post("/api/plan/que-como", data=datos({"fecha": LUNES, "hora": "22:00"}))
    assert r.status_code == 200, r.text
    assert r.json()["opciones"] == []
    assert r.json()["explicacion"] == "Hoy ya no te queda nada de tu plan."
