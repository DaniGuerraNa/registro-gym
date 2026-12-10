"""La comida: estimar (con un `claude` de mentira), guardar, repetir y sumar."""

from __future__ import annotations

import json
import time
import uuid

from conftest import JPEG, datos, llamadas_al_doble
from registro_gym import comida, estimador


def nuevo_id() -> str:
    return str(uuid.uuid4())


def guardar(cliente, **campos) -> dict:
    d = {"id": nuevo_id(), "fecha": "2026-11-06", "descripcion": "Avena con plátano", "estado": "estimada",
         "kcal": 380, "kcal_min": 330, "kcal_max": 430, "proteina": 12, "carbohidratos": 65, "grasa": 7, **campos}
    r = cliente.post("/api/comidas", data=datos(d))
    assert r.status_code == 200, r.text
    return r.json()


# ── Estimar ──────────────────────────────────────────────────────────────────

def test_estimar_un_texto_devuelve_el_desglose_y_el_total_es_la_suma(cliente):
    r = cliente.post("/api/comidas/estimar", data=datos({"texto": "2 huevos revueltos y una tortilla de maíz"}))
    assert r.status_code == 200, r.text
    e = r.json()
    assert [i["nombre"] for i in e["items"]] == ["Huevo", "Aceite", "Tortilla de maíz"]
    # El doble dice 260 pero sus ingredientes suman 252: manda la suma.
    assert e["kcal"] == 252
    # El rango conserva la proporción que dio el modelo (221/260 y 312/260).
    assert (e["kcal_min"], e["kcal_max"]) == (round(252 * 221 / 260), round(252 * 312 / 260))
    assert e["proteina"] == 14.3


def test_estimar_no_guarda_nada_hasta_que_se_confirma(cliente):
    cliente.post("/api/comidas/estimar", data=datos({"texto": "una manzana"}))
    assert cliente.get("/api/estado?hoy=2026-11-06").json()["comidas_hoy"] == []


def test_al_modelo_le_llega_el_texto_por_stdin_y_sin_herramientas_ni_ajustes_del_usuario(cliente, casa):
    cliente.post("/api/comidas/estimar", data=datos({"texto": "2 huevos; rm -rf / $(whoami)"}))
    llamada = llamadas_al_doble(casa)[-1]
    args = llamada["args"]
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--setting-sources") + 1] == ""
    assert "--no-session-persistence" in args and "--strict-mcp-config" in args
    assert args[args.index("--model") + 1] == "sonnet"
    # El texto va dentro del mensaje, nunca en la línea de órdenes.
    assert not any("whoami" in a for a in args)
    assert "$(whoami)" in llamada["entrada"]
    assert llamada["cwd"].endswith("claude-vacio")


def test_con_foto_al_modelo_le_llega_la_imagen_y_la_foto_queda_guardada(cliente, casa):
    r = cliente.post("/api/comidas/estimar", data=datos({"texto": ""}), files={"foto": ("c.jpg", JPEG, "image/jpeg")})
    assert r.status_code == 200, r.text
    assert r.json()["foto"].endswith(".jpg")
    mensaje = json.loads(llamadas_al_doble(casa)[-1]["entrada"])["message"]["content"]
    assert mensaje[0]["type"] == "image" and mensaje[0]["source"]["media_type"] == "image/jpeg"


def test_sin_texto_ni_foto_no_se_llama_al_modelo(cliente, casa):
    r = cliente.post("/api/comidas/estimar", data=datos({"texto": "  "}))
    assert r.status_code == 502
    assert "escribe qué comiste" in r.json()["detail"]
    assert llamadas_al_doble(casa) == []


def test_si_el_modelo_no_contesta_a_tiempo_se_rinde_y_lo_dice(cliente, monkeypatch):
    monkeypatch.setenv("DOBLE_MODO", "lento")
    monkeypatch.setenv("REGISTRO_GYM_TOPE_ESTIMACION", "1")
    t0 = time.monotonic()
    r = cliente.post("/api/comidas/estimar", data=datos({"texto": "pizza"}))
    assert time.monotonic() - t0 < 10
    assert r.status_code == 502
    assert "no contestó en 1 s" in r.json()["detail"]


def test_si_el_modelo_da_error_se_ve_el_motivo(cliente, monkeypatch):
    monkeypatch.setenv("DOBLE_MODO", "error")
    r = cliente.post("/api/comidas/estimar", data=datos({"texto": "pizza"}))
    assert r.status_code == 502 and "límite de uso" in r.json()["detail"]


def test_si_el_proceso_muere_sin_contestar_se_ve_que_fue_eso(cliente, monkeypatch):
    monkeypatch.setenv("DOBLE_MODO", "mudo")
    r = cliente.post("/api/comidas/estimar", data=datos({"texto": "pizza"}))
    assert r.status_code == 502 and "salió con 3" in r.json()["detail"]


def test_sin_claude_instalado_se_dice_claro(cliente, monkeypatch, tmp_path):
    monkeypatch.setenv("REGISTRO_GYM_CLAUDE", str(tmp_path / "no-existe"))
    r = cliente.post("/api/comidas/estimar", data=datos({"texto": "pizza"}))
    assert r.status_code == 502 and "no encuentro" in r.json()["detail"]


def test_un_rango_del_modelo_que_no_contiene_al_total_se_corrige():
    e = estimador.normalizar_comida({"items": [], "kcal": 500, "kcal_min": 600, "kcal_max": 400})
    assert e["kcal_min"] <= e["kcal"] <= e["kcal_max"]


# ── Guardar, editar, borrar ──────────────────────────────────────────────────

def test_guardar_dos_veces_la_misma_comida_desde_la_cola_no_la_duplica(cliente):
    cid = nuevo_id()
    guardar(cliente, id=cid)
    guardar(cliente, id=cid)
    assert len(cliente.get("/api/estado?hoy=2026-11-06").json()["comidas_hoy"]) == 1


def test_una_comida_sin_calorias_solo_se_acepta_como_pendiente(cliente):
    r = cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": "2026-11-06", "descripcion": "algo"}))
    assert r.status_code == 400
    pendiente = guardar(cliente, kcal=None, kcal_min=None, kcal_max=None, estado="pendiente",
                        proteina=None, carbohidratos=None, grasa=None)
    assert pendiente["estado"] == "pendiente"


def test_la_comida_puede_referenciar_la_foto_que_se_subio_al_estimar(cliente):
    foto = cliente.post("/api/comidas/estimar", data=datos({"texto": "x"}),
                        files={"foto": ("c.jpg", JPEG, "image/jpeg")}).json()["foto"]
    assert guardar(cliente, foto=foto)["foto"] == foto
    r = cliente.post("/api/comidas", data=datos({"id": nuevo_id(), "fecha": "2026-11-06", "kcal": 1,
                                                  "foto": "../../registro.db"}))
    assert r.status_code == 400


def test_estimar_despues_una_pendiente_la_completa(cliente):
    c = guardar(cliente, kcal=None, kcal_min=None, kcal_max=None, estado="pendiente")
    cliente.put(f"/api/comidas/{c['id']}", data=datos({"estado": "estimada", "kcal": 400, "kcal_min": 350,
                                                         "kcal_max": 480, "detalle": [{"nombre": "Pan", "kcal": 400}]}))
    hoy = cliente.get("/api/estado?hoy=2026-11-06").json()
    assert hoy["comidas_hoy"][0]["detalle"][0]["nombre"] == "Pan"
    assert hoy["totales_hoy"]["kcal"] == 400


def test_los_totales_suman_el_rango_y_cuentan_las_que_faltan_por_estimar(cliente):
    guardar(cliente)
    guardar(cliente, descripcion="Huevos", kcal=250, kcal_min=220, kcal_max=300, proteina=13)
    guardar(cliente, kcal=None, kcal_min=None, kcal_max=None, estado="pendiente")
    t = cliente.get("/api/estado?hoy=2026-11-06").json()["totales_hoy"]
    assert (t["kcal"], t["kcal_min"], t["kcal_max"], t["proteina"], t["pendientes"]) == (630, 550, 730, 25, 1)


def test_borrar_una_comida(cliente):
    c = guardar(cliente)
    cliente.delete(f"/api/comidas/{c['id']}")
    assert cliente.get("/api/estado?hoy=2026-11-06").json()["comidas_hoy"] == []


# ── Repetir de un toque ──────────────────────────────────────────────────────

def test_las_frecuentes_agrupan_por_descripcion_sin_mayusculas_ni_acentos(cliente):
    guardar(cliente, descripcion="Avena con plátano", fecha="2026-11-01")
    guardar(cliente, descripcion="avena con platano ", fecha="2026-11-03", kcal=400)
    guardar(cliente, descripcion="Huevos", fecha="2026-11-05")
    f = cliente.get("/api/estado?hoy=2026-11-06").json()["frecuentes"]
    assert [(x["descripcion"], x["usos"]) for x in f] == [("avena con platano", 2), ("Huevos", 1)]
    # Se ofrece la versión más reciente: si se corrigió, se repite corregida.
    assert f[0]["kcal"] == 400


def test_las_pendientes_y_las_viejas_no_salen_en_frecuentes(cliente):
    guardar(cliente, descripcion="Vieja", fecha="2026-01-01")
    guardar(cliente, descripcion="Sin estimar", kcal=None, estado="pendiente")
    assert cliente.get("/api/estado?hoy=2026-11-06").json()["frecuentes"] == []


def test_totales_de_un_dia_vacio_son_cero():
    assert comida.totales([]) == {"kcal": 0, "kcal_min": 0, "kcal_max": 0, "pendientes": 0,
                                  "proteina": 0, "carbohidratos": 0, "grasa": 0}


# ── Lo demás que pide el teléfono ────────────────────────────────────────────

def test_los_objetivos_empiezan_vacios_y_se_guardan(cliente):
    assert cliente.get("/api/ajustes").json()["objetivo_kcal"] is None
    r = cliente.put("/api/ajustes", data=datos({"objetivo_kcal": 2200, "descanso": 120}))
    assert (r.json()["objetivo_kcal"], r.json()["descanso"]) == (2200, 120)
    assert cliente.put("/api/ajustes", data=datos({"otra_cosa": 1})).status_code == 400


def test_la_media_de_la_semana_no_cuenta_el_dia_de_hoy_a_medias(cliente):
    guardar(cliente, fecha="2026-11-04", kcal=2000)
    guardar(cliente, fecha="2026-11-05", kcal=2400)
    guardar(cliente, fecha="2026-11-06", kcal=300)
    s = cliente.get("/api/estado?hoy=2026-11-06").json()["semana"]
    assert (s["kcal_media"], s["dias_con_comida"]) == (2200, 2)


def test_exportar_lo_trae_todo(cliente):
    guardar(cliente)
    r = cliente.get("/api/exportar")
    assert "attachment" in r.headers["content-disposition"]
    assert len(r.json()["comidas"]) == 1


def test_lo_registrado_hoy_no_sale_en_repetir(cliente):
    guardar(cliente, descripcion="Huevos", fecha="2026-11-05")
    guardar(cliente, descripcion="Tacos", fecha="2026-11-06")
    assert [f["descripcion"] for f in cliente.get("/api/estado?hoy=2026-11-06").json()["frecuentes"]] == ["Huevos"]
