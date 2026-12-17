"""El asistente: hablar con Claude de tus rutinas, tus dudas y lo que comiste.

Quien la usa le escribe (o le dicta con el micrófono del teclado) y Claude
contesta con lo que la app ya sabe: sus máquinas, sus rutinas, cómo le fue en
las últimas sesiones, lo comido hoy y para qué entrena.

🔴 El asistente nunca cambia nada solo. Contesta y, como mucho, **propone**:
una comida que registrar, un cambio en una rutina o en una máquina. Cada
propuesta se valida aquí (ids que existen, rangos sensatos; lo demás se
descarta sin romper la respuesta) y se aplica en el teléfono con un botón, por
los mismos endpoints y la misma cola que todo lo demás. Aquí sólo se guarda la
conversación y si cada propuesta se aplicó o se descartó.

Hablar con él necesita red (como estimar una comida): la respuesta tarda
segundos y no tendría sentido encolarla para contestarla horas después. Lo que
sí va por la cola es aplicar una propuesta, que funciona igual sin cobertura.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Form, HTTPException

from . import ajustes, comida, config, db, estimador, gym, rutinas
from .entrada import datos_de, fecha, id_de

router = APIRouter()

TIPOS = ("comida", "rutina", "maquina")
ESTADOS = ("pendiente", "aplicada", "descartada")
MAX_PROPUESTAS = 6
SESIONES_POR_MAQUINA = 6
MENSAJES_DE_CONTEXTO = 12
MENSAJES_EN_EL_TELEFONO = 40
DESCANSO_MIN, DESCANSO_MAX = 15, 600
KCAL_MAX, MACRO_MAX = 5000, 500
_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

SISTEMA = """Eres el entrenador de gimnasio y el ayudante de comidas de una persona, dentro de la app con la que registra sus series y lo que come. Te llega en JSON lo que la app sabe: para qué entrena (`objetivo_entreno`), sus máquinas y ejercicios (con su id), sus rutinas con sus máquinas en orden, un resumen de sus últimas sesiones por máquina (sin calentamientos), lo que lleva comido hoy, sus objetivos y los últimos mensajes de la conversación. Al final, `mensaje` es lo que te dice ahora.

Cómo contestas (`respuesta`):
- En español, de tú, breve y concreto: unas pocas frases o una lista corta. Más largo sólo si te lo pide.
- Como un entrenador prudente: progresión gradual, técnica antes que peso, y si algo duele, que pare y lo vea un profesional. No diagnosticas lesiones ni das consejos médicos.
- Apóyate en sus datos cuando sirvan (sus pesos, repeticiones, descansos). Si no sabes algo o sus datos no alcanzan, dilo: nunca inventes cifras de su historial.
- Si `objetivo_entreno` está vacío y importa para contestar, pregúntaselo.
- El descanso de una máquina en null es el que pone la app: 150 s si es compuesto, 75 s si es de aislamiento y, si no se sabe, el general de sus ajustes.
- Tú no cambias nada: propones, y quien te escribe aplica cada propuesta con un botón. Nunca digas que ya lo cambiaste o lo registraste: di que te dejas la propuesta abajo.

Propuestas (`propuestas`): sólo cuando ayudan de verdad, como mucho cinco, y de tres tipos, ninguno más:
- `comida`: cuando te dice lo que comió, aunque sea aproximado. `descripcion` corta; `kcal`, y `proteina`, `carbohidratos` y `grasa` en gramos, estimados con raciones normales de adulto si no da cantidades; `hora` (HH:MM) si la dice, si no null. Una propuesta por comida.
- `rutina`: cambiar una rutina que ya existe (`rutina_id`) —el orden de sus máquinas (`maquinas`: la lista entera, en el orden nuevo, con los ids de sus máquinas) y/o su `nombre`— o crear una nueva (`rutina_id` null, con `nombre` y `maquinas`). Sólo con máquinas que ya tiene: si hace falta otra, dilo en la respuesta.
- `maquina`: cambiar en una máquina que ya existe (`maquina_id`) su `descanso` (segundos), su `tempo` («3-1-1»: bajada, pausa y subida en segundos), su `tipo_ejercicio` (compuesto o aislamiento), sus `calentamientos` (series de calentamiento, de 0 a 3) o sus `notas`. Pon null en lo que no cambie.
- Usa sólo ids que vengan en los datos, copiados tal cual. Nunca inventes uno.
- `motivo`: una frase con el porqué.
Si no hay nada que proponer, `propuestas` vacío."""

_TEXTO_O_NADA = {"type": ["string", "null"]}
_NUMERO_O_NADA = {"type": ["number", "null"]}
_ENTERO_O_NADA = {"type": ["integer", "null"]}

ESQUEMA = {
    "type": "object",
    "properties": {
        "respuesta": {"type": "string"},
        "propuestas": {"type": "array", "items": {"type": "object", "properties": {
            "tipo": {"type": "string", "enum": list(TIPOS)},
            "motivo": {"type": "string"},
            "descripcion": _TEXTO_O_NADA, "kcal": _NUMERO_O_NADA, "proteina": _NUMERO_O_NADA,
            "carbohidratos": _NUMERO_O_NADA, "grasa": _NUMERO_O_NADA, "hora": _TEXTO_O_NADA,
            "rutina_id": _TEXTO_O_NADA, "nombre": _TEXTO_O_NADA,
            "maquinas": {"type": ["array", "null"], "items": {"type": "string"}},
            "maquina_id": _TEXTO_O_NADA, "descanso": _ENTERO_O_NADA, "tempo": _TEXTO_O_NADA,
            "tipo_ejercicio": {"type": ["string", "null"], "enum": [*gym.TIPOS, None]},
            "calentamientos": _ENTERO_O_NADA, "notas": _TEXTO_O_NADA,
        }, "required": ["tipo", "motivo"]}},
    },
    "required": ["respuesta", "propuestas"],
}


# ── Lo que se le cuenta al modelo ────────────────────────────────────────────

def _peso(peso: float, unidad: str) -> str:
    n = f"{peso:g}"
    return {"placa": f"placa {n}", "corporal": f"+{n} kg" if peso else "corporal"}.get(unidad, f"{n} {unidad}")


def _resumen_sesion(series: list[dict], unidad: str) -> dict:
    """Una sesión en una línea, como la enseña el teléfono: «60 kg × 10, 10, 9»."""
    if unidad == "cardio":
        minutos = sum(s["minutos"] or 0 for s in series)
        km = sum(s["distancia"] or 0 for s in series)
        return {"cardio": f"{minutos:g} min" + (f" · {km:g} km" if km else "")}
    mejor = max(series, key=lambda s: gym.rm_estimado(s["peso"], s["reps"]))
    if all(s["peso"] == series[0]["peso"] for s in series):
        texto = _peso(series[0]["peso"], unidad) + " × " + ", ".join(str(s["reps"]) for s in series)
    else:
        texto = " · ".join(f"{_peso(s['peso'], unidad)} × {s['reps']}" for s in series)
    return {"series": texto, "mejor": f"{_peso(mejor['peso'], unidad)} × {mejor['reps']}"}


def _sesiones(con, maquinas: list[dict]) -> dict:
    """Las últimas sesiones de cada máquina, sin calentamientos."""
    filas = db.filas(con.execute(
        """SELECT maquina_id, fecha, peso, reps, minutos, distancia FROM series
           WHERE calentamiento = 0 ORDER BY fecha DESC, hecha, creada, rowid"""))
    unidades = {m["id"]: m["unidad"] for m in maquinas}
    por_maquina: dict[str, dict[str, list]] = {}
    for f in filas:
        if f["maquina_id"] not in unidades:
            continue
        dias = por_maquina.setdefault(f["maquina_id"], {})
        if f["fecha"] in dias or len(dias) < SESIONES_POR_MAQUINA:
            dias.setdefault(f["fecha"], []).append(f)
    return {mid: [{"fecha": dia, **_resumen_sesion(series, unidades[mid])} for dia, series in dias.items()]
            for mid, dias in por_maquina.items()}


def _mensajes_previos(con, antes_de: str) -> list[dict]:
    filas = db.filas(con.execute(
        "SELECT rol, texto FROM asistente_mensajes WHERE id != ? ORDER BY rowid DESC LIMIT ?",
        (antes_de, MENSAJES_DE_CONTEXTO)))
    # Lo largo de Claude se recorta: al modelo le basta el hilo, no el detalle.
    return [{"rol": f["rol"], "texto": f["texto"][:600]} for f in reversed(filas)]


def contexto(con, hoy: str, hora: str | None, mensaje: str, mid: str) -> dict:
    maquinas = db.filas(con.execute(
        "SELECT id, nombre, grupo, unidad, incremento, descanso, tempo, tipo, calentamientos, notas "
        "FROM maquinas WHERE archivada = 0 ORDER BY grupo, nombre COLLATE NOCASE"))
    nombres = {m["id"]: m["nombre"] for m in maquinas}
    comidas = comida.comidas_del_dia(con, hoy)
    aj = ajustes.leer(con)
    return {
        "fecha": hoy, "hora": hora,
        "objetivo_entreno": aj.get("objetivo_entreno") or "",
        "maquinas": [{k: v for k, v in m.items() if v not in (None, "")} for m in maquinas],
        "rutinas": [{"id": r["id"], "nombre": r["nombre"],
                     "maquinas": [{"id": i, "nombre": nombres[i]} for i in r["maquinas"] if i in nombres]}
                    for r in rutinas.todas(con)],
        "ultimas_sesiones": _sesiones(con, maquinas),
        "comido_hoy": [{"que": c["descripcion"], "kcal": c.get("kcal"),
                        **{m: c.get(m) for m in comida.MACROS}} for c in comidas],
        "totales_hoy": comida.totales(comidas),
        "objetivos": {k: aj.get(f"objetivo_{k}") for k in ("kcal", *comida.MACROS)},
        "descanso_general": aj.get("descanso"),
        "conversacion": _mensajes_previos(con, mid),
        "mensaje": mensaje,
    }


# ── Validar lo que propone ───────────────────────────────────────────────────

def _numero(valor, tope: float, *, minimo: float = 0) -> float | None:
    if isinstance(valor, bool):
        return None
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return None
    return n if minimo <= n <= tope else None


def _texto(valor, tope: int) -> str:
    return " ".join(str(valor or "").split())[:tope] if isinstance(valor, (str, int, float)) else ""


def _comida(p: dict, hoy: str) -> dict | None:
    descripcion = _texto(p.get("descripcion"), 200)
    kcal = _numero(p.get("kcal"), KCAL_MAX)
    if not descripcion or not kcal:
        return None
    macros = {}
    for m in comida.MACROS:
        v = _numero(p.get(m), MACRO_MAX)
        if p.get(m) not in (None, "") and v is None:
            return None  # una cifra fuera de rango dice que la estimación entera está mal
        macros[m] = round(v, 1) if v is not None else None
    hora = p.get("hora") if isinstance(p.get("hora"), str) and _HORA.match(p["hora"]) else None
    # El id de la comida lo pone el servidor ya: aplicar dos veces la misma
    # propuesta (dos toques, dos teléfonos) es reenviar la misma comida.
    return {"tipo": "comida", "comida_id": str(uuid.uuid4()), "fecha": hoy, "hora": hora,
            "descripcion": descripcion, "kcal": round(kcal), **macros}


def _rutina(con, p: dict, activas: dict) -> dict | None:
    nombre = _texto(p.get("nombre"), 60)
    pedidas = p.get("maquinas") if isinstance(p.get("maquinas"), list) else []
    lista: list[str] = []
    for v in pedidas[:rutinas.MAX_MAQUINAS]:
        if isinstance(v, str) and v in activas and v not in lista:
            lista.append(v)
    rid = p.get("rutina_id")
    if rid:
        actual = next((r for r in rutinas.todas(con) if r["id"] == rid), None)
        if not actual:
            return None  # una rutina que no existe no se convierte en otra nueva
        antes_activas = [i for i in actual["maquinas"] if i in activas]
        nuevo_nombre = nombre if nombre and nombre != actual["nombre"] else actual["nombre"]
        nuevas = lista or antes_activas
        if nuevo_nombre == actual["nombre"] and nuevas == antes_activas:
            return None
        # Las archivadas no se ven, pero siguen en su rutina (como al editarla a mano).
        archivadas = [i for i in actual["maquinas"] if i not in activas]
        return {"tipo": "rutina", "rutina_id": rid, "nombre": nuevo_nombre, "maquinas": nuevas + archivadas,
                "nombres": [activas[i] for i in nuevas],
                "antes": {"nombre": actual["nombre"], "nombres": [activas[i] for i in antes_activas]}}
    if not nombre or not lista:
        return None
    return {"tipo": "rutina", "rutina_id": None, "nueva_id": str(uuid.uuid4()), "nombre": nombre,
            "maquinas": lista, "nombres": [activas[i] for i in lista], "antes": None}


def _maquina(con, p: dict) -> dict | None:
    mid = p.get("maquina_id")
    m = con.execute("SELECT * FROM maquinas WHERE id = ? AND archivada = 0", (str(mid or ""),)).fetchone()
    if not m:
        return None
    m = dict(m)
    cambios: dict = {}
    if m["unidad"] != "cardio":
        # Después del cardio no hay descanso, ritmo ni calentamiento que valga.
        descanso = _numero(p.get("descanso"), DESCANSO_MAX, minimo=DESCANSO_MIN)
        if descanso is not None:
            cambios["descanso"] = int(round(descanso))
        try:
            if p.get("tempo"):
                cambios["tempo"] = gym.leer_tempo(p["tempo"])
        except ValueError:
            pass
        if p.get("tipo_ejercicio") in gym.TIPOS:
            cambios["tipo"] = p["tipo_ejercicio"]
        calent = _numero(p.get("calentamientos"), gym.MAX_CALENTAMIENTOS)
        if calent is not None and float(calent).is_integer():
            cambios["calentamientos"] = int(calent)
    notas = _texto(p.get("notas"), 200)
    if notas:
        cambios["notas"] = notas
    cambios = {k: v for k, v in cambios.items() if v != m.get(k)}
    if not cambios:
        return None
    return {"tipo": "maquina", "maquina_id": m["id"], "nombre": m["nombre"], "cambios": cambios,
            "antes": {k: m.get(k) for k in cambios}}


def validar(con, crudas, hoy: str) -> list[dict]:
    """Sólo lo que se puede aplicar tal cual: ids que existen, cifras con
    sentido, algo que de verdad cambie. Lo demás se descarta en silencio: la
    respuesta sigue valiendo aunque una propuesta no."""
    if not isinstance(crudas, list):
        return []
    activas = {f["id"]: f["nombre"] for f in con.execute("SELECT id, nombre FROM maquinas WHERE archivada = 0")}
    validas: list[dict] = []
    for p in crudas:
        if len(validas) >= MAX_PROPUESTAS:
            break
        if not isinstance(p, dict) or p.get("tipo") not in TIPOS:
            continue
        if p["tipo"] == "comida":
            limpia = _comida(p, hoy)
        elif p["tipo"] == "rutina":
            limpia = _rutina(con, p, activas)
        else:
            limpia = _maquina(con, p)
        if limpia:
            limpia.update(motivo=_texto(p.get("motivo"), 300), estado="pendiente")
            validas.append(limpia)
    return validas


# ── La conversación ──────────────────────────────────────────────────────────

def _salida(f) -> dict:
    d = dict(f)
    try:
        d["propuestas"] = json.loads(d.get("propuestas") or "[]")
    except ValueError:
        d["propuestas"] = []
    return d


def ultimos(con, n: int = MENSAJES_EN_EL_TELEFONO) -> list[dict]:
    """Los últimos mensajes, del más viejo al más nuevo: viajan en /api/estado
    para que la conversación se vea también sin red."""
    filas = con.execute("SELECT * FROM asistente_mensajes ORDER BY rowid DESC LIMIT ?", (n,)).fetchall()
    return [_salida(f) for f in reversed(filas)]


def _id_de_respuesta(mid: str) -> str:
    # Derivado del de la pregunta: la misma pregunta tiene siempre la misma
    # respuesta, y reenviarla devuelve la guardada en vez de preguntar otra vez.
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "registro-gym:asistente:" + mid))


def _a_medias(creada: str) -> bool:
    """Una pregunta sin respuesta y más vieja que el tope del modelo se quedó
    a medias (la app se reinició mientras contestaba): se puede volver a hacer."""
    try:
        cuando = datetime.fromisoformat(creada)
    except ValueError:
        return True
    return datetime.now(timezone.utc) - cuando > timedelta(seconds=config.tope_asistente() + 30)


@router.post("/api/asistente/mensajes")
def api_enviar(datos: str = Form("{}")):
    """Pregunta y respuesta en una sola petición, idempotente por el id del
    teléfono: si la señal se corta con la respuesta ya guardada, reenviar la
    misma pregunta la devuelve sin volver a preguntar al modelo."""
    d = datos_de(datos)
    mid = id_de(d.get("id"))
    texto = str(d.get("texto") or "").strip()[:2000]
    hoy = fecha(d.get("fecha"))
    hora = d.get("hora") if isinstance(d.get("hora"), str) and _HORA.match(d["hora"]) else None
    if not texto:
        raise HTTPException(400, "escribe algo para Claude")
    with db.conexion() as con:
        previa = con.execute("SELECT * FROM asistente_mensajes WHERE id = ?", (mid,)).fetchone()
        if previa:
            respuesta = con.execute("SELECT * FROM asistente_mensajes WHERE id = ?",
                                    (_id_de_respuesta(mid),)).fetchone()
            if respuesta:
                return {"pregunta": _salida(previa), "respuesta": _salida(respuesta)}
            if not _a_medias(previa["creada"]):
                raise HTTPException(409, "Todavía estoy contestando ese mensaje: espera un momento")
            con.execute("DELETE FROM asistente_mensajes WHERE id = ?", (mid,))
        con.execute("INSERT INTO asistente_mensajes (id, rol, texto, creada) VALUES (?, 'yo', ?, ?)",
                    (mid, texto, db.ahora()))
        ctx = contexto(con, hoy, hora, texto, mid)
    try:
        crudo, segundos = estimador._preguntar(SISTEMA, ESQUEMA, json.dumps(ctx, ensure_ascii=False), None,
                                               tope=config.tope_asistente())
    except estimador.EstimacionFallida as exc:
        # Sin respuesta no se queda la pregunta: el texto sigue en el teléfono
        # y se puede volver a enviar.
        with db.conexion() as con:
            con.execute("DELETE FROM asistente_mensajes WHERE id = ?", (mid,))
        raise HTTPException(502, f"No pude contestar: {exc}")
    with db.conexion() as con:
        propuestas = validar(con, crudo.get("propuestas"), hoy)
        respuesta = str(crudo.get("respuesta") or "").strip()[:4000] or (
            "Te dejo esto abajo." if propuestas else "No sé qué contestarte a eso. ¿Me lo dices de otra forma?")
        rid = _id_de_respuesta(mid)
        con.execute("INSERT OR IGNORE INTO asistente_mensajes (id, rol, texto, propuestas, responde_a, creada) "
                    "VALUES (?, 'claude', ?, ?, ?, ?)",
                    (rid, respuesta, json.dumps(propuestas, ensure_ascii=False), mid, db.ahora()))
        pregunta = con.execute("SELECT * FROM asistente_mensajes WHERE id = ?", (mid,)).fetchone()
        salida = con.execute("SELECT * FROM asistente_mensajes WHERE id = ?", (rid,)).fetchone()
    return {"pregunta": _salida(pregunta), "respuesta": _salida(salida), "segundos": round(segundos, 1)}


@router.get("/api/asistente/mensajes")
def api_historial():
    with db.conexion() as con:
        return ultimos(con, 200)


@router.put("/api/asistente/mensajes/{mid}/propuestas/{indice}")
def api_marcar(mid: str, indice: int, datos: str = Form("{}")):
    """Apuntar que una propuesta se aplicó o se descartó. Lo que cambia de
    verdad ya lo hizo el teléfono por su endpoint; esto sólo lo recuerda.
    Idempotente, y lo aplicado se queda aplicado."""
    mid = id_de(mid)
    estado = datos_de(datos).get("estado")
    if estado not in ("aplicada", "descartada"):
        raise HTTPException(400, "estado no válido")
    with db.conexion() as con:
        f = con.execute("SELECT * FROM asistente_mensajes WHERE id = ? AND rol = 'claude'", (mid,)).fetchone()
        if not f:
            raise HTTPException(404, "ese mensaje ya no existe")
        m = _salida(f)
        if not 0 <= indice < len(m["propuestas"]):
            raise HTTPException(404, "esa propuesta no existe")
        p = m["propuestas"][indice]
        if p.get("estado") != "aplicada":
            p["estado"] = estado
            con.execute("UPDATE asistente_mensajes SET propuestas = ? WHERE id = ?",
                        (json.dumps(m["propuestas"], ensure_ascii=False), mid))
        return m
