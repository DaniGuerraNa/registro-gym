"""La base: SQLite en la carpeta de datos.

🔴 Aquí la base SÍ es la fuente de verdad: lo que se registra en el gimnasio y
lo que se come no se puede rehacer escaneando nada. Por eso se copia sola una
vez al día (`copia.py`) y no se borra nunca para «probar» algo: los tests usan
siempre una carpeta temporal.

Los identificadores los genera el teléfono (`crypto.randomUUID`). Es lo que
hace que la cola sin red sea segura: reenviar una operación que ya llegó no
duplica nada, porque la segunda vez el `id` ya existe.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from . import config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS maquinas (
    id            TEXT PRIMARY KEY,
    nombre        TEXT NOT NULL,
    grupo         TEXT NOT NULL DEFAULT '',
    notas         TEXT NOT NULL DEFAULT '',   -- ajustes de la máquina: «asiento 4»
    foto          TEXT,                       -- archivo dentro de fotos/
    unidad        TEXT NOT NULL DEFAULT 'kg', -- kg | lb | placa | corporal
    incremento    REAL NOT NULL DEFAULT 2.5,  -- lo que suma cada toque de +/-
    -- Lo que traía la lista de alta («Prensa 80 kg 3x12»): sólo se usa para
    -- proponer la primera serie, cuando todavía no hay ninguna registrada.
    peso_inicial  REAL,
    reps_inicial  INTEGER,
    series_inicial INTEGER,
    descanso      INTEGER,                    -- segundos; NULL = el de ajustes
    archivada     INTEGER NOT NULL DEFAULT 0,
    creada        TEXT NOT NULL,
    actualizada   TEXT NOT NULL,
    -- La entrada del catálogo genérico de la que se copió, si salió de él
    -- (catalogo.py). Sin clave foránea: el catálogo es un archivo, no una tabla.
    catalogo_id   TEXT,
    -- Cómo se hace (0.6): el ritmo de cada repetición, «3-1-1» = bajada,
    -- pausa y subida en segundos (NULL = sin indicar); si es un ejercicio
    -- compuesto o de aislamiento (decide el descanso sugerido); y cuántas
    -- series de calentamiento se sugieren (NULL = las decide la app).
    tempo          TEXT,
    tipo           TEXT,                      -- compuesto | aislamiento | NULL
    calentamientos INTEGER
);

CREATE TABLE IF NOT EXISTS series (
    id          TEXT PRIMARY KEY,
    maquina_id  TEXT NOT NULL REFERENCES maquinas(id),
    fecha       TEXT NOT NULL,   -- día local YYYY-MM-DD, el del teléfono
    hecha       TEXT NOT NULL,   -- instante ISO en que se hizo, del teléfono
    peso        REAL NOT NULL DEFAULT 0,
    reps        INTEGER NOT NULL,          -- 0 en el cardio
    notas       TEXT NOT NULL DEFAULT '',
    creada      TEXT NOT NULL,
    -- Sólo en máquinas de cardio (unidad 'cardio'); NULL en las de fuerza.
    minutos     REAL,
    distancia   REAL,                      -- km
    kcal        REAL,                      -- las que marca la máquina, si se apuntan
    -- 1 si es de calentamiento: se guarda para que se vea lo hecho, pero no
    -- cuenta en la última vez, las marcas, el progreso ni lo que se propone.
    calentamiento INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS series_por_maquina ON series(maquina_id, fecha);
CREATE INDEX IF NOT EXISTS series_por_fecha ON series(fecha);

CREATE TABLE IF NOT EXISTS comidas (
    id            TEXT PRIMARY KEY,
    fecha         TEXT NOT NULL,
    hecha         TEXT NOT NULL,
    momento       TEXT NOT NULL DEFAULT '',          -- desayuno | comida | cena | snack
    descripcion   TEXT NOT NULL DEFAULT '',
    foto          TEXT,
    estado        TEXT NOT NULL DEFAULT 'estimada',  -- estimada | manual | pendiente
    kcal          REAL,
    kcal_min      REAL,
    kcal_max      REAL,
    proteina      REAL,
    carbohidratos REAL,
    grasa         REAL,
    detalle       TEXT NOT NULL DEFAULT '[]',        -- JSON: ingredientes estimados
    supuestos     TEXT NOT NULL DEFAULT '',          -- lo que el modelo dio por hecho
    creada        TEXT NOT NULL,
    actualizada   TEXT NOT NULL,
    -- El platillo del que salió, si salió de uno. Sin clave foránea a
    -- propósito: borrar un platillo no toca lo que ya se comió con él.
    platillo_id   TEXT,
    -- Lo comido del plan del nutriólogo (plan.py), igual: sin clave foránea.
    plan_comida_id TEXT,
    plan_opcion_id TEXT
);
CREATE INDEX IF NOT EXISTS comidas_por_fecha ON comidas(fecha);

CREATE TABLE IF NOT EXISTS ajustes (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);

-- Las máquinas de un día («Pierna», «Pecho y tríceps»), en el orden en que
-- se hacen. 🔴 Tampoco se rehace de ningún sitio: la arma quien la usa.
CREATE TABLE IF NOT EXISTS rutinas (
    id          TEXT PRIMARY KEY,
    nombre      TEXT NOT NULL,
    maquinas    TEXT NOT NULL DEFAULT '[]',   -- JSON: ids de máquinas, en orden
    orden       INTEGER NOT NULL DEFAULT 0,
    creada      TEXT NOT NULL,
    actualizada TEXT NOT NULL
);

-- Lo que se come casi igual («Desayuno de siempre»), con lo que quien la usa
-- pesó: cada ingrediente con su cantidad, su unidad y sus calorías y macros
-- por esa cantidad. 🔴 Tampoco se rehace de ningún sitio: lo pesó él.
CREATE TABLE IF NOT EXISTS platillos (
    id           TEXT PRIMARY KEY,
    nombre       TEXT NOT NULL,
    ingredientes TEXT NOT NULL DEFAULT '[]',  -- JSON, la lista entera (ver platillos.py)
    orden        INTEGER NOT NULL DEFAULT 0,
    creada       TEXT NOT NULL,
    actualizada  TEXT NOT NULL
);

-- Lo que se añade a veces a una comida, en cantidad que cambia: tortillas,
-- un refresco, pan. Una sola cosa, con sus calorías y macros por `cantidad`
-- `unidad`. 🔴 Tampoco se rehace de ningún sitio: lo apuntó quien la usa.
CREATE TABLE IF NOT EXISTS complementos (
    id            TEXT PRIMARY KEY,
    nombre        TEXT NOT NULL,
    cantidad      REAL NOT NULL DEFAULT 1,
    unidad        TEXT NOT NULL DEFAULT 'pieza',
    kcal          REAL NOT NULL DEFAULT 0,
    proteina      REAL NOT NULL DEFAULT 0,
    carbohidratos REAL NOT NULL DEFAULT 0,
    grasa         REAL NOT NULL DEFAULT 0,
    orden         INTEGER NOT NULL DEFAULT 0,
    creada        TEXT NOT NULL,
    actualizada   TEXT NOT NULL
);

-- El plan de alimentación que le hizo su nutriólogo (plan.py), transcrito.
-- El original (PDF, foto o texto) se guarda tal cual en planes/. 🔴 Tampoco
-- se rehace de ningún sitio, y nada lo cambia solo: ni el modelo ni la app.
CREATE TABLE IF NOT EXISTS planes (
    id          TEXT PRIMARY KEY,
    nombre      TEXT NOT NULL,
    archivo     TEXT,                        -- el original, dentro de planes/
    notas       TEXT NOT NULL DEFAULT '',    -- indicaciones generales, con sus palabras
    objetivo_kcal          REAL,             -- lo que diga el plan al día; NULL si no lo dice
    objetivo_proteina      REAL,
    objetivo_carbohidratos REAL,
    objetivo_grasa         REAL,
    activo      INTEGER NOT NULL DEFAULT 0,  -- el que se sigue (uno como mucho)
    creado      TEXT NOT NULL,
    actualizado TEXT NOT NULL
);

-- Cada tiempo de comida del plan («Colación (11:00)») y los días en que toca.
CREATE TABLE IF NOT EXISTS plan_comidas (
    id       TEXT PRIMARY KEY,
    plan_id  TEXT NOT NULL REFERENCES planes(id) ON DELETE CASCADE,
    titulo   TEXT NOT NULL,
    momento  TEXT NOT NULL,                  -- desayuno | comida | cena | snack
    dias     TEXT NOT NULL DEFAULT '[0,1,2,3,4,5,6]',  -- JSON, 0 = lunes
    orden    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS plan_comidas_por_plan ON plan_comidas(plan_id);

-- Las opciones que da el plan para un tiempo, con sus palabras. `del_plan`:
-- 1 si las calorías las escribe el plan; 0 si las estimó el modelo.
CREATE TABLE IF NOT EXISTS plan_opciones (
    id             TEXT PRIMARY KEY,
    plan_comida_id TEXT NOT NULL REFERENCES plan_comidas(id) ON DELETE CASCADE,
    texto          TEXT NOT NULL,
    kcal           REAL NOT NULL DEFAULT 0,
    proteina       REAL NOT NULL DEFAULT 0,
    carbohidratos  REAL NOT NULL DEFAULT 0,
    grasa          REAL NOT NULL DEFAULT 0,
    del_plan       INTEGER NOT NULL DEFAULT 0,
    orden          INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS plan_opciones_por_comida ON plan_opciones(plan_comida_id);

-- La conversación con el asistente (asistente.py): lo que escribió quien la
-- usa y lo que contestó Claude, con sus propuestas (JSON, cada una con su
-- estado: pendiente | aplicada | descartada). 🔴 Tampoco se rehace de ningún
-- sitio. Las propuestas nunca cambian nada solas: se aplican con un botón,
-- por los mismos endpoints que el resto de la app.
CREATE TABLE IF NOT EXISTS asistente_mensajes (
    id          TEXT PRIMARY KEY,            -- el del teléfono en lo suyo
    rol         TEXT NOT NULL,               -- yo | claude
    texto       TEXT NOT NULL DEFAULT '',
    propuestas  TEXT NOT NULL DEFAULT '[]',
    responde_a  TEXT,                        -- en las de Claude: el mensaje al que contesta
    creada      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS asistente_por_fecha ON asistente_mensajes(creada);
"""

# Columnas que llegaron después de la primera versión. `CREATE TABLE IF NOT
# EXISTS` no toca una tabla que ya existe: sin esto, la base que ya hay en la
# máquina no las tendría y cada serie de cardio fallaría al guardarse. Sólo se
# añade, nunca se quita ni se renombra: así una base vieja abre con la app
# nueva y, si hiciera falta volver atrás, la app vieja ignora lo que sobra.
COLUMNAS_NUEVAS = [
    ("series", "minutos", "REAL"),
    ("series", "distancia", "REAL"),
    ("series", "kcal", "REAL"),
    ("comidas", "platillo_id", "TEXT"),
    ("maquinas", "catalogo_id", "TEXT"),
    # Lo comido del plan del nutriólogo: de qué tiempo y de qué opción. Sin
    # clave foránea: borrar un plan no toca lo que ya se comió.
    ("comidas", "plan_comida_id", "TEXT"),
    ("comidas", "plan_opcion_id", "TEXT"),
    # 0.6: cómo se hace cada máquina y las series de calentamiento.
    ("maquinas", "tempo", "TEXT"),
    ("maquinas", "tipo", "TEXT"),
    ("maquinas", "calentamientos", "INTEGER"),
    # SQLite admite NOT NULL al añadirla porque lleva valor por omisión: las
    # series que ya había quedan como series de trabajo, que es lo que eran.
    ("series", "calentamiento", "INTEGER NOT NULL DEFAULT 0"),
]


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _abrir() -> sqlite3.Connection:
    con = sqlite3.connect(config.ruta_base(), timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def iniciar() -> None:
    with conexion() as con:
        con.executescript(ESQUEMA)
        for tabla, columna, tipo in COLUMNAS_NUEVAS:
            if columna not in {f["name"] for f in con.execute(f"PRAGMA table_info({tabla})")}:
                con.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo}")


@contextmanager
def conexion() -> Iterator[sqlite3.Connection]:
    """Una conexión por operación, con commit al salir bien y rollback si no."""
    con = _abrir()
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def filas(cursor: sqlite3.Cursor) -> list[dict]:
    return [dict(f) for f in cursor.fetchall()]
