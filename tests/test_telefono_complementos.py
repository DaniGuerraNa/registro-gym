"""Complementos en el teléfono, en Chromium a 390 px, contra el servidor de verdad.

El recorrido de quien la usa: registró su platillo y quería sumarle las
tortillas, que no siempre son las mismas. Apunta la tortilla una vez como
complemento; después la toca, elige cuántas y se suma a la comida que acaba
de registrar, con la hora; o se registra aparte. Sin modelo.
"""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from conftest import abrir_telefono, errores_de_js

pytest.importorskip("playwright.sync_api")


def post(url: str, ruta: str, datos: dict) -> dict:
    r = httpx.post(url + ruta, headers={"Origin": url}, data={"datos": json.dumps(datos)})
    assert r.status_code == 200, r.text
    return r.json()


def comidas_de_hoy(pagina, url: str) -> list[dict]:
    hoy = pagina.evaluate("Nucleo.fechaLocal()")
    return httpx.get(f"{url}/api/estado?hoy={hoy}").json()["comidas_hoy"]


def esperar_guardado(pagina) -> None:
    pagina.wait_for_timeout(600)
    pagina.wait_for_selector("#red[data-estado='ok']", timeout=20000)


@pytest.fixture
def con_datos(navegador, servidor):
    """El teléfono se abre cuando ya está lo que la prueba creó por la API:
    abierto antes, su primera carga podría no traerlo."""
    abiertos = []

    def abrir():
        pagina, contexto, errores = abrir_telefono(navegador, servidor)
        abiertos.append(contexto)
        return pagina, errores

    yield abrir
    for contexto in abiertos:
        contexto.close()


def test_apuntar_la_tortilla_una_vez_y_sumar_tres_al_platillo_recien_registrado_con_su_hora(con_datos, servidor):
    sufijo = uuid.uuid4().hex[:6]
    platillo = f"Enchiladas {sufijo}"
    tortilla = f"Tortilla {sufijo}"
    post(servidor, "/api/platillos", {"id": str(uuid.uuid4()), "nombre": platillo, "ingredientes": [
        {"nombre": "Enchiladas verdes", "cantidad": 1, "unidad": "porción", "kcal": 500, "proteina": 25}]})
    pagina, errores = con_datos()
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=comida]")
    pagina.wait_for_selector(f"#platillos .platillo:has-text('{platillo}')")

    # Apuntarla una vez, a mano: 1 pieza, 60 kcal.
    pagina.locator("#nuevo-complemento:visible, [data-nuevo-complemento]:visible").first.click()
    pagina.wait_for_selector("#hoja-editar-complemento[open]")
    pagina.fill("#ec-nombre", tortilla)
    pagina.select_option("#ec-unidad", "pieza")
    pagina.fill("#ec-kcal", "60")
    pagina.fill("#ec-proteina", "1.5")
    pagina.fill("#ec-carbohidratos", "12")
    pagina.click("#ec-guardar")
    pagina.wait_for_selector("#hoja-editar-complemento:not([open])", state="attached")
    boton = pagina.locator("#complementos .complemento", has_text=tortilla)
    assert "1 pieza · 60 kcal" in boton.text_content()

    # Registrar el platillo de un toque y, enseguida, la tortilla: va con esa comida sin elegir.
    pagina.locator("#platillos .platillo", has_text=platillo).locator(".p-registrar").click()
    pagina.wait_for_selector(f"#comidas .comida:has-text('{platillo}')")
    boton.click()
    pagina.wait_for_selector("#hoja-complemento[open]")
    assert pagina.locator("#co-destinos .co-destino.activa").text_content().startswith(platillo)
    pagina.click("#co-mas")
    pagina.click("#co-mas")
    assert pagina.text_content("#co-cuantos") == "3 piezas"
    assert pagina.text_content("#co-anadir") == "Añadir a la comida · 180 kcal"
    pagina.click("#co-anadir")
    pagina.wait_for_selector("#aviso:has-text('añadido a')")
    pagina.wait_for_selector(f"#comidas .comida:has-text('{platillo}'):has-text('680 kcal')")
    esperar_guardado(pagina)

    [c] = [c for c in comidas_de_hoy(pagina, servidor) if c["descripcion"] == platillo]
    assert (c["kcal"], c["proteina"], c["carbohidratos"]) == (680, 29.5, 36)
    renglon = c["detalle"][-1]
    assert (renglon["nombre"], renglon["cantidad"], renglon["kcal"]) == (tortilla, "3 piezas", 180)
    assert renglon["complemento_id"] and renglon["hecha"]

    # Se ve en la lista, debajo del nombre de la comida.
    tarjeta = pagina.locator("#comidas .comida", has_text=platillo)
    assert f"+ {tortilla} · 3 piezas" in tarjeta.locator(".c-extras").text_content()

    # Tocarla otra vez con esa comida no añade otra: el contador empieza en lo que lleva y se cambia.
    boton.click()
    pagina.wait_for_selector("#hoja-complemento[open]")
    assert pagina.text_content("#co-cuantos") == "3 piezas"
    assert pagina.text_content("#co-ya") == "Ya está en esta comida con 3 piezas: cambia cuántas lleva."
    assert pagina.is_disabled("#co-anadir")
    pagina.click("#co-mas")
    assert pagina.text_content("#co-anadir") == "Dejar en 4 piezas · 240 kcal"
    pagina.click("#co-anadir")
    pagina.wait_for_selector(f"#comidas .comida:has-text('{tortilla} · 4 piezas')")
    esperar_guardado(pagina)
    [c] = [c for c in comidas_de_hoy(pagina, servidor) if c["descripcion"] == platillo]
    assert [(d["cantidad"], d["kcal"]) for d in c["detalle"] if d.get("complemento_id")] == [("4 piezas", 240)]
    assert c["kcal"] == 740

    # Dentro de la comida: una vez, con su hora, y − / + / Quitar en el acto.
    tarjeta.click()
    pagina.wait_for_selector("#hoja-comida[open]")
    assert pagina.locator("#e-detalle .d-fila", has_text=tortilla).count() == 0
    fila = pagina.locator("#e-mis-complementos .item", has_text=tortilla)
    assert "4 piezas · desde las " in fila.text_content()
    fila.locator("[data-ec-menos]").click()
    pagina.wait_for_selector(f"#e-mis-complementos .item:has-text('3 piezas')")
    fila.locator("[data-ec-menos]").click()
    pagina.wait_for_selector(f"#e-mis-complementos .item:has-text('2 piezas')")
    assert pagina.input_value("#f-comida [name=kcal]") == "620"
    esperar_guardado(pagina)
    [c] = [c for c in comidas_de_hoy(pagina, servidor) if c["descripcion"] == platillo]
    assert (c["kcal"], [d["num"] for d in c["detalle"] if d.get("complemento_id")]) == (620, [2])
    # Dos toques seguidos, sin esperar, son dos.
    fila.locator("[data-ec-mas]").click()
    fila.locator("[data-ec-mas]").click()
    pagina.wait_for_selector(f"#e-mis-complementos .item:has-text('4 piezas')")
    esperar_guardado(pagina)
    [c] = [c for c in comidas_de_hoy(pagina, servidor) if c["descripcion"] == platillo]
    assert c["kcal"] == 740
    fila.locator("[data-ec-quitar]").click()
    pagina.wait_for_selector("#e-con", state="hidden")
    esperar_guardado(pagina)
    [c] = [c for c in comidas_de_hoy(pagina, servidor) if c["descripcion"] == platillo]
    assert (c["kcal"], [d["nombre"] for d in c["detalle"]]) == (500, ["Enchiladas verdes"])

    # Desde la comida, otro complemento; pero esta vez aparte.
    pagina.locator("#e-complementos-lista .complemento", has_text=tortilla).click()
    pagina.wait_for_selector("#hoja-complemento[open]")
    assert pagina.locator("#co-destinos .co-destino.activa").text_content().startswith(platillo)
    assert pagina.is_hidden("#co-ya")
    pagina.locator("#co-destinos .co-destino", has_text="Aparte").click()
    assert pagina.text_content("#co-anadir") == "Registrar aparte · 60 kcal"
    pagina.click("#co-anadir")
    pagina.wait_for_selector(f"#comidas .comida:has-text('{tortilla} (1 pieza)')")
    esperar_guardado(pagina)
    aparte = [c for c in comidas_de_hoy(pagina, servidor) if c["descripcion"] == f"{tortilla} (1 pieza)"]
    assert [(c["kcal"], c["estado"]) for c in aparte] == [(60, "manual")]
    assert errores_de_js(errores) == []


def test_un_doble_toque_en_anadir_suma_el_complemento_una_sola_vez(con_datos, servidor):
    sufijo = uuid.uuid4().hex[:6]
    post(servidor, "/api/complementos", {"id": str(uuid.uuid4()), "nombre": f"Refresco {sufijo}",
                                         "cantidad": 1, "unidad": "vaso", "kcal": 140})
    pagina, errores = con_datos()
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=comida]")
    pagina.locator("#complementos .complemento", has_text=f"Refresco {sufijo}").click()
    pagina.wait_for_selector("#hoja-complemento[open]")
    pagina.locator("#co-destinos .co-destino", has_text="Aparte").click()
    pagina.locator("#co-anadir").dblclick()
    pagina.wait_for_selector(f"#comidas .comida:has-text('Refresco {sufijo}')")
    esperar_guardado(pagina)
    assert len([c for c in comidas_de_hoy(pagina, servidor) if c["descripcion"].startswith(f"Refresco {sufijo}")]) == 1
    assert errores_de_js(errores) == []
