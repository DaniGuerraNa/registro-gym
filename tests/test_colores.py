"""Los colores son los del hub, servidos desde la app; «Claro» es el único propio."""

from __future__ import annotations

import json
import re
from pathlib import Path

ESTATICOS = Path(__file__).parents[1] / "src" / "registro_gym" / "static"

BRASA = """/* exportado por el hub */
:root, [data-colores="pizarra"] { --lienzo: #11161d; --texto: #e1e7ef; }
[data-colores="brasa"] { --lienzo: #141318; --texto: #f0ebe5; }
"""


def _hub(casa, juegos=BRASA, elegido=None):
    d = casa / "hub" / "colores"
    d.mkdir(parents=True, exist_ok=True)
    (d / "juegos.css").write_text(juegos)
    if elegido is not None:
        (d / "elegido.json").write_text(json.dumps(elegido))


def test_sin_colores_exportados_por_el_hub_se_sirve_la_copia_de_pizarra(cliente):
    r = cliente.get("/colores.css")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/css")
    assert '[data-colores="pizarra"]' in r.text
    assert cliente.get("/api/estado").json()["colores"]["hub"] == "pizarra"


def test_con_los_colores_del_hub_se_sirven_los_suyos_y_el_juego_que_eligio(cliente, casa):
    _hub(casa, elegido={"juego": "brasa"})
    assert '[data-colores="brasa"]' in cliente.get("/colores.css").text
    c = cliente.get("/api/estado").json()["colores"]
    assert c["hub"] == "brasa"
    assert [j["clave"] for j in c["juegos"]] == ["pizarra", "brasa"]


def test_un_juego_elegido_que_no_esta_en_la_hoja_vuelve_a_pizarra(cliente, casa):
    _hub(casa, elegido={"juego": "inventado"})
    assert cliente.get("/api/estado").json()["colores"]["hub"] == "pizarra"


def test_una_hoja_sin_ningun_juego_no_se_usa(cliente, casa):
    _hub(casa, juegos="body { color: red }")
    assert '[data-colores="pizarra"]' in cliente.get("/colores.css").text


def test_el_hub_no_puede_pisar_el_claro_de_la_app(cliente, casa):
    _hub(casa, juegos=BRASA + '[data-colores="claro"] { --lienzo: #000; }')
    assert "claro" not in [j["clave"] for j in cliente.get("/api/estado").json()["colores"]["juegos"]]


def test_la_hoja_de_la_app_no_escribe_colores_fuera_de_su_bloque_claro():
    css = (ESTATICOS / "app.css").read_text()
    sin_claro = re.sub(r'\[data-colores="claro"\]\s*\{[^}]*\}', "", css)
    sin_comentarios = re.sub(r"/\*.*?\*/", "", sin_claro, flags=re.S)
    sueltos = re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|:\s*(?:white|black)\b", sin_comentarios)
    assert sueltos == []


def test_la_unica_sombra_es_la_de_lo_que_flota():
    css = re.sub(r"/\*.*?\*/", "", (ESTATICOS / "app.css").read_text(), flags=re.S)
    usos = re.findall(r"box-shadow\s*:\s*([^;]+);", css)
    assert usos and all("var(--sombra-flota)" in u or u.strip() == "none" for u in usos), usos


# ── En un navegador ──────────────────────────────────────────────────────────

def test_en_el_telefono_se_pintan_los_del_hub_y_claro_se_queda_en_este_aparato(navegador, servidor):
    from conftest import abrir_telefono, errores_de_js
    pagina, contexto, errores = abrir_telefono(navegador, servidor)
    pagina.wait_for_selector("html[data-colores='pizarra']", state="attached")
    lienzo = pagina.evaluate("getComputedStyle(document.body).backgroundColor")
    assert lienzo == "rgb(17, 22, 29)"  # el --lienzo de Pizarra
    pagina.click(".pestana[data-vista=ajustes]")
    pagina.click("[data-colores-elegir='claro']")
    assert pagina.evaluate("document.documentElement.dataset.colores") == "claro"
    pagina.reload()
    pagina.wait_for_load_state("load")
    assert pagina.evaluate("document.documentElement.dataset.colores") == "claro"
    assert pagina.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(243, 245, 248)"
    assert errores_de_js(errores) == []
    contexto.close()
