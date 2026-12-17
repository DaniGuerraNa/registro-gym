# Registro: gimnasio y comida

Una app para el teléfono que se instala desde el navegador (sin tienda) y corre
en tu propia máquina. En el gimnasio registras una serie en dos o tres toques;
en la mesa, lo que comes de un toque, con una frase, una foto o los números a
mano. Si tu nutriólogo te dio un plan de alimentación, lo subes y la app te
dice qué toca cada día y cuánto te apartaste. Funciona sin cobertura —también
si la abres sin ella— y se sincroniza sola al volver la red.

Es una herramienta opcional del [hub](https://github.com/DaniGuerraNa/hub): el
hub la instala, dice si está en marcha y deja entrar desde el teléfono sólo a
un aparato que diste de alta en él.

## Qué hace

- **Gimnasio.** Elige del catálogo las máquinas y ejercicios que usas (39, con
  imagen), pega tu lista (`Press banca 60 kg 3x10`, `Jalón placa 7`,
  `Caminadora 20 min`…) o sube fotos de tus máquinas o de tu lista escrita. Toca
  una máquina: sale lo de la última vez, ajustas con − / + y «Guardar serie».
  Empieza el descanso. Rutinas («Pierna»: las máquinas en su orden, con
  «Siguiente»), cardio (minutos, km, kcal) y progreso por máquina con tus marcas.
  Antes de la primera serie, el calentamiento sugerido (se apunta de un toque y
  no cuenta como serie de trabajo), el descanso que toca y el ritmo de la
  repetición, con cuánto dura una serie.
- **Claude, tu asistente.** Una pestaña para preguntarle por tus rutinas, tus
  descansos o cómo hacer un ejercicio, o para decirle lo que comiste. Conoce tus
  máquinas, rutinas, pesos y lo comido hoy. Propone (una comida estimada, un
  cambio en una rutina o en una máquina) y tú aplicas cada propuesta con un
  botón: 🔴 nunca cambia nada solo.
- **Comida.** Platillos que comes casi igual (pesados una vez, se registran de
  un toque y se ajustan con − / +), complementos (tortillas, un refresco…) que se
  suman a una comida, y comida suelta: escribe o haz una foto, «Estimar» y
  corriges antes de guardar. O «A mano» si ya sabes los números.
- **Plan de tu nutriólogo.** Súbelo en PDF, foto o texto. Claude lo transcribe
  —tiempos de comida por día, con sus opciones y las palabras del plan— y lo
  revisas antes de guardarlo. Después, en Comida, ves lo que toca ese día y lo
  marcas de un toque; al final del día, cuánto te apartaste en calorías y
  macros. «¿Qué como ahora?» marca una de las opciones de tu plan según la
  hora y lo que llevas, con una explicación que escribe Claude. 🔴 La app nunca genera un plan ni lo cambia: sólo lo
  sigue. Si el plan no escribe las calorías de una opción, se estiman y se
  marcan como «estimadas».
- **Historial** de dos meses (también sin red), **ajustes** (objetivos, descanso,
  colores) y **descargar todos tus datos** en un JSON.

## Lo que necesita

- Linux (o WSL) con Python 3.11 o más y [uv](https://docs.astral.sh/uv/).
- [Claude Code](https://claude.com/claude-code) (`claude`) con tu cuenta, para
  estimar calorías, leer fotos y leer el plan. Sin él funciona todo lo demás.
- Para usarla en el teléfono: el hub en la misma máquina y tu red privada de
  Tailscale (la misma con la que ya entras al hub desde el teléfono).

## Instalarla

Desde el hub: en Ajustes → Guía → «Herramientas opcionales», enciende
**Gimnasio**, ve a su pantalla y pulsa **«Preparar con Claude»**. Una sesión de
Claude la trae, la instala y la arranca contigo.

A mano:

```bash
git clone https://github.com/DaniGuerraNa/registro-gym.git
cd registro-gym
bash install.sh            # servicio de usuario; en http://127.0.0.1:8790/
```

`install.sh` acepta `--puerto N` (el de esta máquina, 8790), `--puerto-fuera N`
(el del teléfono, 8443; `0` no lo abre) y `--sin-servicio` (no escribe la
unidad de systemd: dice el comando para arrancarla a mano). Si ya corría, no la
reinicia: lo dice.

## Ponerla en el teléfono

La app escucha en dos puertos, los dos sólo en `127.0.0.1`:

- **el de esta máquina** (8790), para el navegador de la propia PC. Nunca se
  publica;
- **el del teléfono** (8443), que sí se publica en tu red privada. Cada petición
  que llega por él pregunta al hub si el aparato está dado de alta; si no, no
  entra, y la app dice qué hacer.

Publicarlo lo hace la pantalla Gimnasio del hub con «Preparar con Claude»
(pide permiso para cada orden). Equivale a:

```bash
tailscale serve --bg --https=8443 http://127.0.0.1:8443
```

Después, en el teléfono:

1. Si aún no lo está, da de alta el teléfono en el hub (pantalla Acceso,
   «Generar el QR»).
2. Abre `https://<tu-maquina>.ts.net:8443/` en el **mismo navegador** con el que
   diste de alta el teléfono: el alta es una cookie de ese navegador.
3. Instálala: iPhone, Safari → Compartir → «Añadir a pantalla de inicio»;
   Android, Chrome → ⋮ → «Instalar app».
4. Ábrela una vez con red. A partir de ahí abre y registra también sin ella.

Si sale «Este teléfono no está dado de alta en el hub», vuelve al paso 1. En
iPhone (sin medir todavía): la app instalada en la pantalla de inicio puede no
compartir la cookie del alta con Safari y quedarse ahí aunque el teléfono esté
dado de alta; ábrela en Safari, o bórrala y vuelve a instalarla desde Safari
después de dar de alta el teléfono. Si
sale «No puedo preguntarle al hub…», el hub no está en marcha en la máquina: lo
que registres se queda en el teléfono y se envía al volver.

## Colores

Sigue el juego de colores que elegiste en el hub (lo lee de su carpeta de
datos, `~/.local/share/hub/colores/`, y lo sirve en su propia dirección). En
Ajustes de la app eliges, sólo para ese teléfono: «Los del hub», otro juego del
hub, o «Claro», que es de la app (para el gimnasio a pleno sol).

## Tus datos

En `~/.local/share/registro-gym/` (o `REGISTRO_GYM_HOME`): `registro.db`
(SQLite), `fotos/`, `planes/` (los originales de los planes que guardaste, tal
cual; lo leído y no guardado espera en `planes/pendientes/` y se borra) y
`respaldos/`, con una copia de la base al día (se guardan 14). La base es lo
único que no se puede rehacer: no la borres para «probar» nada. Reinstalar o
actualizar la app no toca esa carpeta.

Qué sale de tu máquina: sólo lo que se le pregunta a Claude con tu cuenta
(`claude -p`, sin herramientas: no lee archivos ni ejecuta nada) al estimar una
comida, leer una foto de máquinas, leer y preguntar sobre tu plan o hablar con
el asistente (que lleva tus máquinas, rutinas, últimas sesiones, lo comido hoy,
tus objetivos y los últimos mensajes). Nada más.

## Catálogo e imágenes

`src/registro_gym/catalogo/maquinas.json` es el catálogo entero: cada máquina
o ejercicio con su imagen, su origen (`ia`: generada para este catálogo;
`libre`: de Wikimedia Commons), su licencia, su autor y su fuente. Los créditos
están en [`catalogo/CREDITOS.md`](src/registro_gym/catalogo/CREDITOS.md) (se
generan con `uv run python scripts/creditos.py`) y en la app (Ajustes →
Máquinas → «Créditos de las imágenes»). Las imágenes se guardan reducidas y sin
metadatos. Elegir una entrada la copia a tus máquinas: después la renombras o
le cambias la foto sin tocar el catálogo.

## Pruebas

```bash
uv sync
uv run pytest      # servidor, la lógica del teléfono en node y la app en Chromium a 390 y 360 px
```

Las pruebas usan siempre una carpeta temporal y un `claude` de mentira
(`tests/doble_claude.py`, un programa de verdad que contesta con la misma
forma). Para Chromium: `uv run playwright install chromium`.

## Decisiones

- **Servidor en tu máquina y no una app nativa.** Así usa `claude -p` con la
  suscripción que ya pagas, sin llaves de API en el teléfono, y los datos viven
  en tu disco con copia diaria.
- **PWA sin build** (HTML, CSS y JS sueltos, sin librerías ni CDN): se instala
  desde el navegador y no hay nada que compilar.
- **Sin red, una cola.** Cada cambio se guarda primero en el teléfono
  (IndexedDB) y se envía después. Los ids los crea el teléfono, así que reenviar
  no duplica; las fotos se guardan con su huella por nombre, así que reenviar
  una foto tampoco. Lo que el servidor rechaza por su contenido se aparta con su
  motivo (se ve en Ajustes); un «no entras» de la puerta no aparta nada.
- **Desde fuera, la puerta es la del hub.** Sin usuario ni lista de nombres
  propios: el puerto del teléfono le pregunta al hub por cada aparato (y lo
  recuerda 10 s, así que quitarlo en el hub lo corta enseguida). Se decide por
  el puerto por el que llega la petición, nunca por el nombre que dice traer.
  Todo lo que cambia algo exige además el `Origin` exacto de la página.
- **La estimación nunca se guarda sola**: vuelve, se corrige y se guarda. Se
  guarda el rango además del total, porque en comida casera el margen es real.
- **El plan es de tu nutriólogo.** Claude lo transcribe con sus palabras y elige
  entre sus opciones por su id; el servidor descarta cualquier id que no sea
  una opción de ese día. La explicación que la acompaña es texto de Claude: se
  le pide que sólo hable de las opciones elegidas, pero eso no se puede
  comprobar como los ids, y la app lo dice. El original que se sube no se queda
  si no lo guardas, y borrar un plan borra su original. El plan del día se enseña como rango (la opción más
  ligera y la más pesada de cada tiempo): con varias opciones no hay una cifra
  única que defender.
- **Los objetivos empiezan vacíos**: una barra contra 2000 kcal que nadie eligió
  es una cifra que no se puede defender.
- **La base sólo crece**: las columnas nuevas se añaden al arrancar y nunca se
  quitan ni se renombran, para que una base vieja abra con la app nueva.
- **Un platillo guarda lo pesado**, ingrediente a ingrediente: 3 tortillas en vez
  de 2 es una regla de tres en el teléfono, sin red y sin modelo, siempre desde
  lo guardado.
- **Registrar un platillo, un complemento o una opción del plan es guardar una
  comida normal** (con de dónde salió). Editar el platillo o el plan después no
  cambia lo ya comido.
- **El asistente propone; no cambia nada.** Contesta con lo que la app sabe y,
  como mucho, propone de una lista cerrada: una comida, una rutina o una
  máquina. El servidor descarta lo que no se puede aplicar tal cual (ids que no
  existen, cifras absurdas, cambios que no cambian nada) sin romper la
  respuesta, y cada propuesta se aplica con un botón por el mismo camino que
  hacerlo a mano (la cola de siempre), así que un cambio del asistente se
  deshace o se corrige igual que cualquier otro. Los ids de lo que crea (la
  comida, la rutina nueva) los pone el servidor al proponerlo: aplicar dos
  veces la misma propuesta no duplica nada.
- **Hablar con el asistente necesita red; aplicar sus propuestas, no.** Una
  pregunta encolada sin cobertura se contestaría cuando ya no importa (en el
  gimnasio, la duda es ahora), y la respuesta tarda segundos: se dice claro
  que hace falta red y lo escrito no se pierde. La pregunta lleva el id del
  teléfono: reenviarla tras un corte devuelve la respuesta guardada sin
  volver a preguntar. Lo que se aplica sí va por la cola, como todo.
- **Para qué entrenas es un ajuste, no está en el código.** El asistente lee
  tu objetivo («hipertrofia; vengo de fuerza») de Ajustes: la app la usan
  otras personas y cada una entrena para lo suyo. Vacío, el asistente lo
  pregunta si le hace falta.
- **El calentamiento se guarda, pero no cuenta.** Es una serie de verdad (se
  ve en el día y se puede corregir), marcada aparte: «la última vez», las
  marcas, el progreso, la rutina hecha y el peso que se propone son de las
  series de trabajo. Si contara, la primera serie de cada día propondría
  40 kg en vez de los 100 que toca. Se sugiere sobre el peso de trabajo
  (≈50 % × 10 y ≈70 % × 5, redondeado a lo que suma cada toque); en cardio y
  con el peso del cuerpo no se sugiere (la mitad del lastre no calienta).
- **El descanso sugerido dice de dónde sale**: el de la máquina si lo pusiste;
  si no, 2:30 en lo compuesto y 1:15 en lo de aislamiento (lo compuesto pide
  más para rendir en la serie siguiente); si no, el de Ajustes.
- **El service worker precarga toda la cáscara**, y una prueba compara la
  precarga con lo que carga la página: con que falte un archivo, abrir la app
  sin cobertura se queda a medias.

## Licencia

El código, MIT (ver `LICENSE`). Las imágenes del catálogo, cada una la suya:
ver `CREDITOS.md`.
