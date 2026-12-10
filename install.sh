#!/usr/bin/env bash
# Instala la app de gimnasio y comida como servicio de usuario.
#
#   bash install.sh [--puerto 8790] [--puerto-fuera 8443] [--sin-servicio]
#
# --puerto: el de esta máquina (127.0.0.1). No se publica nunca.
# --puerto-fuera: el segundo socket, para el teléfono. También sólo en
#   127.0.0.1: lo publica en la red privada «Preparar con Claude» del hub
#   (tailscale serve), y deja entrar sólo a un aparato dado de alta en el hub.
#   0 no lo abre.
# --sin-servicio: no escribe la unidad; dice al final el comando que la arranca.
#
# Qué hace:
#   - prepara su entorno de Python con uv (uv sync --frozen, en esta carpeta);
#   - elige el `claude` más reciente que encuentre y fija su ruta: bajo
#     systemd no está en el PATH;
#   - escribe ~/.config/systemd/user/registro-gym.service y la arranca si no
#     corría. 🔴 Si ya corría NO la reinicia: lo dice, y se reinicia a mano
#     (systemctl --user restart registro-gym).
#
# Los datos viven en ~/.local/share/registro-gym/ (o REGISTRO_GYM_HOME), fuera
# de esta carpeta: instalar otra versión no los toca.
#
# El servicio no lleva ANTHROPIC_API_KEY: con ella, cada estimación se cobraría
# por API en vez de usar la suscripción de Claude de quien lo usa.
set -euo pipefail

KIT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
UNIDAD=registro-gym
PUERTO=8790
PUERTO_FUERA=8443
SERVICIO=1
while [ $# -gt 0 ]; do
  case "$1" in
    --puerto)
      [ $# -ge 2 ] || { echo "Falta el número tras --puerto." >&2; exit 2; }
      PUERTO="$2"; shift 2 ;;
    --puerto-fuera)
      [ $# -ge 2 ] || { echo "Falta el número tras --puerto-fuera." >&2; exit 2; }
      PUERTO_FUERA="$2"; shift 2 ;;
    --sin-servicio) SERVICIO=0; shift ;;
    -h|--help) sed -n '2,27p' "$0"; exit 0 ;;
    *) echo "Opción desconocida: $1" >&2; exit 2 ;;
  esac
done
if ! [[ "$PUERTO" =~ ^[0-9]{1,5}$ ]] || [ "$PUERTO" -lt 1 ] || [ "$PUERTO" -gt 65535 ]; then
  echo "✗ «$PUERTO» no es un puerto (1-65535)." >&2; exit 2
fi
if ! [[ "$PUERTO_FUERA" =~ ^[0-9]{1,5}$ ]] || [ "$PUERTO_FUERA" -gt 65535 ]; then
  echo "✗ «$PUERTO_FUERA» no es un puerto (1-65535, o 0 para no abrirlo)." >&2; exit 2
fi
# Con el mismo número, el de fuera sería el de casa, que no pregunta por el aparato.
if [ "$PUERTO_FUERA" = "$PUERTO" ]; then
  echo "✗ El puerto para otros aparatos no puede ser el mismo que el de esta máquina ($PUERTO)." >&2; exit 2
fi
[ "$PUERTO_FUERA" != 0 ] || PUERTO_FUERA=""

UV=$(type -P uv 2>/dev/null || true)
[ -n "$UV" ] || [ ! -x "$HOME/.local/bin/uv" ] || UV="$HOME/.local/bin/uv"
if [ -z "$UV" ]; then
  echo "✗ Hace falta uv (https://docs.astral.sh/uv/): crea el entorno de Python de la app." >&2; exit 1
fi
( cd "$KIT" && "$UV" sync --frozen --no-dev --quiet )
PY="$KIT/.venv/bin/python"
echo "✓ Entorno de Python listo ($("$PY" --version))"

# El claude más reciente de los que haya: puede haber varios (uno de npm global y
# otro del sistema) y el viejo resuelve los alias de modelo a versiones anteriores.
CLAUDE=""; CLAUDE_V=""
for c in "$HOME/.npm-global/bin/claude" "$HOME/.local/bin/claude" "$HOME/.claude/local/claude" $(type -ap claude 2>/dev/null || true); do
  [ -x "$c" ] || continue
  v=$("$c" --version 2>/dev/null | awk '{print $1}') || continue
  [ -n "$v" ] || continue
  if [ -z "$CLAUDE_V" ] || { [ "$v" != "$CLAUDE_V" ] && [ "$(printf '%s\n%s\n' "$CLAUDE_V" "$v" | sort -V | tail -1)" = "$v" ]; }; then
    CLAUDE="$c"; CLAUDE_V="$v"
  fi
done
if [ -n "$CLAUDE" ]; then
  echo "✓ Claude Code $CLAUDE_V en $CLAUDE (estimar y leer el plan usan tu cuenta de Claude)"
else
  echo "· No encuentro Claude Code (claude): la app funciona, pero sin estimar calorías,"
  echo "  leer fotos ni leer el plan. Si lo instalas después, vuelve a correr esto."
fi

# Si `claude` es un script de node (npm), su node tiene que estar en el PATH del
# servicio; systemd no trae el de la terminal.
RUTAS=""
for b in "$CLAUDE" "$(type -P node 2>/dev/null || true)"; do
  [ -n "$b" ] || continue
  d=$(dirname "$b")
  case ":$RUTAS" in *":$d:"*) ;; *) RUTAS="$RUTAS$d:" ;; esac
done
RUTAS="${RUTAS}/usr/local/bin:/usr/bin:/bin"

DATOS="${REGISTRO_GYM_HOME:-$HOME/.local/share/registro-gym}"
mkdir -p "$DATOS"
chmod 700 "$DATOS"
if [ -f "$DATOS/hosts.txt" ]; then
  echo "· $DATOS/hosts.txt ya no se usa (desde fuera entra sólo un aparato dado de alta en el hub): se puede borrar."
fi

a_mano() {
  local cmd
  cmd="cd $(printf '%q' "$KIT") && env -u ANTHROPIC_API_KEY REGISTRO_GYM_PUERTO=$PUERTO"
  [ -z "$PUERTO_FUERA" ] || cmd="$cmd REGISTRO_GYM_PUERTO_FUERA=$PUERTO_FUERA"
  [ -z "$CLAUDE" ] || cmd="$cmd REGISTRO_GYM_CLAUDE=$(printf '%q' "$CLAUDE")"
  [ -z "${REGISTRO_GYM_HOME:-}" ] || cmd="$cmd REGISTRO_GYM_HOME=$(printf '%q' "$REGISTRO_GYM_HOME")"
  [ -z "${HUB_HOME:-}" ] || cmd="$cmd HUB_HOME=$(printf '%q' "$HUB_HOME")"
  cmd="$cmd $(printf '%q' "$PY") -m registro_gym"
  echo
  echo "Para arrancarla a mano (se para con Ctrl+C):"
  echo "  $cmd"
  echo "Después, ábrela en http://127.0.0.1:$PUERTO/"
}

if [ "$SERVICIO" = 1 ] && ! systemctl --user show-environment >/dev/null 2>&1; then
  echo "· No hay systemd de usuario en esta máquina: no puedo dejarla como servicio."
  SERVICIO=0
fi
if [ "$SERVICIO" = 0 ]; then
  a_mano
  exit 0
fi

DESTINO="$HOME/.config/systemd/user/$UNIDAD.service"
mkdir -p "$(dirname "$DESTINO")"
{
  echo "# Lo escribe install.sh de registro-gym; se reescribe al reinstalar."
  echo "[Unit]"
  echo "Description=Registro de gimnasio y comida (sólo en 127.0.0.1)"
  echo "After=network.target"
  echo
  echo "[Service]"
  echo "Type=simple"
  echo "WorkingDirectory=$KIT"
  echo "ExecStart=\"$PY\" -m registro_gym"
  echo "Environment=\"REGISTRO_GYM_PUERTO=$PUERTO\""
  [ -z "$PUERTO_FUERA" ] || echo "Environment=\"REGISTRO_GYM_PUERTO_FUERA=$PUERTO_FUERA\""
  [ -z "$CLAUDE" ] || echo "Environment=\"REGISTRO_GYM_CLAUDE=$CLAUDE\""
  [ -z "${REGISTRO_GYM_HOME:-}" ] || echo "Environment=\"REGISTRO_GYM_HOME=$REGISTRO_GYM_HOME\""
  # Los colores del hub se leen de su carpeta de datos (HUB_HOME); su puerto, de HUB_PORT.
  [ -z "${HUB_HOME:-}" ] || echo "Environment=\"HUB_HOME=$HUB_HOME\""
  [ -z "${HUB_PORT:-}" ] || echo "Environment=\"HUB_PORT=$HUB_PORT\""
  echo "Environment=\"PATH=$RUTAS\""
  echo "Environment=PYTHONUNBUFFERED=1"
  echo "# Sin la llave de la API, Claude usa la suscripción y no cobra por estimación."
  echo "UnsetEnvironment=ANTHROPIC_API_KEY"
  echo "Restart=on-failure"
  echo "RestartSec=3"
  echo
  echo "[Install]"
  echo "WantedBy=default.target"
} > "$DESTINO.tmp"
mv "$DESTINO.tmp" "$DESTINO"

systemctl --user daemon-reload
systemctl --user enable "$UNIDAD.service" >/dev/null 2>&1
if systemctl --user is-active --quiet "$UNIDAD.service"; then
  echo
  echo "· Ya corría: no la reinicio. Para que use esta versión y estos puertos:"
  echo "  systemctl --user restart $UNIDAD"
  exit 0
fi
systemctl --user start "$UNIDAD.service"

# Que conteste, y que sea ella: en ese puerto podría haber otro programa.
if "$PY" - "$PUERTO" <<'PY'
import json, sys, time, urllib.request
puerto = sys.argv[1]
peticion = urllib.request.Request("http://127.0.0.1:%s/api/salud" % puerto)
for _ in range(40):
    try:
        with urllib.request.urlopen(peticion, timeout=1) as r:
            if json.load(r).get("programa") == "registro-gym":
                sys.exit(0)
    except Exception:
        pass
    time.sleep(0.25)
sys.exit(1)
PY
then
  echo
  echo "✓ En http://127.0.0.1:$PUERTO/  (servicio: systemctl --user status $UNIDAD)"
  echo "  Sólo escucha en esta máquina."
  [ -z "$PUERTO_FUERA" ] || echo "  Para el teléfono, el $PUERTO_FUERA (sin publicar: lo publica «Preparar con Claude» del hub)."
else
  echo
  echo "✗ El servicio no contesta en el puerto $PUERTO. Mira qué dice:"
  echo "  journalctl --user -u $UNIDAD -n 50"
  echo "  (¿hay otro programa en ese puerto? Prueba con --puerto <otro>)"
  exit 1
fi
