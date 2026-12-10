"""Quién puede hablarle a la app: el nombre por el que se entra y el origen."""

from __future__ import annotations

import pytest

from conftest import datos


def test_por_el_socket_de_casa_un_nombre_que_no_es_de_esta_maquina_se_rechaza(cliente):
    r = cliente.get("/", headers={"Host": "rebinding.example"})
    assert r.status_code == 400
    assert "desde esta máquina" in r.text


def test_hosts_txt_ya_no_deja_entrar_por_el_socket_de_casa(cliente, casa):
    # La lista propia de nombres de la 0.4 se retiró: el nombre de fuera lo
    # decide el hub, y sólo por el socket de fuera.
    (casa / "hosts.txt").write_text("maquina.red.ts.net\n")
    r = cliente.get("/api/salud", headers={"Host": "maquina.red.ts.net"})
    assert r.status_code == 400


def test_un_post_desde_otra_web_se_rechaza(cliente):
    r = cliente.post("/api/maquinas", data=datos({"nombre": "x"}), headers={"Origin": "https://otra.example"})
    assert r.status_code == 403


def test_un_post_desde_otra_app_local_en_otro_puerto_se_rechaza(cliente):
    # El hub vive en 127.0.0.1:8787: que sea «local» no lo hace esta app.
    r = cliente.post("/api/maquinas", data=datos({"nombre": "x"}), headers={"Origin": "http://127.0.0.1:8787"})
    assert r.status_code == 403


@pytest.mark.parametrize("origen", ["null", "file://", "ftp://127.0.0.1:8790"])
def test_un_origen_raro_se_rechaza(cliente, origen):
    r = cliente.post("/api/maquinas", data=datos({"nombre": "x"}), headers={"Origin": origen})
    assert r.status_code == 403


def test_desde_esta_maquina_el_post_pasa(cliente):
    r = cliente.post("/api/maquinas", data=datos({"nombre": "Remo"}))
    assert r.status_code == 200


def test_la_pagina_lleva_una_politica_que_solo_ejecuta_scripts_propios(cliente):
    r = cliente.get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert "unsafe-inline" not in r.headers["content-security-policy"].split("script-src")[1].split(";")[0]


def test_la_pagina_no_lleva_scripts_en_linea_que_la_politica_bloquearia(cliente):
    import re
    html = cliente.get("/").text
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert not re.search(r"<[^>]*\son[a-z]+\s*=", html)


def test_el_servidor_escucha_solo_en_loopback():
    from registro_gym import config
    assert config.HOST == "127.0.0.1"


def test_una_peticion_que_anuncia_mas_bytes_que_el_tope_se_rechaza_sin_leerla(cliente, monkeypatch):
    monkeypatch.setenv("REGISTRO_GYM_TOPE_PETICION", "2000")
    r = cliente.post("/api/comidas/estimar", data=datos({"texto": "x" * 5000}))
    assert r.status_code == 413
    assert "MB" in r.json()["detail"] or "grande" in r.json()["detail"]


def test_una_peticion_troceada_sin_tamano_tambien_se_corta_al_pasar_el_tope(cliente, monkeypatch):
    import httpx
    monkeypatch.setenv("REGISTRO_GYM_TOPE_PETICION", "2000")
    peticion = httpx.Request("POST", "http://127.0.0.1:8790/api/comidas/estimar",
                             data=datos({"texto": "x" * 5000}))
    cuerpo = peticion.read()
    # Un generador hace que httpx lo mande troceado, sin Content-Length.
    r = cliente.post("/api/comidas/estimar", content=iter([cuerpo[:1000], cuerpo[1000:]]),
                     headers={"Content-Type": peticion.headers["Content-Type"]})
    assert r.status_code == 413
