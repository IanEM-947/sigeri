"""Registro, cotización y flujo de estados de las remesas."""
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from . import seguimiento, services
from .auth import roles
from .db import get_db, registrar, sello, todos, uno

bp = Blueprint("remesas", __name__, url_prefix="/remesas")
GESTION = ("administrador", "operador", "publicista")

SELECT = """SELECT r.*, c.nombre AS cliente, d.nombre AS destinatario, d.banco, d.cuenta AS cuenta_ben,
  mo.codigo AS mon_o, md.codigo AS mon_d, t.origen_id, t.destino_id, po.nombre AS pais_o,
  pd.nombre AS pais_d, mp.nombre AS medio
  FROM remesa r JOIN cliente c ON c.id=r.cliente_id JOIN destinatario d ON d.id=r.destinatario_id
  JOIN tasa t ON t.id=r.tasa_id JOIN moneda mo ON mo.id=t.origen_id JOIN moneda md ON md.id=t.destino_id
  JOIN pais po ON po.id=r.pais_origen_id JOIN pais pd ON pd.id=r.pais_destino_id
  JOIN medio_pago mp ON mp.id=r.medio_pago_id"""


def remesa_o_404(rid):
    r = uno(get_db(), SELECT + " WHERE r.id=?", rid)
    if r is None:
        abort(404, "La remesa no existe.")
    if g.user["rol"] == "publicista" and r["publicista_id"] != g.user["id"]:
        abort(403, "Solo puede ver remesas de sus clientes.")
    return r


@bp.route("/")
@roles(*GESTION)
def lista():
    donde, p = ["1=1"], []
    f = {k: request.args.get(k, "").strip() for k in ("q", "estado", "desde", "hasta")}
    if g.user["rol"] == "publicista":
        donde.append("r.publicista_id=?")
        p.append(g.user["id"])
    if f["q"]:
        donde.append("(r.codigo LIKE ? OR c.nombre LIKE ?)")
        p += [f"%{f['q']}%"] * 2
    if f["estado"] in services.NOMBRE_ESTADO:
        donde.append("r.estado=?")
        p.append(f["estado"])
    if f["desde"]:
        donde.append("date(r.creado_en) >= ?")
        p.append(f["desde"])
    if f["hasta"]:
        donde.append("date(r.creado_en) <= ?")
        p.append(f["hasta"])
    filas = todos(get_db(), f"{SELECT} WHERE {' AND '.join(donde)} ORDER BY r.id DESC LIMIT 200", *p)
    return render_template("remesas.html", filas=filas, f=f)


def _catalogos(db):
    sql = ("SELECT d.id, d.nombre AS destinatario, p.nombre AS pais, c.nombre AS cliente "
           "FROM destinatario d JOIN cliente c ON c.id=d.cliente_id JOIN pais p ON p.id=d.pais_id "
           "WHERE d.activo=1 AND c.activo=1")
    params = []
    if g.user["rol"] == "publicista":
        sql += " AND c.publicista_id=?"
        params.append(g.user["id"])
    return {"destinatarios": todos(db, sql + " ORDER BY c.nombre, d.nombre", *params),
            "monedas": todos(db, "SELECT * FROM moneda WHERE activo=1 ORDER BY codigo"),
            "medios": todos(db, "SELECT * FROM medio_pago WHERE activo=1 ORDER BY id")}


@bp.route("/cotizar")
@roles(*GESTION)
def cotizar():
    """Vista previa del cálculo (JSON) mientras se llena el formulario."""
    db = get_db()
    try:
        did = request.args.get("destinatario", type=int)
        d = uno(db, "SELECT c.publicista_id FROM destinatario d JOIN cliente c ON c.id=d.cliente_id "
                    "WHERE d.id=?", did)
        propio = g.user["id"] if g.user["rol"] == "publicista" else None
        if propio and did is not None and (d is None or d["publicista_id"] != propio):
            abort(403)
        x = services.calcular(db, services.a_centimos(request.args.get("monto", "")),
                              request.args.get("origen", type=int),
                              request.args.get("destino", type=int),
                              d["publicista_id"] if d else propio)
    except services.ReglaNegocio as e:
        return jsonify(error=str(e))
    return jsonify(comision=x["comision_c"] / 100, tasa=x["tasa_aplicada"], destino=x["destino_c"] / 100)


@bp.route("/nueva", methods=["GET", "POST"])
@roles(*GESTION)
def nueva():
    db = get_db()
    if request.method == "POST":
        did = request.form.get("destinatario_id", type=int)
        if g.user["rol"] == "publicista":
            propio = uno(db, "SELECT 1 FROM destinatario d JOIN cliente c ON c.id=d.cliente_id "
                             "WHERE d.id=? AND c.publicista_id=?", did, g.user["id"])
            if not propio:
                abort(403, "Solo puede cotizar para sus clientes referidos.")
        try:
            rid = services.crear_remesa(
                db, g.user["id"], did, request.form.get("origen_id", type=int),
                request.form.get("destino_id", type=int), request.form.get("medio_id", type=int),
                request.form.get("monto", ""))
            db.commit()
            flash("Cotización registrada.", "ok")
            return redirect(url_for("remesas.detalle", rid=rid))
        except services.ReglaNegocio as e:
            db.rollback()
            flash(str(e), "danger")
    datos = request.form if request.method == "POST" else request.args
    return render_template("remesa_form.html", **_catalogos(db), f=datos)


@bp.route("/<int:rid>")
@roles(*GESTION)
def detalle(rid):
    db = get_db()
    r = remesa_o_404(rid)
    historial = todos(db, "SELECT h.*, u.nombre AS usuario FROM remesa_historial h JOIN usuario u "
                          "ON u.id=h.usuario_id WHERE remesa_id=? ORDER BY h.id", rid)
    siguiente = None
    if r["estado"] in services.FLUJO[:-1]:
        siguiente = services.FLUJO[services.FLUJO.index(r["estado"]) + 1]
    moneda = {"pago_recibido": r["origen_id"], "convertida": r["destino_id"]}.get(siguiente)
    cuentas = todos(db, "SELECT * FROM cuenta WHERE activo=1 AND moneda_id=?", moneda) if moneda else []
    puede_anular = r["estado"] in services.ANULABLES and (
        g.user["rol"] == "administrador" or (g.user["rol"] == "operador" and r["estado"] == "cotizada"))
    return render_template("remesa.html", r=r, historial=historial, siguiente=siguiente,
                           cuentas=cuentas, puede_anular=puede_anular, flujo=services.FLUJO,
                           repetir=url_for("remesas.nueva", destinatario_id=r["destinatario_id"], origen_id=r["origen_id"],
                                           destino_id=r["destino_id"], medio_id=r["medio_pago_id"]),
                           qr=seguimiento.qr_svg(r["codigo"]), url_seg=seguimiento.enlace(r["codigo"]))


@bp.route("/<int:rid>/comprobante.pdf")
@roles(*GESTION)
def comprobante(rid):
    """Comprobante en PDF para entregar al cliente (sin ganancias ni datos internos)."""
    import io
    from flask import send_file
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    r = remesa_o_404(rid)
    if r["estado"] == "anulada":
        abort(404, "Una remesa anulada no tiene comprobante.")
    est = getSampleStyleSheet()
    cuenta = "****" + str(r["cuenta_ben"])[-4:]
    from . import formato_dinero as dinero
    filas = [["Código", r["codigo"]], ["Fecha", r["creado_en"][8:10] + "/" + r["creado_en"][5:7] + "/" + r["creado_en"][:4]],
             ["Estado", services.NOMBRE_ESTADO[r["estado"]]], ["Quien envía", r["cliente"]],
             ["Quien recibe", r["destinatario"]], ["Banco o medio", r["banco"]], ["Cuenta", cuenta],
             ["Envía", f"{dinero(r['monto_c'])} {r['mon_o']}"], ["Comisión", f"{dinero(r['comision_c'])} {r['mon_o']}"],
             ["Tasa aplicada", f"{r['tasa_aplicada']:.8f}".rstrip("0").rstrip(".")],
             ["Recibe", f"{dinero(r['destino_c'])} {r['mon_d']}"]]
    t = Table(filas, colWidths=[110, 220])
    t.setStyle(TableStyle([("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 10),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8c4ce")),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")]))
    salida = io.BytesIO()
    SimpleDocTemplate(salida, pagesize=A5, title="Comprobante " + r["codigo"]).build([
        Paragraph("Comprobante de envío de dinero", est["Title"]), Spacer(1, 8), t, Spacer(1, 14),
        Paragraph("Guarde este comprobante. Con el código puede consultar el estado de su envío.", est["Normal"])])
    salida.seek(0)
    registrar(get_db(), g.user["id"], "comprobante", "remesa", rid, r["codigo"])
    get_db().commit()
    return send_file(salida, mimetype="application/pdf", download_name=f"Comprobante {r['codigo']}.pdf")


@bp.route("/<int:rid>/estado", methods=["POST"])
@roles("administrador", "operador")
def estado(rid):
    db = get_db()
    services.cambiar_estado(db, g.user["id"], g.user["rol"], rid, request.form.get("nuevo", ""),
                            request.form.get("cuenta_id", type=int), request.form.get("nota", ""))
    db.commit()
    flash("Estado actualizado.", "ok")
    return redirect(url_for("remesas.detalle", rid=rid))


@bp.route("/<int:rid>/editar", methods=["GET", "POST"])
@roles("administrador", "operador")
def editar(rid):
    """Solo una cotización sin pago puede modificarse; se recalcula todo."""
    db = get_db()
    r = remesa_o_404(rid)
    if r["estado"] != "cotizada":
        raise services.ReglaNegocio("Solo se edita una remesa en estado «Cotizada».")
    if request.method == "POST":
        monto_c = services.a_centimos(request.form.get("monto", ""))
        medio = request.form.get("medio_id", type=int)
        if uno(db, "SELECT 1 FROM medio_pago WHERE id=? AND activo=1", medio) is None:
            raise services.ReglaNegocio("El medio de pago no está activo.")
        x = services.calcular(db, monto_c, r["origen_id"], r["destino_id"], r["publicista_id"])
        x.update(monto_c=monto_c, medio_pago_id=medio, actualizado_en=sello())
        asignaciones = ", ".join(f"{k}=?" for k in x)
        db.execute(f"UPDATE remesa SET {asignaciones} WHERE id=?", [*x.values(), rid])
        registrar(db, g.user["id"], "editar", "remesa", rid, r["codigo"])
        db.commit()
        flash("Cotización actualizada con la tasa vigente.", "ok")
        return redirect(url_for("remesas.detalle", rid=rid))
    return render_template("remesa_editar.html", r=r,
                           medios=todos(db, "SELECT * FROM medio_pago WHERE activo=1"))
