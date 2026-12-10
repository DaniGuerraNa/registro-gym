"""El socket de fuera: sólo entra un aparato dado de alta en el hub.

Se decide por el socket que aceptó la conexión, nunca por el `Host`. Aquí, con
el cliente de pruebas (su `server` es el del socket) y un hub de mentira
inyectado; y al final, de verdad: la app arrancada con sus dos sockets y un
hub HTTP de prueba al que pregunta por loopback.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from conftest import DOBLE, _puerto_libre, datos

FUERA = 8443
NOMBRE = "maquina.red.ts.net"
HOST = f"{NOMBRE}:{FUERA}"
TESTIGO = "testigo-secreto-del-alta"


class HubDeMentira:
    """Contesta como `GET /api/acceso/aparato` del hub, y apunta lo que le llega."""

    def __init__(self, nombres=(NOMBRE,), testigos=(TESTIGO,)):
        self.nombres, self.testigos, self.llamadas = set(nombres), set(testigos), []

    def __call__(self, testigo, host):
        self.llamadas.append((testigo, host))
        de_fuera = host.split(":")[0] in self.nombres
        alta = de_fuera and testigo in self.testigos
        return {"host": de_fuera, "aparato": {"id": "a1", "nombre": "teléfono"} if alta else None}


@pytest.fixture
def fuera(casa, monkeypatch):
    from fastapi.testclient import TestClient

    from registro_gym import puerta
    from registro_gym.web import app

    hub = HubDeMentira()
    monkeypatch.setattr(puerta, "abierto_fuera", FUERA)
    monkeypatch.setattr(puerta, "PUERTA", puerta.Puerta(hub))
    with TestClient(app, base_url=f"http://127.0.0.1:{FUERA}", headers={"Host": HOST}) as c:
        c.hub = hub
        yield c


def test_sin_la_cookie_del_hub_no_se_entra_ni_a_la_salud_y_dice_que_hacer(fuera):
    r = fuera.get("/api/salud")
    assert r.status_code == 403
    assert "dado de alta en el hub" in r.json()["detail"]
    assert r.json()["puerta"] is True
    assert fuera.hub.llamadas == []  # sin testigo, ni se pregunta


def test_la_pagina_tambien_pasa_por_la_puerta(fuera):
    r = fuera.get("/")
    assert r.status_code == 403
    assert "Acceso" in r.text


def test_un_aparato_dado_de_alta_entra_por_el_nombre_de_fuera(fuera):
    fuera.cookies.set("hub_dispositivo", TESTIGO)
    assert fuera.get("/api/salud").status_code == 200
    assert fuera.get("/").status_code == 200
    assert fuera.hub.llamadas[0] == (TESTIGO, HOST)


def test_un_testigo_que_el_hub_no_conoce_no_entra(fuera):
    fuera.cookies.set("hub_dispositivo", "otro")
    r = fuera.get("/api/estado")
    assert r.status_code == 403
    assert "dado de alta" in r.json()["detail"]


def test_un_nombre_que_no_es_de_fuera_del_hub_no_entra_aunque_el_aparato_este_dado_de_alta(fuera):
    fuera.cookies.set("hub_dispositivo", TESTIGO)
    r = fuera.get("/api/salud", headers={"Host": "127.0.0.1:8443"})
    assert r.status_code == 403
    assert "nombre" in r.json()["detail"]


def test_la_respuesta_del_hub_se_recuerda_diez_segundos_y_no_mas(fuera, monkeypatch):
    from registro_gym import puerta
    fuera.cookies.set("hub_dispositivo", TESTIGO)
    reloj = [1000.0]
    monkeypatch.setattr(puerta.time, "monotonic", lambda: reloj[0])
    fuera.get("/api/salud")
    fuera.get("/api/salud")
    assert len(fuera.hub.llamadas) == 1
    reloj[0] += puerta.RECORDAR_S + 1
    fuera.get("/api/salud")
    assert len(fuera.hub.llamadas) == 2


def test_revocado_en_el_hub_deja_de_entrar_al_caducar_lo_recordado(fuera, monkeypatch):
    from registro_gym import puerta
    fuera.cookies.set("hub_dispositivo", TESTIGO)
    reloj = [1000.0]
    monkeypatch.setattr(puerta.time, "monotonic", lambda: reloj[0])
    assert fuera.get("/api/salud").status_code == 200
    fuera.hub.testigos.clear()
    reloj[0] += puerta.RECORDAR_S + 1
    assert fuera.get("/api/salud").status_code == 403


def test_desde_fuera_un_post_pasa_solo_con_el_origen_exacto_de_la_pagina(fuera):
    fuera.cookies.set("hub_dispositivo", TESTIGO)
    bueno = {"Origin": f"https://{HOST}"}
    assert fuera.post("/api/maquinas", data=datos({"nombre": "Remo"}), headers=bueno).status_code == 200
    for malo in ({}, {"Origin": f"https://{NOMBRE}"}, {"Origin": f"http://{HOST}"},
                 {"Origin": "http://127.0.0.1:8790"}):
        r = fuera.post("/api/maquinas", data=datos({"nombre": "Remo"}), headers=malo)
        assert r.status_code == 403, malo


def test_desde_fuera_una_pagina_del_mismo_sitio_en_otro_puerto_no_escribe(fuera):
    # El hub vive en el mismo nombre de la red privada, en el 443.
    fuera.cookies.set("hub_dispositivo", TESTIGO)
    r = fuera.post("/api/maquinas", data=datos({"nombre": "x"}),
                   headers={"Origin": f"https://{HOST}", "Sec-Fetch-Site": "same-site"})
    assert r.status_code == 403


def test_sin_hub_desde_fuera_no_se_entra_y_se_dice(casa, monkeypatch):
    from fastapi.testclient import TestClient

    from registro_gym import puerta
    from registro_gym.web import app

    monkeypatch.setenv("REGISTRO_GYM_HUB_PUERTO", str(_puerto_libre()))  # nadie escucha
    monkeypatch.setattr(puerta, "abierto_fuera", FUERA)
    monkeypatch.setattr(puerta, "PUERTA", puerta.Puerta())
    with TestClient(app, base_url=f"http://127.0.0.1:{FUERA}", headers={"Host": HOST},
                    cookies={"hub_dispositivo": TESTIGO}) as c:
        r = c.get("/api/estado")
    assert r.status_code == 503
    assert "hub" in r.json()["detail"]


def test_por_el_socket_de_casa_no_se_pregunta_al_hub(cliente, monkeypatch):
    from registro_gym import puerta
    llamadas = []
    monkeypatch.setattr(puerta, "abierto_fuera", FUERA)
    monkeypatch.setattr(puerta, "PUERTA", puerta.Puerta(lambda *a: llamadas.append(a)))
    assert cliente.get("/api/salud").status_code == 200
    assert llamadas == []


# ── De verdad: dos sockets y un hub HTTP ─────────────────────────────────────

class _Hub(BaseHTTPRequestHandler):
    vistas: list[dict] = []

    def do_GET(self):  # noqa: N802
        _Hub.vistas.append(dict(self.headers))
        if self.path != "/api/acceso/aparato":
            self.send_response(404)
            self.end_headers()
            return
        de_fuera = (self.headers.get("X-Hub-Host") or "").split(":")[0] == NOMBRE
        alta = de_fuera and self.headers.get("X-Hub-Dispositivo") == TESTIGO
        cuerpo = json.dumps({"host": de_fuera, "aparato": {"id": "a1", "nombre": "t"} if alta else None}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def dos_sockets(tmp_path_factory):
    casa = tmp_path_factory.mktemp("casa")
    hub = ThreadingHTTPServer(("127.0.0.1", 0), _Hub)
    threading.Thread(target=hub.serve_forever, daemon=True).start()
    p_casa, p_fuera = _puerto_libre(), _puerto_libre()
    entorno = {**os.environ, "REGISTRO_GYM_HOME": str(casa), "REGISTRO_GYM_PUERTO": str(p_casa),
               "REGISTRO_GYM_PUERTO_FUERA": str(p_fuera), "REGISTRO_GYM_HUB_PUERTO": str(hub.server_port),
               "REGISTRO_GYM_CLAUDE": str(DOBLE)}
    registro = open(casa / "servidor.log", "w")
    proceso = subprocess.Popen([sys.executable, "-m", "registro_gym"], env=entorno,
                               stdout=registro, stderr=subprocess.STDOUT)
    for _ in range(100):
        try:
            httpx.get(f"http://127.0.0.1:{p_casa}/api/salud", timeout=1)
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield {"casa": p_casa, "fuera": p_fuera, "datos": casa, "proceso": proceso}
    proceso.terminate()
    proceso.wait(10)
    registro.close()
    hub.shutdown()


def test_de_verdad_la_salud_de_casa_anuncia_el_puerto_de_fuera(dos_sockets):
    salud = httpx.get(f"http://127.0.0.1:{dos_sockets['casa']}/api/salud").json()
    assert salud["programa"] == "registro-gym"
    assert salud["fuera"] == {"puerto": dos_sockets["fuera"]}


def test_de_verdad_el_mismo_host_entra_por_fuera_y_no_por_casa(dos_sockets):
    cabeceras = {"Host": HOST, "Cookie": f"hub_dispositivo={TESTIGO}"}
    assert httpx.get(f"http://127.0.0.1:{dos_sockets['fuera']}/api/estado", headers=cabeceras).status_code == 200
    assert httpx.get(f"http://127.0.0.1:{dos_sockets['casa']}/api/estado", headers=cabeceras).status_code == 400
    # Y al revés: el nombre de casa por el socket de fuera no entra.
    r = httpx.get(f"http://127.0.0.1:{dos_sockets['fuera']}/api/estado",
                  headers={"Cookie": f"hub_dispositivo={TESTIGO}"})
    assert r.status_code == 403


def test_de_verdad_la_cookie_del_hub_solo_va_al_hub_y_no_queda_en_ningun_archivo(dos_sockets):
    cabeceras = {"Host": HOST, "Cookie": f"hub_dispositivo={TESTIGO}", "Origin": f"https://{HOST}"}
    r = httpx.post(f"http://127.0.0.1:{dos_sockets['fuera']}/api/maquinas", headers=cabeceras,
                   data=datos({"nombre": "Prensa"}))
    assert r.status_code == 200
    assert any(v.get("X-Hub-Dispositivo") == TESTIGO for v in _Hub.vistas)
    for archivo in dos_sockets["datos"].rglob("*"):
        if archivo.is_file():
            assert TESTIGO.encode() not in archivo.read_bytes(), archivo


def test_de_verdad_si_el_puerto_de_fuera_esta_ocupado_sigue_en_casa_y_no_lo_anuncia(tmp_path):
    import socket
    ocupado = socket.socket()
    ocupado.bind(("127.0.0.1", 0))
    ocupado.listen(1)
    p_casa = _puerto_libre()
    entorno = {**os.environ, "REGISTRO_GYM_HOME": str(tmp_path), "REGISTRO_GYM_PUERTO": str(p_casa),
               "REGISTRO_GYM_PUERTO_FUERA": str(ocupado.getsockname()[1]), "REGISTRO_GYM_CLAUDE": str(DOBLE)}
    proceso = subprocess.Popen([sys.executable, "-m", "registro_gym"], env=entorno,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        for _ in range(100):
            try:
                salud = httpx.get(f"http://127.0.0.1:{p_casa}/api/salud", timeout=1).json()
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        assert "fuera" not in salud
    finally:
        proceso.terminate()
        salida = proceso.communicate(timeout=10)[0].decode()
        ocupado.close()
    assert "no pude abrir el puerto para otros aparatos" in salida


def test_un_hub_que_contesta_basura_es_un_503_que_lo_explica_y_no_un_500(casa, monkeypatch):
    """En el puerto del hub puede contestar otro programa, y no siempre en HTTP:
    `http.client` lo da como `BadStatusLine`, que no es un `OSError`."""
    import socket

    from fastapi.testclient import TestClient

    from registro_gym import puerta
    from registro_gym.web import app

    servidor = socket.socket()
    servidor.bind(("127.0.0.1", 0))
    servidor.listen(4)

    def contestar_basura():
        for _ in range(4):
            try:
                c, _ = servidor.accept()
            except OSError:
                return
            c.recv(4096)
            c.sendall(b"esto no es HTTP\r\n\r\n")
            c.close()

    threading.Thread(target=contestar_basura, daemon=True).start()
    monkeypatch.setenv("REGISTRO_GYM_HUB_PUERTO", str(servidor.getsockname()[1]))
    monkeypatch.setattr(puerta, "abierto_fuera", FUERA)
    monkeypatch.setattr(puerta, "PUERTA", puerta.Puerta())
    try:
        with TestClient(app, base_url=f"http://127.0.0.1:{FUERA}", headers={"Host": HOST},
                        cookies={"hub_dispositivo": TESTIGO}, raise_server_exceptions=False) as c:
            r = c.get("/api/estado")
    finally:
        servidor.close()
    assert r.status_code == 503, r.text
    assert r.json()["puerta"] is True and "hub" in r.json()["detail"]
