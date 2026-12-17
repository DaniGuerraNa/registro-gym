"""Lo que se le pregunta al modelo: calorías de una comida, máquinas de una foto,
leer el plan del nutriólogo y qué comer de ese plan.

Se usa `claude -p` con la suscripción de quien la usa, en esta misma máquina (el
mismo camino que ya usa el hub). Sin nada de lo que trae el `claude`
interactivo:

- `--tools ""`: el modelo sólo contesta; no lee archivos ni ejecuta nada. El
  texto lo escribe una persona en un teléfono y va por stdin, nunca por una
  shell, así que tampoco hay nada que escapar.
- `--setting-sources ""` y `--strict-mcp-config`: ni hooks, ni permisos, ni
  servidores MCP del usuario.
- `--no-session-persistence`: cada estimación es suelta; guardarlas dejaría un
  transcript por comida en `~/.claude/projects/`.
- Se corre en una carpeta vacía propia para que no se cuele ningún `CLAUDE.md`.

La imagen va como bloque de un mensaje `stream-json`, porque `-p` sólo lee
texto por stdin. Se usa ese camino siempre, con o sin foto: uno solo que probar.
Un PDF va igual, como bloque `document` (medido con el `claude` de verdad: un
plan de dos páginas, 7,8 s, transcrito entero), sin pasarlo a imágenes.

🔴 Del plan del nutriólogo, el modelo sólo transcribe y, si el plan no da las
calorías de una opción, las estima. Nunca genera un plan ni lo cambia: «qué
como» elige entre las opciones del plan por su id, y el servidor rechaza
cualquier otra (`plan.py`).

🔴 Si el modelo no contesta en `config.tope_estimacion()` segundos, se mata y
se dice. En el gimnasio o en la mesa, esperar un minuto sin saber nada es peor
que un «no pude, pon las calorías a mano».
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import config, fotos

GRUPOS = ["pecho", "espalda", "piernas", "glúteos", "hombros", "bíceps", "tríceps",
          "core", "pantorrillas", "antebrazo", "cardio", "otro"]
UNIDADES = ["kg", "lb", "placa", "corporal", "cardio"]

# Directorios de usuario que un servicio de systemd NO tiene en el PATH y una
# shell interactiva sí: probando a mano todo funciona y bajo systemd no se
# encuentra `claude`. Mismo fallo que ya tuvo el hub.
_BIN_DE_USUARIO = ("~/.local/bin", "~/.npm-global/bin", "~/bin")


class EstimacionFallida(RuntimeError):
    """El modelo no contestó, contestó mal o no se pudo arrancar."""


def ruta_claude() -> str | None:
    explicita = os.environ.get("REGISTRO_GYM_CLAUDE")
    if explicita:
        return explicita if Path(explicita).exists() else None
    camino = os.pathsep.join([*(str(Path(d).expanduser()) for d in _BIN_DE_USUARIO),
                              os.environ.get("PATH", "")])
    return shutil.which("claude", path=camino)


def _carpeta_vacia() -> Path:
    d = config.casa() / "claude-vacio"
    d.mkdir(exist_ok=True)
    return d


SISTEMA_COMIDA = """Eres un nutricionista que estima calorías y macronutrientes de comidas reales a partir de una descripción breve, una foto o las dos. Quien te escribe registra lo que come desde el teléfono y acepta un margen de error: sé práctico y concreto.

Reglas:
- Desglosa la comida en ingredientes. Para cada uno da la cantidad que supones (gramos, piezas o medidas caseras) y sus kcal, proteína, carbohidratos y grasa en gramos.
- Si no se dice la cantidad, supón una ración normal de adulto. Si hay foto, estima el tamaño por lo que se ve (plato, cubiertos, manos).
- En comida casera cuenta la grasa de cocción probable (aceite, mantequilla) como ingrediente aparte y dilo.
- `kcal` es la suma de los ingredientes. `kcal_min` y `kcal_max` son un rango honesto: estrecho si las cantidades son explícitas o es un producto envasado, ancho si es una foto de un plato casero.
- `confianza`: alta, media o baja.
- `nombre`: un título corto del plato en español (máximo seis palabras).
- `supuestos`: una o dos frases con lo que diste por hecho (tamaños, aceite, marca). Sin rodeos.
- Usa valores de referencia estándar de composición de alimentos. Redondea kcal a enteros y macros a un decimal.
- Si la foto no muestra comida o el texto no describe comida, devuelve `items` vacío, totales en 0 y explícalo en `supuestos`."""

ESQUEMA_COMIDA = {
    "type": "object",
    "properties": {
        "nombre": {"type": "string"},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nombre": {"type": "string"},
                    "cantidad": {"type": "string"},
                    "kcal": {"type": "number"},
                    "proteina": {"type": "number"},
                    "carbohidratos": {"type": "number"},
                    "grasa": {"type": "number"},
                },
                "required": ["nombre", "cantidad", "kcal", "proteina", "carbohidratos", "grasa"],
            },
        },
        "kcal": {"type": "number"},
        "kcal_min": {"type": "number"},
        "kcal_max": {"type": "number"},
        "proteina": {"type": "number"},
        "carbohidratos": {"type": "number"},
        "grasa": {"type": "number"},
        "confianza": {"type": "string", "enum": ["alta", "media", "baja"]},
        "supuestos": {"type": "string"},
    },
    "required": ["nombre", "items", "kcal", "kcal_min", "kcal_max", "proteina",
                 "carbohidratos", "grasa", "confianza", "supuestos"],
}

SISTEMA_MAQUINAS = f"""Ayudas a dar de alta el catálogo de máquinas y ejercicios de gimnasio de una persona. Te llega una foto que puede ser:
- una máquina o un aparato del gimnasio (`tipo`: "maquina"): identifica el ejercicio que se hace en ella y devuelve uno solo;
- una lista escrita, una nota o una captura de pantalla con ejercicios (`tipo`: "lista"): devuelve uno por cada ejercicio que aparezca, en el mismo orden;
- otra cosa (`tipo`: "otra"): devuelve la lista vacía.

Para cada ejercicio:
- `nombre`: en español, corto y como se dice en un gimnasio («Prensa de piernas», «Jalón al pecho»). Si la foto trae el nombre escrito, respétalo.
- `grupo`: uno de {", ".join(GRUPOS)}.
- `notas`: ajustes visibles o escritos (altura del asiento, agarre); vacío si no hay.
- `peso`, `unidad`, `reps`, `series`: sólo si están escritos en la foto (p. ej. «80 kg 3x12»); si no, null. `unidad` es kg, lb, placa (posición del pasador en una pila de placas numeradas), corporal o cardio.
- Una máquina de cardio (caminadora, bicicleta, elíptica, escaladora, remo ergómetro) lleva `grupo` cardio y `unidad` cardio, con `peso`, `reps` y `series` en null; si hay minutos escritos, van en `notas` («20 min»)."""

ESQUEMA_MAQUINAS = {
    "type": "object",
    "properties": {
        "tipo": {"type": "string", "enum": ["maquina", "lista", "otra"]},
        "ejercicios": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nombre": {"type": "string"},
                    "grupo": {"type": "string", "enum": GRUPOS},
                    "notas": {"type": "string"},
                    "peso": {"type": ["number", "null"]},
                    "unidad": {"type": "string", "enum": UNIDADES},
                    "reps": {"type": ["integer", "null"]},
                    "series": {"type": ["integer", "null"]},
                },
                "required": ["nombre", "grupo", "notas", "peso", "unidad", "reps", "series"],
            },
        },
    },
    "required": ["tipo", "ejercicios"],
}


def _preguntar(sistema: str, esquema: dict, texto: str, imagen: Path | None,
               documento: Path | None = None, tope: int | None = None) -> tuple[dict, float]:
    """Una llamada a `claude -p` con salida estructurada. Devuelve (datos, segundos).

    `documento` es un PDF: va como bloque `document`. `tope`, en segundos; si
    no se da, el de las estimaciones."""
    claude = ruta_claude()
    if not claude:
        raise EstimacionFallida("no encuentro el programa `claude` en esta máquina")
    linea = [claude, "-p", "--model", config.modelo(),
             "--tools", "", "--setting-sources", "", "--strict-mcp-config",
             "--permission-mode", "dontAsk", "--no-session-persistence",
             "--system-prompt", sistema, "--json-schema", json.dumps(esquema),
             "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    bloques: list[dict] = []
    if documento is not None:
        bloques.append({"type": "document", "source": {
            "type": "base64", "media_type": "application/pdf",
            "data": base64.b64encode(documento.read_bytes()).decode()}})
    if imagen is not None:
        extension = imagen.suffix.lstrip(".").lower()
        bloques.append({"type": "image", "source": {
            "type": "base64", "media_type": fotos.media_type(extension),
            "data": base64.b64encode(imagen.read_bytes()).decode()}})
    bloques.append({"type": "text", "text": texto})
    entrada = json.dumps({"type": "user", "message": {"role": "user", "content": bloques}}) + "\n"
    entorno = {**os.environ, "PATH": os.pathsep.join(
        [*(str(Path(d).expanduser()) for d in _BIN_DE_USUARIO), os.environ.get("PATH", "")])}
    tope = tope or config.tope_estimacion()
    t0 = time.monotonic()
    try:
        r = subprocess.run(linea, input=entrada, capture_output=True, text=True, timeout=tope,
                           cwd=_carpeta_vacia(), env=entorno)
    except subprocess.TimeoutExpired as exc:
        raise EstimacionFallida(f"el modelo no contestó en {tope} s") from exc
    except OSError as exc:
        raise EstimacionFallida(f"no se pudo arrancar claude: {exc}") from exc
    segundos = time.monotonic() - t0
    for linea_salida in reversed(r.stdout.splitlines()):
        try:
            d = json.loads(linea_salida)
        except ValueError:
            continue
        if d.get("type") != "result":
            continue
        if d.get("is_error"):
            raise EstimacionFallida(f"claude: {d.get('result') or d.get('subtype') or 'error'}"[:300])
        datos = d.get("structured_output")
        if not isinstance(datos, dict):
            raise EstimacionFallida("el modelo no devolvió una respuesta con la forma pedida")
        return datos, segundos
    cola = (r.stderr or r.stdout or "").strip()[-300:]
    raise EstimacionFallida(f"claude salió con {r.returncode} sin respuesta: {cola}")


def _num(v, decimales: int = 1) -> float:
    try:
        return round(max(float(v), 0.0), decimales)
    except (TypeError, ValueError):
        return 0.0


def normalizar_comida(d: dict) -> dict:
    """El total es la suma de los ingredientes, y el rango se conserva en proporción.

    El modelo a veces suma mal, y el teléfono recalcula al editar un
    ingrediente: si aquí no se usara la misma regla, el total cambiaría de
    valor sólo con abrir y guardar. El margen se guarda como proporción del
    total que dio el modelo, que es lo que expresa su incertidumbre.
    """
    items = []
    for it in d.get("items") or []:
        items.append({
            "nombre": str(it.get("nombre") or "").strip()[:80],
            "cantidad": str(it.get("cantidad") or "").strip()[:40],
            "kcal": _num(it.get("kcal"), 0),
            "proteina": _num(it.get("proteina")),
            "carbohidratos": _num(it.get("carbohidratos")),
            "grasa": _num(it.get("grasa")),
        })
    if items:
        kcal = round(sum(i["kcal"] for i in items))
        macros = {m: round(sum(i[m] for i in items), 1) for m in ("proteina", "carbohidratos", "grasa")}
    else:
        kcal = round(_num(d.get("kcal"), 0))
        macros = {m: _num(d.get(m)) for m in ("proteina", "carbohidratos", "grasa")}
    base = _num(d.get("kcal"), 0) or kcal
    bajo = _num(d.get("kcal_min"), 0) / base if base else 1.0
    alto = _num(d.get("kcal_max"), 0) / base if base else 1.0
    # Un rango que no contiene al total es un error del modelo, no una opinión.
    bajo = min(bajo, 1.0) if bajo > 0 else 0.85
    alto = max(alto, 1.0) if alto > 0 else 1.15
    confianza = d.get("confianza") if d.get("confianza") in ("alta", "media", "baja") else "media"
    return {
        "nombre": str(d.get("nombre") or "").strip()[:60],
        "items": items,
        "kcal": kcal,
        "kcal_min": round(kcal * bajo),
        "kcal_max": round(kcal * alto),
        **macros,
        "confianza": confianza,
        "supuestos": str(d.get("supuestos") or "").strip()[:400],
    }


def estimar_comida(texto: str, foto: Path | None = None) -> dict:
    texto = (texto or "").strip()
    if not texto and foto is None:
        raise EstimacionFallida("escribe qué comiste o añade una foto")
    pregunta = (f"Lo que comí: {texto}" if texto else "Lo que comí está en la foto.")
    if foto is not None and texto:
        pregunta += "\n(La foto es de esa comida.)"
    datos, segundos = _preguntar(SISTEMA_COMIDA, ESQUEMA_COMIDA, pregunta, foto)
    resultado = normalizar_comida(datos)
    resultado["segundos"] = round(segundos, 1)
    return resultado


def leer_maquinas(foto: Path) -> tuple[dict, float]:
    datos, segundos = _preguntar(SISTEMA_MAQUINAS, ESQUEMA_MAQUINAS,
                                 "¿Qué máquinas o ejercicios hay en esta foto?", foto)
    return datos, segundos


# ── El plan del nutriólogo ───────────────────────────────────────────────────

MOMENTOS = ["desayuno", "comida", "cena", "snack"]

SISTEMA_PLAN = """Transcribes el plan de alimentación que le hizo a una persona su nutriólogo, para que pueda seguirlo desde el teléfono. Te llega como PDF, foto o texto.

🔴 No cambias el plan, no lo completas ni lo mejoras, y no inventas nada: si algo no está escrito, no lo pongas. Cada opción va con las palabras del plan (puedes quitar viñetas y repeticiones de formato, nada más).

Forma:
- `nombre`: un título corto para el plan (por ejemplo «Plan de la nutrióloga, diciembre»), sin el nombre de la persona.
- `comidas`: cada tiempo de comida del plan, en el orden del día. `titulo`: como lo llama el plan («Colación (11:00)»). `momento`: desayuno, comida, cena o snack (las colaciones y meriendas son snack). `dias`: los días de la semana en que toca, 0 = lunes … 6 = domingo; si el plan no distingue días, los siete.
- `opciones`: las alternativas que da el plan para ese tiempo (opción A, B…; si sólo hay una, una). Para cada una, sus kcal y gramos de proteína, carbohidratos y grasa: `del_plan` es true si el plan los escribe para esa opción, y entonces van tal cual; si no, los estimas tú con valores de referencia estándar para exactamente lo que dice el texto, y `del_plan` es false.
- `objetivos`: las kcal y gramos al día que diga el plan; null en lo que no diga.
- `notas`: las indicaciones generales del plan (agua, lo que hay que evitar), con sus palabras; vacío si no hay.
- `aviso`: si algo no se lee bien o el archivo no es un plan de alimentación, dilo aquí en una frase; si no, vacío. Si no es un plan, `comidas` vacío."""

_OPCION = {"type": "object", "properties": {
    "texto": {"type": "string"}, "kcal": {"type": "number"}, "proteina": {"type": "number"},
    "carbohidratos": {"type": "number"}, "grasa": {"type": "number"}, "del_plan": {"type": "boolean"}},
    "required": ["texto", "kcal", "proteina", "carbohidratos", "grasa", "del_plan"]}
_NUMERO_O_NADA = {"type": ["number", "null"]}

ESQUEMA_PLAN = {
    "type": "object",
    "properties": {
        "nombre": {"type": "string"},
        "comidas": {"type": "array", "items": {"type": "object", "properties": {
            "titulo": {"type": "string"}, "momento": {"type": "string", "enum": MOMENTOS},
            "dias": {"type": "array", "items": {"type": "integer"}},
            "opciones": {"type": "array", "items": _OPCION}},
            "required": ["titulo", "momento", "dias", "opciones"]}},
        "objetivos": {"type": "object", "properties": {
            "kcal": _NUMERO_O_NADA, "proteina": _NUMERO_O_NADA, "carbohidratos": _NUMERO_O_NADA,
            "grasa": _NUMERO_O_NADA}, "required": ["kcal", "proteina", "carbohidratos", "grasa"]},
        "notas": {"type": "string"},
        "aviso": {"type": "string"},
    },
    "required": ["nombre", "comidas", "objetivos", "notas", "aviso"],
}


def leer_plan(*, texto: str = "", imagen: Path | None = None, documento: Path | None = None) -> tuple[dict, float]:
    if not texto.strip() and imagen is None and documento is None:
        raise EstimacionFallida("sube el plan (PDF o foto) o pega su texto")
    pregunta = "Este es mi plan de alimentación." if not texto.strip() else f"Mi plan de alimentación:\n\n{texto}"
    return _preguntar(SISTEMA_PLAN, ESQUEMA_PLAN, pregunta, imagen, documento)


SISTEMA_QUE_COMO = """Ayudas a una persona a seguir el plan de alimentación que le hizo su nutriólogo. Te pregunta qué le toca comer ahora.

🔴 Sólo puedes elegir entre las opciones del plan que te llegan, por su `id`. Nunca propones otra comida, ni cambias cantidades, ni añades nada, ni opinas del plan: el plan es de su nutriólogo.

Mira la hora, lo que ya comió hoy y lo que le queda del día, y elige el tiempo de comida que toca ahora (o el siguiente) y, dentro de él, la opción o las opciones que mejor cuadran con lo que lleva (si ya va pasado en calorías, la más ligera; si va corto de proteína, la que más tiene). Devuelve sus `id` en `opciones`, la mejor primero, y en `explicacion` dos frases como mucho, en español llano, de tú, diciendo por qué.

🔴 `explicacion` sólo explica las opciones que elegiste: por qué tocan ahora y por qué ésas, nombrándolas como las escribe el plan. Ahí tampoco nunca nombres otra comida, bebida, suplemento o cantidad que no esté en ellas, ni sugieras cambiarlas, quitarles o añadirles nada. Si hoy ya no le queda nada del plan, `opciones` vacío."""

ESQUEMA_QUE_COMO = {
    "type": "object",
    "properties": {"opciones": {"type": "array", "items": {"type": "string"}}, "explicacion": {"type": "string"}},
    "required": ["opciones", "explicacion"],
}


def que_comer(contexto: dict) -> tuple[dict, float]:
    return _preguntar(SISTEMA_QUE_COMO, ESQUEMA_QUE_COMO, json.dumps(contexto, ensure_ascii=False), None)
