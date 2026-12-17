"""La aplicación web: la puerta, la página y lo que el teléfono pide al abrir.

Escucha sólo en 127.0.0.1 (ver `config.HOST`), en dos sockets (`puerta.py`).
Al teléfono llega por la red privada con `tailscale serve`, por el de fuera:
sin usuario ni contraseña propios, porque entra sólo un aparato dado de alta
en el hub de esta máquina.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import (__version__, ajustes, asistente, catalogo, colores, comida, complementos, config, copia, db,
               estimador, fotos, gym, historial, plan, platillos, puerta, rutinas)
from .entrada import fecha as validar_fecha

log = logging.getLogger("registro_gym")

ESTATICOS = Path(__file__).parent / "static"



async def _copias_diarias() -> None:
    """Mira cada hora si falta la copia de hoy. 🔴 Nunca muere por un fallo:
    una copia que deja de hacerse en silencio no se nota hasta el día que hace
    falta."""
    while True:
        try:
            hecha = await asyncio.to_thread(copia.copia_de_hoy)
            if hecha:
                log.info("copia de la base: %s", hecha)
        except Exception:  # noqa: BLE001 — se dice y se sigue
            log.exception("no se pudo hacer la copia diaria de la base")
        await asyncio.sleep(3600)


@asynccontextmanager
async def _vida(app: FastAPI):
    db.iniciar()
    tarea = asyncio.create_task(_copias_diarias())
    try:
        yield
    finally:
        tarea.cancel()


app = FastAPI(title="Registro gym", lifespan=_vida, docs_url=None, redoc_url=None, openapi_url=None)


# ── La puerta ────────────────────────────────────────────────────────────────
#
# Quién entra lo decide el socket por el que llega (`puerta.py`): el de casa
# sólo con los nombres de esta máquina; el de fuera, sólo un aparato dado de
# alta en el hub, por un nombre de fuera del hub.

CABECERAS = {
    # Todo el JavaScript va en archivos de static/: así la página puede negarse
    # a ejecutar cualquier script que no sea suyo.
    "Content-Security-Policy": ("default-src 'self'; img-src 'self' blob: data:; "
                                "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
                                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def _negar(request: Request, cerrada: puerta.Cerrada):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": cerrada.motivo, "puerta": True}, status_code=cerrada.codigo)
    return PlainTextResponse(cerrada.motivo + "\n", status_code=cerrada.codigo)


@app.middleware("http")
async def _la_puerta(request: Request, siguiente):
    host = request.headers.get("host") or ""
    muta = request.method in puerta.MUTAN
    if puerta.es_de_fuera(request.scope):
        try:
            await asyncio.to_thread(puerta.PUERTA.aparato, request.cookies.get(puerta.COOKIE_HUB), host)
        except puerta.Cerrada as exc:
            return _negar(request, exc)
        origen_bueno = puerta.origen_de_fuera(request.headers.get("origin"), host)
    else:
        if puerta.nombre(host) not in config.HOSTS_LOCALES:
            return PlainTextResponse(
                f"Por aquí sólo se entra desde esta máquina (127.0.0.1), y no por «{puerta.nombre(host)}».\n\n"
                "Desde el teléfono se entra por el puerto para otros aparatos, publicado en la red privada.\n",
                status_code=400)
        origen_bueno = puerta.origen_de_casa(request.headers.get("origin"), host)
    if muta and (request.headers.get("sec-fetch-site") in ("cross-site", "same-site") or not origen_bueno):
        return JSONResponse({"detail": "petición rechazada: viene de otro sitio web"}, status_code=403)
    respuesta = await siguiente(request)
    for clave, valor in CABECERAS.items():
        respuesta.headers.setdefault(clave, valor)
    return respuesta


class CuerpoDemasiadoGrande(HTTPException):
    def __init__(self, tope: int):
        super().__init__(413, f"Demasiado grande: el tope es de {tope // (1024 * 1024) or 1} MB por envío")


class TopeDeCuerpo:
    """Corta las peticiones que pasan de `config.tope_peticion()` bytes.

    Si anuncian su tamaño, sin leerlas; si llegan troceadas (sin
    Content-Length), en cuanto lo pasan. Sin esto, una subida de varios GB se
    guardaba entera en el disco temporal antes de que nadie mirara su tamaño.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        tope = config.tope_peticion()
        for clave, valor in scope.get("headers", []):
            if clave == b"content-length" and valor.isdigit() and int(valor) > tope:
                await self._rechazar(send, tope)
                return
        recibido = 0
        excedido = False
        empezada = False

        async def recibir():
            nonlocal recibido, excedido
            mensaje = await receive()
            if mensaje["type"] == "http.request":
                recibido += len(mensaje.get("body", b""))
                if recibido > tope:
                    excedido = True
                    raise CuerpoDemasiadoGrande(tope)
            return mensaje

        async def enviar(mensaje):
            nonlocal empezada
            # Pasado el tope, lo que conteste la app (un 400 por «cuerpo
            # ilegible», porque la excepción le llega envuelta) ya no vale.
            if excedido and not empezada:
                return
            empezada = empezada or mensaje["type"] == "http.response.start"
            await send(mensaje)

        try:
            await self.app(scope, recibir, enviar)
        except Exception:
            if not excedido:
                raise
        if excedido and not empezada:
            await self._rechazar(send, tope)

    @staticmethod
    async def _rechazar(send, tope: int) -> None:
        respuesta = JSONResponse({"detail": CuerpoDemasiadoGrande(tope).detail}, status_code=413)
        await respuesta({"type": "http"}, None, send)


app.add_middleware(TopeDeCuerpo)


# ── La página ────────────────────────────────────────────────────────────────

def _sin_cache(archivo: str, media_type: str | None = None) -> FileResponse:
    # La página y el service worker se revalidan siempre: si se cachearan, una
    # versión nueva no llegaría nunca al teléfono. Lo que funciona sin red lo
    # decide el service worker, no la caché HTTP.
    return FileResponse(ESTATICOS / archivo, media_type=media_type, headers={"Cache-Control": "no-cache"})


@app.get("/")
def pagina():
    return _sin_cache("index.html")


@app.get("/sw.js")
def service_worker():
    return _sin_cache("sw.js", "text/javascript")


@app.get("/manifest.webmanifest")
def manifiesto():
    return _sin_cache("manifest.webmanifest", "application/manifest+json")


class _Estaticos(StaticFiles):
    async def get_response(self, path, scope):
        respuesta = await super().get_response(path, scope)
        respuesta.headers["Cache-Control"] = "no-cache"
        return respuesta


app.mount("/static", _Estaticos(directory=ESTATICOS), name="static")
app.include_router(gym.router)
app.include_router(comida.router)
app.include_router(ajustes.router)
app.include_router(fotos.router)
app.include_router(rutinas.router)
app.include_router(platillos.router)
app.include_router(complementos.router)
app.include_router(colores.router)
app.include_router(catalogo.router)
app.include_router(plan.router)
app.include_router(asistente.router)


# ── Lo que el teléfono pide al abrir ─────────────────────────────────────────

def _semana(con, hoy: str) -> dict:
    # El cardio cuenta como día de gimnasio pero no como series: 30 minutos de
    # bici no son «una serie» y sumarlos inflaría la cifra. El calentamiento,
    # tampoco: no es trabajo.
    sesiones, n_series, cardio_min = con.execute(
        """SELECT COUNT(DISTINCT s.fecha), COALESCE(SUM(s.minutos IS NULL AND s.calentamiento = 0), 0),
                  COALESCE(SUM(s.minutos), 0)
           FROM series s WHERE s.fecha > date(?, '-7 day') AND s.fecha <= ?""", (hoy, hoy)).fetchone()
    dias = db.filas(con.execute(
        """SELECT fecha, SUM(kcal) AS kcal FROM comidas WHERE kcal IS NOT NULL
           AND fecha > date(?, '-7 day') AND fecha < ? GROUP BY fecha""", (hoy, hoy)))
    # Sin contar hoy: un día a medias tiraría la media hacia abajo cada mañana.
    media = round(sum(d["kcal"] for d in dias) / len(dias)) if dias else None
    return {"sesiones": sesiones, "series": n_series, "cardio_min": round(cardio_min),
            "kcal_media": media, "dias_con_comida": len(dias)}


@app.get("/api/estado")
def estado(hoy: str | None = None):
    """Todo lo que el teléfono guarda para poder trabajar sin red."""
    hoy = validar_fecha(hoy) if hoy else date.today().isoformat()
    with db.conexion() as con:
        comidas = comida.comidas_del_dia(con, hoy)
        return {
            "hoy": hoy,
            "maquinas": gym.maquinas_con_contexto(con, hoy),
            "series_hoy": gym.series_del_dia(con, hoy),
            "comidas_hoy": comidas,
            "totales_hoy": comida.totales(comidas),
            "frecuentes": comida.frecuentes(con, hoy),
            "platillos": platillos.todos(con),
            "complementos": complementos.todos(con),
            "historial": historial.historial(con, hoy),
            "rutinas": rutinas.todas(con),
            "ajustes": ajustes.leer(con),
            "semana": _semana(con, hoy),
            "ultima_copia": copia.ultima(),
            "estimador": estimador.ruta_claude() is not None,
            "colores": colores.para_el_telefono(),
            "plan": plan.activo(con),
            "planes": plan.todos(con),
            "asistente": asistente.ultimos(con),
            "version": __version__,
        }


@app.get("/api/dia/{dia}")
def un_dia(dia: str):
    dia = validar_fecha(dia)
    with db.conexion() as con:
        comidas = comida.comidas_del_dia(con, dia)
        series = db.filas(con.execute(
            """SELECT s.*, m.nombre AS maquina, m.unidad AS unidad FROM series s
               JOIN maquinas m ON m.id = s.maquina_id WHERE s.fecha = ? ORDER BY s.hecha""", (dia,)))
    return {"fecha": dia, "comidas": comidas, "totales": comida.totales(comidas), "series": series}


@app.get("/api/maquinas")
def todas_las_maquinas():
    """Con las archivadas: es la lista para gestionar el catálogo."""
    with db.conexion() as con:
        return db.filas(con.execute("SELECT * FROM maquinas ORDER BY archivada, grupo, nombre COLLATE NOCASE"))


@app.get("/api/exportar")
def exportar():
    """Todo, en un JSON que se puede guardar en el teléfono. Los datos son de
    quien la usa: tiene que poder llevárselos sin pedirle nada a nadie."""
    with db.conexion() as con:
        datos = {tabla: db.filas(con.execute(f"SELECT * FROM {tabla}"))
                 for tabla in ("maquinas", "series", "comidas", "ajustes", "rutinas", "platillos", "complementos",
                              "planes", "plan_comidas", "plan_opciones", "asistente_mensajes")}
    datos["version"] = __version__
    return JSONResponse(datos, headers={
        "Content-Disposition": f'attachment; filename="registro-gym-{date.today().isoformat()}.json"'})


@app.get("/api/salud")
def salud():
    """Lo que el hub lee para su pantalla (`programa`, `version`, `claude`,
    `fuera`) y poco más. Ni rutas ni datos: el hub sólo dice cómo está."""
    hay_claude = estimador.ruta_claude() is not None
    datos = {"ok": True, "programa": "registro-gym", "version": __version__, "claude": hay_claude,
             "estimador": hay_claude, "ultima_copia": copia.ultima()}
    if puerta.abierto_fuera is not None:
        datos["fuera"] = {"puerto": puerta.abierto_fuera}
    return datos

