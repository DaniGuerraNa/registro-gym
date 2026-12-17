"""El asistente, el calentamiento y el descanso sugerido en el teléfono, en Chromium
a 390 y 360 px, contra el servidor de verdad y el `claude` de mentira.

El recorrido es el de quien la usa: le escribe a Claude lo que comió y que le
ajuste la rutina, le llegan tres propuestas (una comida, una rutina y una
máquina), aplica cada una con su botón y el dato cambia de verdad; después,
en una máquina, ve el calentamiento antes de sus series y el descanso que le
toca y por qué. Nada cambia antes de tocar «Aplicar».

Con `REGISTRO_GYM_CAPTURAS=<carpeta>` guarda capturas de las dos pantallas.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest

from conftest import abrir_telefono, errores_de_js
from test_telefono_toques import MEDIR, esperar_quieta

HOY = date.today().isoformat()
HACE_4 = (date.today() - timedelta(days=4)).isoformat()


def crear_maquina(url: str, nombre: str, **campos) -> str:
    mid = str(uuid.uuid4())
    r = httpx.post(url + "/api/maquinas", headers={"Origin": url},
                   data={"datos": json.dumps({"id": mid, "nombre": nombre, **campos})})
    assert r.status_code == 200, r.text
    return mid


def serie(url: str, mid: str, fecha: str, peso: float, reps: int) -> None:
    r = httpx.post(url + "/api/series", headers={"Origin": url}, data={"datos": json.dumps(
        {"id": str(uuid.uuid4()), "maquina_id": mid, "fecha": fecha, "peso": peso, "reps": reps})})
    assert r.status_code == 200, r.text


def crear_rutina(url: str, nombre: str, maquinas: list[str]) -> str:
    rid = str(uuid.uuid4())
    r = httpx.post(url + "/api/rutinas", headers={"Origin": url},
                   data={"datos": json.dumps({"id": rid, "nombre": nombre, "maquinas": maquinas})})
    assert r.status_code == 200, r.text
    return rid


def estado(url: str) -> dict:
    return httpx.get(f"{url}/api/estado?hoy={HOY}").json()


def capturar(pagina, nombre: str) -> None:
    carpeta = os.environ.get("REGISTRO_GYM_CAPTURAS")
    if carpeta:
        Path(carpeta).mkdir(parents=True, exist_ok=True)
        pagina.screenshot(path=str(Path(carpeta) / nombre), full_page=False)


@pytest.mark.parametrize("ancho,alto", [(390, 844), (360, 740)])
def test_se_le_escribe_a_claude_y_cada_propuesta_se_aplica_con_su_boton(navegador, servidor, ancho, alto):
    prensa = crear_maquina(servidor, f"Prensa {ancho}", grupo="piernas")
    femoral = crear_maquina(servidor, f"Femoral {ancho}", grupo="piernas")
    serie(servidor, prensa, HACE_4, 100, 8)
    serie(servidor, femoral, HACE_4, 40, 10)
    rid = crear_rutina(servidor, f"Pierna {ancho}", [femoral, prensa])

    pagina, contexto, errores = abrir_telefono(navegador, servidor, ancho, alto)
    try:
        pequenos: set[str] = set()
        medir = lambda: pequenos.update(pagina.evaluate(MEDIR))  # noqa: E731
        pagina.wait_for_selector("#red[data-estado='ok']")
        pagina.click(".pestana[data-vista=claude]")
        assert pagina.text_content("#titulo") == "Claude"
        assert "micrófono" in pagina.get_attribute("#cl-texto", "placeholder")
        medir()

        antes = pagina.locator("#cl-mensajes .cl-mensaje.claude").count()
        pagina.fill("#cl-texto", f"Comí dos tacos de pastor y un refresco. Optimiza mi Pierna {ancho} "
                                 f"y dime cómo hago la Prensa {ancho} para hipertrofia")
        pagina.click("#cl-enviar")
        pagina.wait_for_selector(f"#cl-mensajes .cl-mensaje.claude >> nth={antes}")
        ultimo = pagina.locator("#cl-mensajes .cl-mensaje.claude").nth(antes)
        assert pagina.input_value("#cl-texto") == ""
        assert ultimo.locator(".cl-burbuja").text_content().startswith("Recibido: Comí dos tacos")
        tarjetas = ultimo.locator(".cl-propuesta")
        assert tarjetas.count() == 3
        assert "2 tacos de pastor" in tarjetas.nth(0).text_content()
        # Antes → después, con los nombres de sus máquinas.
        assert f"Femoral {ancho}, Prensa {ancho}" in tarjetas.nth(1).text_content()
        assert f"1. Prensa {ancho}, 2. Femoral {ancho}" in tarjetas.nth(1).text_content()
        assert "automático" in tarjetas.nth(2).text_content() and "2:00" in tarjetas.nth(2).text_content()
        medir()
        if ancho == 390:
            ultimo.evaluate("el => el.scrollIntoView({block: 'start'})")
            pagina.evaluate("window.scrollBy(0, -90)")
            capturar(pagina, "claude-propuestas-390.png")

        # 🔴 Proponer no ha cambiado nada.
        e = estado(servidor)
        tacos_antes = [c for c in e["comidas_hoy"] if "pastor" in c["descripcion"]]
        assert next(r for r in e["rutinas"] if r["id"] == rid)["maquinas"] == [femoral, prensa]

        for i in range(3):
            tarjetas.nth(i).locator("[data-cl-aplicar]").dblclick()   # un doble toque aplica una vez
            tarjetas.nth(i).locator(".cl-hecho").wait_for()
        assert tarjetas.locator(".cl-hecho").all_text_contents() == ["✓ Aplicada"] * 3
        assert pagina.locator("[data-cl-aplicar]").count() == 0
        pagina.wait_for_timeout(600)
        pagina.wait_for_selector("#red[data-estado='ok']", timeout=15000)

        e = estado(servidor)
        tacos = [c for c in e["comidas_hoy"] if "pastor" in c["descripcion"] and c not in tacos_antes]
        assert [(c["descripcion"], c["estado"], c["kcal"], c["proteina"]) for c in tacos] == \
            [("2 tacos de pastor y un refresco", "estimada", 520, 22)]
        rutina = next(r for r in e["rutinas"] if r["id"] == rid)
        assert (rutina["nombre"], rutina["maquinas"]) == (f"Pierna {ancho} hipertrofia", [prensa, femoral])
        m = next(x for x in e["maquinas"] if x["id"] == prensa)
        assert (m["descanso"], m["tempo"], m["tipo"], m["calentamientos"]) == (120, "3-1-1", "compuesto", 2)
        respuesta = [x for x in e["asistente"] if x["rol"] == "claude"][-1]
        assert [p["estado"] for p in respuesta["propuestas"]] == ["aplicada"] * 3
        assert errores_de_js(errores) == []

        # La máquina: calentamiento antes de lo de la última vez, y el descanso con su porqué.
        pagina.click(".pestana[data-vista=gym]")
        pagina.fill("#buscar", f"Femoral {ancho}")
        pagina.locator("#maquinas .maquina", has_text=f"Femoral {ancho}").click()
        pagina.wait_for_selector("#hoja-serie[open]")
        assert pagina.text_content("#s-como").startswith("Descanso 1:30 · el general de Ajustes")
        pagina.click("#s-editar")
        pagina.wait_for_selector("#hoja-maquina[open]")
        esperar_quieta(pagina, "#hoja-maquina")
        pagina.click("#m-tipos [data-tipo=compuesto]")
        assert pagina.get_attribute("#f-maquina [name=descanso]", "placeholder") == "auto: 2:30"
        pagina.fill("#f-maquina [name=tempo]", "3-1-1")
        medir()
        pagina.click("#f-maquina .cta")
        pagina.wait_for_selector("#hoja-serie[open] #s-como:has-text('por ser compuesto')")
        esperar_quieta(pagina, "#hoja-serie")
        como = pagina.text_content("#s-como")
        assert "Descanso 2:30 · por ser compuesto" in como and "unos 50 s por serie de 10" in como
        assert [x.strip() for x in pagina.locator("#s-calentar .chip").all_text_contents()] == ["20 × 10", "27,5 × 5"]
        medir()
        if ancho == 390:
            capturar(pagina, "maquina-calentamiento-390.png")
        pagina.click("#s-calentar [data-calentar='0']")
        pagina.wait_for_selector("#s-calentar .chip.hecha")
        # El calentamiento no es la serie 1 ni cambia lo que se propone.
        assert pagina.text_content("#s-guardar") == "Guardar serie 1"
        assert pagina.input_value("#s-peso") == "40"
        pagina.click("#s-guardar")
        pagina.wait_for_selector("#descanso:not([hidden])")
        # 2:30 recién empezado (unos segundos menos si la máquina va cargada).
        assert pagina.text_content("#descanso-reloj") in ("2:30", "2:29", "2:28", "2:27", "2:26", "2:25")
        assert pagina.is_hidden("#s-calentar")
        pagina.wait_for_timeout(600)
        pagina.wait_for_selector("#red[data-estado='ok']", timeout=15000)
        hoy = [s for s in estado(servidor)["series_hoy"] if s["maquina_id"] == femoral]
        assert [(s["peso"], s["reps"], s["calentamiento"]) for s in hoy] == [(20, 10, 1), (40, 10, 0)]
        assert pequenos == set()
        assert errores_de_js(errores) == []
    finally:
        contexto.close()


def test_sin_red_el_mensaje_no_se_pierde_y_aplicar_espera_en_la_cola(navegador, servidor):
    crear_maquina(servidor, "Remo sin red", grupo="espalda")
    pagina, contexto, errores = abrir_telefono(navegador, servidor)
    try:
        pagina.wait_for_selector("#red[data-estado='ok']")
        pagina.click(".pestana[data-vista=claude]")
        contexto.set_offline(True)
        pagina.fill("#cl-texto", "Comí un plato de pozole")
        pagina.click("#cl-enviar")
        pagina.wait_for_selector("#cl-estado:not([hidden])")
        # Según sepa ya o no que no hay red: lo dice, y el texto se queda.
        assert "Tu mensaje" in pagina.text_content("#cl-estado")
        assert pagina.input_value("#cl-texto") == "Comí un plato de pozole"
        contexto.set_offline(False)
        # Cerrar la app con el mensaje escrito tampoco lo pierde.
        pagina.reload()
        pagina.wait_for_selector("#vista-claude:not([hidden])")
        assert pagina.input_value("#cl-texto") == "Comí un plato de pozole"
        pagina.wait_for_selector("#red[data-estado='ok']")
        pagina.click("#cl-enviar")
        pagina.wait_for_selector("#cl-mensajes [data-cl-aplicar]")
        assert pagina.input_value("#cl-texto") == ""
        pastor = lambda: len([c for c in estado(servidor)["comidas_hoy"] if "pastor" in c["descripcion"]])  # noqa: E731
        en_el_servidor = pastor()
        en_pantalla = pagina.locator("#comidas .comida:has-text('2 tacos de pastor')").count()

        # Aplicar sin cobertura: se ve ya y se envía al volver, como todo.
        contexto.set_offline(True)
        pagina.locator("[data-cl-aplicar]").first.click()
        pagina.wait_for_selector("#cl-mensajes .cl-propuesta.aplicada")
        pagina.click(".pestana[data-vista=comida]")
        pagina.wait_for_selector(f"#comidas .comida:has-text('2 tacos de pastor') >> nth={en_pantalla}")
        assert pastor() == en_el_servidor
        contexto.set_offline(False)
        pagina.click("#red")
        pagina.wait_for_timeout(600)
        pagina.wait_for_selector("#red[data-estado='ok']", timeout=15000)
        assert pastor() == en_el_servidor + 1
        assert errores_de_js(errores) == []
    finally:
        contexto.close()
