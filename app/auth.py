"""Autenticación, sesiones y control de acceso por rol."""
from datetime import timedelta
from functools import wraps

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import ahora, get_db, registrar, sello, uno

bp = Blueprint("auth", __name__)
MAX_INTENTOS = 5
MINUTOS_BLOQUEO = 15


def validar_clave(clave):
    if len(clave) < 8 or not any(c.isdigit() for c in clave) or not any(c.isalpha() for c in clave):
        return "La contraseña necesita 8 caracteres o más, con letras y números."
    return None


@bp.before_app_request
def cargar_usuario():
    g.user = None
    if "uid" in session:
        u = uno(get_db(), "SELECT * FROM usuario WHERE id=? AND activo=1", session["uid"])
        # Si la clave cambió (p. ej., restablecida), la sesión anterior deja de valer.
        if u and session.get("marca") == u["clave_hash"][-16:]:
            g.user = u
        else:
            session.clear()
    if (g.user and g.user["debe_cambiar"]
            and request.endpoint not in ("auth.cambiar_clave", "auth.salir", "static")):
        return redirect(url_for("auth.cambiar_clave"))
    return None


def roles(*permitidos):
    """Protege una vista: exige sesión y uno de los roles indicados."""
    def decorador(vista):
        @wraps(vista)
        def envoltura(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.entrar"))
            if permitidos and g.user["rol"] not in permitidos:
                abort(403, "Su rol no tiene permiso para esta sección.")
            return vista(*args, **kwargs)
        return envoltura
    return decorador


@bp.route("/login", methods=["GET", "POST"])
def entrar():
    if request.method == "POST":
        db = get_db()
        u = uno(db, "SELECT * FROM usuario WHERE usuario=?", request.form.get("usuario", "").strip())
        if u and u["bloqueado_hasta"] and u["bloqueado_hasta"] > sello():
            flash("Cuenta bloqueada temporalmente por intentos fallidos.", "danger")
        elif u and u["activo"] and check_password_hash(u["clave_hash"], request.form.get("clave", "")):
            db.execute("UPDATE usuario SET intentos=0, bloqueado_hasta=NULL WHERE id=?", (u["id"],))
            registrar(db, u["id"], "ingreso", "usuario", u["id"])
            db.commit()
            session.clear()
            session.permanent = True
            session["uid"], session["marca"] = u["id"], u["clave_hash"][-16:]
            return redirect(url_for("panel.inicio"))
        else:
            if u:
                n = u["intentos"] + 1
                hasta = sello(ahora() + timedelta(minutes=MINUTOS_BLOQUEO)) if n >= MAX_INTENTOS else None
                db.execute("UPDATE usuario SET intentos=?, bloqueado_hasta=? WHERE id=?",
                           (0 if hasta else n, hasta, u["id"]))
                registrar(db, u["id"], "ingreso_fallido", "usuario", u["id"])
                db.commit()
            flash("Usuario o contraseña incorrectos.", "danger")
    return render_template("login.html")


@bp.route("/salir", methods=["POST"])
def salir():
    session.clear()
    return redirect(url_for("auth.entrar"))


@bp.route("/recuperar", methods=["GET", "POST"])
def recuperar():
    if request.method == "POST":
        db = get_db()
        db.execute("UPDATE usuario SET pide_reset=1 WHERE usuario=? AND activo=1",
                   (request.form.get("usuario", "").strip(),))
        db.commit()
        # Respuesta idéntica exista o no el usuario.
        flash("Si el usuario existe, el administrador recibirá su solicitud.", "ok")
        return redirect(url_for("auth.entrar"))
    return render_template("recuperar.html")


@bp.route("/cambiar-clave", methods=["GET", "POST"])
@roles()
def cambiar_clave():
    if request.method == "POST":
        actual, nueva = request.form.get("actual", ""), request.form.get("nueva", "")
        error = validar_clave(nueva)
        if not check_password_hash(g.user["clave_hash"], actual):
            error = "La contraseña actual no es correcta."
        elif nueva != request.form.get("repetir"):
            error = "Las contraseñas nuevas no coinciden."
        elif nueva == actual:
            error = "La contraseña nueva debe ser distinta."
        if error:
            flash(error, "danger")
        else:
            db = get_db()
            nuevo_hash = generate_password_hash(nueva)
            db.execute("UPDATE usuario SET clave_hash=?, debe_cambiar=0 WHERE id=?",
                       (nuevo_hash, g.user["id"]))
            registrar(db, g.user["id"], "cambiar_clave", "usuario", g.user["id"])
            db.commit()
            session["marca"] = nuevo_hash[-16:]
            flash("Contraseña actualizada.", "ok")
            return redirect(url_for("panel.inicio"))
    return render_template("cambiar_clave.html")
