"""Seguimiento público de una remesa: lo ve quien escanea el QR, sin iniciar sesión.

Solo muestra el país de origen y de destino, el estado y las fechas de cada paso.
No muestra nombres, montos ni cuentas. El enlace lleva una clave que no se puede adivinar.
"""
import hashlib
import hmac
import os

import segno
from flask import Blueprint, abort, current_app, jsonify, render_template, request, url_for

from . import services
from .db import get_db, todos, uno

bp = Blueprint("seguimiento", __name__)


def clave(codigo):
    """Clave corta calculada con el secreto del sistema; sirve para armar el enlace."""
    secreto = current_app.config["SECRET_KEY"].encode()
    return hmac.new(secreto, codigo.encode(), hashlib.sha256).hexdigest()[:12]


def enlace(codigo):
    """Enlace que lleva el QR. Si se definió SIGERI_URL_PUBLICA (por ejemplo la dirección de
    la computadora en el Wi-Fi), se usa esa; así el celular no recibe un enlace a 127.0.0.1."""
    base = os.environ.get("SIGERI_URL_PUBLICA", "").rstrip("/")
    if base:
        return base + url_for("seguimiento.ver", codigo=codigo, clave=clave(codigo))
    return url_for("seguimiento.ver", codigo=codigo, clave=clave(codigo), _external=True)


def qr_svg(codigo):
    """Código QR del enlace de seguimiento, listo para pegar en la página."""
    return segno.make(enlace(codigo), error="m").svg_inline(
        scale=5, border=2, dark="#0e3b3c", light="#ffffff", omitsize=True, svgclass="qr")


def _datos(codigo, k):
    if not hmac.compare_digest(k, clave(codigo)):
        abort(404, "El enlace de seguimiento no es válido.")
    db = get_db()
    r = uno(db, "SELECT r.id, r.codigo, r.estado, po.nombre AS origen, pd.nombre AS destino "
                "FROM remesa r JOIN pais po ON po.id=r.pais_origen_id "
                "JOIN pais pd ON pd.id=r.pais_destino_id WHERE r.codigo=?", codigo)
    if r is None:
        abort(404, "El enlace de seguimiento no es válido.")
    fechas = {h["estado"]: h["fecha"] for h in todos(
        db, "SELECT estado, MAX(fecha) AS fecha FROM remesa_historial WHERE remesa_id=? GROUP BY estado", r["id"])}
    pasos = [{"clave": e, "nombre": services.NOMBRE_ESTADO[e], "fecha": fechas.get(e)} for e in services.FLUJO]
    return r, pasos


@bp.route("/seguimiento/<codigo>/<clave>")
def ver(codigo, clave):
    r, pasos = _datos(codigo, clave)
    actual = services.FLUJO.index(r["estado"]) if r["estado"] in services.FLUJO else -1
    return render_template("seguimiento.html", r=r, pasos=pasos, actual=actual)


@bp.route("/seguimiento/<codigo>/<clave>/estado.json")
def estado(codigo, clave):
    r, pasos = _datos(codigo, clave)
    resp = jsonify({"estado": r["estado"], "nombre": services.NOMBRE_ESTADO[r["estado"]]})
    resp.headers["Cache-Control"] = "no-store"
    return resp
