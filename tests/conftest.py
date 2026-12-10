"""Cada test con su propia carpeta de datos: la base real no se toca nunca."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

DOBLE = Path(__file__).with_name("doble_claude.py")
ORIGEN = {"Origin": "http://127.0.0.1:8790"}


@pytest.fixture
def casa(tmp_path, monkeypatch):
    monkeypatch.setenv("REGISTRO_GYM_HOME", str(tmp_path))
    # Los colores se leen del hub: nunca del de esta máquina en una prueba.
    monkeypatch.setenv("HUB_HOME", str(tmp_path / "hub"))
    monkeypatch.setenv("REGISTRO_GYM_CLAUDE", str(DOBLE))
    monkeypatch.setenv("DOBLE_ANOTAR", str(tmp_path / "doble.jsonl"))
    return tmp_path


@pytest.fixture
def cliente(casa):
    from fastapi.testclient import TestClient

    from registro_gym.web import app

    with TestClient(app, base_url="http://127.0.0.1:8790", headers=ORIGEN) as c:
        yield c


def datos(d: dict) -> dict:
    """El cuerpo de un formulario con su campo `datos`, como lo manda el teléfono."""
    return {"datos": json.dumps(d)}


def llamadas_al_doble(casa: Path) -> list[dict]:
    archivo = casa / "doble.jsonl"
    if not archivo.exists():
        return []
    return [json.loads(l) for l in archivo.read_text().splitlines()]


# Una foto mínima pero válida (JPEG de 1x1) para lo que sólo necesita «una foto».
JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f"
    "141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100"
    "ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000"
    "017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a"
    "3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485868788898a9293949596"
    "9798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2"
    "f3f4f5f6f7f8f9faffda0008010100003f00fbd3ffd9")

sys.path.insert(0, str(Path(__file__).parent))


# ── La app en un navegador de verdad ─────────────────────────────────────────
#
# Cada módulo de pruebas del teléfono arranca su propio servidor con su propia
# carpeta de datos, y cada prueba abre un contexto nuevo (otro teléfono, sin
# nada guardado). Se salta si no hay Chromium de Playwright descargado.

CHROMIUM = sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux*/chrome"))


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def servidor(tmp_path_factory):
    casa = tmp_path_factory.mktemp("casa")
    puerto = _puerto_libre()
    entorno = {**os.environ, "REGISTRO_GYM_HOME": str(casa), "REGISTRO_GYM_PUERTO": str(puerto),
               "REGISTRO_GYM_CLAUDE": str(DOBLE), "HUB_HOME": str(casa / "hub")}
    registro = open(casa / "servidor.log", "w")
    proceso = subprocess.Popen([sys.executable, "-m", "registro_gym"], env=entorno,
                               stdout=registro, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{puerto}"
    for _ in range(100):
        try:
            if httpx.get(url + "/api/salud", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proceso.kill()
        pytest.fail("el servidor no arrancó: " + (casa / "servidor.log").read_text())
    yield url
    proceso.terminate()
    proceso.wait(10)
    registro.close()


@pytest.fixture(scope="module")
def navegador():
    sync_api = pytest.importorskip("playwright.sync_api")
    if not CHROMIUM:
        pytest.skip("no hay Chromium de Playwright descargado")
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch(executable_path=str(CHROMIUM[-1]), args=["--no-sandbox"])
        yield b
        b.close()


def abrir_telefono(navegador, url, ancho=390, alto=844, tema="light"):
    contexto = navegador.new_context(viewport={"width": ancho, "height": alto}, device_scale_factor=2,
                                     is_mobile=True, has_touch=True, locale="es-MX",
                                     timezone_id="America/Mexico_City", color_scheme=tema)
    pagina = contexto.new_page()
    errores: list[str] = []
    pagina.on("pageerror", lambda e: errores.append(str(e)))
    pagina.on("console", lambda m: m.type == "error" and errores.append(m.text))
    pagina.goto(url + "/")
    return pagina, contexto, errores


@pytest.fixture
def telefono(navegador, servidor):
    pagina, contexto, errores = abrir_telefono(navegador, servidor)
    yield pagina, contexto, errores
    contexto.close()


def errores_de_js(errores: list[str]) -> list[str]:
    """Sin red, el navegador anota en la consola cada petición que falla: eso
    es lo esperado. Un error de JavaScript, no."""
    return [e for e in errores if "Failed to load resource" not in e and "Failed to fetch" not in e]
