"""La comida: registrar lo que se come, estimar calorías y macros, repetir.

La estimación nunca se guarda sola: vuelve al teléfono, se corrige si hace
falta y sólo entonces se guarda. Un número del modelo que nadie miró no vale
más que ninguno, y en comida casera el margen es grande: por eso se guarda el
rango además del total.
"""

from __future__ import annotations

import json
import unicodedata

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from . import db, estimador, fotos
from .entrada import datos_de, fecha, foto_existente, foto_subida, id_de, numero

router = APIRouter()

MOMENTOS = ("desayuno", "comida", "cena", "snack")
ESTADOS = ("estimada", "manual", "pendiente")
MACROS = ("proteina", "carbohidratos", "grasa")


@router.post("/api/comidas/estimar")
async def api_estimar(datos: str = Form("{}"), foto: UploadFile | None = File(None)):
    """Estima sin guardar. La foto sí se guarda ya, para no subirla dos veces:
    la comida que se guarde después la referencia por su nombre."""
    d = datos_de(datos)
    nombre_foto = await foto_subida(foto) or foto_existente(d.get("foto"))
    try:
        resultado = estimador.estimar_comida(str(d.get("texto") or "")[:1000],
                                             fotos.ruta(nombre_foto) if nombre_foto else None)
    except estimador.EstimacionFallida as exc:
        # 502 y el motivo en castellano: el teléfono lo enseña tal cual y ofrece
        # guardar sin estimar o poner las calorías a mano.
        raise HTTPException(502, f"No pude estimar: {exc}")
    resultado["foto"] = nombre_foto
    return resultado


def _detalle(valor) -> str:
    """Los ingredientes de una comida, como se comieron.

    `cantidad` es el texto que se enseña («3 piezas»). Lo que viene de un
    platillo lleva además la cantidad en número (`num`), su `unidad` y su
    margen (`kcal_min`, `kcal_max`): es lo que deja convertir esa comida otra
    vez en un platillo sin adivinar nada. Un complemento añadido lleva además
    `complemento_id` y la hora en que se añadió (`hecha`).
    """
    if not isinstance(valor, list):
        return "[]"
    limpio = []
    for it in valor[:40]:
        if not isinstance(it, dict):
            continue
        d = {
            "nombre": str(it.get("nombre") or "")[:80],
            "cantidad": str(it.get("cantidad") or "")[:40],
            "kcal": numero(it.get("kcal"), defecto=0.0),
            **{m: numero(it.get(m), defecto=0.0, tope=2000) for m in MACROS},
        }
        if it.get("num") not in (None, ""):
            d["num"] = numero(it.get("num"))
            d["unidad"] = str(it.get("unidad") or "")[:20]
        for clave in ("kcal_min", "kcal_max"):
            if it.get(clave) not in (None, ""):
                d[clave] = numero(it.get(clave))
        # Un complemento añadido (complementos.py): de cuál salió y cuándo se
        # añadió, que puede ser horas después de la comida.
        if it.get("complemento_id"):
            d["complemento_id"] = id_de(it["complemento_id"])
            if it.get("hecha"):
                d["hecha"] = str(it["hecha"])[:40]
        limpio.append(d)
    return json.dumps(limpio, ensure_ascii=False)


def _campos(d: dict, *, nueva: bool) -> dict:
    campos: dict = {}
    if nueva or "fecha" in d:
        campos["fecha"] = fecha(d.get("fecha"))
    if nueva:
        campos["hecha"] = str(d.get("hecha") or db.ahora())[:40]
    if "momento" in d or nueva:
        momento = d.get("momento") or ""
        if momento and momento not in MOMENTOS:
            raise HTTPException(400, "momento no válido")
        campos["momento"] = momento
    if "descripcion" in d or nueva:
        campos["descripcion"] = str(d.get("descripcion") or "").strip()[:500]
    if "estado" in d or nueva:
        estado = d.get("estado") or "estimada"
        if estado not in ESTADOS:
            raise HTTPException(400, "estado no válido")
        campos["estado"] = estado
    for clave in ("kcal", "kcal_min", "kcal_max", *MACROS):
        if clave in d:
            campos[clave] = numero(d[clave], tope=20000)
    if "detalle" in d:
        campos["detalle"] = _detalle(d["detalle"])
    if "supuestos" in d:
        campos["supuestos"] = str(d.get("supuestos") or "")[:400]
    if d.get("platillo_id"):
        campos["platillo_id"] = id_de(d["platillo_id"])
    if d.get("plan_opcion_id") or d.get("plan_comida_id"):
        # Lo comido de una opción del plan del nutriólogo (plan.py); que exista
        # se comprueba al guardar, dentro de la misma transacción.
        campos["plan_comida_id"] = id_de(d.get("plan_comida_id"))
        campos["plan_opcion_id"] = id_de(d.get("plan_opcion_id"))
    if "foto" in d and d["foto"]:
        campos["foto"] = foto_existente(d["foto"])
    elif d.get("quitar_foto"):
        campos["foto"] = None
    return campos


def _fila(con, cid: str) -> dict | None:
    f = con.execute("SELECT * FROM comidas WHERE id = ?", (cid,)).fetchone()
    return _salida(dict(f)) if f else None


def _salida(f: dict) -> dict:
    try:
        f["detalle"] = json.loads(f.get("detalle") or "[]")
    except ValueError:
        f["detalle"] = []
    return f


@router.post("/api/comidas")
async def api_crear(datos: str = Form("{}"), foto: UploadFile | None = File(None)):
    d = datos_de(datos)
    cid = id_de(d.get("id"))
    with db.conexion() as con:
        existente = _fila(con, cid)
        if existente:
            return existente  # reenvío desde la cola: ya estaba
    campos = _campos(d, nueva=True)
    nombre_foto = await foto_subida(foto)
    if nombre_foto:
        campos["foto"] = nombre_foto
    if campos["estado"] != "pendiente" and campos.get("kcal") is None:
        raise HTTPException(400, "faltan las calorías (o guárdala como pendiente de estimar)")
    campos.update(id=cid, creada=db.ahora(), actualizada=db.ahora())
    with db.conexion() as con:
        if "plan_opcion_id" in campos:
            from . import plan
            plan.opcion_de_hoy(con, campos["plan_comida_id"], campos["plan_opcion_id"])
        con.execute(f"INSERT OR IGNORE INTO comidas ({', '.join(campos)}) "
                    f"VALUES ({', '.join('?' * len(campos))})", tuple(campos.values()))
        return _fila(con, cid)


@router.put("/api/comidas/{cid}")
async def api_editar(cid: str, datos: str = Form("{}"), foto: UploadFile | None = File(None)):
    cid = id_de(cid)
    campos = _campos(datos_de(datos), nueva=False)
    nombre_foto = await foto_subida(foto)
    if nombre_foto:
        campos["foto"] = nombre_foto
    with db.conexion() as con:
        if not con.execute("SELECT 1 FROM comidas WHERE id = ?", (cid,)).fetchone():
            raise HTTPException(404, "esa comida ya no existe")
        if campos:
            campos["actualizada"] = db.ahora()
            con.execute(f"UPDATE comidas SET {', '.join(f'{c} = ?' for c in campos)} WHERE id = ?",
                        (*campos.values(), cid))
        return _fila(con, cid)


@router.delete("/api/comidas/{cid}")
def api_borrar(cid: str):
    with db.conexion() as con:
        con.execute("DELETE FROM comidas WHERE id = ?", (id_de(cid),))
    return {"ok": True}


def comidas_del_dia(con, dia: str) -> list[dict]:
    return [_salida(f) for f in db.filas(con.execute(
        "SELECT * FROM comidas WHERE fecha = ? ORDER BY hecha, creada", (dia,)))]


def totales(comidas: list[dict]) -> dict:
    """Suma del día. Las pendientes de estimar no suman, pero se cuentan: un
    total que calla que le faltan dos comidas engaña."""
    contadas = [c for c in comidas if c.get("kcal") is not None]
    t = {"kcal": round(sum(c["kcal"] for c in contadas)),
         "kcal_min": round(sum(c.get("kcal_min") or c["kcal"] for c in contadas)),
         "kcal_max": round(sum(c.get("kcal_max") or c["kcal"] for c in contadas)),
         "pendientes": len(comidas) - len(contadas)}
    for m in MACROS:
        t[m] = round(sum(c.get(m) or 0 for c in contadas), 1)
    return t


def _clave(texto: str) -> str:
    sin = unicodedata.normalize("NFKD", (texto or "").lower().strip())
    return " ".join("".join(c for c in sin if not unicodedata.combining(c)).split())


def frecuentes(con, hoy: str, limite: int = 8) -> list[dict]:
    """Lo que más se repite en los 90 días anteriores, para registrarlo de un toque.

    Lo de hoy no cuenta: se acaba de registrar, y ofrecer repetir lo que uno
    comió hace una hora empuja hacia abajo lo que sí se repite. Se agrupa por la descripción (sin mayúsculas ni acentos) y se ofrece la
    versión más reciente de cada una: si la última vez se corrigieron las
    calorías, se repite la corrección.
    """
    # Lo que salió de un platillo que sigue existiendo ya está arriba, a un
    # toque: repetirlo aquí sólo empujaría hacia abajo lo demás. Lo mismo un
    # complemento comido aparte (una comida que es sólo él) y lo comido del
    # plan del nutriólogo, que tiene su propia sección.
    filas = db.filas(con.execute(
        """SELECT * FROM comidas WHERE estado != 'pendiente' AND kcal IS NOT NULL
           AND descripcion != '' AND fecha >= date(?, '-90 day') AND fecha < ?
           AND (platillo_id IS NULL OR platillo_id NOT IN (SELECT id FROM platillos))
           AND plan_opcion_id IS NULL
           AND NOT (json_valid(detalle) AND json_array_length(detalle) = 1
                    AND json_extract(detalle, '$[0].complemento_id') IN (SELECT id FROM complementos))
           ORDER BY fecha DESC, hecha DESC, creada DESC""", (hoy, hoy)))
    grupos: dict[str, dict] = {}
    for f in filas:
        clave = _clave(f["descripcion"])
        if clave in grupos:
            grupos[clave]["usos"] += 1
        else:
            grupos[clave] = {**_salida(f), "usos": 1}
    # Más usadas primero y, a igual número de usos, la más reciente (las
    # filas ya vienen de la más nueva a la más vieja y el orden es estable).
    orden = sorted(grupos.values(), key=lambda g: g["usos"], reverse=True)
    return [{k: g[k] for k in ("id", "descripcion", "momento", "kcal", "kcal_min", "kcal_max",
                               *MACROS, "detalle", "foto", "usos", "supuestos")}
            for g in orden[:limite]]
