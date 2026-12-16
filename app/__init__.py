"""SIGERI: Sistema Integrado de Gestión de Remesas Internacionales."""
import os
import secrets
from pathlib import Path

from flask import Flask, abort, g, redirect, render_template, request, session, url_for

from . import db, services


def _clave_secreta(carpeta):
    """Usa SECRET_KEY del entorno o genera una local fuera del repositorio."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    archivo = Path(carpeta) / "secret_key"
    if not archivo.exists():
        archivo.parent.mkdir(parents=True, exist_ok=True)
        archivo.write_text(secrets.token_hex(32), encoding="utf-8")
    return archivo.read_text(encoding="utf-8")


def formato_dinero(centimos):
    texto = f"{(centimos or 0) / 100:,.2f}"
    return texto.replace(",", " ")


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(DATABASE=str(Path(app.instance_path) / "sigeri.db"),
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      PERMANENT_SESSION_LIFETIME=3600, CSRF=True)
    app.config.update(config or {})
    app.config.setdefault("SECRET_KEY", None)
    app.config["SECRET_KEY"] = app.config["SECRET_KEY"] or _clave_secreta(app.instance_path)
    app.teardown_appcontext(db.cerrar_db)

    from . import asistente, auth, caja, clientes, configuracion, panel, remesas, reportes, seguimiento
    for modulo in (auth, panel, clientes, remesas, caja, configuracion, reportes, asistente, seguimiento):
        app.register_blueprint(modulo.bp)

    app.add_template_filter(formato_dinero, "dinero")
    app.add_template_filter(lambda v: f"{v:.8f}".rstrip("0").rstrip("."), "tasa")
    app.add_template_filter(lambda v: f"{v[8:10]}/{v[5:7]}/{v[:4]} {v[11:16]}" if v else "—", "fecha")

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]

    @app.before_request
    def proteger_csrf():
        if request.method == "POST" and app.config["CSRF"]:
            enviado = request.form.get("csrf", "")
            if not secrets.compare_digest(enviado.encode(), session.get("csrf", "").encode()) or not enviado:
                abort(400, "Formulario caducado. Recargue la página e intente de nuevo.")

    @app.context_processor
    def comunes():
        avisos = services.alertas(db.get_db(), g.user["rol"]) if g.get("user") else []
        return {"csrf_token": csrf_token, "ESTADOS": services.NOMBRE_ESTADO, "avisos": avisos}

    @app.after_request
    def cabeceras(resp):
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'"
        return resp

    for codigo, titulo in ((400, "Solicitud no válida"), (403, "Acceso no autorizado"),
                           (404, "Página no encontrada")):
        def manejar(e, titulo=titulo):
            return render_template("error.html", titulo=titulo, detalle=e.description), e.code
        app.register_error_handler(codigo, manejar)

    @app.errorhandler(services.ReglaNegocio)
    def regla(e):
        db.get_db().rollback()
        from flask import flash
        flash(str(e), "danger")
        return redirect(request.referrer or url_for("panel.inicio"))

    return app
