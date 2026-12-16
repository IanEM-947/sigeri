"""Panel de inicio con indicadores."""
from datetime import timedelta

from flask import Blueprint, g, redirect, render_template, request, url_for

from .auth import roles
from .db import ahora, get_db, sello, todos, uno
from .services import FLUJO, cuentas_con_saldo

bp = Blueprint("panel", __name__)


@bp.route("/")
@roles()
def inicio():
    db = get_db()
    mes = sello(ahora().replace(day=1, hour=0, minute=0, second=0))
    filtro, p = "", []
    if g.user["rol"] == "publicista":
        filtro, p = " AND r.publicista_id=?", [g.user["id"]]
    kpi = uno(db, f"""SELECT COUNT(*) AS total,
        SUM(r.estado='entregada') AS entregadas,
        SUM(r.estado IN ('cotizada','pago_recibido','convertida','enviada')) AS en_curso,
        COALESCE(SUM(CASE WHEN r.estado='entregada' THEN r.ganancia_usd_c END),0) AS ganancia,
        COALESCE(SUM(CASE WHEN r.estado='entregada' THEN r.com_publicista_usd_c END),0) AS comision,
        COALESCE(SUM(CASE WHEN r.estado='entregada' THEN r.part_socio_usd_c END),0) AS socio
        FROM remesa r WHERE r.creado_en >= ?{filtro}""", mes, *p)
    estados = todos(db, f"SELECT estado, COUNT(*) n FROM remesa r WHERE creado_en >= ?{filtro} "
                        "GROUP BY estado ORDER BY n DESC", mes, *p)
    corredores = todos(db, f"""SELECT o.nombre || ' → ' || d.nombre AS corredor, COUNT(*) n
        FROM remesa r JOIN pais o ON o.id=r.pais_origen_id JOIN pais d ON d.id=r.pais_destino_id
        WHERE r.estado<>'anulada' AND r.creado_en >= ?{filtro}
        GROUP BY corredor ORDER BY n DESC LIMIT 5""", sello(ahora() - timedelta(days=30)), *p)
    recientes = todos(db, f"""SELECT r.*, c.nombre AS cliente, mo.codigo AS mon_o
        FROM remesa r JOIN cliente c ON c.id=r.cliente_id JOIN tasa t ON t.id=r.tasa_id
        JOIN moneda mo ON mo.id=t.origen_id WHERE 1=1{filtro} ORDER BY r.id DESC LIMIT 6""", *p)
    saldos = cuentas_con_saldo(db) if g.user["rol"] != "publicista" else []
    cambios = todos(db, """SELECT o.codigo AS o, d.codigo AS d, t.tasa FROM tasa t
        JOIN moneda o ON o.id=t.origen_id JOIN moneda d ON d.id=t.destino_id
        WHERE t.vigente=1 AND o.activo=1 AND d.activo=1
        ORDER BY (o.codigo='PEN') DESC, (d.codigo='VES') DESC, o.codigo, d.codigo LIMIT 5""")
    monedas = todos(db, "SELECT * FROM moneda WHERE activo=1 ORDER BY codigo")
    return render_template("panel.html", kpi=kpi, estados={e["estado"]: e["n"] for e in estados},
                           corredores=corredores, recientes=recientes, saldos=saldos,
                           cambios=cambios, monedas=monedas, flujo=FLUJO)


@bp.route("/buscar")
@roles("administrador", "operador", "publicista")
def buscar():
    """Buscador general: remesas por código y clientes por nombre o documento."""
    q = " ".join(request.args.get("q", "").split())[:40]
    db = get_db()
    remesas, clientes = [], []
    if q:
        pub, p = "", []
        if g.user["rol"] == "publicista":
            pub, p = " AND publicista_id=?", [g.user["id"]]
        like = f"%{q}%"
        remesas = todos(db, "SELECT r.id, r.codigo, r.estado, r.creado_en, c.nombre AS cliente FROM remesa r "
                            "JOIN cliente c ON c.id=r.cliente_id WHERE (r.codigo LIKE ? OR c.nombre LIKE ?)"
                            + pub.replace("publicista_id", "r.publicista_id") + " ORDER BY r.id DESC LIMIT 8", like, like, *p)
        clientes = todos(db, "SELECT id, nombre, tipo_doc, num_doc FROM cliente WHERE (nombre LIKE ? OR num_doc LIKE ?)"
                             + pub + " ORDER BY nombre LIMIT 15", like, like, *p)
        if len(remesas) + len(clientes) == 1:
            return redirect(url_for("remesas.detalle", rid=remesas[0]["id"]) if remesas
                            else url_for("clientes.detalle", cid=clientes[0]["id"]))
    return render_template("buscar.html", q=q, remesas=remesas, clientes=clientes)
