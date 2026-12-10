"""El recorrido de los platillos, en Chromium a 390 px, con capturas y lo medido.

    uv run python scripts/recorrido_platillos.py --url http://127.0.0.1:8798 --log /ruta/servidor.log

Va contra un servidor ya arrancado (con su carpeta de datos temporal, nunca la
real) para poder leer su registro de peticiones: así se mide que mientras la
red está cortada no le llega nada, también desde la app recién abierta. No
llama al modelo.

Lo que hace: crea el desayuno de siempre (huevo con chorizo, 2 tortillas de
maíz, frijoles), corta la red, abre la app de cero en una pestaña nueva,
registra el platillo de un toque y con 3 tortillas, una serie siguiendo una
rutina, devuelve la red y comprueba que llega todo una sola vez. Después, el
historial, «A mano» y el modo oscuro a 360 px.
"""

from __future__ import annotations

import argparse
import json
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parents[1]
CHROMIUM = sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux*/chrome"))
HOY = date.today()


def post(url: str, ruta: str, datos: dict) -> dict:
    r = httpx.post(url + ruta, headers={"Origin": url}, data={"datos": json.dumps(datos)})
    r.raise_for_status()
    return r.json()


def estado(url: str) -> dict:
    return httpx.get(f"{url}/api/estado?hoy={HOY.isoformat()}").json()


def sembrar(url: str) -> None:
    """Una máquina con su rutina y tres días anteriores, como si ya se usara."""
    prensa = post(url, "/api/maquinas", {"id": str(uuid.uuid4()), "nombre": "Prensa de piernas", "grupo": "piernas",
                                         "peso_inicial": 120})["id"]
    femoral = post(url, "/api/maquinas", {"id": str(uuid.uuid4()), "nombre": "Curl femoral", "grupo": "piernas",
                                          "peso_inicial": 35})["id"]
    post(url, "/api/rutinas", {"id": str(uuid.uuid4()), "nombre": "Pierna", "maquinas": [prensa, femoral]})
    for dias, desc, kcal, p in ((-1, "Pozole rojo", 650, 38), (-1, "Licuado de proteína", 260, 25),
                                (-2, "Enchiladas verdes", 720, 30), (-4, "Tacos de pastor", 820, 35)):
        post(url, "/api/comidas", {"id": str(uuid.uuid4()), "fecha": (HOY + timedelta(days=dias)).isoformat(),
                                   "descripcion": desc, "estado": "manual", "kcal": kcal, "proteina": p,
                                   "momento": "comida"})
    for dias, peso, reps in ((-1, 120, 12), (-1, 120, 10), (-4, 115, 12)):
        post(url, "/api/series", {"id": str(uuid.uuid4()), "maquina_id": prensa,
                                  "fecha": (HOY + timedelta(days=dias)).isoformat(), "peso": peso, "reps": reps})


def peticiones(log: Path) -> int:
    """Las peticiones HTTP que ha atendido el servidor (una línea de acceso cada una)."""
    return sum(1 for linea in log.read_text(errors="replace").splitlines() if '" 2' in linea or '" 4' in linea
               or '" 3' in linea or '" 5' in linea)


def esperar_service_worker(pagina) -> None:
    for _ in range(150):
        if pagina.evaluate("navigator.serviceWorker.getRegistration().then(r => !!(r && r.active && "
                           "r.active.state === 'activated'))"):
            return
        time.sleep(0.1)
    raise SystemExit("el service worker no llegó a activarse")


def escribir(pagina, i, nombre, cantidad, unidad, kcal, p, c, g) -> None:
    f = pagina.locator("#ep-filas .ep-fila").nth(i)
    f.locator("[data-campo=nombre]").fill(nombre)
    f.locator("[data-campo=cantidad]").fill(str(cantidad))
    f.locator("[data-campo=unidad]").select_option(unidad)
    for campo, v in (("kcal", kcal), ("proteina", p), ("carbohidratos", c), ("grasa", g)):
        f.locator(f"[data-campo={campo}]").fill(str(v))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--log", type=Path, required=True, help="el registro del servidor, para contar peticiones")
    ap.add_argument("--salida", type=Path, default=RAIZ / "capturas")
    a = ap.parse_args()
    a.salida.mkdir(exist_ok=True)
    url = a.url
    medido: dict = {}
    errores: list[str] = []
    sembrar(url)

    with sync_playwright() as pw:
        nav = pw.chromium.launch(executable_path=str(CHROMIUM[-1]), args=["--no-sandbox"])
        ctx = nav.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True,
                              has_touch=True, locale="es-MX", timezone_id="America/Mexico_City", color_scheme="light")

        def nueva_pagina():
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errores.append("JS: " + str(e)))
            pg.on("console", lambda m: m.type == "error" and "Failed to" not in m.text and errores.append(m.text))
            return pg

        foto = lambda pg, nombre: pg.screenshot(path=str(a.salida / nombre))  # noqa: E731

        # ── Con red: crear el desayuno de siempre ────────────────────────────
        pg = nueva_pagina()
        pg.goto(url + "/")
        pg.wait_for_selector("#red[data-estado='ok']")
        pg.click(".pestana[data-vista=comida]")
        pg.wait_for_timeout(300)
        foto(pg, "30-comida-sin-platillos.png")
        pg.click("[data-nuevo-platillo]")
        pg.fill("#ep-nombre", "Desayuno de siempre")
        escribir(pg, 0, "Huevo con chorizo", 1, "porción", 310, 18, 2, 25)
        pg.click("#ep-anadir")
        escribir(pg, 1, "Tortilla de maíz", 2, "pieza", 104, 2.8, 21.4, 1.4)
        pg.click("#ep-anadir")
        escribir(pg, 2, "Frijoles de la olla", 1, "porción", 132, 8.4, 23, 0.6)
        pg.evaluate("document.activeElement.blur(); document.querySelector('#hoja-editar-platillo').scrollTop = 99999")
        pg.wait_for_timeout(300)
        foto(pg, "31-platillo-nuevo.png")
        pg.click("#ep-guardar")
        pg.wait_for_selector("#platillos .platillo:has-text('Desayuno de siempre')")
        pg.wait_for_selector("#red[data-estado='ok']")
        pg.wait_for_selector("#aviso", state="hidden", timeout=10000)
        pg.evaluate("window.scrollTo(0, 0)")
        foto(pg, "32-comida-con-platillo.png")
        esperar_service_worker(pg)
        pg.close()

        # ── Sin red, y la app recién abierta en una pestaña nueva ───────────
        antes_comidas = len(estado(url)["comidas_hoy"])
        antes_series = len(estado(url)["series_hoy"])
        ctx.set_offline(True)
        time.sleep(0.5)
        log_antes = peticiones(a.log)
        pg = nueva_pagina()
        t0 = time.monotonic()
        pg.goto(url + "/")
        pg.wait_for_selector("#red[data-estado='sin-red']")
        medido["abrir_sin_red_hasta_pintar_s"] = round(time.monotonic() - t0, 2)
        pg.click(".pestana[data-vista=comida]")
        pg.wait_for_selector("#platillos .platillo:has-text('Desayuno de siempre')")
        pg.wait_for_timeout(300)
        foto(pg, "33-sin-red-recien-abierta.png")

        t0 = time.monotonic()
        pg.locator("#platillos .platillo", has_text="Desayuno de siempre").locator(".p-registrar").click()
        pg.wait_for_selector("#comidas .comida:has-text('Desayuno de siempre')")
        medido["un_toque_hasta_verlo_registrado_s"] = round(time.monotonic() - t0, 2)
        pg.wait_for_timeout(300)
        foto(pg, "34-sin-red-registrado.png")
        pg.wait_for_timeout(1200)

        pg.locator("#platillos .platillo", has_text="Desayuno de siempre").locator(".p-ajustar").click()
        pg.wait_for_selector("#hoja-platillo[open]")
        pg.locator("#pl-items .pl-item", has_text="Tortilla de maíz").locator("[data-pl-mas]").click()
        pg.wait_for_timeout(250)
        foto(pg, "35-ajustar-tres-tortillas.png")
        medido["ajustado_total"] = pg.text_content("#pl-total b")
        pg.click("#pl-registrar")
        pg.wait_for_selector("#hoja-platillo:not([open])", state="attached")

        # El gimnasio, igual sin red: la rutina, máquina por máquina.
        pg.click(".pestana[data-vista=gym]")
        pg.click("[data-rutina]:has-text('Pierna')")
        pg.wait_for_selector("#hoja-serie[open] #s-nombre:has-text('Prensa de piernas')")
        pg.click("#s-guardar")
        pg.wait_for_selector("#s-siguiente:has-text('Curl femoral')")
        pg.wait_for_timeout(300)
        foto(pg, "36-sin-red-gym.png")
        pg.click("#hoja-serie [data-cerrar]")
        if pg.is_visible("#descanso"):
            pg.click("#descanso-fin")
        pg.wait_for_selector("#red:has-text('3 por enviar')")
        medido["por_enviar_sin_red"] = pg.text_content("#red-texto")
        time.sleep(1)
        medido["peticiones_al_servidor_sin_red"] = peticiones(a.log) - log_antes
        medido["comidas_en_el_servidor_sin_red"] = len(estado(url)["comidas_hoy"]) - antes_comidas

        # ── Vuelve la red ───────────────────────────────────────────────────
        t0 = time.monotonic()
        ctx.set_offline(False)
        pg.wait_for_selector("#red[data-estado='ok']", timeout=30000)
        medido["volver_la_red_hasta_sincronizado_s"] = round(time.monotonic() - t0, 2)
        pg.click(".pestana[data-vista=comida]")
        pg.wait_for_selector("#aviso", state="hidden", timeout=10000)
        pg.evaluate("window.scrollTo(0, 0)")
        foto(pg, "37-de-vuelta-sincronizado.png")
        pg.click("#red")                  # otra vuelta a propósito: no reenvía nada
        pg.wait_for_timeout(1500)
        pg.reload()
        pg.wait_for_selector("#red[data-estado='ok']")
        e = estado(url)
        medido["comidas_desayuno_en_el_servidor"] = sorted(c["kcal"] for c in e["comidas_hoy"]
                                                         if c["descripcion"] == "Desayuno de siempre")
        medido["series_nuevas_en_el_servidor"] = len(e["series_hoy"]) - antes_series
        tortillas = [d for c in e["comidas_hoy"] for d in c["detalle"] if d["nombre"] == "Tortilla de maíz"]
        medido["tortillas_por_comida"] = sorted(d["num"] for d in tortillas)
        medido["platillo_sigue_en"] = [p["kcal"] for p in e["platillos"]]

        # ── Historial ───────────────────────────────────────────────────────
        pg.click(".pestana[data-vista=comida]")
        pg.evaluate("document.querySelector('#bloque-historial').scrollIntoView()")
        pg.wait_for_timeout(300)
        foto(pg, "38-historial.png")
        ayer = (HOY - timedelta(days=1)).isoformat()
        pg.click(f"#historial-dias [data-dia='{ayer}']")
        pg.wait_for_selector("#comidas .comida:has-text('Pozole rojo')")
        pg.wait_for_timeout(300)
        foto(pg, "39-dia-anterior.png")
        pg.click("#dia-hoy")

        # ── A mano ──────────────────────────────────────────────────────────
        pg.click("#c-a-mano")
        pg.fill("#r-titulo", "Barrita de proteína")
        pg.fill("#r-kcal", "210")
        pg.fill("#r-proteina", "20")
        pg.evaluate("document.activeElement.blur(); document.querySelector('#captura').scrollIntoView()")
        pg.wait_for_timeout(300)
        foto(pg, "40-a-mano.png")
        pg.click("#r-guardar")
        pg.wait_for_selector("#comidas .comida:has-text('Barrita de proteína')")
        ctx.close()

        # ── Oscuro y a 360 px ───────────────────────────────────────────────
        oscuro = nav.new_context(viewport={"width": 360, "height": 740}, device_scale_factor=2, is_mobile=True,
                                 has_touch=True, locale="es-MX", timezone_id="America/Mexico_City", color_scheme="dark")
        po = oscuro.new_page()
        po.on("pageerror", lambda e: errores.append("JS (oscuro): " + str(e)))
        po.goto(url + "/")
        po.wait_for_selector("#red[data-estado='ok']")
        po.click(".pestana[data-vista=comida]")
        po.wait_for_timeout(300)
        po.screenshot(path=str(a.salida / "41-oscuro-360-comida.png"))
        po.locator("#platillos .platillo").first.locator(".p-ajustar").click()
        po.wait_for_selector("#hoja-platillo[open]")
        po.wait_for_timeout(300)
        po.screenshot(path=str(a.salida / "42-oscuro-360-ajustar.png"))
        oscuro.close()
        nav.close()

    medido["errores_js"] = errores
    print(json.dumps(medido, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
