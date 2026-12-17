# CLAUDE.md — registro-gym

App de gimnasio y comida para el teléfono, servida desde la máquina de quien la
usa. Es una herramienta opcional del hub: el hub la instala como kit, enseña si
está en marcha y es quien decide qué aparato entra desde fuera. El porqué de
cada decisión está en `README.md`, «Decisiones».

## Reglas

- **Sólo `127.0.0.1`, en dos sockets** (`puerta.py`). `config.HOST` no se hace
  configurable. El de casa (`REGISTRO_GYM_PUERTO`, 8790) sólo admite los
  nombres de casa y nunca se publica. El de fuera (`REGISTRO_GYM_PUERTO_FUERA`)
  pregunta al hub (`GET /api/acceso/aparato`) por cada petición y lo recuerda
  10 s. Se decide por el socket que aceptó la conexión, **nunca por el `Host`**.
  Sin lista propia de nombres ni de aparatos: si hace falta una, la puerta está
  mal planteada. La cookie del alta del hub sólo se pasa al hub por loopback;
  nunca se guarda ni se escribe en un registro.
- **Todo lo que cambia algo comprueba `Origin`**: en casa, un nombre de casa con
  el mismo puerto; fuera, exactamente `https://<Host>`. `Sec-Fetch-Site`
  `cross-site` y `same-site` se rechazan. Lo imponen `tests/test_puerta.py` y
  `tests/test_puerta_fuera.py`.
- **La base es la fuente de verdad** y no se rehace de ningún sitio: nunca se
  borra `~/.local/share/registro-gym/registro.db`. Los tests y los recorridos
  usan siempre una carpeta temporal (y `HUB_HOME` temporal: los colores se leen
  del hub).
- **El esquema sólo crece.** Una columna nueva va en el `CREATE TABLE` y en
  `db.COLUMNAS_NUEVAS` (se añade sola a la base que ya existe al arrancar);
  una tabla nueva, con `IF NOT EXISTS`. Nunca se quita ni se renombra nada.
- **Los ids los genera el teléfono** y todo endpoint de escritura es
  idempotente por id: es lo que hace segura la cola sin red. Las fotos y los
  originales de los planes se nombran por su huella (SHA-256): reenviar no
  deja copias.
- **Todo cambio del teléfono pasa por `operar()`** (app.js) y la cola; lo que
  se pinta es siempre `servidor + cola` (`Nucleo.aplicar`). No abrir un
  segundo camino «con red».
- **Todo lo que registra algo va envuelto en `unaVez()`** (app.js): un doble
  toque no puede guardar dos veces. Si falta un dato, la función devuelve
  `false` y el toque siguiente sí cuenta.
- **La lógica del teléfono va en `static/nucleo.js`** (pura, sin DOM) para
  poder ejecutarla en node (`tests/js/nucleo.test.js`). El JS se prueba
  ejecutándolo, también en Chromium.
- **Sin scripts en línea** ni `eval`: la página lleva una política de
  seguridad que sólo ejecuta archivos de `static/` (por eso las pruebas no usan
  `wait_for_function`).
- **`claude -p` sin herramientas ni ajustes del usuario**, el texto por stdin,
  con tope de tiempo y fallo claro: todas las preguntas al modelo pasan por
  `estimador._preguntar`. Un PDF va como bloque `document` (medido). En los
  tests va el doble `tests/doble_claude.py`, que es un programa de verdad.
- 🔴 **El plan del nutriólogo no se genera ni se cambia.** El modelo sólo lo
  transcribe (y estima las calorías que el plan no escribe, marcadas como
  estimadas) y, en «qué como», elige entre las opciones del día por su id: el
  servidor descarta cualquier otro id (`plan.api_que_como`). Su `explicacion`
  es texto libre: el prompt la ata a las opciones elegidas, sin opciones la
  pone el servidor, y la app no la presenta como parte del plan. No prometas
  más de eso.
- 🔴 **El asistente propone; nunca aplica** (`asistente.py`). Lista cerrada de
  propuestas (`asistente.TIPOS`: comida, rutina, máquina), cada una validada
  en el servidor (ids que existen, rangos; lo demás se descarta sin romper la
  respuesta) y aplicada en el teléfono con un botón por `operar()`, con los
  endpoints de siempre. Un tipo nuevo, o que algo se aplique sin ese botón,
  es otra decisión: no se cuela por el prompt.
- **El calentamiento no es trabajo**: las series con `calentamiento = 1` no
  cuentan en la última vez, marcas, progreso, historial, rutina hecha ni lo
  que se propone. Todo lo nuevo que lea `series` las excluye (servidor:
  `calentamiento = 0`; teléfono: `Nucleo.trabajo`).
- 🔴 **El original del plan es un dato de salud.** Leído y sin confirmar espera
  en `planes/pendientes/`; se borra al descartar, si leer falla y, olvidado,
  al día. Borrar un plan borra su original (salvo que otro lo comparta).
- **El catálogo vive en un solo archivo** (`catalogo/maquinas.json`): imagen,
  origen (`ia` | `libre`), licencia de la lista cerrada (`catalogo.LICENCIAS`),
  autor y fuente. Una imagen nueva lleva su entrada; `CREDITOS.md` se rehace
  con `scripts/creditos.py`; las imágenes van sin metadatos. Lo comprueba
  `tests/test_catalogo.py`. Nunca fotos de una persona concreta del gimnasio de
  quien la usa: sólo genéricas.
- **Colores: los del hub.** Los tokens de color (`--lienzo`, `--superficie`,
  `--texto`, `--acento`…) llegan de `/colores.css` (la hoja que exporta el hub,
  o la copia de Pizarra). `app.css` sólo define los suyos en función de ésos y
  el bloque «Claro»: ni un color suelto, y nada de sombras salvo lo que flota
  (`tests/test_colores.py`).
- **Sin build ni CDN.** Botones de 48 px; nada que se toque mide menos de 44 px
  ni tiene texto que se salga: lo mide `MEDIR` en Chromium a 390 y 360 px. Si
  añades una pantalla, añádela a esa medición.
- **Cambiar `index.html` o `app.js` sube `VERSION` en `sw.js`**: si no, el
  teléfono puede mezclar la página nueva con el JavaScript viejo. Y todo
  archivo que cargue la página va en su `CASCARA` (lo comprueba
  `tests/test_telefono_platillos.py`): la app tiene que abrir sin red en una
  pestaña nueva, no sólo al recargar.
- **Un platillo se escala siempre desde lo guardado** (`Nucleo.conBase` /
  `escalar`), nunca desde el último ajuste, y registrarlo crea una comida
  normal: el platillo sólo cambia si se edita a propósito.
- **No importa nada del hub.** Del hub sólo usa dos puertas: `GET
  /api/acceso/aparato` por loopback y la carpeta `HUB_HOME/colores/`, leída.
- **La versión**: `__version__` y `pyproject.toml` (`X.Y.Z`), `kit.yml`
  (`"X.Y"`, la etiqueta es `vX.Y`) y su entrada en `CHANGELOG.md`. Lo comprueba
  `tests/test_kit.py`.
- **Español** en código, comentarios y UI. Tests con nombre de frase.
- **Para el servidor de pruebas, por su PID**, nunca por patrón. Los fixtures
  del navegador (`servidor`, `navegador`, `telefono`) están en `conftest.py`.
