"""Reportes con filtros, exportables a PDF y Excel."""
import io
from datetime import date

from flask import Blueprint, abort, g, render_template, request, send_file
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .auth import roles
from .db import ahora, get_db, todos

bp = Blueprint("reportes", __name__, url_prefix="/reportes")

REPORTES = {
    "ganancias": ("Ganancias por período", ("administrador", "socio")),
    "corredores": ("Volumen por corredor", ("administrador", "operador", "socio")),
    "comisiones": ("Comisiones por publicista", ("administrador", "publicista", "socio")),
    "clientes": ("Ranking de clientes", ("administrador", "operador")),
    "saldos": ("Saldos por moneda", ("administrador", "operador", "socio")),
}


def _usd(c):
    return round((c or 0) / 100, 2)


def generar(db, nombre, f, usuario):
    """Devuelve (encabezados, filas) del reporte solicitado."""
    donde = ["r.estado='entregada'", "date(r.creado_en) BETWEEN ? AND ?"]
    p = [f["desde"], f["hasta"]]
    if f["moneda"]:
        donde.append("t.origen_id=?")
        p.append(f["moneda"])
    if f["destino"]:
        donde.append("r.pais_destino_id=?")
        p.append(f["destino"])
    base = "FROM remesa r JOIN tasa t ON t.id=r.tasa_id JOIN moneda m ON m.id=t.origen_id"
    cond = " AND ".join(donde)

    if nombre == "ganancias":
        grupo = "substr(r.creado_en,1,7)" if f["agrupar"] == "mes" else "date(r.creado_en)"
        filas = todos(db, f"""SELECT {grupo} g, COUNT(*) n, SUM(r.ganancia_usd_c) gan,
            SUM(r.com_publicista_usd_c) com, SUM(r.part_socio_usd_c) soc {base}
            WHERE {cond} GROUP BY g ORDER BY g""", *p)
        return (["Período", "Remesas", "Ganancia bruta USD", "Publicistas USD", "Socio USD", "Neto USD"],
                [[x["g"], x["n"], _usd(x["gan"]), _usd(x["com"]), _usd(x["soc"]),
                  _usd(x["gan"] - x["com"] - x["soc"])] for x in filas])
    if nombre == "corredores":
        filas = todos(db, f"""SELECT o.nombre o, d.nombre d, m.codigo mon, COUNT(*) n, SUM(r.monto_c) monto,
            SUM(r.monto_c*m.usd_ref) usd {base} JOIN pais o ON o.id=r.pais_origen_id
            JOIN pais d ON d.id=r.pais_destino_id WHERE {cond} GROUP BY o,d,mon ORDER BY usd DESC""", *p)
        return (["Origen", "Destino", "Moneda", "Remesas", "Monto enviado", "Equivalente USD"],
                [[x["o"], x["d"], x["mon"], x["n"], _usd(x["monto"]), _usd(x["usd"])] for x in filas])
    if nombre == "comisiones":
        if usuario["rol"] == "publicista":
            cond += " AND r.publicista_id=?"
            p.append(usuario["id"])
        filas = todos(db, f"""SELECT u.nombre u, COUNT(*) n, SUM(r.monto_c*m.usd_ref) vol,
            SUM(r.com_publicista_usd_c) com {base} JOIN usuario u ON u.id=r.publicista_id
            WHERE {cond} GROUP BY u.id ORDER BY com DESC""", *p)
        return (["Publicista", "Remesas", "Volumen USD", "Comisión USD"],
                [[x["u"], x["n"], _usd(x["vol"]), _usd(x["com"])] for x in filas])
    if nombre == "clientes":
        filas = todos(db, f"""SELECT c.nombre c, c.num_doc doc, COUNT(*) n, SUM(r.monto_c*m.usd_ref) vol,
            SUM(r.ganancia_usd_c) gan, MAX(date(r.creado_en)) ult {base} JOIN cliente c ON c.id=r.cliente_id
            WHERE {cond} GROUP BY c.id ORDER BY vol DESC LIMIT 30""", *p)
        return (["N.°", "Cliente", "Documento", "Remesas", "Volumen USD", "Ganancia USD", "Última"],
                [[i, x["c"], x["doc"], x["n"], _usd(x["vol"]), _usd(x["gan"]), x["ult"]]
                 for i, x in enumerate(filas, 1)])
    # Saldos: movimientos del período y saldo acumulado a la fecha final.
    filas = todos(db, """SELECT m.codigo mon, c.nombre cta,
        COALESCE(SUM(CASE WHEN v.tipo='entrada' AND date(v.fecha)>=? THEN v.monto_c END),0) ent,
        COALESCE(SUM(CASE WHEN v.tipo='salida' AND date(v.fecha)>=? THEN v.monto_c END),0) sal,
        COALESCE(SUM(CASE v.tipo WHEN 'entrada' THEN v.monto_c ELSE -v.monto_c END),0) saldo
        FROM cuenta c JOIN moneda m ON m.id=c.moneda_id
        LEFT JOIN movimiento v ON v.cuenta_id=c.id AND date(v.fecha)<=?
        WHERE (? = '' OR m.id = ?) GROUP BY c.id ORDER BY m.codigo, c.nombre""",
                  f["desde"], f["desde"], f["hasta"], f["moneda"], f["moneda"])
    return (["Moneda", "Cuenta", "Entradas del período", "Salidas del período", "Saldo al cierre"],
            [[x["mon"], x["cta"], _usd(x["ent"]), _usd(x["sal"]), _usd(x["saldo"])] for x in filas])


def _filtros():
    hoy = ahora().date()
    f = {"desde": request.args.get("desde") or hoy.replace(day=1).isoformat(),
         "hasta": request.args.get("hasta") or hoy.isoformat(),
         "moneda": request.args.get("moneda", type=int) or "",
         "destino": request.args.get("destino", type=int) or "",
         "agrupar": "mes" if request.args.get("agrupar") == "mes" else "dia"}
    try:
        if date.fromisoformat(f["desde"]) > date.fromisoformat(f["hasta"]):
            abort(400, "La fecha inicial no puede ser posterior a la final.")
    except ValueError:
        abort(400, "Fecha no válida.")
    return f


def _texto(v):
    return f"{v:,.2f}".replace(",", " ") if isinstance(v, float) else str(v)


def a_excel(titulo, cab, filas, periodo):
    wb = Workbook()
    ws = wb.active
    ws.title = titulo[:31]
    ws.append([titulo])
    ws.append([periodo])
    ws.append(cab)
    ws["A1"].font = Font(bold=True, size=14)
    for c in ws[3]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="12395B")
        c.alignment = Alignment(wrap_text=True)
    for fila in filas:
        ws.append(fila)
        for celda in ws[ws.max_row]:
            if isinstance(celda.value, float):
                celda.number_format = "#,##0.00"
            elif isinstance(celda.value, str):
                celda.data_type = "s"   # evita que un texto se interprete como fórmula
    for i, _ in enumerate(cab):
        ws.column_dimensions[chr(65 + i)].width = 22
    salida = io.BytesIO()
    wb.save(salida)
    salida.seek(0)
    return salida


def a_pdf(titulo, cab, filas, periodo):
    salida = io.BytesIO()
    doc = SimpleDocTemplate(salida, pagesize=landscape(A4), title=titulo)
    est = getSampleStyleSheet()
    tabla = Table([cab] + [[_texto(v) for v in f] for f in filas] if filas else
                  [cab, ["Sin datos"] + [""] * (len(cab) - 1)], repeatRows=1)
    tabla.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#12395B")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B8C4CE")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F5F8")])]))
    doc.build([Paragraph(titulo, est["Title"]), Paragraph(periodo, est["Normal"]), Spacer(1, 12), tabla])
    salida.seek(0)
    return salida


@bp.route("/")
@roles()
def indice():
    visibles = {k: v[0] for k, v in REPORTES.items() if g.user["rol"] in v[1]}
    return render_template("reportes.html", visibles=visibles)


@bp.route("/<nombre>")
@roles()
def ver(nombre):
    if nombre not in REPORTES:
        abort(404, "El reporte no existe.")
    titulo, permitidos = REPORTES[nombre]
    if g.user["rol"] not in permitidos:
        abort(403, "Su rol no tiene acceso a este reporte.")
    db = get_db()
    f = _filtros()
    cab, filas = generar(db, nombre, f, g.user)
    periodo = f"Del {f['desde']} al {f['hasta']} · Generado {ahora():%d/%m/%Y %H:%M} por {g.user['usuario']}"
    formato = request.args.get("formato")
    if formato == "xlsx":
        return send_file(a_excel(titulo, cab, filas, periodo), as_attachment=True,
                         download_name=f"{nombre}_{f['desde']}_{f['hasta']}.xlsx")
    if formato == "pdf":
        return send_file(a_pdf(titulo, cab, filas, periodo), as_attachment=True,
                         mimetype="application/pdf",
                         download_name=f"{nombre}_{f['desde']}_{f['hasta']}.pdf")
    return render_template("reporte.html", nombre=nombre, titulo=titulo, cab=cab, filas=filas, f=f,
                           texto=_texto, args={**{k: v for k, v in f.items() if v}},
                           monedas=todos(db, "SELECT id, codigo FROM moneda ORDER BY codigo"),
                           paises=todos(db, "SELECT * FROM pais ORDER BY nombre"))
