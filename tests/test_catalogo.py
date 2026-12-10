"""El catálogo genérico: cada imagen con su crédito, sin metadatos, y elegir copia."""

from __future__ import annotations

import uuid

import pytest

from conftest import datos
from registro_gym import catalogo


def _segmentos_jpeg(datos_jpeg: bytes) -> list[int]:
    """Los marcadores de un JPEG hasta el comienzo de la imagen (SOS)."""
    assert datos_jpeg[:2] == b"\xff\xd8"
    i, marcas = 2, []
    while i < len(datos_jpeg):
        assert datos_jpeg[i] == 0xFF
        marca = datos_jpeg[i + 1]
        if marca == 0xDA:
            break
        marcas.append(marca)
        i += 2 + int.from_bytes(datos_jpeg[i + 2:i + 4], "big")
    return marcas


def test_cada_imagen_de_la_carpeta_tiene_su_entrada_y_cada_entrada_su_imagen():
    en_disco = {p.name for p in catalogo.IMAGENES.iterdir()}
    en_datos = {e["imagen"] for e in catalogo.entradas()}
    assert en_disco == en_datos


def test_las_licencias_y_los_origenes_son_de_la_lista_cerrada_y_hay_de_los_dos_origenes():
    origenes = {e["origen"] for e in catalogo.entradas()}
    assert origenes == {"ia", "libre"}
    assert all(e["licencia"] in catalogo.LICENCIAS for e in catalogo.entradas())
    assert all(e["fuente"].startswith("https://commons.wikimedia.org/") for e in catalogo.entradas()
               if e["origen"] == "libre")


def test_una_entrada_con_una_licencia_fuera_de_la_lista_no_se_acepta():
    mala = {**catalogo.entradas()[0], "licencia": "todos-los-derechos-reservados"}
    with pytest.raises(catalogo.CatalogoInvalido):
        catalogo.validar([mala])


def test_los_creditos_son_exactamente_los_que_salen_del_catalogo():
    escrito = (catalogo.CARPETA / "CREDITOS.md").read_text(encoding="utf-8")
    assert escrito == catalogo.creditos(), "rehazlos con: uv run python scripts/creditos.py"


def test_ninguna_imagen_del_catalogo_lleva_exif_xmp_iptc_ni_comentarios():
    for p in catalogo.IMAGENES.iterdir():
        marcas = _segmentos_jpeg(p.read_bytes())
        # APP1 (Exif, XMP), APP13 (IPTC), COM, y APP2 (perfil ICC).
        assert not {0xE1, 0xED, 0xFE, 0xE2} & set(marcas), (p.name, [hex(m) for m in marcas])


def test_el_telefono_recibe_el_catalogo_con_imagen_y_credito(cliente):
    lista = cliente.get("/api/catalogo").json()
    assert len(lista) == len(catalogo.entradas())
    primera = lista[0]
    assert primera["credito"] and primera["imagen"].startswith("/catalogo/imagenes/")
    r = cliente.get(primera["imagen"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert cliente.get("/catalogo/imagenes/..%2Fmaquinas.json").status_code == 404


def test_elegir_del_catalogo_crea_una_maquina_con_sus_datos_su_foto_y_catalogo_id(cliente, casa):
    mid = str(uuid.uuid4())
    entrada = next(e for e in cliente.get("/api/catalogo").json() if e["id"] == "prensa-de-piernas")
    m = cliente.post("/api/maquinas", data=datos({"id": mid, "catalogo_id": "prensa-de-piernas"})).json()
    assert (m["nombre"], m["grupo"], m["unidad"], m["catalogo_id"]) == ("Prensa de piernas", "piernas", "kg",
                                                                        "prensa-de-piernas")
    # La foto es la que el teléfono ya sabía que iba a tener, también sin red.
    assert m["foto"] == entrada["foto"]
    assert (casa / "fotos" / m["foto"]).exists()


def test_un_nombre_cambiado_al_elegir_manda_sobre_el_del_catalogo(cliente):
    m = cliente.post("/api/maquinas", data=datos({"id": str(uuid.uuid4()), "catalogo_id": "pec-deck",
                                                  "nombre": "Mariposa del fondo"})).json()
    assert m["nombre"] == "Mariposa del fondo" and m["grupo"] == "pecho"


def test_reenviar_la_eleccion_desde_la_cola_no_duplica_ni_deja_fotos_de_mas(cliente, casa):
    mid = str(uuid.uuid4())
    for _ in range(3):
        cliente.post("/api/maquinas", data=datos({"id": mid, "catalogo_id": "caminadora"}))
    assert len([m for m in cliente.get("/api/maquinas").json() if m["catalogo_id"] == "caminadora"]) == 1
    assert len(list((casa / "fotos").iterdir())) == 1


def test_una_entrada_que_no_esta_en_el_catalogo_se_rechaza(cliente):
    r = cliente.post("/api/maquinas", data=datos({"id": str(uuid.uuid4()), "catalogo_id": "inventada"}))
    assert r.status_code == 400


def test_los_creditos_no_dicen_que_todas_las_libres_son_de_la_misma_licencia():
    from registro_gym import catalogo
    libres = {e["licencia"] for e in catalogo.entradas() if e["origen"] == "libre"}
    texto = catalogo.creditos()
    assert len(libres) > 1, libres
    assert "cada una conserva su licencia" in texto and "BY-SA siguen" not in texto
    assert all(e["licencia"] == "CC0-1.0" for e in catalogo.entradas() if e["origen"] == "ia")
