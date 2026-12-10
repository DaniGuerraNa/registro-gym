"""El catálogo, el plan del nutriólogo, los créditos y el aviso de la puerta, en
Chromium a 390 y 360 px contra el servidor de verdad (con el `claude` de mentira).
"""

from __future__ import annotations

import json
import uuid
from datetime import date

import httpx
import pytest

from conftest import abrir_telefono, errores_de_js
from test_telefono_toques import MEDIR, esperar_quieta

pytest.importorskip("playwright.sync_api")

PDF = b"%PDF-1.4\n% plan de prueba\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"


def estado(url: str, pagina) -> dict:
    hoy = pagina.evaluate("Nucleo.fechaLocal()")
    return httpx.get(f"{url}/api/estado?hoy={hoy}").json()


def esperar_guardado(pagina) -> None:
    pagina.wait_for_timeout(600)
    pagina.wait_for_selector("#red[data-estado='ok']", timeout=15000)


@pytest.mark.parametrize("ancho,alto", [(390, 844), (360, 740)])
def test_elegir_del_catalogo_crea_las_maquinas_con_su_foto_y_no_las_vuelve_a_ofrecer(navegador, servidor, ancho, alto):
    pagina, contexto, errores = abrir_telefono(navegador, servidor, ancho, alto)
    try:
        pagina.wait_for_selector("#red[data-estado='ok']")
        pagina.locator("[data-abrir-alta]:visible").first.click()
        pagina.wait_for_selector("#hoja-alta[open] #cat-lista .cat-item")
        esperar_quieta(pagina, "#hoja-alta")
        assert pagina.locator("#cat-lista .cat-item").count() == 39
        # Cada ancho elige otras: las dos vueltas comparten servidor.
        cardio, otra, id_cardio, id_otra = (("Remo ergómetro", "Pec deck", "remo-ergometro", "pec-deck") if ancho == 390
                                            else ("Elíptica", "Curl femoral", "eliptica", "curl-femoral"))
        pagina.fill("#cat-buscar", "remo")
        nombres = pagina.locator("#cat-lista .cat-nombre").all_text_contents()
        assert set(nombres) == {"Remo sentado en polea", "Remo con barra", "Remo ergómetro"}
        pagina.fill("#cat-buscar", "")
        pagina.locator("#cat-lista .cat-item:not([disabled])", has_text=cardio).click()
        pagina.locator("#cat-lista .cat-item:not([disabled])", has_text=otra).click()
        assert pagina.text_content("#cat-anadir") == "Añadir 2"
        assert pagina.evaluate(MEDIR) == []
        pagina.screenshot(path=str(servidor_capturas() / f"catalogo-{ancho}.png"))
        pagina.click("#cat-anadir")
        pagina.wait_for_selector("#hoja-alta:not([open])", state="attached")
        esperar_guardado(pagina)
        creadas = {m["catalogo_id"]: m for m in estado(servidor, pagina)["maquinas"] if m.get("catalogo_id")}
        assert {id_cardio, id_otra} <= set(creadas)
        assert creadas[id_cardio]["unidad"] == "cardio" and creadas[id_cardio]["foto"]
        assert httpx.get(f"{servidor}/fotos/{creadas[id_otra]['foto']}").status_code == 200
        # Ya las tiene: al volver al catálogo salen sin poder elegirse.
        pagina.locator("[data-abrir-alta]:visible").first.click()
        pagina.wait_for_selector(f"#cat-lista .cat-item[disabled]:has-text('{otra}')")
        assert "Ya la tienes" in pagina.text_content(f"#cat-lista .cat-item:has-text('{otra}')")
        assert errores_de_js(errores) == []
    finally:
        contexto.close()


def test_los_creditos_de_las_imagenes_se_ven_con_su_licencia_y_su_fuente(telefono, servidor):
    pagina, _, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=ajustes]")
    pagina.locator("[data-creditos]:visible").first.click()
    pagina.wait_for_selector("#hoja-creditos[open] li.credito")
    assert pagina.locator("#creditos li.credito").count() == 39
    texto = pagina.text_content("#creditos")
    assert "Everkinetic" in texto and "CC BY-SA 3.0" in texto and "Generada con IA" in texto
    assert pagina.locator("#creditos a[href^='https://commons.wikimedia.org/']").count() == 24
    assert errores_de_js(errores) == []


@pytest.mark.parametrize("ancho,alto", [(390, 844), (360, 740)])
def test_subir_el_plan_revisarlo_seguirlo_y_ver_cuanto_te_apartaste(navegador, servidor, ancho, alto):
    pagina, contexto, errores = abrir_telefono(navegador, servidor, ancho, alto)
    try:
        pagina.wait_for_selector("#red[data-estado='ok']")
        pagina.click(".pestana[data-vista=comida]")
        if pagina.is_visible("#sin-plan"):
            pagina.click("#sin-plan [data-subir-plan]")
        else:
            pagina.click(".pestana[data-vista=ajustes]")
            pagina.locator("[data-subir-plan]:visible").first.click()
        pagina.wait_for_selector("#hoja-plan[open]")
        pagina.set_input_files("#plan-archivo", files=[{"name": "plan.pdf", "mimeType": "application/pdf", "buffer": PDF}])
        assert pagina.text_content("#plan-archivo-texto") == "plan.pdf"
        pagina.click("#plan-leer")
        pagina.wait_for_selector("#plan-revision:not([hidden]) .plan-tiempo")
        esperar_quieta(pagina, "#hoja-plan")
        revision = pagina.text_content("#plan-revision")
        assert "2 huevos + 1 tortilla" in revision and "estimadas" in revision and "del plan" in revision
        assert "lunes, miércoles y viernes" in revision
        assert pagina.evaluate(MEDIR) == []
        pagina.screenshot(path=str(servidor_capturas() / f"plan-revisar-{ancho}.png"))
        pagina.click("#plan-guardar")
        pagina.wait_for_selector("#hoja-plan:not([open])", state="attached")
        esperar_guardado(pagina)
        assert estado(servidor, pagina)["plan"]["nombre"] == "Plan de prueba (PDF)"

        # Lo que toca hoy, en Comida.
        pagina.wait_for_selector("#vista-comida:not([hidden]) #plan-tiempos .plan-tiempo")
        assert pagina.text_content("#plan-titulo").startswith("Tu plan · ")
        assert "Cómo vas" in pagina.text_content("#plan-cuenta")

        # ¿Qué como? El modelo elige entre las opciones de hoy; se marca abajo.
        pagina.click("#plan-que-como")
        pagina.wait_for_selector("#plan-respuesta:not([hidden])")
        assert pagina.locator(".pt-opcion.sugerida").count() == 1
        assert pagina.evaluate(MEDIR) == []
        pagina.screenshot(path=str(servidor_capturas() / f"plan-hoy-{ancho}.png"), full_page=True)

        # Marcar cada tiempo de hoy con su primera opción.
        n = pagina.locator("#plan-tiempos .plan-tiempo").count()
        for i in range(n):
            pagina.locator("#plan-tiempos .plan-tiempo").nth(i).locator(".pt-opcion").first.click()
            pagina.wait_for_selector(f"#plan-tiempos .plan-tiempo:nth-child({i + 1}).hecho")
        esperar_guardado(pagina)
        e = estado(servidor, pagina)
        tiempos = {t["id"] for t in e["plan"]["comidas"]}
        del_plan = [c for c in e["comidas_hoy"] if c.get("plan_comida_id") in tiempos]
        assert len(del_plan) == n
        cuenta = pagina.text_content("#plan-cuenta")
        assert "Cómo te fue" in cuenta and "Te apartaste" in cuenta
        assert ("Dentro de tu plan" in cuenta) or ("kcal por" in cuenta)
        pagina.screenshot(path=str(servidor_capturas() / f"plan-hecho-{ancho}.png"), full_page=True)
        assert errores_de_js(errores) == []
    finally:
        contexto.close()


def test_si_la_puerta_no_deja_entrar_se_dice_por_que_y_lo_registrado_espera(telefono, servidor):
    pagina, _, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    motivo = "Este teléfono no está dado de alta en el hub."
    pagina.route("**/api/**", lambda ruta: ruta.fulfill(status=403, json={"detail": motivo, "puerta": True}))
    pagina.reload()
    pagina.wait_for_selector("#puerta:not([hidden])")
    assert pagina.text_content("#puerta-texto") == motivo
    assert errores_de_js([e for e in errores if "403" not in e]) == []


def servidor_capturas():
    from pathlib import Path
    d = Path(__file__).parents[1] / "capturas"
    d.mkdir(exist_ok=True)
    return d


def test_cerrar_la_hoja_sin_guardar_borra_el_original_leido(telefono, servidor):
    """El original del plan es un dato de salud: lo leído y no guardado no se
    queda en el servidor. Se mira desde fuera: confirmarlo después ya no
    encuentra su original."""
    pagina, _, errores = telefono
    pagina.wait_for_selector("#red[data-estado='ok']")
    pagina.click(".pestana[data-vista=ajustes]")
    pagina.locator("[data-subir-plan]:visible").first.click()
    pagina.wait_for_selector("#hoja-plan[open]")
    pagina.fill("#plan-texto", "Desayuno: avena con fruta. Comida: pollo con arroz.")
    with pagina.expect_response("**/api/planes/leer") as respuesta:
        pagina.click("#plan-leer")
    leido = respuesta.value.json()
    pagina.wait_for_selector("#plan-revision:not([hidden]) .plan-tiempo")
    pagina.click("#hoja-plan [data-cerrar]")
    pagina.wait_for_selector("#hoja-plan:not([open])", state="attached")
    esperar_guardado(pagina)
    r = httpx.post(f"{servidor}/api/planes", headers={"Origin": servidor},
                   data={"datos": json.dumps({"id": str(uuid.uuid4()), **leido})})
    assert r.status_code == 200 and r.json()["archivo"] is None
    httpx.delete(f"{servidor}/api/planes/{r.json()['id']}", headers={"Origin": servidor})
    assert errores_de_js(errores) == []
