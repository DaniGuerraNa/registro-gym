"""El kit: su manifiesto casa con la versión, y su install.sh cumple el contrato
de los kits con servicio del hub (--puerto, --puerto-fuera, --sin-servicio)."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).parents[1]


def test_la_version_del_kit_es_la_de_la_app_sin_el_ultimo_numero():
    from registro_gym import __version__
    kit = (RAIZ / "kit.yml").read_text(encoding="utf-8")
    version = re.search(r'^version: "(\d+\.\d+)"$', kit, re.M).group(1)
    assert __version__.startswith(version + ".")
    assert f'version = "{__version__}"' in (RAIZ / "pyproject.toml").read_text()


@pytest.mark.parametrize("args,mensaje", [
    (["--puerto", "abc"], "no es un puerto"),
    (["--puerto", "8790", "--puerto-fuera", "8790"], "no puede ser el mismo"),
    (["--nada"], "Opción desconocida"),
])
def test_install_sh_rechaza_puertos_y_opciones_que_no_valen(args, mensaje):
    r = subprocess.run(["bash", str(RAIZ / "install.sh"), *args], capture_output=True, text=True)
    assert r.returncode == 2 and mensaje in r.stderr


def test_install_sh_sin_servicio_prepara_el_entorno_y_dice_como_arrancarla(tmp_path):
    # En una copia limpia: sólo lo que viajaría en el repositorio (sin .venv,
    # sin cachés), como la que clona el hub.
    import shutil
    copia = tmp_path / "kit"
    archivos = subprocess.run(["git", "-C", str(RAIZ), "ls-files", "--cached", "--others", "--exclude-standard"],
                              capture_output=True, text=True, check=True).stdout.split()
    for nombre in archivos:
        if (RAIZ / nombre).is_file():
            (copia / nombre).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(RAIZ / nombre, copia / nombre)
    entorno = {**os.environ, "REGISTRO_GYM_HOME": str(tmp_path / "datos")}
    r = subprocess.run(["bash", str(copia / "install.sh"), "--sin-servicio", "--puerto", "8991",
                        "--puerto-fuera", "8992"], capture_output=True, text=True, env=entorno, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "REGISTRO_GYM_PUERTO=8991" in r.stdout and "REGISTRO_GYM_PUERTO_FUERA=8992" in r.stdout
    assert (copia / ".venv" / "bin" / "python").exists()
