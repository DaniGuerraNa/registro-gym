#!/usr/bin/env python3
"""Un `claude` de mentira para los tests: lee lo mismo y contesta con la misma forma.

Es un programa de verdad, no un parche en Python: así se ejercita el camino
entero —buscar el binario, pasarle la entrada por stdin en stream-json,
esperar con tope, leer la última línea `result`—, que es donde fallaría la
llamada real. Lo que NO prueba es que el modelo conteste bien: eso se midió a
mano una vez (ver README, «Cómo se probó»).

`DOBLE_MODO`: normal | lento | error | mudo | raro | inventa (en «qué como»,
un id que no es del plan) | mezcla (uno inventado y uno bueno). `DOBLE_ANOTAR`: archivo donde
deja los argumentos y la entrada recibidos, para comprobarlos desde el test.
"""
import json
import os
import sys
import time

args = sys.argv[1:]
entrada = sys.stdin.read()
modo = os.environ.get("DOBLE_MODO", "normal")
if os.environ.get("DOBLE_ANOTAR"):
    with open(os.environ["DOBLE_ANOTAR"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"args": args, "entrada": entrada, "cwd": os.getcwd()}) + "\n")

if modo == "lento":
    time.sleep(30)
if modo == "mudo":
    sys.exit(3)

esquema = args[args.index("--json-schema") + 1] if "--json-schema" in args else ""
mensaje = json.loads(entrada.splitlines()[0])["message"]["content"]
texto = next(b["text"] for b in mensaje if b["type"] == "text")
con_imagen = any(b["type"] == "image" for b in mensaje)
con_pdf = any(b["type"] == "document" and b["source"]["media_type"] == "application/pdf" for b in mensaje)

if "del_plan" in esquema:
    # Leer un plan: lo que un modelo transcribe, con un tiempo vacío y días
    # fuera de rango que el servidor debe limpiar.
    datos = {
        "nombre": "Plan de prueba" + (" (PDF)" if con_pdf else " (foto)" if con_imagen else " (texto)"),
        "comidas": [
            {"titulo": "Desayuno", "momento": "desayuno", "dias": [0, 1, 2, 3, 4, 5, 6], "opciones": [
                {"texto": "2 huevos + 1 tortilla", "kcal": 250, "proteina": 14, "carbohidratos": 15, "grasa": 13,
                 "del_plan": False},
                {"texto": "Avena con fruta", "kcal": 300, "proteina": 10, "carbohidratos": 50, "grasa": 6,
                 "del_plan": False}]},
            {"titulo": "Colación (11:00)", "momento": "snack", "dias": [0, 2, 4, 9], "opciones": [
                {"texto": "1 manzana", "kcal": 95, "proteina": 0.5, "carbohidratos": 25, "grasa": 0.3,
                 "del_plan": True}]},
            {"titulo": "Comida", "momento": "comida", "dias": [], "opciones": [
                {"texto": "150 g de pollo + arroz", "kcal": 550, "proteina": 45, "carbohidratos": 55, "grasa": 12,
                 "del_plan": False}]},
            {"titulo": "Vacío", "momento": "cena", "dias": [0], "opciones": []},
        ],
        "objetivos": {"kcal": 1800, "proteina": 130, "carbohidratos": None, "grasa": None},
        "notas": "Agua: 2 L al día.", "aviso": "",
    }
elif "explicacion" in esquema:
    contexto = json.loads(texto)
    pendientes = [t for t in contexto["plan_de_hoy"] if not t["ya_comido"]]
    buenas = [o["id"] for o in pendientes[0]["opciones"]] if pendientes else []
    inventada = "00000000-0000-4000-8000-000000000000"
    datos = {"opciones": {"inventa": [inventada], "mezcla": [inventada] + buenas[:1]}.get(modo, buenas[:1]),
             "explicacion": "Te toca " + (pendientes[0]["tiempo"] if pendientes else "nada más hoy") + "."}
elif "ejercicios" in esquema and modo == "raro":
    # Lo que un modelo puede devolver aunque el esquema diga otra cosa.
    datos = {"tipo": "lista", "ejercicios": [
        {"nombre": "Prensa", "grupo": "pierna", "notas": "", "peso": "80kg", "unidad": "stones",
         "reps": "10-12", "series": -3},
        {"nombre": "Curl", "grupo": "otro", "notas": "", "peso": 20, "unidad": "kg", "reps": 12.4, "series": 3}]}
elif "ejercicios" in esquema:
    datos = {"tipo": "maquina", "ejercicios": [
        {"nombre": "Curl con barra", "grupo": "bíceps", "notas": "agarre cerrado",
         "peso": None, "unidad": "kg", "reps": None, "series": None}]}
else:
    datos = {
        "nombre": "Huevos revueltos con tortilla",
        "items": [
            {"nombre": "Huevo", "cantidad": "2 piezas", "kcal": 143, "proteina": 12.6,
             "carbohidratos": 0.7, "grasa": 9.5},
            {"nombre": "Aceite", "cantidad": "5 g", "kcal": 44, "proteina": 0, "carbohidratos": 0, "grasa": 5},
            {"nombre": "Tortilla de maíz", "cantidad": "1 pieza (30 g)", "kcal": 65, "proteina": 1.7,
             "carbohidratos": 13.6, "grasa": 0.9},
        ],
        # Suma mal a propósito (252 de verdad): el servidor debe recalcular.
        "kcal": 260, "kcal_min": 221, "kcal_max": 312,
        "proteina": 14.3, "carbohidratos": 14.3, "grasa": 15.4,
        "confianza": "media" if con_imagen else "alta",
        "supuestos": "Huevos medianos revueltos con una cucharadita de aceite.",
    }

print(json.dumps({"type": "system", "subtype": "init"}))
if modo == "error":
    print(json.dumps({"type": "result", "is_error": True, "result": "límite de uso alcanzado"}))
else:
    print(json.dumps({"type": "result", "is_error": False, "result": "", "structured_output": datos}))
