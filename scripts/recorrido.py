"""Recorre la app en Chromium a 390 px y guarda capturas de cada paso.

    uv run python scripts/recorrido.py              # con el claude de mentira
    uv run python scripts/recorrido.py --real       # con el claude de verdad

Arranca su propio servidor con una carpeta de datos temporal (nunca la real),
siembra unas semanas de historial para que «la última vez» y la gráfica tengan
algo que enseñar, registra una sesión y una comida, corta la red y la
devuelve. Al terminar para el servidor por su PID.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parents[1]
DOBLE = RAIZ / "tests" / "doble_claude.py"
CHROMIUM = sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux*/chrome"))

LISTA = """Pecho:
Press banca 60 kg 3x10
Press inclinado mancuernas 22 kg
Aperturas en máquina placa 6
Espalda:
Jalón al pecho placa 8
Remo sentado 50 kg 3x12
Pierna:
Prensa de piernas (asiento 4) 120 kg 4x12
Curl femoral 35 kg
Elevaciones laterales 8 kg
Cardio:
Caminadora 20 min"""

NOTA_FOTO = """<html><body style="margin:0;background:#fffbe8;font:28px/1.5 'Comic Sans MS','Segoe Print',cursive;color:#223;padding:40px">
<div style="font-weight:bold;margin-bottom:10px">Rutina jueves (brazo)</div>
<div>• Curl con barra 25kg 3x10</div><div>• Curl martillo 12 kg</div>
<div>• Tríceps en polea placa 9</div><div>• Fondos (con 10kg) 3x8</div>
<div>• Extensión de tríceps sobre cabeza 16kg</div></body></html>"""


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def sembrar(url: str) -> None:
    """Tres semanas de historial en tres máquinas, como si ya se usara."""
    cab = {"Origin": url}
    maquinas = httpx.get(url + "/api/maquinas").json()
    por_nombre = {m["nombre"]: m["id"] for m in maquinas}
    hoy = date.today()
    plan = {
        "Press banca": [(-17, [(55, 10), (55, 10), (55, 9)]), (-12, [(57.5, 10), (57.5, 9), (57.5, 8)]),
                        (-7, [(57.5, 10), (60, 8), (60, 8)]), (-3, [(60, 10), (60, 10), (60, 9)])],
        "Prensa de piernas": [(-15, [(110, 12), (110, 12)]), (-8, [(120, 12), (120, 10)]),
                              (-2, [(125, 12), (125, 11), (125, 10)])],
        "Jalón al pecho": [(-10, [(7, 12), (7, 12)]), (-4, [(8, 10), (8, 10), (8, 9)])],
        "Curl femoral": [(-8, [(35, 12), (35, 10)]), (-2, [(37.5, 10), (37.5, 10)])],
    }
    for nombre, sesiones in plan.items():
        for dias, series in sesiones:
            for peso, reps in series:
                httpx.post(url + "/api/series", headers=cab, data={"datos": json.dumps({
                    "id": str(uuid.uuid4()), "maquina_id": por_nombre[nombre],
                    "fecha": (hoy + timedelta(days=dias)).isoformat(), "peso": peso, "reps": reps})})
    for dias, minutos, km in [(-9, 20, 2.6), (-5, 25, 3.4), (-2, 30, 4.1)]:
        httpx.post(url + "/api/series", headers=cab, data={"datos": json.dumps({
            "id": str(uuid.uuid4()), "maquina_id": por_nombre["Caminadora"],
            "fecha": (hoy + timedelta(days=dias)).isoformat(), "minutos": minutos, "distancia": km})})
    for dias, desc, kcal in [(-3, "Avena con plátano y miel", 420), (-2, "Avena con plátano y miel", 420),
                             (-2, "Pechuga a la plancha con arroz", 610), (-1, "Licuado de proteína", 260),
                             (-1, "Avena con plátano y miel", 420)]:
        httpx.post(url + "/api/comidas", headers=cab, data={"datos": json.dumps({
            "id": str(uuid.uuid4()), "fecha": (hoy + timedelta(days=dias)).isoformat(), "descripcion": desc,
            "estado": "estimada", "kcal": kcal, "kcal_min": round(kcal * .88), "kcal_max": round(kcal * 1.15),
            "proteina": round(kcal * .06), "carbohidratos": round(kcal * .12), "grasa": round(kcal * .025),
            "momento": "desayuno"})})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", action="store_true", help="usar el claude de verdad para estimar")
    ap.add_argument("--foto-comida", type=Path, help="foto de una comida para estimar")
    ap.add_argument("--salida", type=Path, default=RAIZ / "capturas")
    ap.add_argument("--conservar", action="store_true", help="no borrar la carpeta de datos temporal")
    a = ap.parse_args()
    a.salida.mkdir(exist_ok=True)

    casa = Path(tempfile.mkdtemp(prefix="registro-gym-recorrido-"))
    puerto = puerto_libre()
    url = f"http://127.0.0.1:{puerto}"
    entorno = {**os.environ, "REGISTRO_GYM_HOME": str(casa), "REGISTRO_GYM_PUERTO": str(puerto)}
    if not a.real:
        entorno["REGISTRO_GYM_CLAUDE"] = str(DOBLE)
    else:
        entorno.pop("REGISTRO_GYM_CLAUDE", None)
    log = open(casa / "servidor.log", "w")
    servidor = subprocess.Popen([sys.executable, "-m", "registro_gym"], env=entorno, stdout=log, stderr=subprocess.STDOUT)
    print(f"servidor PID {servidor.pid} en {url}, datos en {casa}")
    tiempos: dict[str, float] = {}
    try:
        for _ in range(100):
            try:
                if httpx.get(url + "/api/salud", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        with sync_playwright() as p:
            navegador = p.chromium.launch(executable_path=str(CHROMIUM[-1]), args=["--no-sandbox"])
            recorrer(navegador, url, a, casa, tiempos)
            navegador.close()
    finally:
        servidor.terminate()
        try:
            servidor.wait(10)
        except subprocess.TimeoutExpired:
            servidor.kill()
        log.close()
        print("servidor parado")
        if not a.conservar:
            shutil.rmtree(casa, ignore_errors=True)
    print(json.dumps(tiempos, indent=1))


def recorrer(navegador, url, a, casa, tiempos) -> None:
    errores: list[str] = []
    contexto = navegador.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                     is_mobile=True, has_touch=True, locale="es-ES", color_scheme="light")
    pg = contexto.new_page()
    pg.on("pageerror", lambda e: errores.append("JS: " + str(e)))
    pg.on("console", lambda m: m.type == "error" and errores.append("consola: " + m.text))
    foto = lambda nombre: pg.screenshot(path=str(a.salida / nombre))  # noqa: E731

    pg.goto(url + "/")
    pg.wait_for_selector("#sin-maquinas:not([hidden])")
    foto("01-gym-vacio.png")

    # Alta: la lista pegada.
    pg.click("#sin-maquinas .cta")
    pg.click("[data-modo=texto]")
    pg.fill("#a-texto", LISTA)
    pg.click("#a-leer-texto")
    pg.wait_for_selector("#a-propuestas .propuesta >> nth=8")
    pg.evaluate("document.querySelector('#a-estado').scrollIntoView()")
    foto("02-alta-lista.png")
    pg.click("#a-crear")
    pg.wait_for_selector("#maquinas .maquina >> nth=8")

    # Alta: una foto de una lista escrita, leída por el modelo.
    nota = casa / "nota.png"
    otra = navegador.new_page(viewport={"width": 700, "height": 420})
    otra.set_content(NOTA_FOTO)
    otra.screenshot(path=str(nota))
    otra.close()
    pg.click("#nueva-maquina ~ [data-abrir-alta]")
    pg.click("[data-modo=fotos]")
    pg.set_input_files("#a-fotos", str(nota))
    t0 = time.monotonic()
    pg.click("#a-leer-fotos")
    pg.wait_for_selector("#a-propuestas .propuesta", timeout=150000)
    tiempos["leer_foto_de_lista_s"] = round(time.monotonic() - t0, 1)
    foto("03-alta-desde-foto.png")
    pg.click("#a-crear")
    pg.wait_for_selector("#hoja-alta:not([open])", state="attached")

    sembrar(url)
    pg.reload()
    pg.wait_for_selector("#red[data-estado='ok']")
    foto("04-gym-lista.png")

    # Una sesión: Press banca, lo de la última vez, +2,5, guardar tres series.
    pg.locator("#maquinas .maquina", has_text="Press banca").click()
    pg.wait_for_timeout(350)
    foto("05-serie.png")
    pg.click("[data-paso=peso][data-signo='1']")
    pg.click("#s-guardar")
    pg.wait_for_selector("#aviso:not([hidden])")
    pg.wait_for_timeout(300)
    foto("06-serie-guardada.png")
    pg.click("#s-guardar")
    pg.click("[data-paso=reps][data-signo='-1']")
    pg.click("#s-guardar")
    pg.click("#hoja-serie [data-cerrar]")

    # Sin red en el gimnasio: Prensa con «repetir lo de la última vez».
    contexto.set_offline(True)
    pg.locator("#maquinas .maquina", has_text="Prensa de piernas").click()
    pg.click("#s-repetir")
    pg.click("#hoja-serie [data-cerrar]")
    pg.wait_for_selector("#red[data-estado='sin-red']:has-text('por enviar')")
    pg.wait_for_timeout(400)
    foto("07-sin-red.png")
    contexto.set_offline(False)
    pg.wait_for_selector("#red[data-estado='ok']", timeout=20000)
    pg.wait_for_selector("#aviso", state="hidden", timeout=10000)
    foto("08-de-vuelta-con-red.png")

    # Una rutina: se arma tocando las máquinas en orden y se recorre al llegar.
    if pg.is_visible("#descanso"):
        pg.click("#descanso-fin")
    pg.click("#nueva-rutina")
    pg.fill("#f-rutina [name=nombre]", "Pierna")
    for nombre in ("Prensa de piernas", "Curl femoral", "Caminadora"):
        pg.locator("#ru-maquinas [data-elegir]", has_text=nombre).click()
    pg.evaluate("document.querySelector('#hoja-rutina').scrollTop = 99999")
    pg.wait_for_timeout(300)
    foto("19-rutina-nueva.png")
    pg.click("#ru-guardar")
    pg.wait_for_selector("#hoja-rutina:not([open])", state="attached")
    pg.wait_for_selector("#aviso", state="hidden", timeout=10000)
    pg.evaluate("window.scrollTo(0, 0)")
    foto("20-gym-con-rutina.png")
    pg.click("[data-rutina]:has-text('Pierna')")
    pg.wait_for_selector("#hoja-serie[open] #s-nombre:has-text('Curl femoral')")
    pg.click("#s-guardar")
    pg.wait_for_selector("#s-siguiente:has-text('Caminadora')")
    pg.wait_for_timeout(300)
    foto("21-rutina-siguiente.png")
    pg.click("#s-siguiente")
    pg.wait_for_selector("#s-nombre:has-text('Caminadora')")
    pg.wait_for_timeout(300)
    foto("22-rutina-cardio.png")
    pg.click("[data-paso=minutos][data-signo='1']")
    pg.click("#s-guardar")
    pg.wait_for_selector("#s-siguiente:has-text('Terminar')")
    pg.click("#hoja-serie [data-cerrar]")
    pg.wait_for_selector("#aviso", state="hidden", timeout=10000)
    foto("23-rutina-hecha.png")
    pg.click("#rutina-activa [data-ra-salir]")

    # Progreso de una máquina.
    pg.click(".pestana[data-vista=progreso]")
    foto("09-progreso.png")
    pg.locator("[data-progreso]", has_text="Press banca").click()
    pg.wait_for_selector("#p-grafica svg")
    pg.wait_for_timeout(350)
    foto("10-progreso-maquina.png")
    pg.click("#hoja-progreso [data-cerrar]")
    pg.locator("[data-progreso]", has_text="Caminadora").click()
    pg.wait_for_selector("#p-grafica svg")
    pg.wait_for_timeout(350)
    foto("24-progreso-cardio.png")
    pg.click("#hoja-progreso [data-cerrar]")

    # Fuera del gimnasio: se da el descanso por terminado.
    if pg.is_visible("#descanso"):
        pg.click("#descanso-fin")

    # Objetivo diario.
    pg.click(".pestana[data-vista=ajustes]")
    pg.fill("[name=objetivo_kcal]", "2300")
    pg.fill("[name=objetivo_proteina]", "150")
    pg.click("#objetivos .cta")
    pg.wait_for_timeout(500)
    foto("11-ajustes.png")

    # Comida por texto.
    pg.click(".pestana[data-vista=comida]")
    pg.fill("#c-texto", "2 huevos revueltos y una tortilla de maíz")
    t0 = time.monotonic()
    pg.click("#c-estimar")
    pg.wait_for_selector("#resultado .r-total", timeout=150000)
    tiempos["estimar_texto_desde_la_app_s"] = round(time.monotonic() - t0, 1)
    pg.wait_for_timeout(700)
    foto("12-comida-estimada.png")
    pg.click("#r-guardar")
    pg.wait_for_selector("#comidas .comida")

    # Comida por foto.
    if a.foto_comida:
        pg.set_input_files("#c-foto", str(a.foto_comida))
        pg.wait_for_selector("#c-foto-vista:not([hidden])")
        t0 = time.monotonic()
        pg.click("#c-estimar")
        pg.wait_for_selector("#resultado .r-total", timeout=150000)
        tiempos["estimar_foto_desde_la_app_s"] = round(time.monotonic() - t0, 1)
        pg.wait_for_timeout(700)
        foto("13-comida-foto-estimada.png")
        pg.click("#r-guardar")
        pg.wait_for_selector("#comidas .comida >> nth=1")

    # Con la señal colgada: la estimación no vuelve y se guarda sin esperarla.
    pg.route("**/api/comidas/estimar", lambda ruta: None)
    pg.fill("#c-texto", "torta de milanesa")
    pg.click("#c-estimar")
    pg.wait_for_selector("#c-sin-esperar:visible")
    pg.evaluate("document.querySelector('#captura').scrollIntoView()")
    foto("25-comida-sin-esperar.png")
    pg.click("#c-sin-esperar")
    pg.wait_for_selector(".comida.pendiente:has-text('torta de milanesa')")
    pg.unroute("**/api/comidas/estimar")

    # Repetir de un toque.
    pg.locator(".frecuente", has_text="Avena").click()
    pg.wait_for_timeout(400)
    pg.evaluate("window.scrollTo(0, 0)")
    foto("14-comida-dia.png")
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    foto("15-comida-lista.png")

    # Oscuro.
    oscuro = navegador.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                   is_mobile=True, has_touch=True, locale="es-ES", color_scheme="dark")
    po = oscuro.new_page()
    po.on("pageerror", lambda e: errores.append("JS (oscuro): " + str(e)))
    po.goto(url + "/")
    po.wait_for_selector("#red[data-estado='ok']")
    po.screenshot(path=str(a.salida / "16-oscuro-gym.png"))
    po.locator("#maquinas .maquina", has_text="Press banca").click()
    po.wait_for_timeout(300)
    po.screenshot(path=str(a.salida / "17-oscuro-serie.png"))
    po.click("#hoja-serie [data-cerrar]")
    po.click(".pestana[data-vista=comida]")
    po.screenshot(path=str(a.salida / "18-oscuro-comida.png"))
    oscuro.close()

    # A 360 px y en oscuro, la rutina: el teléfono más estrecho que se espera.
    estrecho = navegador.new_context(viewport={"width": 360, "height": 740}, device_scale_factor=2,
                                     is_mobile=True, has_touch=True, locale="es-MX", color_scheme="dark")
    pe = estrecho.new_page()
    pe.on("pageerror", lambda e: errores.append("JS (360): " + str(e)))
    pe.goto(url + "/")
    pe.wait_for_selector("#red[data-estado='ok']")
    # Ya está hecha hoy entera: tocarla enseña «Rutina completa» en vez de abrir una máquina.
    pe.click("[data-rutina]:has-text('Pierna')")
    pe.wait_for_selector("#rutina-activa:has-text('3 de 3')")
    pe.screenshot(path=str(a.salida / "26-oscuro-360-rutina-completa.png"))
    pe.locator("#maquinas .maquina").first.click()
    pe.wait_for_selector("#hoja-serie[open]")
    pe.wait_for_timeout(300)
    pe.screenshot(path=str(a.salida / "27-oscuro-360-serie.png"))
    estrecho.close()

    tiempos["errores_js"] = [e for e in errores if "Failed to load resource" not in e]
    estimaciones = [json.loads(l) for l in (casa / "doble.jsonl").read_text().splitlines()] \
        if (casa / "doble.jsonl").exists() else []
    tiempos["llamadas_al_doble"] = len(estimaciones)
    contexto.close()


if __name__ == "__main__":
    main()
