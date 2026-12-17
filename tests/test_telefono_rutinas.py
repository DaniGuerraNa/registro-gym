"""Rutinas y cardio en el teléfono, en Chromium a 390 px, contra el servidor de verdad.

Lo que se prueba es el recorrido del gimnasio: tocar «Pierna» al llegar e ir
máquina por máquina, cada una con lo de la última vez, sin volver a la lista;
y apuntar 30 minutos de bici con dos toques.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta

import httpx

from conftest import abrir_telefono, errores_de_js
from test_telefono_toques import MEDIR

HOY = date.today().isoformat()
HACE_4 = (date.today() - timedelta(days=4)).isoformat()


def crear_maquina(url: str, nombre: str, **campos) -> str:
    mid = str(uuid.uuid4())
    r = httpx.post(url + "/api/maquinas", headers={"Origin": url},
                   data={"datos": json.dumps({"id": mid, "nombre": nombre, **campos})})
    assert r.status_code == 200, r.text
    return mid


def serie(url: str, mid: str, fecha: str, **campos) -> None:
    r = httpx.post(url + "/api/series", headers={"Origin": url}, data={"datos": json.dumps(
        {"id": str(uuid.uuid4()), "maquina_id": mid, "fecha": fecha, **campos})})
    assert r.status_code == 200, r.text


def estado(url: str) -> dict:
    return httpx.get(f"{url}/api/estado?hoy={HOY}").json()


def test_una_rutina_se_arma_en_orden_y_se_recorre_maquina_por_maquina_con_lo_de_la_ultima_vez(navegador, servidor):
    prensa = crear_maquina(servidor, "Prensa R", grupo="piernas")
    femoral = crear_maquina(servidor, "Femoral R", grupo="piernas")
    extension = crear_maquina(servidor, "Extensión R", grupo="piernas")
    crear_maquina(servidor, "Press R", grupo="pecho")
    serie(servidor, prensa, HACE_4, peso=120, reps=12)
    serie(servidor, femoral, HACE_4, peso=35, reps=10)

    pagina, contexto, errores = abrir_telefono(navegador, servidor)
    try:
        pagina.wait_for_selector("#red[data-estado='ok']")
        pagina.click("#nueva-rutina")
        pagina.fill("#f-rutina [name=nombre]", "Pierna")
        for nombre in ("Extensión R", "Prensa R", "Femoral R"):      # el orden en que se hacen
            pagina.locator("#ru-maquinas [data-elegir]", has_text=nombre).click()
        assert pagina.text_content("#ru-maquinas [data-elegir]:has-text('Prensa R') .orden") == "2"
        tactiles = pagina.evaluate(MEDIR)
        pagina.click("#ru-guardar")
        pagina.wait_for_selector("#hoja-rutina:not([open])", state="attached")
        pagina.wait_for_selector("#red[data-estado='ok']")
        rutina = estado(servidor)["rutinas"][0]
        assert (rutina["nombre"], rutina["maquinas"]) == ("Pierna", [extension, prensa, femoral])

        # Al llegar al gimnasio: un toque en la rutina y ya está en la primera.
        pagina.click("[data-rutina]:has-text('Pierna')")
        pagina.wait_for_selector("#hoja-serie[open] #s-nombre:has-text('Extensión R')")
        assert "Pierna · 1 de 3" in pagina.text_content("#s-rutina")
        pagina.fill("#s-peso", "40")
        pagina.click("#s-guardar")
        pagina.wait_for_selector("#s-siguiente:has-text('Prensa R')")
        tactiles += pagina.evaluate(MEDIR)
        pagina.click("#s-siguiente")
        # La siguiente abre con lo de la última vez, sin pasar por la lista.
        pagina.wait_for_selector("#s-nombre:has-text('Prensa R')")
        assert pagina.input_value("#s-peso") == "120"
        pagina.click("#s-guardar")
        pagina.click("#s-siguiente")
        pagina.wait_for_selector("#s-nombre:has-text('Femoral R')")
        assert pagina.input_value("#s-peso") == "35"
        pagina.click("#s-guardar")
        pagina.wait_for_selector("#s-siguiente:has-text('Terminar')")

        # Cerrar la app a mitad no pierde por dónde iba.
        pagina.reload()
        pagina.wait_for_selector("#rutina-activa:has-text('3 de 3')")
        assert pagina.locator("#maquinas .maquina").count() == 3
        tactiles += pagina.evaluate(MEDIR)
        pagina.click("#rutina-activa [data-ra-salir]")
        pagina.wait_for_selector("#rutinas [data-rutina]")
        assert pagina.locator("#maquinas .maquina").count() >= 4

        pagina.wait_for_selector("#red[data-estado='ok']")
        hechas = {s["maquina_id"] for s in estado(servidor)["series_hoy"]}
        assert {extension, prensa, femoral} <= hechas
        assert tactiles == []
        assert errores_de_js(errores) == []
    finally:
        contexto.close()


def test_el_cardio_se_apunta_con_lo_de_la_ultima_vez_y_sin_temporizador_de_descanso(telefono, servidor):
    pagina, _, errores = telefono
    # Que la primera carga termine antes de crear nada: si cayera entre la
    # máquina y su serie, el teléfono guardaría la bici sin su última vez.
    pagina.wait_for_selector("#red[data-estado='ok']")
    bici = crear_maquina(servidor, "Bici estática", unidad="cardio", grupo="cardio")
    serie(servidor, bici, HACE_4, minutos=30, distancia=9.5)
    pagina.reload()
    # «Guardado» ya sale con el estado que el teléfono tenía guardado: hay que
    # esperar al que trae la bici con su serie.
    pagina.wait_for_selector("#maquinas .maquina:has-text('Bici estática'):has-text('30 min')")
    assert "30 min · 9,5 km" in pagina.text_content("#maquinas .maquina:has-text('Bici estática')")
    pagina.locator("#maquinas .maquina", has_text="Bici estática").click()
    pagina.wait_for_selector("#hoja-serie[open]")
    assert pagina.is_hidden("#s-peso") and pagina.is_visible("#s-minutos")
    assert (pagina.input_value("#s-minutos"), pagina.input_value("#s-distancia")) == ("30", "9,5")
    pagina.click("[data-paso=minutos][data-signo='1']")
    pagina.fill("#s-kcal", "260")
    pagina.click("#s-guardar")
    pagina.wait_for_selector("#aviso:has-text('Marca')")    # 35 min: la sesión más larga
    assert pagina.is_hidden("#descanso")
    pagina.wait_for_selector("#red[data-estado='ok']")
    hoy = [s for s in estado(servidor)["series_hoy"] if s["maquina_id"] == bici]
    assert [(s["minutos"], s["distancia"], s["kcal"]) for s in hoy] == [(35, 9.5, 260)]
    assert errores_de_js(errores) == []


def test_una_maquina_de_cardio_nueva_se_crea_desde_el_telefono_y_pide_minutos(telefono, servidor):
    pagina, _, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.locator("#nueva-maquina:visible, [data-nueva-maquina]:visible").first.click()
    pagina.fill("#f-maquina [name=nombre]", "Elíptica")
    pagina.click("#m-unidades [data-unidad=cardio]")
    assert pagina.input_value("#f-maquina [name=incremento]") == "5"
    pagina.click("#f-maquina .cta")
    pagina.wait_for_selector("#hoja-serie[open] #s-nombre:has-text('Elíptica')")
    assert pagina.input_value("#s-minutos") == ""
    pagina.click("#s-guardar")
    pagina.wait_for_selector("#aviso:has-text('Faltan los minutos')")
    pagina.click("[data-paso=minutos][data-signo='1']")
    pagina.click("[data-paso=minutos][data-signo='1']")
    pagina.click("#s-guardar")
    pagina.wait_for_selector("#aviso:has-text('10 min')")   # +5 dos veces
    assert errores_de_js(errores) == []


def test_con_varias_rutinas_la_pagina_no_crece_a_lo_ancho_y_la_fila_se_desliza(navegador, servidor):
    """En el teléfono, cuatro rutinas hacían la página de 770 px en uno de 390:
    la fila de rutinas no se deslizaba y el navegador alejaba o cortaba la vista."""
    mid = crear_maquina(servidor, "Prensa ancha", grupo="piernas")
    for nombre in ("Pierna completa", "Pecho y tríceps", "Espalda y bíceps", "Hombro y abdomen"):
        r = httpx.post(servidor + "/api/rutinas", headers={"Origin": servidor},
                       data={"datos": json.dumps({"id": str(uuid.uuid4()), "nombre": nombre, "maquinas": [mid]})})
        assert r.status_code == 200, r.text

    pagina, contexto, errores = abrir_telefono(navegador, servidor)
    try:
        pagina.wait_for_selector("#rutinas:not([hidden]) .rutina >> nth=3")
        medida = pagina.evaluate("""() => {const r = document.querySelector('#rutinas');
            return {pagina: document.documentElement.scrollWidth, ventana: innerWidth,
                    fila: r.scrollWidth, caja: r.clientWidth, desliza: getComputedStyle(r).overflowX};}""")
        assert medida["pagina"] <= 390 and medida["ventana"] == 390, medida
        assert medida["fila"] > medida["caja"] and medida["desliza"] == "auto", medida
        assert errores_de_js(errores) == []
    finally:
        contexto.close()
