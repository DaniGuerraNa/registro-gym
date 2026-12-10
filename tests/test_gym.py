"""El gimnasio: alta de máquinas, series, la última vez, marcas e historial."""

from __future__ import annotations

import uuid

import pytest

from conftest import JPEG, datos
from registro_gym import gym


def nuevo_id() -> str:
    return str(uuid.uuid4())


def crear_maquina(cliente, **campos) -> dict:
    r = cliente.post("/api/maquinas", data=datos({"id": nuevo_id(), "nombre": "Press banca", **campos}))
    assert r.status_code == 200, r.text
    return r.json()


def serie(cliente, maquina_id, fecha, peso, reps, sid=None):
    r = cliente.post("/api/series", data=datos({"id": sid or nuevo_id(), "maquina_id": maquina_id,
                                                 "fecha": fecha, "peso": peso, "reps": reps}))
    assert r.status_code == 200, r.text
    return r.json()


# ── La lista pegada ──────────────────────────────────────────────────────────

def test_lee_peso_series_y_repeticiones_de_cada_linea():
    p = gym.leer_lista("Press banca 60kg 3x10")[0]
    assert (p["nombre"], p["peso_inicial"], p["series_inicial"], p["reps_inicial"], p["unidad"]) == \
        ("Press banca", 60.0, 3, 10, "kg")


def test_entiende_libras_placas_y_decimales_con_coma():
    lb, placa, coma = gym.leer_lista("Remo 90 lbs\nJalón al pecho placa 7\nCurl 12,5 kg")
    assert (lb["peso_inicial"], lb["unidad"]) == (90.0, "lb")
    assert (placa["peso_inicial"], placa["unidad"], placa["nombre"]) == (7.0, "placa", "Jalón al pecho")
    assert coma["peso_inicial"] == 12.5


def test_adivina_el_grupo_por_el_nombre_sin_confundir_los_casos_dificiles():
    nombres = {p["nombre"]: p["grupo"] for p in gym.leer_lista(
        "Curl femoral\nCurl con barra\nJalón al pecho\nExtensión de tríceps\nPrensa de piernas\nElevaciones laterales")}
    assert nombres == {"Curl femoral": "piernas", "Curl con barra": "bíceps", "Jalón al pecho": "espalda",
                       "Extensión de tríceps": "tríceps", "Prensa de piernas": "piernas",
                       "Elevaciones laterales": "hombros"}


def test_lo_escrito_en_la_linea_manda_sobre_lo_adivinado_y_los_parentesis_son_notas():
    p = gym.leer_lista("- Máquina rara (espalda) (asiento 4)")[0]
    assert (p["nombre"], p["grupo"], p["notas"]) == ("Máquina rara", "espalda", "asiento 4")


def test_un_titulo_de_seccion_da_grupo_solo_a_lo_que_no_dice_nada():
    p = gym.leer_lista("Día de pierna:\nExtensiones\nPress banca")
    assert [x["grupo"] for x in p] == ["piernas", "pecho"]


def test_ignora_lineas_vacias_y_vinetas():
    assert [p["nombre"] for p in gym.leer_lista("\n• Remo\n\n2) Dominadas\n")] == ["Remo", "Dominadas"]


# ── Máquinas ─────────────────────────────────────────────────────────────────

def test_crear_dos_veces_la_misma_maquina_no_la_duplica(cliente):
    mid = nuevo_id()
    for _ in range(2):
        cliente.post("/api/maquinas", data=datos({"id": mid, "nombre": "Remo"}))
    assert [m["nombre"] for m in cliente.get("/api/maquinas").json()] == ["Remo"]


def test_el_incremento_por_omision_depende_de_la_unidad(cliente):
    assert crear_maquina(cliente, unidad="lb")["incremento"] == 5
    assert crear_maquina(cliente, unidad="placa")["incremento"] == 1


def test_una_maquina_archivada_desaparece_de_la_lista_pero_conserva_su_historial(cliente):
    m = crear_maquina(cliente)
    serie(cliente, m["id"], "2026-11-01", 40, 10)
    cliente.put(f"/api/maquinas/{m['id']}", data=datos({"archivada": True}))
    assert cliente.get("/api/estado?hoy=2026-11-06").json()["maquinas"] == []
    assert len(cliente.get(f"/api/maquinas/{m['id']}/historial").json()["sesiones"]) == 1


def test_la_foto_de_una_maquina_se_guarda_y_se_sirve(cliente):
    r = cliente.post("/api/maquinas", data=datos({"id": nuevo_id(), "nombre": "Remo"}),
                     files={"foto": ("x.jpg", JPEG, "image/jpeg")})
    foto = r.json()["foto"]
    assert foto.endswith(".jpg")
    assert cliente.get(f"/fotos/{foto}").content == JPEG


def test_algo_que_no_es_una_foto_se_rechaza_aunque_diga_que_lo_es(cliente):
    r = cliente.post("/api/maquinas", data=datos({"id": nuevo_id(), "nombre": "Remo"}),
                     files={"foto": ("x.jpg", b"#!/bin/sh\necho hola", "image/jpeg")})
    assert r.status_code == 400


def test_no_se_sirve_nada_fuera_de_la_carpeta_de_fotos(cliente):
    assert cliente.get("/fotos/..%2Fregistro.db").status_code == 404
    assert cliente.get("/fotos/registro.db").status_code == 404


def test_alta_en_lote_desde_las_propuestas_de_una_lista(cliente):
    propuestas = cliente.post("/api/maquinas/lote/texto",
                              data=datos({"texto": "Press banca 60 kg 3x10\nRemo"})).json()["propuestas"]
    creadas = cliente.post("/api/maquinas/lote", data=datos({"maquinas": propuestas})).json()["creadas"]
    assert [(m["nombre"], m["peso_inicial"]) for m in creadas] == [("Press banca", 60.0), ("Remo", None)]


def test_leer_fotos_propone_la_maquina_con_su_foto_puesta(cliente, casa):
    r = cliente.post("/api/maquinas/lote/fotos", files=[("fotos", ("a.jpg", JPEG, "image/jpeg"))])
    p = r.json()["propuestas"]
    assert [(x["nombre"], x["grupo"]) for x in p] == [("Curl con barra", "bíceps")]
    assert p[0]["foto"]
    creadas = cliente.post("/api/maquinas/lote", data=datos({"maquinas": p})).json()["creadas"]
    assert creadas[0]["foto"] == p[0]["foto"]


def test_si_el_modelo_falla_con_una_foto_la_foto_no_se_pierde(cliente, monkeypatch):
    monkeypatch.setenv("DOBLE_MODO", "error")
    r = cliente.post("/api/maquinas/lote/fotos", files=[("fotos", ("a.jpg", JPEG, "image/jpeg"))]).json()
    assert r["propuestas"][0]["nombre"] == "Máquina 1"
    assert r["propuestas"][0]["foto"]
    assert "límite de uso" in r["avisos"][0]


# ── Series ───────────────────────────────────────────────────────────────────

def test_reenviar_una_serie_desde_la_cola_no_la_duplica(cliente):
    m = crear_maquina(cliente)
    sid = nuevo_id()
    serie(cliente, m["id"], "2026-11-06", 40, 10, sid)
    serie(cliente, m["id"], "2026-11-06", 40, 10, sid)
    assert len(cliente.get("/api/estado?hoy=2026-11-06").json()["series_hoy"]) == 1


def test_una_serie_de_una_maquina_que_no_existe_se_rechaza_con_409(cliente):
    r = cliente.post("/api/series", data=datos({"id": nuevo_id(), "maquina_id": nuevo_id(),
                                                 "fecha": "2026-11-06", "peso": 40, "reps": 10}))
    assert r.status_code == 409


@pytest.mark.parametrize("cambio", [{"reps": 0}, {"peso": "nan"}, {"peso": -5}, {"fecha": "ayer"}, {"id": "1; DROP"}])
def test_una_serie_mal_formada_se_rechaza(cliente, cambio):
    m = crear_maquina(cliente)
    d = {"id": nuevo_id(), "maquina_id": m["id"], "fecha": "2026-11-06", "peso": 40, "reps": 10, **cambio}
    assert cliente.post("/api/series", data=datos(d)).status_code == 400


def test_borrar_una_serie_dos_veces_no_es_un_error(cliente):
    m = crear_maquina(cliente)
    s = serie(cliente, m["id"], "2026-11-06", 40, 10)
    assert cliente.delete(f"/api/series/{s['id']}").status_code == 200
    assert cliente.delete(f"/api/series/{s['id']}").status_code == 200


def test_la_ultima_vez_es_la_sesion_anterior_entera_y_no_cuenta_la_de_hoy(cliente):
    m = crear_maquina(cliente)
    serie(cliente, m["id"], "2026-10-30", 35, 12)
    serie(cliente, m["id"], "2026-11-03", 40, 10)
    serie(cliente, m["id"], "2026-11-03", 42.5, 8)
    serie(cliente, m["id"], "2026-11-06", 45, 6)
    maquina = cliente.get("/api/estado?hoy=2026-11-06").json()["maquinas"][0]
    assert maquina["ultima"] == {"fecha": "2026-11-03", "series": [{"peso": 40, "reps": 10}, {"peso": 42.5, "reps": 8}]}
    assert maquina["marca"] == {"peso_max": 42.5, "rm_max": round(42.5 * (1 + 8 / 30), 1), "sesiones": 2}


def test_el_historial_da_un_punto_por_dia_y_las_marcas_personales(cliente):
    m = crear_maquina(cliente)
    serie(cliente, m["id"], "2026-11-01", 40, 10)
    serie(cliente, m["id"], "2026-11-01", 40, 8)
    serie(cliente, m["id"], "2026-11-04", 45, 5)
    h = cliente.get(f"/api/maquinas/{m['id']}/historial").json()
    assert [(p["fecha"], p["peso_max"], p["volumen"]) for p in h["puntos"]] == \
        [("2026-11-01", 40, 720), ("2026-11-04", 45, 225)]
    assert h["marcas"]["peso_max"] == {"peso": 45, "reps": 5, "fecha": "2026-11-04"}
    assert h["marcas"]["rm"]["valor"] == round(40 * (1 + 10 / 30), 1)   # 53,3 gana a 45×5 = 52,5
    assert h["marcas"]["reps_max"]["reps"] == 10
    assert [s["fecha"] for s in h["sesiones"]] == ["2026-11-04", "2026-11-01"]


def test_el_1rm_de_una_sola_repeticion_es_el_propio_peso():
    assert gym.rm_estimado(100, 1) == 100


def test_lo_que_el_modelo_lee_de_una_foto_se_limpia_antes_de_proponerlo(cliente, monkeypatch):
    # Si el modelo devuelve «10-12» como repeticiones, la propuesta no puede
    # llevarlo: al crear el lote entero se rechazaría por una sola máquina.
    monkeypatch.setenv("DOBLE_MODO", "raro")
    p = cliente.post("/api/maquinas/lote/fotos", files=[("fotos", ("a.jpg", JPEG, "image/jpeg"))]).json()["propuestas"]
    assert [(x["peso_inicial"], x["reps_inicial"], x["series_inicial"], x["unidad"], x["grupo"]) for x in p] == \
        [(None, None, None, "kg", ""), (20.0, 12, 3, "kg", "")]
    r = cliente.post("/api/maquinas/lote", data=datos({"maquinas": p}))
    assert r.status_code == 200, r.text


def test_mas_de_diez_fotos_de_golpe_se_rechazan_con_un_motivo_claro_y_sin_llamar_al_modelo(cliente, casa):
    r = cliente.post("/api/maquinas/lote/fotos", files=[("fotos", (f"{i}.jpg", JPEG, "image/jpeg")) for i in range(11)])
    assert r.status_code == 400
    assert "10" in r.json()["detail"]
    from conftest import llamadas_al_doble
    assert llamadas_al_doble(casa) == []
