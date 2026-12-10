"""Platillos en el teléfono, en Chromium a 390 px, contra el servidor de verdad.

El recorrido de quien la usa: su desayuno de casi siempre (huevo con
chorizo, dos tortillas de maíz, frijoles), pesado una vez y guardado como
platillo; registrarlo de un toque; registrarlo con tres tortillas. Y todo eso
sin red desde que se abre la app —no sólo si ya estaba abierta—, con lo
registrado sincronizándose al volver sin duplicar nada.

La estimación usa el `claude` de mentira; lo de los platillos no la necesita.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import date, timedelta

import httpx
import pytest

from conftest import abrir_telefono, errores_de_js

pytest.importorskip("playwright.sync_api")

HOY = date.today().isoformat()

DESAYUNO = [
    {"nombre": "Huevo con chorizo", "cantidad": 1, "unidad": "porción", "kcal": 310, "proteina": 18,
     "carbohidratos": 2, "grasa": 25},
    {"nombre": "Tortilla de maíz", "cantidad": 2, "unidad": "pieza", "kcal": 104, "proteina": 2.8,
     "carbohidratos": 21.4, "grasa": 1.4},
    {"nombre": "Frijoles de la olla", "cantidad": 1, "unidad": "porción", "kcal": 132, "proteina": 8.4,
     "carbohidratos": 23, "grasa": 0.6},
]


def post(url: str, ruta: str, datos: dict) -> dict:
    r = httpx.post(url + ruta, headers={"Origin": url}, data={"datos": json.dumps(datos)})
    assert r.status_code == 200, r.text
    return r.json()


def crear_platillo(url: str, nombre: str, ingredientes=DESAYUNO) -> str:
    return post(url, "/api/platillos", {"id": str(uuid.uuid4()), "nombre": nombre, "ingredientes": ingredientes})["id"]


def estado(url: str, hoy: str = HOY) -> dict:
    return httpx.get(f"{url}/api/estado?hoy={hoy}").json()


def comidas_de(url: str, descripcion: str) -> list[dict]:
    return [c for c in estado(url)["comidas_hoy"] if c["descripcion"] == descripcion]


def esperar_guardado(pagina) -> None:
    pagina.wait_for_timeout(600)
    pagina.wait_for_selector("#red[data-estado='ok']", timeout=20000)


def esperar_service_worker(pagina) -> None:
    """Hasta que el service worker está activo, es decir, con todo precargado
    (la instalación no termina hasta que la caché tiene cada archivo). Se
    sondea con `evaluate`: la política de la página bloquea `wait_for_function`."""
    for _ in range(150):
        if pagina.evaluate("navigator.serviceWorker.getRegistration().then(r => !!(r && r.active && "
                           "r.active.state === 'activated'))"):
            return
        time.sleep(0.1)
    pytest.fail("el service worker no llegó a activarse")


def fila(pagina, i: int):
    return pagina.locator("#ep-filas .ep-fila").nth(i)


def escribir_ingrediente(pagina, i: int, nombre, cantidad, unidad, kcal, p="", c="", g="") -> None:
    f = fila(pagina, i)
    f.locator("[data-campo=nombre]").fill(nombre)
    f.locator("[data-campo=cantidad]").fill(str(cantidad))
    f.locator("[data-campo=unidad]").select_option(unidad)
    f.locator("[data-campo=kcal]").fill(str(kcal))
    for campo, v in (("proteina", p), ("carbohidratos", c), ("grasa", g)):
        if v != "":
            f.locator(f"[data-campo={campo}]").fill(str(v))


def crear_el_desayuno_en_la_app(pagina, nombre: str) -> None:
    pagina.locator("#nuevo-platillo:visible, [data-nuevo-platillo]:visible").first.click()
    pagina.wait_for_selector("#hoja-editar-platillo[open]")
    pagina.fill("#ep-nombre", nombre)
    escribir_ingrediente(pagina, 0, "Huevo con chorizo", 1, "porción", 310, 18, 2, 25)
    pagina.click("#ep-anadir")
    escribir_ingrediente(pagina, 1, "Tortilla de maíz", 2, "pieza", 104, 2.8, 21.4, 1.4)
    pagina.click("#ep-anadir")
    escribir_ingrediente(pagina, 2, "Frijoles de la olla", 1, "porción", 132, 8.4, 23, 0.6)
    assert "546" in pagina.text_content("#ep-total")
    pagina.click("#ep-guardar")
    pagina.wait_for_selector("#hoja-editar-platillo:not([open])", state="attached")


def test_crear_el_desayuno_de_siempre_registrarlo_de_un_toque_y_con_tres_tortillas(telefono, servidor):
    pagina, contexto, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=comida]")
    # Arriba de todo, antes que el formulario de estimar.
    assert pagina.evaluate("document.querySelector('#bloque-platillos').compareDocumentPosition("
                           "document.querySelector('#captura')) & Node.DOCUMENT_POSITION_FOLLOWING") > 0

    crear_el_desayuno_en_la_app(pagina, "Desayuno de siempre")
    tarjeta = pagina.locator("#platillos .platillo", has_text="Desayuno de siempre")
    assert "546 kcal" in tarjeta.text_content()
    esperar_guardado(pagina)
    servidor_platillo = [p for p in estado(servidor)["platillos"] if p["nombre"] == "Desayuno de siempre"]
    assert [(p["kcal"], len(p["ingredientes"])) for p in servidor_platillo] == [(546, 3)]

    # Un toque: registrado.
    tarjeta.locator(".p-registrar").click()
    pagina.wait_for_selector("#aviso:has-text('Desayuno de siempre')")
    pagina.wait_for_selector("#comidas .comida:has-text('Desayuno de siempre')")
    esperar_guardado(pagina)
    assert [c["kcal"] for c in comidas_de(servidor, "Desayuno de siempre")] == [546]

    # Ajustar: tres tortillas. El total cambia sin preguntarle al modelo.
    tarjeta.locator(".p-ajustar").click()
    pagina.wait_for_selector("#hoja-platillo[open]")
    tortilla = pagina.locator("#pl-items .pl-item", has_text="Tortilla de maíz")
    assert tortilla.locator(".pl-cantidad").text_content() == "2 piezas"
    assert pagina.is_hidden("#pl-actualizar")
    tortilla.locator("[data-pl-mas]").click()
    assert tortilla.locator(".pl-cantidad").text_content() == "3 piezas"
    assert "598" in pagina.text_content("#pl-total")
    assert pagina.is_visible("#pl-actualizar")
    pagina.click("#pl-registrar")
    pagina.wait_for_selector("#hoja-platillo:not([open])", state="attached")
    esperar_guardado(pagina)
    hechas = comidas_de(servidor, "Desayuno de siempre")
    assert sorted(c["kcal"] for c in hechas) == [546, 598]
    ajustada = next(c for c in hechas if c["kcal"] == 598)
    assert [(d["nombre"], d["num"]) for d in ajustada["detalle"]][1] == ("Tortilla de maíz", 3)
    # El platillo sigue con dos: lo ajustado era de esa comida.
    assert [p["kcal"] for p in estado(servidor)["platillos"] if p["nombre"] == "Desayuno de siempre"] == [546]

    # «Actualizar el platillo» sí lo cambia, y quitar un ingrediente también cuenta.
    tarjeta.locator(".p-ajustar").click()
    pagina.locator("#pl-items .pl-item", has_text="Frijoles").locator("[data-pl-quitar]").click()
    assert "414" in pagina.text_content("#pl-total")
    pagina.click("#pl-actualizar")
    pagina.wait_for_selector("#aviso:has-text('actualizado')")
    pagina.click("#hoja-platillo [data-cerrar]")
    esperar_guardado(pagina)
    assert [p["kcal"] for p in estado(servidor)["platillos"] if p["nombre"] == "Desayuno de siempre"] == [414]
    assert errores_de_js(errores) == []


def test_sin_red_desde_que_se_abre_la_app_el_gimnasio_y_los_platillos_funcionan_y_al_volver_no_se_duplica_nada(
        navegador, servidor):
    crear_platillo(servidor, "Desayuno sin red")
    mid = post(servidor, "/api/maquinas", {"id": str(uuid.uuid4()), "nombre": "Prensa sin red", "peso_inicial": 100})["id"]
    post(servidor, "/api/rutinas", {"id": str(uuid.uuid4()), "nombre": "Pierna sin red", "maquinas": [mid]})
    antes = estado(servidor)
    n_series, n_platillos = len(antes["series_hoy"]), len(antes["platillos"])

    pagina, contexto, errores = abrir_telefono(navegador, servidor)
    try:
        pagina.wait_for_selector("#red[data-estado='ok']")
        esperar_service_worker(pagina)
        pagina.close()

        # El gimnasio, sin cobertura: la app se abre de cero en una pestaña nueva.
        contexto.set_offline(True)
        pagina = contexto.new_page()
        pagina.on("pageerror", lambda e: errores.append(str(e)))
        pagina.goto(servidor + "/")
        pagina.wait_for_selector("#red[data-estado='sin-red']")

        pagina.click(".pestana[data-vista=gym]")
        pagina.click("[data-rutina]:has-text('Pierna sin red')")
        pagina.wait_for_selector("#hoja-serie[open] #s-nombre:has-text('Prensa sin red')")
        assert pagina.input_value("#s-peso") == "100"
        pagina.click("#s-guardar")
        pagina.wait_for_selector("#aviso:has-text('Serie 1 guardada')")
        pagina.click("#hoja-serie [data-cerrar]")

        pagina.click(".pestana[data-vista=comida]")
        tarjeta = pagina.locator("#platillos .platillo", has_text="Desayuno sin red")
        tarjeta.locator(".p-registrar").click()
        pagina.wait_for_selector("#comidas .comida:has-text('Desayuno sin red')")
        pagina.wait_for_timeout(300)
        tarjeta.locator(".p-ajustar").click()
        pagina.locator("#pl-items .pl-item", has_text="Tortilla").locator("[data-pl-mas]").click()
        pagina.click("#pl-registrar")
        pagina.wait_for_selector("#hoja-platillo:not([open])", state="attached")

        # Un platillo nuevo sin red se guarda en la cola como todo lo demás.
        crear_el_desayuno_en_la_app(pagina, "Platillo hecho sin red")
        pagina.locator("#platillos .platillo", has_text="Platillo hecho sin red").locator(".p-registrar").click()
        pagina.wait_for_selector("#red[data-estado='sin-red']:has-text('5 por enviar')")

        # Nada ha llegado todavía.
        ahora = estado(servidor)
        assert len(ahora["series_hoy"]) == n_series
        assert comidas_de(servidor, "Desayuno sin red") == []
        assert len(ahora["platillos"]) == n_platillos

        # Vuelve la red: se envía solo, una vez cada cosa.
        contexto.set_offline(False)
        pagina.wait_for_selector("#red[data-estado='ok']", timeout=20000)
        pagina.click("#red")                      # forzar otra vuelta no reenvía nada
        esperar_guardado(pagina)
        pagina.reload()
        esperar_guardado(pagina)
        despues = estado(servidor)
        assert len(despues["series_hoy"]) == n_series + 1
        assert sorted(c["kcal"] for c in comidas_de(servidor, "Desayuno sin red")) == [546, 598]
        assert [c["kcal"] for c in comidas_de(servidor, "Platillo hecho sin red")] == [546]
        assert [p["nombre"] for p in despues["platillos"]].count("Platillo hecho sin red") == 1
        assert errores_de_js(errores) == []
    finally:
        contexto.close()


def test_guardar_como_platillo_una_estimacion_corregida_y_una_comida_ya_registrada(telefono, servidor):
    pagina, contexto, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=comida]")
    pagina.fill("#c-texto", "2 huevos revueltos y una tortilla de maíz")
    pagina.click("#c-estimar")
    pagina.wait_for_selector("#resultado .r-total")
    pagina.click("#r-como-platillo")
    pagina.wait_for_selector("#hoja-editar-platillo[open]")
    assert pagina.input_value("#ep-nombre") == "2 huevos revueltos y una tortilla de maíz"
    assert pagina.locator("#ep-filas .ep-fila").count() == 3
    assert fila(pagina, 0).locator("[data-campo=cantidad]").input_value() == "2"
    assert fila(pagina, 0).locator("[data-campo=unidad]").input_value() == "pieza"
    assert "252" in pagina.text_content("#ep-total")
    # Los huevos los pesó: 150 kcal. Lo demás se queda como lo estimó el modelo.
    pagina.fill("#ep-nombre", "Huevos del domingo")
    fila(pagina, 0).locator("[data-campo=kcal]").fill("150")
    assert "259" in pagina.text_content("#ep-total")
    pagina.click("#ep-guardar")
    pagina.wait_for_selector("#platillos .platillo:has-text('Huevos del domingo')")
    esperar_guardado(pagina)
    p = next(x for x in estado(servidor)["platillos"] if x["nombre"] == "Huevos del domingo")
    assert p["kcal"] == 259
    # Lo pesado no tiene margen; lo estimado conserva el suyo.
    assert p["ingredientes"][0]["kcal_min"] == p["ingredientes"][0]["kcal_max"] == 150
    assert p["ingredientes"][1]["kcal_max"] > p["ingredientes"][1]["kcal"]

    # La estimación sigue ahí: se guarda también como comida de hoy.
    pagina.click("#r-guardar")
    pagina.wait_for_selector("#comidas .comida:has-text('2 huevos revueltos')")
    pagina.locator("#comidas .comida", has_text="2 huevos revueltos").click()
    pagina.wait_for_selector("#hoja-comida[open]")
    pagina.click("#e-como-platillo")
    pagina.wait_for_selector("#hoja-editar-platillo[open]")
    assert pagina.locator("#ep-filas .ep-fila").count() == 3
    pagina.fill("#ep-nombre", "Huevos de la comida")
    pagina.click("#ep-guardar")
    pagina.wait_for_selector("#platillos .platillo:has-text('Huevos de la comida')")
    assert "252 kcal" in pagina.text_content("#platillos .platillo:has-text('Huevos de la comida')")
    assert errores_de_js(errores) == []


def test_una_comida_suelta_a_mano_se_guarda_sin_pasar_por_el_modelo(telefono, servidor):
    pagina, contexto, errores = telefono
    estimaciones = []
    pagina.on("request", lambda r: "/api/comidas/estimar" in r.url and estimaciones.append(r.url))
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=comida]")
    pagina.click("#c-a-mano")
    pagina.fill("#r-titulo", "Barrita de proteína")
    pagina.fill("#r-kcal", "210")
    pagina.fill("#r-proteina", "20")
    pagina.click("#r-guardar")
    pagina.wait_for_selector("#comidas .comida:has-text('Barrita de proteína')")
    esperar_guardado(pagina)
    [c] = comidas_de(servidor, "Barrita de proteína")
    assert (c["kcal"], c["proteina"], c["carbohidratos"], c["estado"]) == (210, 20, None, "manual")
    assert estimaciones == []

    # Sin nombre no se guarda: «Comida» a secas no dice nada al verlo luego. (La
    # espera es la de una persona: dos guardados en menos de 1,5 s son un doble toque.)
    pagina.wait_for_timeout(1600)
    pagina.click("#c-a-mano")
    pagina.fill("#r-titulo", "")
    pagina.fill("#r-kcal", "100")
    pagina.click("#r-guardar")
    pagina.wait_for_selector("#aviso:has-text('nombre')")
    assert errores_de_js(errores) == []


def test_el_historial_ensena_los_dias_anteriores_y_abre_uno_tambien_sin_red(telefono, servidor):
    pagina, contexto, errores = telefono
    ayer = (date.today() - timedelta(days=1)).isoformat()
    hace_3 = (date.today() - timedelta(days=3)).isoformat()
    mid = post(servidor, "/api/maquinas", {"id": str(uuid.uuid4()), "nombre": "Prensa del historial"})["id"]
    for fecha, desc, kcal in ((ayer, "Pozole de ayer", 650), (hace_3, "Enchiladas de hace tres", 700)):
        post(servidor, "/api/comidas", {"id": str(uuid.uuid4()), "fecha": fecha, "descripcion": desc,
                                        "estado": "manual", "kcal": kcal, "proteina": 30})
    for reps in (10, 9):
        post(servidor, "/api/series", {"id": str(uuid.uuid4()), "maquina_id": mid, "fecha": ayer,
                                       "peso": 100, "reps": reps})
    pagina.reload()
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=comida]")
    dia_ayer = pagina.locator("#historial-dias [data-dia='%s']" % ayer)
    texto = dia_ayer.text_content()
    assert "ayer" in texto and "650" in texto and "2 series" in texto
    dia_ayer.click()
    pagina.wait_for_selector("#comidas .comida:has-text('Pozole de ayer')")
    assert pagina.text_content("#dia-hoy") == "ayer"
    assert "Prensa del historial" in pagina.text_content("#series-dia")
    assert "100 kg × 10, 9" in pagina.text_content("#series-dia")
    pagina.click("#dia-hoy")

    # Sin red: lo que ya se vio de un día se vuelve a ver; de los demás, el resumen.
    esperar_service_worker(pagina)
    contexto.set_offline(True)
    pagina.reload()
    pagina.wait_for_selector("#red[data-estado='sin-red']")
    pagina.click(".pestana[data-vista=comida]")
    pagina.click("#historial-dias [data-dia='%s']" % ayer)
    pagina.wait_for_selector("#comidas .comida:has-text('Pozole de ayer')")
    pagina.click("#dia-hoy")
    pagina.click("#historial-dias [data-dia='%s']" % hace_3)
    pagina.wait_for_selector("#totales:has-text('700')")
    assert "resumen" in pagina.text_content("#totales")
    assert errores_de_js(errores) == []


def test_el_service_worker_precarga_todo_lo_que_la_pagina_y_el_manifiesto_cargan(servidor):
    # Si index.html gana un script o un icono y nadie lo añade a la precarga,
    # la app abierta sin red en una pestaña nueva se queda a medias. Esto lo
    # dice antes de que lo note quien la usa en el gimnasio.
    import re
    html = httpx.get(servidor + "/").text
    manifiesto = httpx.get(servidor + "/manifest.webmanifest").json()
    sw = httpx.get(servidor + "/sw.js").text
    precarga = set(re.findall(r"'(/[^']*)'", sw.split("const CASCARA")[1].split("];")[0]))
    # /api/ no se precarga a propósito (lo de sin red de los datos lo guarda la app): sólo la cáscara.
    usados = {r for r in re.findall(r'(?:src|href)="(/[^"#]*)"', html) if not r.startswith("/api/")}
    usados |= {i["src"] for i in manifiesto["icons"]}
    assert usados - precarga == set()
    for ruta in precarga:
        assert httpx.get(servidor + ruta).status_code == 200, ruta
