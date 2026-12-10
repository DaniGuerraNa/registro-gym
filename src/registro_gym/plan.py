"""El plan de alimentación de su nutriólogo: subirlo, seguirlo y preguntar qué toca.

🔴 La app no genera planes ni los cambia. Lo que hace:

1. **Leer** (`/api/planes/leer`): se sube el plan —PDF, foto o texto pegado—, el
   original se guarda tal cual en `planes/pendientes/` y el modelo lo transcribe a tiempos
   de comida por día con sus opciones, con las palabras del plan. Las calorías
   de una opción son las del plan si las escribe; si no, las estima el modelo y
   se marcan como estimadas. No se guarda nada más: vuelve al teléfono para
   revisarlo, como una estimación de comida.
2. **Guardar** (`POST /api/planes`, por la cola): lo revisado, con su id del
   teléfono, y su original pasa a `planes/`. Pasa a ser el plan que se sigue;
   los anteriores se quedan.

   🔴 El original es un dato de salud: si no se confirma, no se queda. Se
   borra al descartar lo leído (`DELETE /api/planes/leidos/<archivo>`), si
   leer falla, y si alguien lo olvida, al día (`barrer_leidos`). Borrar un plan
   borra su original, salvo que otro plan lo comparta.
3. **Seguir**: el teléfono enseña lo que toca hoy y, con un toque en una
   opción, la registra como una comida normal con `plan_comida_id` y
   `plan_opcion_id` (`comida.py`). Al final del día, cuánto se apartó: lo
   calcula el teléfono (`Nucleo.seguimientoPlan`), también sin red.
4. **Qué como** (`/api/plan/que-como`): el modelo elige entre las opciones de
   hoy por su id; el servidor descarta cualquier id que no sea de una opción de
   hoy, y si no queda ninguna, no contesta nada inventado. Lo garantizado son
   los ids; su explicación es texto de Claude, atado sólo por el prompt (sin
   opciones, la pone el servidor), y la app la enseña como suya.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from datetime import date

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from . import config, db, estimador, fotos
from .entrada import datos_de, fecha, id_de, numero

router = APIRouter()

MOMENTOS = ("desayuno", "comida", "cena", "snack")
MACROS = ("proteina", "carbohidratos", "grasa")
TOPE_ARCHIVO = 15 * 1024 * 1024
TOPE_TEXTO = 20000
TOPE_COMIDAS = 40
TOPE_OPCIONES = 8
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


# ── El original ──────────────────────────────────────────────────────────────

def _tipo(datos: bytes) -> str | None:
    if datos.startswith(b"%PDF-"):
        return "pdf"
    return fotos.tipo_de(datos)


#: Cuánto espera lo leído sin confirmar antes de barrerse.
OLVIDO_S = 24 * 3600


def guardar_original(datos: bytes, extension: str) -> str:
    """En `pendientes/`, con su huella por nombre, como las fotos: subirlo dos
    veces no lo duplica."""
    nombre = f"{hashlib.sha256(datos).hexdigest()[:32]}.{extension}"
    destino = config.carpeta_planes_leidos() / nombre
    if not destino.exists():
        temporal = destino.with_suffix(".tmp")
        temporal.write_bytes(datos)
        temporal.replace(destino)
    return nombre


def _nombre_valido(nombre: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{32}\.(pdf|jpg|png|webp|txt)", nombre or ""):
        raise HTTPException(400, "ese original no es válido")
    return nombre


def barrer_leidos(ahora: float | None = None) -> None:
    """Lo leído que nadie confirmó ni descartó (el teléfono se cerró a medias)
    no se queda más de `OLVIDO_S`."""
    ahora = time.time() if ahora is None else ahora
    for f in config.carpeta_planes_leidos().iterdir():
        try:
            if ahora - f.stat().st_mtime > OLVIDO_S:
                f.unlink()
        except OSError:
            pass


def _confirmar_original(nombre: str) -> str | None:
    """Lo leído pasa a `planes/`. Si ya no está (se barrió o se descartó antes de
    que llegara desde la cola), el plan se guarda sin original: apartarlo
    perdería lo que se revisó."""
    nombre = _nombre_valido(nombre)
    destino = config.carpeta_planes() / nombre
    leido = config.carpeta_planes_leidos() / nombre
    if leido.exists():
        leido.replace(destino)
    return nombre if destino.exists() else None


def _ruta_original(nombre: str):
    ruta = config.carpeta_planes() / _nombre_valido(nombre)
    if not ruta.exists():
        raise HTTPException(400, "ese original no existe")
    return ruta


# ── Leer ─────────────────────────────────────────────────────────────────────

def _num(v, tope: float = 5000) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return 0.0
    return round(min(max(n, 0.0), tope), 1)


def normalizar(d: dict) -> dict:
    """Lo que devuelve el modelo, dentro de la forma y los topes. Nada se completa:
    un tiempo sin opciones o con días raros se queda fuera, no se adivina."""
    comidas = []
    for c in (d.get("comidas") or [])[:TOPE_COMIDAS]:
        if not isinstance(c, dict):
            continue
        dias = sorted({int(x) for x in c.get("dias") or [] if isinstance(x, int) and 0 <= x <= 6}) or list(range(7))
        opciones = []
        for o in (c.get("opciones") or [])[:TOPE_OPCIONES]:
            if not isinstance(o, dict) or not str(o.get("texto") or "").strip():
                continue
            opciones.append({"texto": str(o["texto"]).strip()[:500], "kcal": round(_num(o.get("kcal"))),
                             **{m: _num(o.get(m), 1000) for m in MACROS}, "del_plan": bool(o.get("del_plan"))})
        if not opciones:
            continue
        comidas.append({"titulo": str(c.get("titulo") or "").strip()[:80] or "Comida",
                        "momento": c.get("momento") if c.get("momento") in MOMENTOS else "snack",
                        "dias": dias, "opciones": opciones})
    objetivos = d.get("objetivos") if isinstance(d.get("objetivos"), dict) else {}
    return {
        "nombre": str(d.get("nombre") or "").strip()[:80] or "Plan de alimentación",
        "comidas": comidas,
        "objetivos": {k: (round(_num(objetivos.get(k), 10000)) if objetivos.get(k) not in (None, "") else None)
                      for k in ("kcal", *MACROS)},
        "notas": str(d.get("notas") or "").strip()[:1500],
        "aviso": str(d.get("aviso") or "").strip()[:300],
    }


@router.post("/api/planes/leer")
async def api_leer(datos: str = Form("{}"), archivo: UploadFile | None = File(None)):
    d = datos_de(datos)
    texto = str(d.get("texto") or "").strip()[:TOPE_TEXTO]
    imagen = documento = None
    barrer_leidos()
    if archivo is not None:
        contenido = await archivo.read(TOPE_ARCHIVO + 1)
        if len(contenido) > TOPE_ARCHIVO:
            raise HTTPException(400, "el archivo pasa de 15 MB")
        tipo = _tipo(contenido)
        if tipo is None:
            raise HTTPException(400, "eso no parece un PDF ni una foto (JPEG, PNG o WebP)")
        nombre = guardar_original(contenido, tipo)
        if tipo == "pdf":
            documento = config.carpeta_planes_leidos() / nombre
        else:
            imagen = config.carpeta_planes_leidos() / nombre
    elif texto:
        nombre = guardar_original(texto.encode("utf-8"), "txt")
    else:
        raise HTTPException(400, "sube el plan (PDF o foto) o pega su texto")
    try:
        leido, segundos = estimador.leer_plan(texto="" if archivo is not None else texto,
                                              imagen=imagen, documento=documento)
    except estimador.EstimacionFallida as exc:
        (config.carpeta_planes_leidos() / nombre).unlink(missing_ok=True)
        raise HTTPException(502, f"No pude leer el plan: {exc}")
    return {**normalizar(leido), "archivo": nombre, "segundos": round(segundos, 1)}


# ── Guardar, activar, borrar ─────────────────────────────────────────────────

def _comidas_validas(lista) -> list[dict]:
    if not isinstance(lista, list) or not lista:
        raise HTTPException(400, "el plan no trae ningún tiempo de comida")
    salida = []
    for c in lista[:TOPE_COMIDAS]:
        if not isinstance(c, dict) or c.get("momento") not in MOMENTOS:
            raise HTTPException(400, "un tiempo de comida del plan no es válido")
        dias = c.get("dias")
        if not isinstance(dias, list) or not dias or any(not isinstance(x, int) or not 0 <= x <= 6 for x in dias):
            raise HTTPException(400, "los días de un tiempo de comida no son válidos")
        opciones = []
        for o in (c.get("opciones") or [])[:TOPE_OPCIONES]:
            if not isinstance(o, dict) or not str(o.get("texto") or "").strip():
                raise HTTPException(400, "una opción del plan no tiene texto")
            opciones.append({"id": id_de(o["id"]) if o.get("id") else str(uuid.uuid4()),
                             "texto": str(o["texto"]).strip()[:500],
                             "kcal": numero(o.get("kcal"), defecto=0.0, tope=5000),
                             **{m: numero(o.get(m), defecto=0.0, tope=1000) for m in MACROS},
                             "del_plan": 1 if o.get("del_plan") else 0})
        if not opciones:
            raise HTTPException(400, "un tiempo de comida del plan no tiene opciones")
        # Los ids los pone el teléfono, como todo: así lo guardado sin red ya
        # se puede marcar como comido antes de llegar aquí.
        salida.append({"id": id_de(c["id"]) if c.get("id") else str(uuid.uuid4()),
                       "titulo": str(c.get("titulo") or "").strip()[:80] or "Comida", "momento": c["momento"],
                       "dias": sorted(set(dias)), "opciones": opciones})
    return salida


@router.post("/api/planes")
def api_crear(datos: str = Form("{}")):
    d = datos_de(datos)
    pid = id_de(d.get("id"))
    with db.conexion() as con:
        if con.execute("SELECT 1 FROM planes WHERE id = ?", (pid,)).fetchone():
            return plan_completo(con, pid)  # reenvío desde la cola: ya estaba
    comidas = _comidas_validas(d.get("comidas"))
    archivo = _confirmar_original(str(d["archivo"])) if d.get("archivo") else None
    objetivos = d.get("objetivos") if isinstance(d.get("objetivos"), dict) else {}
    ahora = db.ahora()
    with db.conexion() as con:
        # El nuevo pasa a ser el que se sigue: subir un plan es empezar a seguirlo.
        con.execute("UPDATE planes SET activo = 0 WHERE activo = 1")
        con.execute(
            "INSERT INTO planes (id, nombre, archivo, notas, objetivo_kcal, objetivo_proteina, "
            "objetivo_carbohidratos, objetivo_grasa, activo, creado, actualizado) VALUES (?,?,?,?,?,?,?,?,1,?,?)",
            (pid, str(d.get("nombre") or "").strip()[:80] or "Plan de alimentación", archivo or None,
             str(d.get("notas") or "").strip()[:1500],
             *(numero(objetivos.get(k), tope=10000) for k in ("kcal", *MACROS)), ahora, ahora))
        for i, c in enumerate(comidas):
            cid = c["id"]
            con.execute("INSERT INTO plan_comidas (id, plan_id, titulo, momento, dias, orden) VALUES (?,?,?,?,?,?)",
                        (cid, pid, c["titulo"], c["momento"], json.dumps(c["dias"]), i))
            for j, o in enumerate(c["opciones"]):
                con.execute("INSERT INTO plan_opciones (id, plan_comida_id, texto, kcal, proteina, carbohidratos, "
                            "grasa, del_plan, orden) VALUES (?,?,?,?,?,?,?,?,?)",
                            (o["id"], cid, o["texto"], o["kcal"], o["proteina"], o["carbohidratos"],
                             o["grasa"], o["del_plan"], j))
        return plan_completo(con, pid)


@router.put("/api/planes/{pid}")
def api_editar(pid: str, datos: str = Form("{}")):
    """Sólo qué plan se sigue y su nombre: lo que dice el plan no se edita aquí."""
    pid = id_de(pid)
    d = datos_de(datos)
    with db.conexion() as con:
        if not con.execute("SELECT 1 FROM planes WHERE id = ?", (pid,)).fetchone():
            raise HTTPException(404, "ese plan ya no existe")
        if "activo" in d:
            con.execute("UPDATE planes SET activo = 0 WHERE activo = 1")
            con.execute("UPDATE planes SET activo = ?, actualizado = ? WHERE id = ?",
                        (1 if d["activo"] else 0, db.ahora(), pid))
        if str(d.get("nombre") or "").strip():
            con.execute("UPDATE planes SET nombre = ?, actualizado = ? WHERE id = ?",
                        (str(d["nombre"]).strip()[:80], db.ahora(), pid))
        return plan_completo(con, pid)


@router.delete("/api/planes/{pid}")
def api_borrar(pid: str):
    """Borra el plan, sus tiempos y su original (salvo que otro plan lo
    comparta); lo ya comido con él se queda (es lo que pasó)."""
    pid = id_de(pid)
    with db.conexion() as con:
        f = con.execute("SELECT archivo FROM planes WHERE id = ?", (pid,)).fetchone()
        con.execute("DELETE FROM planes WHERE id = ?", (pid,))
        archivo = f["archivo"] if f else None
        compartido = archivo and con.execute("SELECT 1 FROM planes WHERE archivo = ?", (archivo,)).fetchone()
    if archivo and not compartido:
        (config.carpeta_planes() / _nombre_valido(archivo)).unlink(missing_ok=True)
    return {"ok": True}


@router.delete("/api/planes/leidos/{archivo}")
def api_descartar(archivo: str):
    """Lo leído que no se confirma: su original se borra. Sólo de
    `pendientes/`: nunca el de un plan confirmado. Idempotente (la cola)."""
    (config.carpeta_planes_leidos() / _nombre_valido(archivo)).unlink(missing_ok=True)
    return {"ok": True}


@router.get("/api/planes/{pid}/original")
def api_original(pid: str):
    with db.conexion() as con:
        f = con.execute("SELECT archivo FROM planes WHERE id = ?", (id_de(pid),)).fetchone()
    if not f or not f["archivo"]:
        raise HTTPException(404, "ese plan no tiene original")
    ruta = _ruta_original(f["archivo"])
    tipos = {"pdf": "application/pdf", "txt": "text/plain; charset=utf-8", "jpg": "image/jpeg",
             "png": "image/png", "webp": "image/webp"}
    return FileResponse(ruta, media_type=tipos[ruta.suffix.lstrip(".")])


# ── Lo que el teléfono guarda ────────────────────────────────────────────────

def plan_completo(con, pid: str) -> dict | None:
    p = con.execute("SELECT * FROM planes WHERE id = ?", (pid,)).fetchone()
    if not p:
        return None
    plan = dict(p)
    comidas = db.filas(con.execute("SELECT * FROM plan_comidas WHERE plan_id = ? ORDER BY orden", (pid,)))
    for c in comidas:
        c["dias"] = json.loads(c["dias"])
        c["opciones"] = db.filas(con.execute(
            "SELECT * FROM plan_opciones WHERE plan_comida_id = ? ORDER BY orden", (c["id"],)))
    plan["comidas"] = comidas
    return plan


def activo(con) -> dict | None:
    f = con.execute("SELECT id FROM planes WHERE activo = 1 LIMIT 1").fetchone()
    return plan_completo(con, f["id"]) if f else None


def todos(con) -> list[dict]:
    return db.filas(con.execute("SELECT id, nombre, activo, creado FROM planes ORDER BY creado DESC"))


def opcion_de_hoy(con, plan_comida_id, plan_opcion_id) -> None:
    """Que lo comido «del plan» apunte a una opción que existe y es de ese tiempo."""
    if not plan_comida_id and not plan_opcion_id:
        return
    f = con.execute("SELECT 1 FROM plan_opciones WHERE id = ? AND plan_comida_id = ?",
                    (str(plan_opcion_id or ""), str(plan_comida_id or ""))).fetchone()
    if not f:
        raise HTTPException(409, "esa opción no es del plan (¿lo cambiaste?)")


# ── Qué como ─────────────────────────────────────────────────────────────────

def dia_semana(dia: str) -> int:
    return date.fromisoformat(dia).weekday()


@router.post("/api/plan/que-como")
def api_que_como(datos: str = Form("{}")):
    from . import comida as _comida
    d = datos_de(datos)
    hoy = fecha(d.get("fecha"))
    hora = str(d.get("hora") or "")[:5]
    with db.conexion() as con:
        plan = activo(con)
        if not plan:
            raise HTTPException(409, "no hay un plan que seguir: súbelo primero")
        comidas_hoy = _comida.comidas_del_dia(con, hoy)
    wd = dia_semana(hoy)
    tiempos = [c for c in plan["comidas"] if wd in c["dias"]]
    if not tiempos:
        raise HTTPException(409, f"tu plan no tiene nada para los {DIAS[wd]}")
    validas = {o["id"]: (c, o) for c in tiempos for o in c["opciones"]}
    hechos = {c.get("plan_comida_id") for c in comidas_hoy if c.get("plan_comida_id")}
    contexto = {
        "hora": hora, "dia": DIAS[wd],
        "plan_de_hoy": [{"tiempo": c["titulo"], "momento": c["momento"], "ya_comido": c["id"] in hechos,
                         "opciones": [{"id": o["id"], "texto": o["texto"], "kcal": o["kcal"],
                                       **{m: o[m] for m in MACROS}} for o in c["opciones"]]} for c in tiempos],
        "comido_hoy": [{"que": c["descripcion"], "kcal": c.get("kcal"), **{m: c.get(m) for m in MACROS}}
                       for c in comidas_hoy],
        "objetivos_del_plan": {k: plan.get(f"objetivo_{k}") for k in ("kcal", *MACROS)},
    }
    try:
        r, segundos = estimador.que_comer(contexto)
    except estimador.EstimacionFallida as exc:
        raise HTTPException(502, f"No pude preguntar: {exc}")
    # 🔴 Sólo opciones de hoy: un id que no lo sea (inventado, de otro día, de
    # otro plan) se descarta, y si no queda ninguno no se contesta nada.
    elegidas = [i for i in dict.fromkeys(str(x) for x in (r.get("opciones") or [])) if i in validas]
    if not elegidas and r.get("opciones"):
        raise HTTPException(502, "No pude preguntar: la respuesta no eran opciones de tu plan")
    # La explicación es texto de Claude: el prompt la ata a las opciones
    # elegidas, pero no se puede validar como los ids. Sin opciones no hay nada
    # que explique, y lo que dijera podría ser comida fuera del plan: la pone
    # el servidor.
    explicacion = (str(r.get("explicacion") or "").strip()[:400] if elegidas
                   else "Hoy ya no te queda nada de tu plan.")
    return {"opciones": [{"id": i, "plan_comida_id": validas[i][0]["id"], "tiempo": validas[i][0]["titulo"],
                          "texto": validas[i][1]["texto"]} for i in elegidas],
            "explicacion": explicacion, "segundos": round(segundos, 1)}
