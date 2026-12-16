"""Entradas, salidas y saldos por moneda y cuenta."""
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from . import services
from .auth import roles
from .db import get_db, todos

bp = Blueprint("caja", __name__, url_prefix="/caja")


@bp.route("/")
@roles("administrador", "operador", "socio")
def inicio():
    db = get_db()
    cuenta = request.args.get("cuenta", type=int)
    sql = ("SELECT v.*, c.nombre AS cuenta, m.codigo AS moneda, u.nombre AS usuario FROM movimiento v "
           "JOIN cuenta c ON c.id=v.cuenta_id JOIN moneda m ON m.id=c.moneda_id "
           "JOIN usuario u ON u.id=v.usuario_id")
    params = []
    if cuenta:
        sql += " WHERE v.cuenta_id=?"
        params.append(cuenta)
    return render_template("caja.html", cuentas=services.cuentas_con_saldo(db), sel=cuenta,
                           movimientos=todos(db, sql + " ORDER BY v.fecha DESC, v.id DESC LIMIT 60", *params))


@bp.route("/movimiento", methods=["POST"])
@roles("administrador")
def ajuste():
    db = get_db()
    tipo = request.form.get("tipo")
    concepto = request.form.get("concepto", "").strip()
    if tipo not in ("entrada", "salida") or not concepto:
        raise services.ReglaNegocio("Indique el tipo y el concepto del movimiento.")
    services.movimiento(db, g.user["id"], request.form.get("cuenta_id", type=int), tipo,
                        services.a_centimos(request.form.get("monto", "")), concepto)
    db.commit()
    flash("Movimiento registrado.", "ok")
    return redirect(url_for("caja.inicio"))


@bp.route("/transferencia", methods=["POST"])
@roles("administrador", "operador")
def transferencia():
    db = get_db()
    f = request.form
    services.transferir(db, g.user["id"], f.get("desde", type=int), f.get("hacia", type=int),
                        f.get("sale", ""), f.get("entra", ""), f.get("concepto", ""))
    db.commit()
    flash("Operación entre cuentas registrada.", "ok")
    return redirect(url_for("caja.inicio"))
