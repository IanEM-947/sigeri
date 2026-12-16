"""Clientes y destinatarios: historial, frecuencia y baja lógica."""
import re
import sqlite3
from datetime import timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import roles
from .db import ahora, get_db, insertar, registrar, sello, todos, uno

bp = Blueprint("clientes", __name__, url_prefix="/clientes")
GESTION = ("administrador", "operador", "publicista")
FORMATOS_DOC = {"DNI": r"\d{8}", "CE": r"[A-Z0-9]{9,12}", "PAS": r"[A-Z0-9]{6,12}",
                "CC": r"\d{6,10}", "NIE": r"[XYZ]\d{7}[A-Z]"}


def cliente_o_404(cid):
    c = uno(get_db(), "SELECT c.*, p.nombre AS pais, u.nombre AS publicista FROM cliente c "
                      "JOIN pais p ON p.id=c.pais_id LEFT JOIN usuario u ON u.id=c.publicista_id "
                      "WHERE c.id=?", cid)
    if c is None:
        abort(404, "El cliente no existe.")
    if g.user["rol"] == "publicista" and c["publicista_id"] != g.user["id"]:
        abort(403, "Solo puede ver a sus clientes referidos.")
    return c


def frecuencia(db, cid):
    n = uno(db, "SELECT COUNT(*) n FROM remesa WHERE cliente_id=? AND estado<>'anulada' "
                "AND creado_en >= ?", cid, sello(ahora() - timedelta(days=90)))["n"]
    return "Frecuente" if n >= 6 else "Ocasional" if n >= 2 else "Nuevo"


@bp.route("/")
@roles(*GESTION)
def lista():
    q = request.args.get("q", "").strip()
    sql = """SELECT c.*, p.nombre AS pais, COUNT(r.id) AS operaciones, MAX(r.creado_en) AS ultima
             FROM cliente c JOIN pais p ON p.id=c.pais_id
             LEFT JOIN remesa r ON r.cliente_id=c.id AND r.estado<>'anulada'
             WHERE (c.nombre LIKE ? OR c.num_doc LIKE ?)"""
    params = [f"%{q}%", f"%{q}%"]
    if g.user["rol"] == "publicista":
        sql += " AND c.publicista_id=?"
        params.append(g.user["id"])
    filas = todos(get_db(), sql + " GROUP BY c.id ORDER BY c.activo DESC, c.nombre", *params)
    return render_template("clientes.html", filas=filas, q=q)


def _datos_cliente(form):
    tipo = form.get("tipo_doc", "")
    datos = {"tipo_doc": tipo, "num_doc": form.get("num_doc", "").strip().upper(),
             "nombre": " ".join(form.get("nombre", "").split()),
             "telefono": form.get("telefono", "").strip(),
             "pais_id": form.get("pais_id", type=int)}
    if tipo not in FORMATOS_DOC or not re.fullmatch(FORMATOS_DOC[tipo], datos["num_doc"]):
        return datos, "El número no cumple el formato del tipo de documento."
    if len(datos["nombre"]) < 5:
        return datos, "Escriba nombres y apellidos completos."
    if datos["telefono"] and not re.fullmatch(r"\+?[\d ]{7,16}", datos["telefono"]):
        return datos, "El teléfono solo admite dígitos, espacios y el signo +."
    if uno(get_db(), "SELECT 1 FROM pais WHERE id=?", datos["pais_id"]) is None:
        return datos, "Seleccione un país."
    return datos, None


@bp.route("/nuevo", methods=["GET", "POST"])
@bp.route("/<int:cid>/editar", methods=["GET", "POST"])
@roles(*GESTION)
def formulario(cid=None):
    db = get_db()
    actual = cliente_o_404(cid) if cid else None
    datos = dict(actual) if actual else {}
    if request.method == "POST":
        datos, error = _datos_cliente(request.form)
        if g.user["rol"] == "publicista":
            publicista = g.user["id"]
        else:
            publicista = request.form.get("publicista_id", type=int)
            if publicista and uno(db, "SELECT 1 FROM usuario WHERE id=? AND rol='publicista'",
                                  publicista) is None:
                error = "Publicista no válido."
        if not error:
            try:
                if actual:
                    db.execute("UPDATE cliente SET tipo_doc=?, num_doc=?, nombre=?, telefono=?, "
                               "pais_id=?, publicista_id=? WHERE id=?",
                               (*datos.values(), publicista, cid))
                else:
                    cid = insertar(db, "cliente", **datos, publicista_id=publicista, creado_en=sello())
                registrar(db, g.user["id"], "editar" if actual else "crear", "cliente", cid,
                          datos["nombre"])
                db.commit()
                flash("Cliente guardado.", "ok")
                return redirect(url_for("clientes.detalle", cid=cid))
            except sqlite3.IntegrityError:
                db.rollback()
                error = "Ya existe un cliente con ese documento."
        flash(error, "danger")
        datos["publicista_id"] = publicista
    return render_template(
        "cliente_form.html", d=datos, editar=actual is not None, tipos=list(FORMATOS_DOC),
        paises=todos(db, "SELECT * FROM pais ORDER BY id"),
        publicistas=todos(db, "SELECT id, nombre FROM usuario WHERE rol='publicista' AND activo=1"))


@bp.route("/<int:cid>")
@roles(*GESTION)
def detalle(cid):
    db = get_db()
    c = cliente_o_404(cid)
    destinatarios = todos(db, "SELECT d.*, p.nombre AS pais FROM destinatario d JOIN pais p "
                              "ON p.id=d.pais_id WHERE cliente_id=? ORDER BY activo DESC, nombre", cid)
    historial = todos(db, "SELECT r.*, d.nombre AS destinatario, m.codigo AS mon_o FROM remesa r "
                          "JOIN destinatario d ON d.id=r.destinatario_id JOIN tasa t ON t.id=r.tasa_id "
                          "JOIN moneda m ON m.id=t.origen_id WHERE r.cliente_id=? ORDER BY r.id DESC", cid)
    return render_template("cliente.html", c=c, destinatarios=destinatarios, historial=historial,
                           frecuencia=frecuencia(db, cid))


@bp.route("/<int:cid>/estado", methods=["POST"])
@roles("administrador", "operador")
def alternar(cid):
    db = get_db()
    c = cliente_o_404(cid)
    db.execute("UPDATE cliente SET activo=? WHERE id=?", (1 - c["activo"], cid))
    registrar(db, g.user["id"], "baja" if c["activo"] else "reactivar", "cliente", cid, c["nombre"])
    db.commit()
    flash("Cliente dado de baja." if c["activo"] else "Cliente reactivado.", "ok")
    return redirect(url_for("clientes.detalle", cid=cid))


@bp.route("/<int:cid>/destinatarios/nuevo", methods=["GET", "POST"])
@bp.route("/<int:cid>/destinatarios/<int:did>", methods=["GET", "POST"])
@roles(*GESTION)
def destinatario(cid, did=None):
    db = get_db()
    c = cliente_o_404(cid)
    d = {}
    if did:
        fila = uno(db, "SELECT * FROM destinatario WHERE id=? AND cliente_id=?", did, cid)
        if fila is None:
            abort(404, "El destinatario no existe.")
        d = dict(fila)
    if request.method == "POST":
        d = {k: " ".join(request.form.get(k, "").split()) for k in ("nombre", "documento", "banco", "cuenta")}
        d["pais_id"] = request.form.get("pais_id", type=int)
        pais_ok = uno(db, "SELECT 1 FROM pais WHERE id=?", d["pais_id"])
        if not all(d.values()) or not pais_ok:
            flash("Complete todos los campos del destinatario.", "danger")
        else:
            if did:
                db.execute("UPDATE destinatario SET nombre=?, documento=?, banco=?, cuenta=?, pais_id=?, "
                           "activo=? WHERE id=?", (*d.values(), 1 if request.form.get("activo") else 0, did))
            else:
                did = insertar(db, "destinatario", cliente_id=cid, **d)
            registrar(db, g.user["id"], "guardar", "destinatario", did, d["nombre"])
            db.commit()
            flash("Destinatario guardado.", "ok")
            return redirect(url_for("clientes.detalle", cid=cid))
    return render_template("destinatario_form.html", c=c, d=d, did=did,
                           paises=todos(db, "SELECT * FROM pais ORDER BY id"))
