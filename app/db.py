"""Acceso a la base de datos y bitácora de auditoría."""
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import current_app, g

ZONA = ZoneInfo("America/Lima")
FORMATO = "%Y-%m-%d %H:%M:%S"


def ahora():
    return datetime.now(ZONA).replace(tzinfo=None)


def sello(momento=None):
    return (momento or ahora()).strftime(FORMATO)


def conectar(ruta):
    con = sqlite3.connect(ruta)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def get_db():
    if "db" not in g:
        g.db = conectar(current_app.config["DATABASE"])
    return g.db


def cerrar_db(_error=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def crear_esquema(ruta):
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    con = conectar(ruta)
    con.executescript((Path(__file__).parent / "schema.sql").read_text(encoding="utf-8"))
    con.commit()
    con.close()


def uno(con, sql, *params):
    return con.execute(sql, params).fetchone()


def todos(con, sql, *params):
    return con.execute(sql, params).fetchall()


def insertar(con, tabla, **campos):
    # Los nombres de tabla y columna los fija el código, nunca el usuario.
    columnas = ", ".join(campos)
    marcas = ", ".join("?" * len(campos))
    cur = con.execute(f"INSERT INTO {tabla} ({columnas}) VALUES ({marcas})", list(campos.values()))
    return cur.lastrowid


def registrar(con, usuario_id, accion, entidad, entidad_id=None, detalle="", momento=None):
    insertar(con, "bitacora", usuario_id=usuario_id, accion=accion, entidad=entidad,
             entidad_id=entidad_id, detalle=detalle, fecha=sello(momento))
