"""El gimnasio: catálogo de máquinas, series registradas, historial y marcas.

Una fila de `series` es una serie (un set): peso × repeticiones en una máquina,
un día. La «sesión» no es una tabla: es lo registrado ese día. Así no hay que
abrirla ni cerrarla, que en el gimnasio son dos toques que nadie da.
"""

from __future__ import annotations

import math
import re
import unicodedata
import uuid

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from . import catalogo, db, estimador, fotos
from .entrada import datos_de as _datos
from .entrada import fecha as _fecha
from .entrada import foto_existente as _foto_existente
from .entrada import foto_subida as _foto_subida
from .entrada import id_de as _id
from .entrada import numero as _numero

router = APIRouter()

# En el cardio (caminadora, bici, elíptica) el «incremento» son minutos.
INCREMENTO_POR_UNIDAD = {"kg": 2.5, "lb": 5.0, "placa": 1.0, "corporal": 2.5, "cardio": 5.0}

# Compuesto: varias articulaciones y mucho peso (prensa, press, remo); pide
# más descanso para rendir en la serie siguiente. Aislamiento: una sola
# (curl, extensión). Lo usa el descanso sugerido del teléfono.
TIPOS = ("compuesto", "aislamiento")
MAX_CALENTAMIENTOS = 3

# «3-1-1»: bajada, pausa y subida, en segundos. Sólo tres cifras: es lo que el
# teléfono sabe explicar y sumar (el tiempo de una serie).
_TEMPO = re.compile(r"^(\d{1,2})-(\d{1,2})-(\d{1,2})$")


def leer_tempo(valor) -> str | None:
    """El ritmo limpio («3-1-1») o None si viene vacío. Lo que no tiene esa
    forma, o pide más de 20 s por fase, no es un ritmo: se rechaza."""
    texto = re.sub(r"\s+", "", str(valor or "")).replace("–", "-").replace("/", "-")
    if not texto:
        return None
    m = _TEMPO.match(texto)
    if not m or any(int(x) > 20 for x in m.groups()):
        raise ValueError(f"«{valor}» no es un ritmo como 3-1-1 (bajada-pausa-subida, en segundos)")
    return "-".join(str(int(x)) for x in m.groups())


def leer_tipo(valor) -> str | None:
    if valor in (None, ""):
        return None
    if valor not in TIPOS:
        raise ValueError("el tipo es compuesto o aislamiento")
    return valor


def leer_calentamientos(valor) -> int | None:
    if valor in (None, ""):
        return None
    n = _numero(valor, entero=True, tope=MAX_CALENTAMIENTOS)
    return n


# Cada foto es una llamada al modelo de hasta un minuto y medio: elegir sin
# querer el carrete entero no puede convertirse en una hora de espera.
MAX_FOTOS_LOTE = 10


def _numero_leido(valor, *, entero: bool = False, tope: float = 1000):
    """Lo que el modelo lee de una foto se propone, no se impone: un número
    raro («10-12», «80kg», negativo) se deja vacío para que lo ponga quien lo
    revisa, en vez de hacer fallar el alta de todo el lote."""
    if isinstance(valor, bool):
        return None
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(n) or n <= 0 or n > tope:
        return None
    return int(round(n)) if entero else n


# ── Leer una lista pegada ────────────────────────────────────────────────────
#
# Mucha gente ya tiene sus máquinas apuntadas en texto. Esto convierte esa lista
# en propuestas editables sin pasar por el modelo: es instantáneo, funciona sin
# red hacia fuera y hace siempre lo mismo con la misma entrada.

# Orden importa: lo específico primero («curl femoral» es pierna, no bíceps;
# «extensión de tríceps» es tríceps, no cuádriceps; «jalón al pecho» es espalda).
_PISTAS_DE_GRUPO: list[tuple[str, tuple[str, ...]]] = [
    # Antes que espalda y piernas: «remo ergómetro» no es un remo con polea y
    # «bicicleta» no es un ejercicio de pierna con peso.
    ("cardio", ("caminadora", "cinta de correr", "trotadora", "eliptica", "bici", "spinning", "escaladora",
                "escalera", "stair", "remadora", "ergometro", "correr", "trotar", "cardio", "airbike")),
    ("piernas", ("curl femoral", "femoral", "isquio")),
    ("tríceps", ("tricep", "fondos", "press frances", "copa", "patada de tricep")),
    ("glúteos", ("glute", "hip thrust", "puente de glut", "abductor", "patada de glut")),
    ("pantorrillas", ("pantorrilla", "gemelo", "chamorro", "calf")),
    ("piernas", ("prensa", "sentadilla", "squat", "hack", "cuadricep", "extension de pierna",
                 "extensiones de pierna", "pierna", "leg", "zancada", "desplante", "aductor", "bulgara")),
    ("espalda", ("jalon", "remo", "dominada", "pulldown", "pull down", "pullover", "espalda", "lat ",
                 "dorsal", "peso muerto", "hiperextension", "lumbar")),
    ("pecho", ("press banca", "banca", "pecho", "pec deck", "peck", "apertura", "cruce", "chest",
               "press inclinado", "press declinado", "mariposa", "contractor")),
    ("hombros", ("hombro", "militar", "lateral", "deltoid", "face pull", "pajaro", "press de hombro",
                 "arnold", "trapecio", "encogimiento")),
    ("bíceps", ("bicep", "curl", "martillo", "predicador", "scott")),
    ("core", ("abdominal", "abdomen", "crunch", "plancha", "core", "oblicuo", "rueda")),
    ("antebrazo", ("antebrazo", "muñeca", "muneca")),
]

_GRUPO_POR_PALABRA = {
    "pecho": "pecho", "espalda": "espalda", "pierna": "piernas", "piernas": "piernas",
    "gluteo": "glúteos", "gluteos": "glúteos", "hombro": "hombros", "hombros": "hombros",
    "bicep": "bíceps", "biceps": "bíceps", "tricep": "tríceps", "triceps": "tríceps",
    "core": "core", "abdomen": "core", "abdominales": "core", "pantorrilla": "pantorrillas",
    "pantorrillas": "pantorrillas", "antebrazo": "antebrazo", "brazo": "bíceps", "cardio": "cardio",
}


def _plano(texto: str) -> str:
    """Minúsculas y sin acentos, para comparar como escribe la gente con prisa."""
    sin = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in sin if not unicodedata.combining(c))


def adivinar_grupo(nombre: str) -> str:
    plano = f" {_plano(nombre)} "
    for grupo, pistas in _PISTAS_DE_GRUPO:
        if any(p in plano for p in pistas):
            return grupo
    return ""


def _grupo_de_palabra(texto: str) -> str:
    plano = _plano(texto).strip(" :.-")
    for palabra in re.split(r"\s+y\s+|[\s/,]+", plano):
        if palabra in _GRUPO_POR_PALABRA:
            return _GRUPO_POR_PALABRA[palabra]
    return ""


_SERIES_X_REPS = re.compile(r"(\d+)\s*[x×X*]\s*(\d+)")
_PESO = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|kgs|kilos?|lb|lbs|libras?)\b", re.I)
_PLACA = re.compile(r"\b(?:placa|pin|posici[oó]n)\s*(\d+)\b", re.I)
_VINETA = re.compile(r"^\s*(?:[-*•·]+|\d+[.)])\s*")
_PARENTESIS = re.compile(r"\(([^)]*)\)")
_MINUTOS = re.compile(r"\b(\d+)\s*(?:min|mins|minutos)\b\.?", re.I)


def leer_lista(texto: str) -> list[dict]:
    """Una propuesta por línea. Las líneas que acaban en «:» son títulos de
    sección («Día 1 - Pecho:») y, si nombran un grupo, se lo dan a las de abajo."""
    propuestas: list[dict] = []
    grupo_seccion = ""
    for cruda in (texto or "").splitlines():
        linea = _VINETA.sub("", cruda).strip()
        if not linea:
            continue
        if linea.endswith(":"):
            grupo_seccion = _grupo_de_palabra(linea.split("-")[-1]) or _grupo_de_palabra(linea)
            continue
        series = reps = None
        peso = None
        unidad = ""
        if m := _SERIES_X_REPS.search(linea):
            series, reps = int(m.group(1)), int(m.group(2))
            linea = linea[:m.start()] + " " + linea[m.end():]
        if m := _PESO.search(linea):
            peso = float(m.group(1).replace(",", "."))
            unidad = "lb" if m.group(2).lower().startswith(("lb", "libra")) else "kg"
            linea = linea[:m.start()] + " " + linea[m.end():]
        elif m := _PLACA.search(linea):
            peso = float(m.group(1))
            unidad = "placa"
            linea = linea[:m.start()] + " " + linea[m.end():]
        grupo = ""
        notas: list[str] = []
        if m := _MINUTOS.search(linea):
            # «Caminadora 20 min»: los minutos son lo que se hizo, no el nombre.
            notas.append(f"{m.group(1)} min")
            linea = linea[:m.start()] + " " + linea[m.end():]
        for contenido in _PARENTESIS.findall(linea):
            g = _grupo_de_palabra(contenido)
            if g and not grupo:
                grupo = g
            elif contenido.strip():
                notas.append(contenido.strip())
        linea = _PARENTESIS.sub(" ", linea)
        # «Remo - espalda» / «Remo: espalda»: el trozo final puede ser el grupo.
        partes = re.split(r"\s+[-–:]\s+|:\s*", linea, maxsplit=1)
        if len(partes) == 2:
            g = _grupo_de_palabra(partes[1])
            if g and not grupo:
                grupo = g
                linea = partes[0]
            elif partes[1].strip():
                notas.append(partes[1].strip())
                linea = partes[0]
        nombre = re.sub(r"\s{2,}", " ", linea).strip(" ,;-–")
        if not nombre:
            continue
        nombre = nombre[0].upper() + nombre[1:]
        # Lo escrito en la línea manda; luego lo que dice el nombre; el título
        # de sección sólo decide si el nombre no dice nada («Lunes - pierna:»
        # suele mezclar grupos).
        grupo = grupo or adivinar_grupo(nombre) or grupo_seccion
        propuestas.append({
            "nombre": nombre[:80],
            "grupo": grupo,
            "notas": "; ".join(notas)[:200],
            "unidad": unidad or ("cardio" if grupo == "cardio" else "kg"),
            "peso_inicial": peso,
            "reps_inicial": reps,
            "series_inicial": series,
        })
    return propuestas


# ── Máquinas ─────────────────────────────────────────────────────────────────

def _campos_maquina(d: dict, *, nueva: bool) -> dict:
    campos: dict = {}
    if nueva or "nombre" in d:
        nombre = str(d.get("nombre") or "").strip()[:80]
        if not nombre:
            raise HTTPException(400, "la máquina necesita un nombre")
        campos["nombre"] = nombre
    for clave in ("grupo", "notas"):
        if clave in d:
            campos[clave] = str(d.get(clave) or "").strip()[:200]
    if "unidad" in d:
        unidad = d.get("unidad") or "kg"
        if unidad not in INCREMENTO_POR_UNIDAD:
            raise HTTPException(400, "unidad no válida")
        campos["unidad"] = unidad
    if "incremento" in d:
        campos["incremento"] = _numero(d["incremento"]) or INCREMENTO_POR_UNIDAD[campos.get("unidad", "kg")]
    elif nueva:
        campos["incremento"] = INCREMENTO_POR_UNIDAD[campos.get("unidad", "kg")]
    for clave, entero in (("peso_inicial", False), ("reps_inicial", True),
                          ("series_inicial", True), ("descanso", True)):
        if clave in d:
            campos[clave] = _numero(d[clave], entero=entero)
    if "archivada" in d:
        campos["archivada"] = 1 if d["archivada"] else 0
    try:
        if "tempo" in d:
            campos["tempo"] = leer_tempo(d["tempo"])
        if "tipo" in d:
            campos["tipo"] = leer_tipo(d["tipo"])
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if "calentamientos" in d:
        campos["calentamientos"] = leer_calentamientos(d["calentamientos"])
    return campos


def crear_maquina(con, d: dict, foto: str | None = None) -> dict:
    mid = _id(d.get("id") or uuid.uuid4())
    existente = con.execute("SELECT * FROM maquinas WHERE id = ?", (mid,)).fetchone()
    if existente:
        return dict(existente)  # reenvío desde la cola: ya estaba
    del_catalogo: dict = {}
    if d.get("catalogo_id"):
        # Elegida del catálogo: sus datos y su imagen se copian; lo que mande
        # el teléfono (un nombre cambiado al elegirla) manda sobre ellos.
        del_catalogo = catalogo.campos_de_maquina(d["catalogo_id"])
        d = {**{k: v for k, v in del_catalogo.items() if k != "foto"}, **{k: v for k, v in d.items() if v}}
    campos = _campos_maquina(d, nueva=True)
    campos.update(id=mid, foto=foto or del_catalogo.get("foto") or _foto_existente(d.get("foto")),
                  creada=db.ahora(), actualizada=db.ahora())
    if del_catalogo:
        campos["catalogo_id"] = del_catalogo["catalogo_id"]
    columnas = ", ".join(campos)
    con.execute(f"INSERT INTO maquinas ({columnas}) VALUES ({', '.join('?' * len(campos))})",
                tuple(campos.values()))
    return dict(con.execute("SELECT * FROM maquinas WHERE id = ?", (mid,)).fetchone())


@router.post("/api/maquinas")
async def api_crear_maquina(datos: str = Form("{}"), foto: UploadFile | None = File(None)):
    d = _datos(datos)
    nombre_foto = await _foto_subida(foto)
    with db.conexion() as con:
        return crear_maquina(con, d, nombre_foto)


@router.put("/api/maquinas/{mid}")
async def api_editar_maquina(mid: str, datos: str = Form("{}"), foto: UploadFile | None = File(None)):
    mid = _id(mid)
    d = _datos(datos)
    campos = _campos_maquina(d, nueva=False)
    nombre_foto = await _foto_subida(foto)
    if nombre_foto:
        campos["foto"] = nombre_foto
    elif d.get("quitar_foto"):
        campos["foto"] = None
    with db.conexion() as con:
        if not con.execute("SELECT 1 FROM maquinas WHERE id = ?", (mid,)).fetchone():
            raise HTTPException(404, "esa máquina no existe")
        if campos:
            campos["actualizada"] = db.ahora()
            asignaciones = ", ".join(f"{c} = ?" for c in campos)
            con.execute(f"UPDATE maquinas SET {asignaciones} WHERE id = ?", (*campos.values(), mid))
        return dict(con.execute("SELECT * FROM maquinas WHERE id = ?", (mid,)).fetchone())


@router.post("/api/maquinas/lote/texto")
def api_leer_texto(datos: str = Form("{}")):
    return {"propuestas": leer_lista(_datos(datos).get("texto", ""))}


@router.post("/api/maquinas/lote/fotos")
async def api_leer_fotos(fotos_subidas: list[UploadFile] = File(..., alias="fotos")):
    """Cada foto se lee con el modelo: una máquina, o una lista escrita.

    Si el modelo falla con una foto, esa foto no se pierde: queda como una
    propuesta «Máquina N» con la foto puesta, para nombrarla a mano.
    """
    if len(fotos_subidas) > MAX_FOTOS_LOTE:
        raise HTTPException(400, f"Son {len(fotos_subidas)} fotos: elige {MAX_FOTOS_LOTE} como mucho "
                                 "y después el resto")
    propuestas: list[dict] = []
    avisos: list[str] = []
    segundos = 0.0
    for n, subida in enumerate(fotos_subidas, start=1):
        nombre_foto = await _foto_subida(subida)
        try:
            leido, s = estimador.leer_maquinas(fotos.ruta(nombre_foto))
            segundos += s
        except estimador.EstimacionFallida as exc:
            avisos.append(f"Foto {n}: {exc}")
            propuestas.append({"nombre": f"Máquina {n}", "grupo": "", "notas": "", "unidad": "kg",
                               "peso_inicial": None, "reps_inicial": None, "series_inicial": None,
                               "foto": nombre_foto})
            continue
        ejercicios = leido.get("ejercicios")
        ejercicios = [e for e in ejercicios if isinstance(e, dict)] if isinstance(ejercicios, list) else []
        if not ejercicios:
            avisos.append(f"Foto {n}: no vi ninguna máquina ni ejercicio")
        for e in ejercicios:
            grupo = e.get("grupo") if e.get("grupo") in estimador.GRUPOS else ""
            propuestas.append({
                "nombre": str(e.get("nombre") or "").strip()[:80] or f"Máquina {n}",
                "grupo": "" if grupo == "otro" else grupo,
                "notas": str(e.get("notas") or "").strip()[:200],
                "unidad": e.get("unidad") if e.get("unidad") in INCREMENTO_POR_UNIDAD else "kg",
                "peso_inicial": _numero_leido(e.get("peso")),
                "reps_inicial": _numero_leido(e.get("reps"), entero=True),
                "series_inicial": _numero_leido(e.get("series"), entero=True, tope=50),
                # La foto de una máquina se queda como su foto; la de una lista no.
                "foto": nombre_foto if leido.get("tipo") == "maquina" and len(ejercicios) == 1 else None,
            })
    return {"propuestas": propuestas, "avisos": avisos, "segundos": round(segundos, 1)}


@router.post("/api/maquinas/lote")
def api_crear_lote(datos: str = Form("{}")):
    lista = _datos(datos).get("maquinas") or []
    if not isinstance(lista, list) or not lista:
        raise HTTPException(400, "no hay máquinas que crear")
    with db.conexion() as con:
        creadas = [crear_maquina(con, d if isinstance(d, dict) else {}) for d in lista[:200]]
    return {"creadas": creadas}


# ── Series ───────────────────────────────────────────────────────────────────

@router.post("/api/series")
def api_crear_serie(datos: str = Form("{}")):
    d = _datos(datos)
    sid = _id(d.get("id"))
    with db.conexion() as con:
        existente = con.execute("SELECT * FROM series WHERE id = ?", (sid,)).fetchone()
        if existente:
            return dict(existente)
        mid = _id(d.get("maquina_id"))
        maquina = con.execute("SELECT unidad FROM maquinas WHERE id = ?", (mid,)).fetchone()
        if not maquina:
            raise HTTPException(409, "la máquina de esa serie no existe")
        if maquina["unidad"] == "cardio":
            peso, reps = 0.0, 0
            minutos, distancia, kcal = _cardio(d)
        else:
            peso = _numero(d.get("peso"), defecto=0.0)
            reps = _numero(d.get("reps"), entero=True)
            if not reps:
                raise HTTPException(400, "faltan las repeticiones")
            minutos = distancia = kcal = None
        # En el cardio no hay calentamiento que apartar: son minutos.
        calentamiento = 1 if d.get("calentamiento") and maquina["unidad"] != "cardio" else 0
        con.execute(
            "INSERT INTO series (id, maquina_id, fecha, hecha, peso, reps, notas, creada, minutos, distancia, kcal, "
            "calentamiento) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (sid, mid, _fecha(d.get("fecha")), str(d.get("hecha") or db.ahora())[:40],
             peso, reps, str(d.get("notas") or "")[:200], db.ahora(), minutos, distancia, kcal, calentamiento))
        return dict(con.execute("SELECT * FROM series WHERE id = ?", (sid,)).fetchone())


def _minutos(valor):
    minutos = _numero(valor, tope=1440)
    if not minutos:
        raise HTTPException(400, "faltan los minutos")
    return minutos


def _cardio(d: dict) -> tuple:
    """Minutos obligatorios; distancia (km) y calorías, si se apuntan."""
    return (_minutos(d.get("minutos")), _numero(d.get("distancia"), tope=1000) or None,
            _numero(d.get("kcal"), tope=10000) or None)


@router.put("/api/series/{sid}")
def api_editar_serie(sid: str, datos: str = Form("{}")):
    sid = _id(sid)
    d = _datos(datos)
    with db.conexion() as con:
        if not con.execute("SELECT 1 FROM series WHERE id = ?", (sid,)).fetchone():
            raise HTTPException(404, "esa serie ya no existe")
        if "peso" in d:
            con.execute("UPDATE series SET peso = ? WHERE id = ?", (_numero(d["peso"], defecto=0.0), sid))
        if "reps" in d:
            reps = _numero(d["reps"], entero=True)
            if not reps:
                raise HTTPException(400, "faltan las repeticiones")
            con.execute("UPDATE series SET reps = ? WHERE id = ?", (reps, sid))
        if "notas" in d:
            con.execute("UPDATE series SET notas = ? WHERE id = ?", (str(d["notas"] or "")[:200], sid))
        if "minutos" in d:
            con.execute("UPDATE series SET minutos = ? WHERE id = ?", (_minutos(d["minutos"]), sid))
        if "distancia" in d:
            con.execute("UPDATE series SET distancia = ? WHERE id = ?",
                        (_numero(d["distancia"], tope=1000) or None, sid))
        if "kcal" in d:
            con.execute("UPDATE series SET kcal = ? WHERE id = ?", (_numero(d["kcal"], tope=10000) or None, sid))
        if "calentamiento" in d:
            con.execute("UPDATE series SET calentamiento = ? WHERE id = ? AND minutos IS NULL",
                        (1 if d["calentamiento"] else 0, sid))
        return dict(con.execute("SELECT * FROM series WHERE id = ?", (sid,)).fetchone())


@router.delete("/api/series/{sid}")
def api_borrar_serie(sid: str):
    # Idempotente: borrar algo que ya no está es haber llegado al mismo sitio.
    with db.conexion() as con:
        con.execute("DELETE FROM series WHERE id = ?", (_id(sid),))
    return {"ok": True}


# ── Lo que el teléfono necesita para trabajar sin red ────────────────────────

def rm_estimado(peso: float, reps: int) -> float:
    """1RM por la fórmula de Epley. Con 1 repetición es el propio peso."""
    if reps <= 1:
        return float(peso)
    return peso * (1 + reps / 30)


def maquinas_con_contexto(con, hoy: str) -> list[dict]:
    """Cada máquina con lo de la última vez (antes de hoy) y sus marcas.

    Sin las series de calentamiento: «la última vez» es lo que se trabajó, y
    lo que se propone sale de ahí; 30 kg × 10 antes de 60 kg no es la marca
    de nadie."""
    maquinas = db.filas(con.execute(
        "SELECT * FROM maquinas WHERE archivada = 0 ORDER BY grupo, nombre COLLATE NOCASE"))
    ultimas = db.filas(con.execute(
        """SELECT s.maquina_id, s.fecha, s.peso, s.reps, s.minutos, s.distancia, s.kcal FROM series s
           JOIN (SELECT maquina_id, MAX(fecha) AS fecha FROM series WHERE fecha < ? AND calentamiento = 0
                 GROUP BY maquina_id) u ON u.maquina_id = s.maquina_id AND u.fecha = s.fecha
           WHERE s.calentamiento = 0
           ORDER BY s.hecha, s.creada""", (hoy,)))
    por_maquina: dict[str, dict] = {}
    for f in ultimas:
        u = por_maquina.setdefault(f["maquina_id"], {"fecha": f["fecha"], "series": []})
        s = {"peso": f["peso"], "reps": f["reps"]}
        if f["minutos"] is not None:
            s.update(minutos=f["minutos"], distancia=f["distancia"], kcal=f["kcal"])
        u["series"].append(s)
    marcas: dict[str, dict] = {}
    for f in db.filas(con.execute(
            "SELECT maquina_id, peso, reps, fecha, minutos, distancia FROM series WHERE fecha < ? AND calentamiento = 0",
            (hoy,))):
        m = marcas.setdefault(f["maquina_id"], {"peso_max": 0.0, "rm_max": 0.0, "sesiones": set(),
                                                "minutos_max": None, "distancia_max": None})
        m["peso_max"] = max(m["peso_max"], f["peso"])
        m["rm_max"] = max(m["rm_max"], rm_estimado(f["peso"], f["reps"]))
        m["sesiones"].add(f["fecha"])
        if f["minutos"] is not None:
            m["minutos_max"] = max(m["minutos_max"] or 0, f["minutos"])
            m["distancia_max"] = max(m["distancia_max"] or 0, f["distancia"] or 0) or None
    for maquina in maquinas:
        maquina["ultima"] = por_maquina.get(maquina["id"])
        m = marcas.get(maquina["id"])
        maquina["marca"] = ({"peso_max": m["peso_max"], "rm_max": round(m["rm_max"], 1),
                             "sesiones": len(m["sesiones"])} if m else None)
        if m and maquina["unidad"] == "cardio":
            maquina["marca"].update(minutos_max=m["minutos_max"], distancia_max=m["distancia_max"])
    return maquinas


def series_del_dia(con, fecha: str) -> list[dict]:
    return db.filas(con.execute(
        "SELECT * FROM series WHERE fecha = ? ORDER BY hecha, creada", (fecha,)))


@router.get("/api/maquinas/{mid}/historial")
def api_historial(mid: str):
    mid = _id(mid)
    with db.conexion() as con:
        maquina = con.execute("SELECT * FROM maquinas WHERE id = ?", (mid,)).fetchone()
        if not maquina:
            raise HTTPException(404, "esa máquina no existe")
        # El progreso es de las series de trabajo: el calentamiento no entra.
        series = db.filas(con.execute(
            "SELECT id, fecha, hecha, peso, reps, minutos, distancia, kcal FROM series "
            "WHERE maquina_id = ? AND calentamiento = 0 ORDER BY fecha, hecha", (mid,)))
    return historial(dict(maquina), series)


def historial(maquina: dict, series: list[dict]) -> dict:
    """Sesiones, puntos para la gráfica (uno por día) y marcas personales."""
    sesiones: dict[str, list[dict]] = {}
    for s in series:
        sesiones.setdefault(s["fecha"], []).append(s)
    puntos = []
    for fecha, lista in sesiones.items():
        puntos.append({
            "fecha": fecha,
            "peso_max": max(s["peso"] for s in lista),
            "rm": round(max(rm_estimado(s["peso"], s["reps"]) for s in lista), 1),
            "volumen": round(sum(s["peso"] * s["reps"] for s in lista), 1),
            "reps": sum(s["reps"] for s in lista),
            "series": len(lista),
            "minutos": round(sum(s.get("minutos") or 0 for s in lista), 1),
            "distancia": round(sum(s.get("distancia") or 0 for s in lista), 2),
        })
    marcas: dict = {}
    if series and maquina.get("unidad") == "cardio":
        mas_tiempo = max(puntos, key=lambda p: p["minutos"])
        mas_lejos = max(puntos, key=lambda p: p["distancia"])
        marcas = {"minutos": {"valor": mas_tiempo["minutos"], "fecha": mas_tiempo["fecha"]},
                  "distancia": {"valor": mas_lejos["distancia"], "fecha": mas_lejos["fecha"]}}
    elif series:
        pesada = max(series, key=lambda s: (s["peso"], s["reps"]))
        mejor_rm = max(series, key=lambda s: rm_estimado(s["peso"], s["reps"]))
        mas_reps = max(series, key=lambda s: (s["reps"], s["peso"]))
        mas_volumen = max(puntos, key=lambda p: p["volumen"])
        marcas = {
            "peso_max": {"peso": pesada["peso"], "reps": pesada["reps"], "fecha": pesada["fecha"]},
            "rm": {"valor": round(rm_estimado(mejor_rm["peso"], mejor_rm["reps"]), 1),
                   "peso": mejor_rm["peso"], "reps": mejor_rm["reps"], "fecha": mejor_rm["fecha"]},
            "reps_max": {"peso": mas_reps["peso"], "reps": mas_reps["reps"], "fecha": mas_reps["fecha"]},
            "volumen": {"valor": mas_volumen["volumen"], "fecha": mas_volumen["fecha"]},
        }
    return {
        "maquina": maquina,
        "sesiones": [{"fecha": f, "series": lista} for f, lista in sorted(sesiones.items(), reverse=True)],
        "puntos": puntos,
        "marcas": marcas,
    }
