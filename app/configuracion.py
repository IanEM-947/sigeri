"""Tasas, catálogos, reglas de comisión, usuarios y bitácora."""
import math
import secrets
import sqlite3

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .auth import roles
from .db import get_db, insertar, registrar, sello, todos, uno
from .services import ReglaNegocio

bp = Blueprint("config", __name__)
ROLES = ("administrador", "operador", "publicista", "socio")


def _numero(nombre, minimo=0, maximo=1e12):
    try:
        v = float(request.form.get(nombre, "").replace(",", "."))
    except ValueError:
        raise ReglaNegocio(f"El campo «{nombre}» debe ser numérico.")
    if not math.isfinite(v) or not minimo <= v <= maximo:
        raise ReglaNegocio(f"El campo «{nombre}» está fuera de rango.")
    return v


@bp.route("/tasas", methods=["GET", "POST"])
@roles()
def tasas():
    db = get_db()
    if request.method == "POST":
        if g.user["rol"] != "administrador":
            abort(403, "Solo el administrador actualiza las tasas.")
        o, d = request.form.get("origen_id", type=int), request.form.get("destino_id", type=int)
        ref, tasa = _numero("tasa_ref", 1e-9), _numero("tasa", 1e-9)
        comision = _numero("comision_pct", 0, 99)
        if o == d:
            raise ReglaNegocio("Las monedas deben ser distintas.")
        if tasa > ref:
            raise ReglaNegocio("La tasa ofrecida no puede superar la tasa de mercado.")
        for m in (o, d):
            if uno(db, "SELECT 1 FROM moneda WHERE id=? AND activo=1", m) is None:
                raise ReglaNegocio("Seleccione monedas activas.")
        db.execute("UPDATE tasa SET vigente=0 WHERE origen_id=? AND destino_id=?", (o, d))
        tid = insertar(db, "tasa", origen_id=o, destino_id=d, tasa_ref=ref, tasa=tasa,
                       comision_pct=comision, creado_en=sello(), usuario_id=g.user["id"])
        registrar(db, g.user["id"], "actualizar", "tasa", tid, f"{tasa} (ref. {ref})")
        db.commit()
        flash("Tasa vigente actualizada.", "ok")
        return redirect(url_for("config.tasas"))
    filas = todos(db, "SELECT t.*, o.codigo AS o, d.codigo AS d, u.nombre AS usuario FROM tasa t "
                      "JOIN moneda o ON o.id=t.origen_id JOIN moneda d ON d.id=t.destino_id "
                      "JOIN usuario u ON u.id=t.usuario_id WHERE vigente=1 ORDER BY o.codigo, d.codigo")
    return render_template("tasas.html", filas=filas,
                           monedas=todos(db, "SELECT * FROM moneda WHERE activo=1 ORDER BY codigo"))


CATALOGOS = {"monedas": "moneda", "medios": "medio_pago", "cuentas": "cuenta"}


@bp.route("/catalogos", methods=["GET", "POST"])
@roles("administrador")
def catalogos():
    db = get_db()
    if request.method == "POST":
        cat = request.form.get("catalogo")
        if cat not in CATALOGOS:
            abort(400)
        tabla, fid = CATALOGOS[cat], request.form.get("id", type=int)
        try:
            if request.form.get("accion") == "alternar":
                db.execute(f"UPDATE {tabla} SET activo=1-activo WHERE id=?", (fid,))
                accion = "baja_o_alta"
            elif request.form.get("accion") == "referencia" and cat == "monedas":
                db.execute("UPDATE moneda SET usd_ref=? WHERE id=?", (_numero("usd_ref", 1e-9), fid))
                accion = "actualizar"
            else:
                nombre = request.form.get("nombre", "").strip()
                if not nombre:
                    raise ReglaNegocio("El nombre es obligatorio.")
                campos = {"nombre": nombre}
                if cat == "monedas":
                    codigo = request.form.get("codigo", "").strip().upper()
                    if not 3 <= len(codigo) <= 5 or not codigo.isalpha():
                        raise ReglaNegocio("El código de moneda tiene de 3 a 5 letras.")
                    campos.update(codigo=codigo, usd_ref=_numero("usd_ref", 1e-9))
                elif cat == "cuentas":
                    campos.update(moneda_id=request.form.get("moneda_id", type=int),
                                  minimo_c=round(_numero("minimo") * 100))
                fid, accion = insertar(db, tabla, **campos), "crear"
            registrar(db, g.user["id"], accion, tabla, fid)
            db.commit()
            flash("Catálogo actualizado.", "ok")
        except sqlite3.IntegrityError:
            db.rollback()
            flash("Registro duplicado o datos incompletos.", "danger")
        return redirect(url_for("config.catalogos"))
    return render_template(
        "catalogos.html", monedas=todos(db, "SELECT * FROM moneda ORDER BY codigo"),
        medios=todos(db, "SELECT * FROM medio_pago ORDER BY nombre"),
        cuentas=todos(db, "SELECT c.*, m.codigo AS moneda FROM cuenta c JOIN moneda m "
                          "ON m.id=c.moneda_id ORDER BY m.codigo"))


@bp.route("/reglas", methods=["GET", "POST"])
@roles("administrador")
def reglas():
    db = get_db()
    if request.method == "POST":
        if request.form.get("accion") == "alternar":
            rid = request.form.get("id", type=int)
            db.execute("UPDATE regla_comision SET activo=1-activo WHERE id=?", (rid,))
        else:
            tipo, base = request.form.get("tipo"), request.form.get("base")
            if tipo not in ("publicista", "socio") or base not in ("ganancia", "monto"):
                raise ReglaNegocio("Seleccione el tipo y la base de la regla.")
            usuario = request.form.get("usuario_id", type=int) if tipo == "publicista" else None
            if usuario and uno(db, "SELECT 1 FROM usuario WHERE id=? AND rol='publicista'", usuario) is None:
                raise ReglaNegocio("Publicista no válido.")
            pct = _numero("porcentaje", 0, 100)
            db.execute("UPDATE regla_comision SET activo=0 WHERE tipo=? AND usuario_id IS ?", (tipo, usuario))
            rid = insertar(db, "regla_comision", tipo=tipo, usuario_id=usuario, base=base, porcentaje=pct)
        registrar(db, g.user["id"], "guardar", "regla_comision", rid)
        db.commit()
        flash("Regla guardada. Se aplica a las remesas nuevas.", "ok")
        return redirect(url_for("config.reglas"))
    return render_template(
        "reglas.html",
        filas=todos(db, "SELECT r.*, u.nombre AS usuario FROM regla_comision r LEFT JOIN usuario u "
                        "ON u.id=r.usuario_id ORDER BY r.activo DESC, r.tipo, r.id"),
        publicistas=todos(db, "SELECT id, nombre FROM usuario WHERE rol='publicista' AND activo=1"))


@bp.route("/usuarios", methods=["GET", "POST"])
@roles("administrador")
def usuarios():
    db = get_db()
    temporal = None
    if request.method == "POST":
        accion, uid = request.form.get("accion"), request.form.get("id", type=int)
        if accion == "alternar":
            if uid == g.user["id"]:
                raise ReglaNegocio("No puede darse de baja a sí mismo.")
            db.execute("UPDATE usuario SET activo=1-activo WHERE id=?", (uid,))
        else:
            clave = "Tmp-" + secrets.token_hex(4) + "7a"
            if accion == "restablecer":
                db.execute("UPDATE usuario SET clave_hash=?, debe_cambiar=1, pide_reset=0, intentos=0, "
                           "bloqueado_hasta=NULL WHERE id=? AND id<>?",
                           (generate_password_hash(clave), uid, g.user["id"]))
                fila = uno(db, "SELECT usuario FROM usuario WHERE id=?", uid)
                login = fila["usuario"] if fila else ""
            else:
                login = request.form.get("usuario", "").strip().lower()
                nombre, rol = request.form.get("nombre", "").strip(), request.form.get("rol")
                if len(login) < 4 or not nombre or rol not in ROLES:
                    raise ReglaNegocio("Complete usuario (mín. 4 caracteres), nombre y rol.")
                try:
                    uid = insertar(db, "usuario", usuario=login, nombre=nombre, rol=rol,
                                   clave_hash=generate_password_hash(clave), debe_cambiar=1)
                except sqlite3.IntegrityError:
                    raise ReglaNegocio("Ese nombre de usuario ya existe.")
            temporal = (login, clave)
        registrar(db, g.user["id"], accion or "crear", "usuario", uid)
        db.commit()
    return render_template("usuarios.html", temporal=temporal, ROLES=ROLES,
                           filas=todos(db, "SELECT * FROM usuario ORDER BY activo DESC, rol, usuario"))


@bp.route("/bitacora")
@roles("administrador")
def bitacora():
    q = request.args.get("q", "").strip()
    filas = todos(get_db(), "SELECT b.*, u.usuario FROM bitacora b LEFT JOIN usuario u ON u.id=b.usuario_id "
                            "WHERE COALESCE(u.usuario,'') LIKE ? OR b.entidad LIKE ? OR b.accion LIKE ? "
                            "ORDER BY b.id DESC LIMIT 150", *[f"%{q}%"] * 3)
    return render_template("bitacora.html", filas=filas, q=q)
