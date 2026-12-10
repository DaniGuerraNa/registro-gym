"""La lógica del teléfono (static/nucleo.js), ejecutada de verdad en node.

Comprobar que la página se sirve con 200 no dice nada de si su JavaScript
funciona. Aquí se ejecuta: qué se propone en una serie, cómo queda el estado
con la cola sin enviar, qué se aparta al sincronizar, cómo se escala la gráfica.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

PRUEBAS = Path(__file__).parent / "js" / "nucleo.test.js"


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el JS")
def test_la_logica_del_telefono_pasa_sus_pruebas_en_node():
    r = subprocess.run(["node", "--test", "--test-reporter=spec", str(PRUEBAS)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
