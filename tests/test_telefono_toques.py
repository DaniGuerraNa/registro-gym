"""El teléfono en el gimnasio: una mano, dedos sudados, mala cobertura.

Lo que aquí se prueba son los fallos que no se ven al usarla tranquilo en el
escritorio: un doble toque que duplica, un número mal tecleado que se guarda
como cero, un botón demasiado pequeño, cerrar la app a mitad de una comida o
una estimación que no vuelve nunca porque la señal se quedó colgada.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import date, timedelta

import httpx
import pytest

from conftest import abrir_telefono, errores_de_js

HOY = date.today().isoformat()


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


def estado(url: str) -> dict:
    return httpx.get(f"{url}/api/estado?hoy={HOY}").json()


def series_de(url: str, mid: str) -> list[dict]:
    return [s for s in estado(url)["series_hoy"] if s["maquina_id"] == mid]


def esperar_guardado(pagina) -> None:
    pagina.wait_for_timeout(600)
    pagina.wait_for_selector("#red[data-estado='ok']", timeout=15000)


def abrir_maquina(pagina, nombre: str) -> None:
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.fill("#buscar", nombre)
    pagina.locator("#maquinas .maquina", has_text=nombre).click()
    pagina.wait_for_selector("#hoja-serie[open]")


# ── Números y dobles toques ──────────────────────────────────────────────────

def test_un_peso_mal_tecleado_no_se_guarda_como_cero(telefono, servidor):
    pagina, _, errores = telefono
    mid = crear_maquina(servidor, "Prensa tecleada", peso_inicial=80)
    pagina.reload()
    abrir_maquina(pagina, "Prensa tecleada")
    pagina.fill("#s-peso", "8O")          # una O en vez de un cero
    pagina.click("#s-guardar")
    pagina.wait_for_selector("#aviso:has-text('no es un número')")
    esperar_guardado(pagina)
    assert series_de(servidor, mid) == []
    assert errores_de_js(errores) == []


def test_un_doble_toque_en_guardar_serie_guarda_una_sola(telefono, servidor):
    pagina, _, errores = telefono
    mid = crear_maquina(servidor, "Remo doble", peso_inicial=50)
    pagina.reload()
    abrir_maquina(pagina, "Remo doble")
    pagina.locator("#s-guardar").dblclick()
    esperar_guardado(pagina)
    assert len(series_de(servidor, mid)) == 1
    assert pagina.text_content("#s-guardar") == "Guardar serie 2"
    assert errores_de_js(errores) == []


def test_un_doble_toque_en_repetir_la_ultima_vez_no_duplica_las_series(telefono, servidor):
    pagina, _, errores = telefono
    mid = crear_maquina(servidor, "Jalón repetido", unidad="placa")
    ayer = (date.today() - timedelta(days=2)).isoformat()
    for reps in (12, 10, 9):
        serie(servidor, mid, ayer, 8, reps)
    pagina.reload()
    abrir_maquina(pagina, "Jalón repetido")
    pagina.locator("#s-repetir").dblclick()
    esperar_guardado(pagina)
    assert [s["reps"] for s in series_de(servidor, mid)] == [12, 10, 9]
    assert errores_de_js(errores) == []


def test_un_doble_toque_al_crear_una_maquina_crea_una(telefono, servidor):
    pagina, _, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.locator("#nueva-maquina:visible, [data-nueva-maquina]:visible").first.click()
    pagina.fill("#f-maquina [name=nombre]", "Hack doble")
    pagina.locator("#f-maquina .cta").dblclick()
    esperar_guardado(pagina)
    assert [m["nombre"] for m in estado(servidor)["maquinas"]].count("Hack doble") == 1
    assert errores_de_js(errores) == []


def test_un_doble_toque_en_guardar_una_comida_la_guarda_una_vez(telefono, servidor):
    pagina, _, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=comida]")
    pagina.fill("#c-texto", "molletes dobles")
    pagina.click("#c-estimar")
    pagina.wait_for_selector("#resultado .r-total")
    pagina.fill("#r-titulo", "molletes dobles")
    pagina.locator("#r-guardar").dblclick()
    esperar_guardado(pagina)
    assert [c["descripcion"] for c in estado(servidor)["comidas_hoy"]].count("molletes dobles") == 1
    assert errores_de_js(errores) == []


def test_un_doble_toque_en_repetir_de_un_toque_la_registra_una_vez(telefono, servidor):
    pagina, _, errores = telefono
    anteayer = (date.today() - timedelta(days=2)).isoformat()
    httpx.post(servidor + "/api/comidas", headers={"Origin": servidor}, data={"datos": json.dumps({
        "id": str(uuid.uuid4()), "fecha": anteayer, "descripcion": "Licuado de siempre", "estado": "manual",
        "kcal": 300})})
    pagina.reload()
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=comida]")
    pagina.locator(".frecuente", has_text="Licuado de siempre").dblclick()
    esperar_guardado(pagina)
    assert [c["descripcion"] for c in estado(servidor)["comidas_hoy"]].count("Licuado de siempre") == 1
    assert errores_de_js(errores) == []


# ── El tamaño de lo que se toca ──────────────────────────────────────────────

MEDIR = r"""
() => {
  const fuera = [];
  for (const el of document.querySelectorAll('button, a, input, select, textarea, label.boton')) {
    if (el.type === 'file') continue;
    const d = el.closest('dialog'); if (d && !d.open) continue;
    // Una casilla se toca por toda su etiqueta, no sólo por el cuadradito.
    const r = ((el.type === 'checkbox' && el.closest('label')) || el).getBoundingClientRect();
    const cs = getComputedStyle(el);
    if (!r.width || !r.height || cs.visibility === 'hidden') continue;
    const nombre = (el.id || el.className || el.tagName) + ' «' +
      (el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 24) + '» ';
    if (r.width < 44 || r.height < 44) fuera.push(nombre + Math.round(r.width) + '×' + Math.round(r.height));
    // Un botón cuyo texto no cabe se sale por los lados (los botones no parten línea).
    if (el.tagName === 'BUTTON' && el.scrollWidth > el.clientWidth + 1) fuera.push(nombre + 'se desborda');
  }
  return fuera;
}
"""


def esperar_quieta(pagina, selector: str) -> None:
    """Hasta que la hoja termina de subir. A mitad de la animación su
    desplazamiento lleva decimales y un campo de 44 px se mide 43,999: no es
    la pantalla, es medirla en movimiento. Se sondea con `evaluate`: la
    política de la página bloquea `wait_for_function`."""
    for _ in range(50):
        if pagina.evaluate(f"document.querySelector('{selector}').getAnimations().length === 0"):
            return
        pagina.wait_for_timeout(20)


@pytest.mark.parametrize("ancho,alto", [(390, 844), (360, 740)])
def test_ningun_objetivo_tactil_visible_mide_menos_de_44_px(navegador, servidor, ancho, alto):
    nombre = f"Press medido {ancho}"
    mid = crear_maquina(servidor, nombre, peso_inicial=60)
    serie(servidor, mid, (date.today() - timedelta(days=3)).isoformat(), 60, 10)
    # Un platillo y un día anterior con comida: la pantalla de Comida entera, con sus hojas.
    httpx.post(servidor + "/api/platillos", headers={"Origin": servidor}, data={"datos": json.dumps({
        "id": str(uuid.uuid4()), "nombre": f"Desayuno de siempre con nombre largo {ancho}", "ingredientes": [
            {"nombre": "Huevo con chorizo", "cantidad": 1, "unidad": "porción", "kcal": 310},
            {"nombre": "Tortilla de maíz", "cantidad": 2, "unidad": "pieza", "kcal": 104}]})})
    httpx.post(servidor + "/api/comidas", headers={"Origin": servidor}, data={"datos": json.dumps({
        "id": str(uuid.uuid4()), "fecha": (date.today() - timedelta(days=2)).isoformat(),
        "descripcion": "Pozole", "estado": "manual", "kcal": 650})})
    complemento = str(uuid.uuid4())
    httpx.post(servidor + "/api/complementos", headers={"Origin": servidor}, data={"datos": json.dumps({
        "id": complemento, "nombre": f"Tortilla de harina grande con nombre largo {ancho}", "cantidad": 1,
        "unidad": "pieza", "kcal": 150})})
    # Una comida de hoy con ese complemento: su hoja enseña la lista con − / + / Quitar.
    httpx.post(servidor + "/api/comidas", headers={"Origin": servidor}, data={"datos": json.dumps({
        "id": str(uuid.uuid4()), "fecha": date.today().isoformat(), "descripcion": f"Tacos medidos {ancho}",
        "estado": "manual", "kcal": 700, "detalle": [
            {"nombre": "Tacos", "cantidad": "1 porción", "kcal": 400},
            {"nombre": f"Tortilla de harina grande con nombre largo {ancho}", "cantidad": "2 piezas", "num": 2,
             "unidad": "pieza", "kcal": 300, "complemento_id": complemento, "hecha": "2026-11-23T18:00:00Z"}]})})
    pagina, contexto, errores = abrir_telefono(navegador, servidor, ancho, alto)
    try:
        pequenos: set[str] = set()
        medir = lambda: pequenos.update(pagina.evaluate(MEDIR))  # noqa: E731
        pagina.wait_for_selector("#red[data-estado='ok']")
        medir()
        abrir_maquina(pagina, nombre)
        pagina.click("#s-guardar")
        pagina.wait_for_selector("#aviso:not([hidden])")
        medir()
        pagina.click("#hoja-serie [data-cerrar]")
        pagina.click("#botones-maquinas [data-abrir-alta]")
        pagina.click("[data-modo=texto]")
        pagina.fill("#a-texto", "Curl femoral 35 kg\nRemo 50 kg")
        pagina.click("#a-leer-texto")
        pagina.wait_for_selector("#a-propuestas .propuesta")
        medir()
        pagina.click("#hoja-alta [data-cerrar]")
        pagina.click(".pestana[data-vista=comida]")
        pagina.fill("#c-texto", "huevos")
        pagina.click("#c-estimar")
        pagina.wait_for_selector("#resultado .r-total")
        medir()
        pagina.locator(".platillo", has_text=f"con nombre largo {ancho}").locator(".p-ajustar").click()
        pagina.wait_for_selector("#hoja-platillo[open]")
        pagina.locator("#pl-items [data-pl-mas]").first.click()
        pagina.click("#pl-anadir")
        medir()
        pagina.click("#hoja-platillo [data-cerrar]")
        pagina.click("#nuevo-platillo")
        pagina.wait_for_selector("#hoja-editar-platillo[open]")
        medir()
        pagina.click("#hoja-editar-platillo [data-cerrar]")
        pagina.locator("#complementos .complemento", has_text=f"con nombre largo {ancho}").click()
        pagina.wait_for_selector("#hoja-complemento[open]")
        pagina.click("#co-mas")
        esperar_quieta(pagina, "#hoja-complemento")
        medir()
        pagina.click("#co-editar")
        pagina.wait_for_selector("#hoja-editar-complemento[open]")
        esperar_quieta(pagina, "#hoja-editar-complemento")
        medir()
        pagina.click("#hoja-editar-complemento [data-cerrar]")
        pagina.locator("#comidas .comida", has_text=f"Tacos medidos {ancho}").click()
        pagina.wait_for_selector("#hoja-comida[open] #e-mis-complementos .item")
        esperar_quieta(pagina, "#hoja-comida")
        medir()
        pagina.click("#hoja-comida [data-cerrar]")
        pagina.locator("#historial-dias [data-dia]").first.click()
        pagina.wait_for_selector("#comidas .comida:has-text('Pozole')")
        medir()
        pagina.click("#dia-hoy")
        pagina.click(".pestana[data-vista=progreso]")
        pagina.locator("[data-progreso]", has_text=nombre).click()
        pagina.wait_for_selector("#p-grafica svg")
        medir()
        pagina.click("#hoja-progreso [data-cerrar]")
        pagina.click(".pestana[data-vista=ajustes]")
        medir()
        assert sorted(pequenos) == []
        assert errores_de_js(errores) == []
    finally:
        contexto.close()


# ── Cerrar a mitad, mala cobertura, cortes ───────────────────────────────────

def test_lo_escrito_y_la_estimacion_sobreviven_a_cerrar_la_app(telefono, servidor):
    pagina, _, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=comida]")
    pagina.fill("#c-texto", "chilaquiles verdes")
    pagina.reload()                              # Android mata la app al abrir la cámara
    pagina.wait_for_selector("#red[data-estado='ok']")
    assert pagina.input_value("#c-texto") == "chilaquiles verdes"

    pagina.click("#c-estimar")
    pagina.wait_for_selector("#resultado .r-total")
    pagina.locator("#resultado [data-factor='0.5']").first.click()
    assert "324 kcal" in pagina.text_content("#resultado .r-total")
    pagina.reload()                              # la estimación costó 15 s: no se pierde
    pagina.wait_for_selector("#resultado .r-total")
    assert "324 kcal" in pagina.text_content("#resultado .r-total")
    pagina.click("#r-guardar")
    pagina.wait_for_selector(".comida:has-text('chilaquiles verdes')")
    pagina.reload()
    pagina.wait_for_selector(".comida:has-text('chilaquiles verdes')")
    assert pagina.is_hidden("#resultado")
    assert pagina.input_value("#c-texto") == ""
    assert errores_de_js(errores) == []


def test_con_la_senal_colgada_se_puede_guardar_sin_esperar_a_la_estimacion(telefono, servidor):
    pagina, _, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    colgadas = []
    # La petición sale y no vuelve nunca: la señal de una barra en el sótano.
    pagina.route("**/api/comidas/estimar", lambda ruta: colgadas.append(ruta))
    pagina.click(".pestana[data-vista=comida]")
    pagina.fill("#c-texto", "torta de milanesa")
    pagina.click("#c-estimar")
    pagina.wait_for_selector("#c-sin-esperar:visible")
    assert pagina.evaluate(MEDIR) == []
    pagina.click("#c-sin-esperar")
    pagina.wait_for_selector(".comida.pendiente:has-text('torta de milanesa')")
    assert colgadas
    esperar_guardado(pagina)
    assert any(c["descripcion"] == "torta de milanesa" and c["estado"] == "pendiente"
               for c in estado(servidor)["comidas_hoy"])
    assert errores_de_js(errores) == []


def test_si_crear_el_lote_se_corta_a_medias_reintentar_no_duplica_maquinas(telefono, servidor):
    pagina, _, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    cortes = []

    def cortar_la_primera(ruta):
        if not cortes:
            cortes.append(ruta.fetch())      # llega al servidor…
            ruta.abort()                      # …pero la respuesta se pierde por el camino
        else:
            ruta.continue_()

    pagina.route("**/api/maquinas/lote", cortar_la_primera)
    pagina.locator("[data-abrir-alta]:visible").first.click()
    pagina.click("[data-modo=texto]")
    pagina.fill("#a-texto", "Abductora cortada 40 kg\nAductora cortada 40 kg")
    pagina.click("#a-leer-texto")
    pagina.wait_for_selector("#a-propuestas .propuesta >> nth=1")
    pagina.click("#a-crear")
    pagina.wait_for_selector("#a-estado:has-text('conexión')")
    pagina.click("#a-crear")
    pagina.wait_for_selector("#hoja-alta:not([open])", state="attached")
    nombres = [m["nombre"] for m in estado(servidor)["maquinas"]]
    assert nombres.count("Abductora cortada") == 1 and nombres.count("Aductora cortada") == 1
    assert errores_de_js(errores) == []


def test_el_teclado_encoge_la_pantalla_en_vez_de_tapar_las_hojas(servidor):
    # Chrome en Android, por omisión, deja la página del alto entero y pone el
    # teclado encima: una hoja pegada abajo queda tapada con su botón de
    # guardar. Con `resizes-content` la pantalla encoge y la hoja sube.
    html = httpx.get(servidor + "/").text
    assert "interactive-widget=resizes-content" in html


# ── La medianoche ────────────────────────────────────────────────────────────

def test_una_serie_guardada_pasada_la_medianoche_va_al_dia_nuevo_y_no_desaparece(navegador, servidor):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    mexico = ZoneInfo("America/Mexico_City")
    antes = datetime.combine(date.today(), datetime.min.time(), mexico) + timedelta(hours=23, minutes=58)
    despues = antes + timedelta(minutes=3)
    mid = crear_maquina(servidor, "Prensa de medianoche", peso_inicial=100)
    contexto = navegador.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                     locale="es-MX", timezone_id="America/Mexico_City")
    pagina = contexto.new_page()
    try:
        pagina.clock.install(time=antes)
        pagina.goto(servidor + "/")
        abrir_maquina(pagina, "Prensa de medianoche")
        pagina.clock.set_system_time(despues)          # la hoja sigue abierta; ya es otro día
        pagina.click("#s-guardar")
        pagina.wait_for_selector("#s-hoy .chip")
        assert pagina.text_content("#s-guardar") == "Guardar serie 2"
        esperar_guardado(pagina)
        manana = despues.date().isoformat()
        hechas = httpx.get(f"{servidor}/api/estado?hoy={manana}").json()["series_hoy"]
        assert [s["fecha"] for s in hechas if s["maquina_id"] == mid] == [manana]
    finally:
        contexto.close()
