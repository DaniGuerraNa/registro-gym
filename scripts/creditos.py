"""Rehace src/registro_gym/catalogo/CREDITOS.md a partir de maquinas.json.

    uv run python scripts/creditos.py

Los créditos no se escriben a mano: una prueba comprueba que el archivo es
exactamente lo que sale de aquí.
"""

from registro_gym import catalogo

if __name__ == "__main__":
    (catalogo.CARPETA / "CREDITOS.md").write_text(catalogo.creditos(), encoding="utf-8")
    print(f"{len(catalogo.entradas())} entradas → {catalogo.CARPETA / 'CREDITOS.md'}")
