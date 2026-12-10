"""La app entera en un navegador de verdad, a 390 px, contra el servidor de verdad.

Es la prueba que cuenta: que la página se sirva no dice que su JavaScript
arranque, y la cola sin red sólo se puede probar quitando la red de verdad
(Playwright corta la conexión del navegador, que dispara `offline`/`online`
como en el teléfono). La estimación usa el `claude` de mentira.

Se salta si no hay Chromium descargado en ~/.cache/ms-playwright.
"""

from __future__ import annotations

import time

import httpx
import pytest

from conftest import errores_de_js

pytest.importorskip("playwright.sync_api")


def series_en_servidor(url: str) -> int:
    from datetime import date
    return len(httpx.get(f"{url}/api/estado?hoy={date.today().isoformat()}").json()["series_hoy"])


def test_registrar_series_con_y_sin_red_y_una_comida_de_principio_a_fin(telefono, servidor):
    pagina, contexto, errores = telefono

    # Sin máquinas: la app lo dice y ofrece el alta de varias.
    pagina.get_by_role("button", name="Dar de alta mis máquinas").click()
    pagina.click("[data-modo=texto]")
    pagina.fill("#a-texto", "Press banca 60 kg 3x10\nPrensa de piernas (asiento 4) 120 kg\nJalón al pecho placa 7")
    pagina.click("#a-leer-texto")
    pagina.wait_for_selector("#a-propuestas .propuesta >> nth=2")
    pagina.click("#a-crear")
    pagina.wait_for_selector("#maquinas .maquina >> nth=2")

    # Una serie: tocar la máquina, subir el peso una vez, guardar.
    pagina.locator("#maquinas .maquina", has_text="Press banca").click()
    assert pagina.input_value("#s-peso") == "60"
    pagina.click("[data-paso=peso][data-signo='1']")
    assert pagina.input_value("#s-peso") == "62,5"
    pagina.click("#s-guardar")
    pagina.wait_for_selector("#aviso:has-text('Serie 1 guardada')")
    assert pagina.is_visible("#descanso")
    assert pagina.text_content("#s-guardar") == "Guardar serie 2"
    pagina.wait_for_selector("#red[data-estado='ok']")
    assert series_en_servidor(servidor) == 1

    # Sin red: se sigue registrando y se ve que queda por enviar. (La espera
    # es la de una persona: dos toques en menos de un segundo son un doble
    # toque y se ignoran, ver test_telefono_toques.py.)
    contexto.set_offline(True)
    pagina.wait_for_timeout(800)
    pagina.click("#s-guardar")
    pagina.wait_for_selector("#red[data-estado='sin-red']:has-text('1 por enviar')")
    assert series_en_servidor(servidor) == 1
    pagina.click("#hoja-serie [data-cerrar]")
    assert "Hoy: 62,5 kg × 10, 10" in pagina.text_content("#maquinas .maquina:has-text('Press banca')")

    # Vuelve la red: la cola se vacía sola.
    contexto.set_offline(False)
    pagina.wait_for_selector("#red[data-estado='ok']", timeout=15000)
    assert series_en_servidor(servidor) == 2

    # Comida: escribir, estimar, corregir una cantidad y guardar.
    pagina.click(".pestana[data-vista=comida]")
    pagina.fill("#c-texto", "2 huevos revueltos y una tortilla de maíz")
    pagina.click("#c-estimar")
    pagina.wait_for_selector("#resultado .r-total")
    assert "252 kcal" in pagina.text_content("#resultado .r-total")
    pagina.locator("#resultado [data-factor='0.5']").first.click()
    assert "324 kcal" in pagina.text_content("#resultado .r-total")    # 143 × 1,5 + 44 + 65
    pagina.click("#r-guardar")
    pagina.wait_for_selector("#comidas .comida")
    assert "324" in pagina.text_content("#totales")
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.reload()
    pagina.wait_for_selector("#comidas .comida")

    assert errores_de_js(errores) == []


def test_al_recargar_sin_red_la_app_abre_con_lo_ultimo_que_vio(telefono, servidor):
    pagina, contexto, errores = telefono
    import json
    import uuid
    httpx.post(servidor + "/api/maquinas", headers={"Origin": servidor},
               data={"datos": json.dumps({"id": str(uuid.uuid4()), "nombre": "Remo sentado"})})
    pagina.reload()
    pagina.wait_for_selector("#red[data-estado='ok']")
    # El service worker toma la página sin recargar (clients.claim). Se espera
    # sondeando con `evaluate`: `wait_for_function` evalúa texto dentro de la
    # página y la política de seguridad (sin 'unsafe-eval') lo bloquea, como
    # bloquearía cualquier eval.
    pagina.evaluate("navigator.serviceWorker.ready.then(() => true)")
    for _ in range(100):
        if pagina.evaluate("navigator.serviceWorker.controller !== null"):
            break
        time.sleep(0.1)
    else:
        pytest.fail("el service worker no tomó la página")
    contexto.set_offline(True)
    pagina.reload()
    pagina.wait_for_selector("#maquinas .maquina:has-text('Remo sentado')")
    pagina.wait_for_selector("#red[data-estado='sin-red']")
    assert errores_de_js(errores) == []


def test_una_comida_sin_red_se_guarda_sin_estimar_y_se_estima_al_volver(telefono, servidor):
    pagina, contexto, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=comida]")
    contexto.set_offline(True)
    pagina.wait_for_selector("#c-estimar:has-text('Guardar sin estimar')")
    pagina.fill("#c-texto", "tacos de canasta")
    pagina.click("#c-estimar")
    pagina.wait_for_selector(".comida.pendiente:has-text('tacos de canasta')")
    assert "sin estimar" in pagina.text_content("#totales")

    contexto.set_offline(False)
    pagina.wait_for_selector("#red[data-estado='ok']", timeout=15000)
    pagina.click(".comida.pendiente")
    # Al abrirla con red se estima sola; se revisa y se guarda.
    pagina.wait_for_selector("#e-sub:has-text('Nueva estimación')")
    assert pagina.input_value("#f-comida [name=kcal]") == "252"
    pagina.click("#f-comida .cta")
    pagina.wait_for_selector(".comida:not(.pendiente):has-text('tacos de canasta')")
    assert "252" in pagina.text_content(".comida:has-text('tacos de canasta')")
    assert errores_de_js(errores) == []


def test_crear_una_maquina_de_placas_abre_su_registro_y_atras_cierra_la_hoja(telefono, servidor):
    pagina, contexto, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    boton = pagina.locator("#nueva-maquina:visible, [data-nueva-maquina]:visible").first
    boton.click()
    pagina.fill("#f-maquina [name=nombre]", "Pec deck")
    pagina.click("#m-unidades [data-unidad=placa]")
    assert pagina.input_value("#f-maquina [name=incremento]") == "1"
    pagina.click("#f-maquina .cta")
    # Recién creada, se abre directamente para registrar.
    pagina.wait_for_selector("#hoja-serie[open] #s-nombre:has-text('Pec deck')")
    assert pagina.text_content("#s-peso-etq") == "Placa"
    pagina.click("[data-paso=peso][data-signo='1']")
    pagina.click("[data-paso=peso][data-signo='1']")
    assert pagina.input_value("#s-peso") == "2"
    # El botón «atrás» del teléfono cierra la hoja en vez de salir de la app.
    pagina.go_back()
    pagina.wait_for_selector("#hoja-serie:not([open])", state="attached")
    assert pagina.url.endswith("/")
    assert pagina.is_visible("#maquinas")
    assert errores_de_js(errores) == []
