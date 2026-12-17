"""Los días anteriores, de un vistazo: lo comido y lo entrenado de cada uno.

Va dentro de /api/estado, así que el teléfono lo guarda y lo enseña también
sin red. Sólo el resumen de cada día (unas decenas de filas); el detalle de un
día se pide al tocarlo (/api/dia/{fecha}).
"""

from __future__ import annotations

from . import db

DIAS = 60


def historial(con, hoy: str, dias: int = DIAS) -> list[dict]:
    """Del más reciente al más viejo, sin hoy (eso ya está arriba) y sólo los
    días con algo registrado.

    Mismas reglas que el resto: las comidas sin estimar se cuentan pero no
    suman, el cardio son minutos, no series, y el calentamiento no es una
    serie de trabajo."""
    comidas = db.filas(con.execute(
        """SELECT fecha, COUNT(*) AS comidas, SUM(kcal IS NULL) AS pendientes,
                  COALESCE(SUM(kcal), 0) AS kcal, COALESCE(SUM(COALESCE(kcal_min, kcal)), 0) AS kcal_min,
                  COALESCE(SUM(COALESCE(kcal_max, kcal)), 0) AS kcal_max,
                  COALESCE(SUM(proteina), 0) AS proteina, COALESCE(SUM(carbohidratos), 0) AS carbohidratos,
                  COALESCE(SUM(grasa), 0) AS grasa
           FROM comidas WHERE fecha > date(?, ?) AND fecha < ? GROUP BY fecha""",
        (hoy, f"-{dias} day", hoy)))
    series = db.filas(con.execute(
        """SELECT fecha, COALESCE(SUM(minutos IS NULL AND calentamiento = 0), 0) AS series,
                  COALESCE(SUM(minutos), 0) AS cardio_min,
                  COUNT(DISTINCT maquina_id) AS maquinas
           FROM series WHERE fecha > date(?, ?) AND fecha < ? GROUP BY fecha""",
        (hoy, f"-{dias} day", hoy)))
    vacio = {"comidas": 0, "pendientes": 0, "kcal": 0, "kcal_min": 0, "kcal_max": 0, "proteina": 0,
             "carbohidratos": 0, "grasa": 0, "series": 0, "cardio_min": 0, "maquinas": 0}
    por_dia: dict[str, dict] = {}
    for f in comidas + series:
        por_dia.setdefault(f["fecha"], {"fecha": f["fecha"], **vacio}).update(f)
    salida = []
    for d in sorted(por_dia.values(), key=lambda d: d["fecha"], reverse=True):
        for clave in ("kcal", "kcal_min", "kcal_max", "cardio_min"):
            d[clave] = round(d[clave])
        for clave in ("proteina", "carbohidratos", "grasa"):
            d[clave] = round(d[clave], 1)
        salida.append(d)
    return salida
