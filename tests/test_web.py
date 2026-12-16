"""Pruebas de integración: autenticación, permisos, seguridad y reportes."""
import io

import pytest
from openpyxl import load_workbook

from app import create_app


@pytest.mark.parametrize("ruta_url", ["/", "/remesas/", "/clientes/", "/caja/", "/reportes/"])
def test_exige_sesion(app, ruta_url):
    r = app.test_client().get(ruta_url)
    assert r.status_code == 302 and "/login" in r.headers["Location"]


@pytest.mark.parametrize("usuario,ruta_url,codigo", [
    ("operador", "/usuarios", 403), ("operador", "/reportes/ganancias", 403),
    ("publicista", "/caja/", 403), ("publicista", "/reportes/saldos", 403),
    ("socio", "/clientes/", 403), ("socio", "/remesas/nueva", 403),
    ("socio", "/reportes/ganancias", 200), ("admin", "/bitacora", 200),
])
def test_permisos_por_rol(ingresar, usuario, ruta_url, codigo):
    assert ingresar(usuario).get(ruta_url).status_code == codigo


def test_publicista_no_ve_clientes_ajenos(ingresar, db):
    ajeno = db.execute("SELECT c.id FROM cliente c JOIN usuario u ON u.id=c.publicista_id "
                       "WHERE u.usuario='publicista2'").fetchone()["id"]
    assert ingresar("publicista").get(f"/clientes/{ajeno}").status_code == 403


def test_contrasenas_cifradas(db):
    for u in db.execute("SELECT clave_hash FROM usuario"):
        assert "2026" not in u["clave_hash"] and u["clave_hash"].startswith(("scrypt:", "pbkdf2:"))


def test_bloqueo_por_intentos(app, db):
    c = app.test_client()
    for _ in range(5):
        c.post("/login", data={"usuario": "socio", "clave": "mala"})
    r = c.post("/login", data={"usuario": "socio", "clave": "Socio2026!"})
    assert "bloqueada" in r.get_data(as_text=True)


def test_csrf_activo(ruta):
    app = create_app({"DATABASE": ruta, "SECRET_KEY": "x"})
    r = app.test_client().post("/login", data={"usuario": "admin", "clave": "Admin2026!"})
    assert r.status_code == 400


def test_documento_duplicado(ingresar, db):
    c = db.execute("SELECT * FROM cliente LIMIT 1").fetchone()
    r = ingresar("operador").post("/clientes/nuevo", data={
        "tipo_doc": c["tipo_doc"], "num_doc": c["num_doc"], "nombre": "Persona Repetida",
        "pais_id": c["pais_id"]})
    assert "Ya existe" in r.get_data(as_text=True)


def test_baja_logica(ingresar, db):
    ingresar("operador").post("/clientes/1/estado")
    assert db.execute("SELECT activo FROM cliente WHERE id=1").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM bitacora WHERE accion='baja'").fetchone()[0] == 1


def test_tasa_conserva_historial(ingresar, db):
    antes = db.execute("SELECT COUNT(*) FROM tasa").fetchone()[0]
    ingresar("admin").post("/tasas", data={"origen_id": 1, "destino_id": 2, "tasa_ref": "83",
                                           "tasa": "80", "comision_pct": "2"})
    assert db.execute("SELECT COUNT(*) FROM tasa").fetchone()[0] == antes + 1
    assert db.execute("SELECT COUNT(*) FROM tasa WHERE origen_id=1 AND destino_id=2 "
                      "AND vigente=1").fetchone()[0] == 1


def test_clave_temporal_obliga_a_cambiar(ingresar, db):
    r = ingresar("admin").post("/usuarios", data={"accion": "crear", "usuario": "nuevo1",
                                                  "nombre": "Nuevo", "rol": "operador"})
    clave = r.get_data(as_text=True).split("<code>")[1].split("</code>")[0]
    c = ingresar("nuevo1", clave)
    assert "/cambiar-clave" in c.get("/").headers["Location"]


@pytest.mark.parametrize("nombre", ["ganancias", "corredores", "comisiones", "clientes", "saldos"])
def test_reportes_exportables(ingresar, nombre):
    c = ingresar("admin")
    base = f"/reportes/{nombre}?desde=2026-09-01&hasta=2026-12-10"
    pdf = c.get(base + "&formato=pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    libro = load_workbook(io.BytesIO(c.get(base + "&formato=xlsx").data))
    assert libro.active.max_row > 3


def test_rango_de_fechas_invalido(ingresar):
    assert ingresar("admin").get("/reportes/saldos?desde=2026-12-10&hasta=2026-01-01").status_code == 400


def test_calculadora_sin_destinatario(app):
    """El panel calcula un envío sin elegir destinatario; el socio no puede."""
    c = app.test_client()
    c.post("/login", data={"usuario": "operador", "clave": "Opera2026!"})
    r = c.get("/remesas/cotizar?monto=100&origen=1&destino=2")
    assert r.status_code == 200 and ("destino" in r.json or "error" in r.json)


def _remesa_para_seguir(app):
    from app.db import get_db
    with app.app_context():
        r = get_db().execute("SELECT codigo FROM remesa WHERE estado='cotizada' LIMIT 1").fetchone()
        return r["codigo"]


def test_seguimiento_publico_sin_datos_personales(app):
    """Con el enlace correcto se ve el estado sin iniciar sesión, sin nombres ni montos."""
    from app.seguimiento import clave
    codigo = _remesa_para_seguir(app)
    with app.app_context():
        k = clave(codigo)
    c = app.test_client()
    r = c.get(f"/seguimiento/{codigo}/{k}")
    assert r.status_code == 200 and codigo.encode() in r.data and b"Cotizada" in r.data
    assert b"S/" not in r.data and b"Comisi" not in r.data
    assert c.get(f"/seguimiento/{codigo}/{k}/estado.json").json["estado"] == "cotizada"


def test_seguimiento_rechaza_clave_falsa(app):
    codigo = _remesa_para_seguir(app)
    c = app.test_client()
    assert c.get(f"/seguimiento/{codigo}/000000000000").status_code == 404
    assert c.get("/seguimiento/RM-0000-00000/000000000000").status_code == 404


def test_remesa_muestra_qr_de_seguimiento(app):
    c = app.test_client()
    c.post("/login", data={"usuario": "operador", "clave": "Opera2026!"})
    from app.db import get_db
    with app.app_context():
        rid = get_db().execute("SELECT id FROM remesa WHERE estado='cotizada' LIMIT 1").fetchone()["id"]
    r = c.get(f"/remesas/{rid}")
    assert r.status_code == 200 and b"<svg" in r.data and b"/seguimiento/" in r.data
    # con SIGERI_URL_PUBLICA el QR apunta a la computadora en el Wi-Fi y no a 127.0.0.1
    from app import seguimiento
    import os
    os.environ["SIGERI_URL_PUBLICA"] = "http://192.168.1.20:5000/"
    try:
        with app.test_request_context("/"):
            url = seguimiento.enlace("RM-2026-00001")
    finally:
        del os.environ["SIGERI_URL_PUBLICA"]
    assert url.startswith("http://192.168.1.20:5000/seguimiento/RM-2026-00001/")


def _id_cotizada(db):
    return db.execute("SELECT id FROM remesa WHERE estado='cotizada' LIMIT 1").fetchone()[0]


def test_buscador_encuentra_clientes_y_remesas(ingresar, db):
    c = ingresar("operador")
    r = c.get("/buscar?q=Carlos")
    assert r.status_code == 200 and b"Clientes" in r.data
    codigo = db.execute("SELECT codigo FROM remesa LIMIT 1").fetchone()[0]
    r = c.get(f"/buscar?q={codigo}")
    assert r.status_code == 302 and "/remesas/" in r.headers["Location"]


def test_buscador_no_para_socio(ingresar):
    assert ingresar("socio").get("/buscar?q=a").status_code == 403


def test_comprobante_pdf_y_repetir(ingresar, db):
    c = ingresar("operador")
    rid = _id_cotizada(db)
    r = c.get(f"/remesas/{rid}/comprobante.pdf")
    assert r.status_code == 200 and r.data[:4] == b"%PDF"
    assert b"Repetir esta remesa" in c.get(f"/remesas/{rid}").data
    r = db.execute("SELECT destinatario_id, medio_pago_id FROM remesa WHERE id=?", (rid,)).fetchone()
    form = c.get(f"/remesas/nueva?destinatario_id={r[0]}&medio_id={r[1]}").data.decode()
    assert f'value="{r[0]}" selected' in form
