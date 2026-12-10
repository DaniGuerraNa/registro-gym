"""Quién entra, decidido por el socket por el que llega la petición.

La app escucha en dos sockets, los dos sólo en 127.0.0.1:

- **El de casa** (`config.puerto()`, 8790): para el navegador de esta misma
  máquina. Sólo admite los nombres de casa (`127.0.0.1`, `localhost`, `::1`) y
  nunca se publica en la red.
- **El de fuera** (`config.puerto_fuera()`, opcional): el que se publica en la
  red privada con `tailscale serve`, para el teléfono. Cada petición —la
  página, los estáticos y `/api/salud` incluidos— pregunta al hub de esta
  máquina (`GET /api/acceso/aparato`) si el nombre por el que llegó es uno de
  fuera del hub y si el aparato está dado de alta en él, y lo recuerda
  `RECORDAR_S` segundos. Sin lista propia de nombres ni de aparatos: el alta es
  la del hub (su QR) y los nombres, los suyos. Sin hub, desde fuera no se entra.

🔴 Se decide por el socket, nunca por el `Host`: detrás de `tailscale serve` todo
llega por loopback, y el `Host` lo escribe quien llama.

🔴 La cookie del alta del hub (`hub_dispositivo`) llega a esta app porque una
cookie no distingue puertos. Sólo se le pasa al hub, por loopback y en una
cabecera; nunca se guarda ni se escribe en un registro. Lo recordado es su
huella, no ella.

Escuchar en 127.0.0.1 protege de la red, no del navegador: cualquier página
abierta en el mismo navegador puede mandar un POST a 127.0.0.1:8790. Por eso,
además, todo lo que cambia algo comprueba el `Origin` —en el de casa, un nombre
de casa con el mismo puerto; en el de fuera, exactamente `https://<Host>`— y
rechaza `Sec-Fetch-Site` `cross-site` y `same-site`: el hub vive en el mismo
nombre de la red privada, en otro puerto, y es otro origen del mismo sitio.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from . import config

#: Revocar un aparato en el hub lo corta aquí en este tiempo, como en el
#: laboratorio de arquitecturas y el Puente KVM.
RECORDAR_S = 10.0
ESPERA_HUB_S = 2.0
#: La cookie del alta del hub (`acceso.COOKIE` en el hub).
COOKIE_HUB = "hub_dispositivo"

MUTAN = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_PUERTO_DE = {"http": 80, "https": 443}

#: El puerto del socket de fuera si de verdad se abrió (lo pone `__main__`).
#: None: no hay socket de fuera y nada entra como «de fuera».
abierto_fuera: int | None = None


class Cerrada(Exception):
    """Por qué no entra una petición, para quien está delante del teléfono."""

    def __init__(self, motivo: str, codigo: int = 403):
        super().__init__(motivo)
        self.motivo, self.codigo = motivo, codigo


SIN_ALTA = ("Este teléfono no está dado de alta en el hub. En la máquina del hub, pantalla Acceso, "
            "«Generar el QR», y escanéalo con este teléfono.")


def nombre(host: str | None) -> str:
    if not host:
        return ""
    try:
        return (urlsplit(f"//{host}").hostname or "").lower()
    except ValueError:
        return ""


def es_de_fuera(scope: dict) -> bool:
    """Si la petición llegó por el socket de fuera: lo dice el socket local que
    la aceptó (`scope["server"]`), no ninguna cabecera."""
    servidor = scope.get("server") or (None, None)
    return abierto_fuera is not None and servidor[1] == abierto_fuera


# ── La pregunta al hub ───────────────────────────────────────────────────────

class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


# Sin proxy del entorno ni redirecciones: la pregunta va a 127.0.0.1 y a nada más.
_ABRIDOR = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SinRedirecciones())


def preguntar_al_hub(testigo: str, host: str) -> dict:
    """La puerta de lectura del hub: si `host` es uno de sus nombres de fuera y
    el testigo, el de un aparato dado de alta. El testigo va sólo en la
    cabecera de esta petición."""
    peticion = urllib.request.Request(f"http://127.0.0.1:{config.puerto_hub()}/api/acceso/aparato",
                                      headers={"X-Hub-Dispositivo": testigo, "X-Hub-Host": host})
    try:
        with _ABRIDOR.open(peticion, timeout=ESPERA_HUB_S) as r:
            return json.loads(r.read(16 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise Cerrada(f"El hub no contestó como esperaba (HTTP {exc.code}).", 503) from None
    # `http.client.HTTPException`: en su puerto contesta algo que no es HTTP
    # (`BadStatusLine` no es un `OSError`); sin esto, un 500 que no dice nada.
    except (OSError, ValueError, http.client.HTTPException):
        raise Cerrada("No puedo preguntarle al hub si este teléfono está dado de alta: ¿está en marcha "
                      "en la máquina? Lo que registres se guarda en el teléfono y se envía al volver.",
                      503) from None


class Puerta:
    """Quién entra por el socket de fuera: preguntado al hub y recordado `RECORDAR_S`."""

    def __init__(self, preguntar=None):
        self.preguntar = preguntar or preguntar_al_hub
        self._buenas: dict[tuple[str, str], float] = {}
        self._cerrojo = threading.Lock()

    def aparato(self, testigo: str | None, host: str) -> None:
        if not host:
            raise Cerrada("Sin nombre no se entra.", 400)
        if not testigo:
            raise Cerrada(SIN_ALTA)
        clave = (hashlib.sha256(testigo.encode("utf-8")).hexdigest(), host.lower())
        ahora = time.monotonic()
        with self._cerrojo:
            visto = self._buenas.get(clave)
        if visto is not None and ahora - visto < RECORDAR_S:
            return
        r = self.preguntar(testigo, host)
        if not isinstance(r, dict) or r.get("host") is not True:
            raise Cerrada("Por este nombre no se entra: llega por la red privada, con el nombre que el hub "
                          "tiene en Acceso.")
        aparato = r.get("aparato")
        if not isinstance(aparato, dict) or not aparato.get("id"):
            with self._cerrojo:
                self._buenas.pop(clave, None)
            raise Cerrada(SIN_ALTA)
        with self._cerrojo:
            self._buenas[clave] = ahora


PUERTA = Puerta()


# ── El origen de lo que cambia algo ──────────────────────────────────────────

def origen_de_casa(origen: str | None, host: str | None) -> bool:
    """Sin `Origin` se pasa (no lo mandó un navegador: quien puede ejecutar
    `curl` en esta máquina ya puede leer la base); con uno ajeno, no. Se exige
    un nombre de casa y el mismo puerto que el `Host`: sin eso, cualquier otra
    app servida en 127.0.0.1 —el hub, un servidor de desarrollo— pasaría por
    «de aquí»."""
    if origen is None:
        return True
    try:
        partes = urlsplit(origen)
        puerto_origen = partes.port or _PUERTO_DE.get(partes.scheme)
        destino = urlsplit(f"//{host or ''}")
        puerto_host = destino.port or _PUERTO_DE.get(partes.scheme)
    except ValueError:
        return False
    if partes.scheme not in ("http", "https"):
        return False
    return ((partes.hostname or "").lower() in config.HOSTS_LOCALES
            and (destino.hostname or "").lower() in config.HOSTS_LOCALES
            and puerto_origen == puerto_host)


def origen_de_fuera(origen: str | None, host: str | None) -> bool:
    """Desde fuera, sólo el origen exacto de esta página tal como la sirve
    `tailscale serve`: `https://<Host>`. Sin `Origin` tampoco: desde fuera
    sólo habla un navegador."""
    return bool(host) and origen == f"https://{host}"
