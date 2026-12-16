"""Asistente de ayuda: responde preguntas frecuentes con reglas simples.

No usa servicios externos. Entiende la pregunta por palabras clave, consulta
la base de datos y respeta lo que cada rol puede ver. Solo lee: nunca cambia datos.
"""
import re
import unicodedata

from flask import Blueprint, g, jsonify, request, url_for

from . import services
from .db import ahora, get_db, sello, todos, uno

bp = Blueprint("asistente", __name__)

# Palabras con las que la gente nombra cada moneda.
MONEDAS = {
    "PEN": r"sol(?:es)?|pen|peru",
    "VES": r"bolivar(?:es)?|ves|bs|venezuela",
    "COP": r"pesos?(?: colombianos?)?|cop|colombia",
    "EUR": r"euros?|eur|espana",
    "USDT": r"usdt|tether",
}
NOMBRE = {"PEN": "soles", "VES": "bolívares", "COP": "pesos colombianos", "EUR": "euros", "USDT": "USDT"}
SUGERENCIAS = {
    None: ["No puedo ingresar", "Olvidé mi contraseña"],
    "administrador": ["¿Qué tengo pendiente?", "Saldos", "Ganancia del mes", "¿Cuánto llega si envío 200 soles a Venezuela?", "¿Cómo creo un usuario?"],
    "operador": ["¿Qué tengo pendiente?", "¿Cuánto llega si envío 200 soles a Venezuela?", "Saldos", "¿Cómo registro un cliente?", "¿Cómo anulo una remesa?"],
    "publicista": ["Mi comisión del mes", "¿Qué tengo pendiente?", "¿Cuánto llega si envío 100 euros a Colombia?", "¿Cómo registro un cliente?"],
    "socio": ["Mi participación del mes", "Ganancia del mes", "Saldos", "Tasas de hoy"],
}
TODOS = ("administrador", "operador", "publicista", "socio")
OPERAN = ("administrador", "operador", "publicista")
# (palabras que activan la ayuda, roles que pueden hacerlo, explicación, página)
GUIAS = [
    (r"(?=.*contrasen|.*clave).*(olvid|recuper|perdi)", TODOS + (None,),
     "En la pantalla de ingreso toca «¿Olvidó su contraseña?», escribe tu usuario y envía la solicitud. El administrador te dará una clave temporal y al entrar crearás una nueva.", "auth.recuperar"),
    (r"(contrasen|clave).*(cambi)|cambi.*(contrasen|clave)", TODOS,
     "Arriba a la derecha toca «Cambiar contraseña». La nueva debe tener 8 caracteres o más, con letras y números.", "auth.cambiar_clave"),
    (r"destinatario|quien recibe|familiar", OPERAN,
     "Entra a la ficha del cliente y toca «+ Agregar» en Destinatarios. Llena nombre, documento, país, banco y número de cuenta, y guarda.", "clientes.lista"),
    (r"(registr|crear|creo|nuevo|agreg|anad).*client|client.*(nuevo|registr)", OPERAN,
     "1. Entra a Clientes y toca «+ Nuevo cliente».\n2. Escribe su documento, nombre, teléfono y país.\n3. Guarda. Después agrega a la persona que recibirá el dinero.", "clientes.formulario"),
    (r"anul|cancel", ("administrador", "operador"),
     "Abre la remesa, escribe el motivo y toca «Anular». Si el cliente ya pagó, solo el administrador puede hacerlo. Si ya se envió, no se puede anular.", "remesas.lista"),
    (r"(cambi|avanz|actualiz|marc).*estado|pago recibido|marcar", ("administrador", "operador"),
     "Abre la remesa y toca el botón verde del siguiente paso. El orden es: Cotizada → Pago recibido → Convertida → Enviada → Entregada.", "remesas.lista"),
    (r"(nueva|registr|crear|creo|hago|hacer).*(remesa|envio|giro)|como envio", OPERAN,
     "Toca «Enviar dinero» o entra a Remesas → «+ Nueva remesa». Elige cliente, monedas, monto y medio de pago. Verás cuánto llega antes de guardar.", "remesas.nueva"),
    (r"export|pdf|excel|descarg|reporte", TODOS,
     "Entra a Reportes, elige uno, pon las fechas y toca «Consultar». Luego usa «Exportar PDF» o «Exportar Excel».", "reportes.indice"),
    (r"(actualiz|cambi|pon|registr).*tasa", ("administrador",),
     "En Tasas de cambio elige las dos monedas, escribe la tasa del mercado, la tasa que ofreces y la comisión, y guarda.", "config.tasas"),
    (r"usuario", ("administrador",),
     "En Usuarios escribe el usuario, el nombre y el rol, y toca «Crear». Anota la clave temporal y entrégala en privado.", "config.usuarios"),
    (r"cambio entre cuentas|traslad|pasar dinero|vender usdt", ("administrador", "operador"),
     "En Caja y saldos usa «Cambio o traslado entre cuentas»: indica de dónde sale, cuánto, a dónde entra y el motivo.", "caja.inicio"),
]


def normalizar(texto):
    t = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def dinero(centimos):
    return f"{(centimos or 0) / 100:,.2f}".replace(",", " ")


def respuesta(texto, enlaces=(), rol=None, sugerencias=None):
    return {"texto": texto, "enlaces": [{"texto": t, "url": u} for t, u in enlaces],
            "sugerencias": sugerencias or SUGERENCIAS[rol]}


def monedas_en(t):
    """Monedas mencionadas, en el orden en que aparecen."""
    halladas = sorted((m.start(), codigo) for codigo, patron in MONEDAS.items()
                      for m in re.finditer(rf"\b(?:{patron})\b", t))
    orden = []
    for _, codigo in halladas:
        if codigo not in orden:
            orden.append(codigo)
    return orden


def monto_en(t):
    m = re.search(r"(?<![\w-])(\d{1,3}(?:[ .]\d{3})+|\d+)(?:[.,](\d{1,2}))?(?![\w-])", t)
    if not m:
        return None
    return re.sub(r"[ .]", "", m[1]) + ("." + m[2] if m[2] else "")


def _ids(db):
    return {m["codigo"]: m["id"] for m in todos(db, "SELECT id, codigo FROM moneda WHERE activo=1")}


def cotizar(db, rol, monto, pares):
    if len(pares) < 2:
        return respuesta("Dime las dos monedas. Por ejemplo: «¿Cuánto llega si envío 200 soles a Venezuela?»", rol=rol)
    origen, destino = pares[0], pares[1]
    ids = _ids(db)
    publicista = g.user["id"] if rol == "publicista" else None
    try:
        monto_c = services.a_centimos(monto)
        d = services.calcular(db, monto_c, ids.get(origen), ids.get(destino), publicista)
    except services.ReglaNegocio as e:
        return respuesta(str(e), rol=rol)
    texto = (f"Si envías {dinero(monto_c)} {NOMBRE[origen]}:\n"
             f"• Comisión: {dinero(d['comision_c'])} {NOMBRE[origen]}\n"
             f"• Tasa: {d['tasa_aplicada']:.8f}".rstrip("0").rstrip(".") +
             f"\n• Llegan: {dinero(d['destino_c'])} {NOMBRE[destino]}\n"
             "Es un cálculo con la tasa de este momento.")
    enlaces = [] if rol == "socio" else [("Registrar este envío", url_for("remesas.nueva"))]
    return respuesta(texto, enlaces, rol)


def tasas(db, rol, pares):
    filas = todos(db, """SELECT o.codigo AS o, d.codigo AS d, t.tasa FROM tasa t
        JOIN moneda o ON o.id=t.origen_id JOIN moneda d ON d.id=t.destino_id WHERE t.vigente=1""")
    if len(pares) >= 2:
        filas = [f for f in filas if (f["o"], f["d"]) == (pares[0], pares[1])]
    else:
        base = pares[0] if pares else "PEN"
        filas = [f for f in filas if f["o"] == base]
    if not filas:
        return respuesta("No tengo una tasa para esas monedas.", rol=rol)
    lineas = [f"• 1 {f['o']} = " + f"{f['tasa']:.8f}".rstrip("0").rstrip(".") + f" {f['d']}" for f in filas]
    return respuesta("Tasas de ahora:\n" + "\n".join(lineas), [("Ver todas las tasas", url_for("config.tasas"))], rol)


def estado_remesa(db, rol, numero):
    if rol == "socio":
        return respuesta("Tu rol no ve remesas una por una. Puedes ver los totales en Reportes.", rol=rol)
    r = uno(db, """SELECT r.*, c.nombre AS cliente FROM remesa r JOIN cliente c ON c.id=r.cliente_id
                   WHERE r.id=?""", numero)
    if r is None or (rol == "publicista" and r["publicista_id"] != g.user["id"]):
        return respuesta("No encontré esa remesa entre las que puedes ver. Revisa el código.", rol=rol)
    sigue = {"cotizada": "falta que el cliente pague", "pago_recibido": "falta convertir el dinero",
             "convertida": "falta enviarlo", "enviada": "falta que confirmen la entrega",
             "entregada": "ya está terminada", "anulada": "fue anulada"}[r["estado"]]
    return respuesta(f"{r['codigo']} de {r['cliente']}: {services.NOMBRE_ESTADO[r['estado']]}; {sigue}.",
                     [("Abrir remesa", url_for("remesas.detalle", rid=r["id"]))], rol)


def pendientes(db, rol):
    if rol == "socio":
        return respuesta("Como socio no tienes tareas pendientes: solo consultas.", rol=rol)
    filtro, p = ("AND publicista_id=?", [g.user["id"]]) if rol == "publicista" else ("", [])
    filas = todos(db, f"""SELECT estado, COUNT(*) n FROM remesa
        WHERE estado IN ('cotizada','pago_recibido','convertida','enviada') {filtro} GROUP BY estado""", *p)
    if not filas:
        return respuesta("No hay remesas pendientes. ¡Todo al día!", rol=rol)
    n = {f["estado"]: f["n"] for f in filas}
    lineas = [f"• {n[e]} en «{services.NOMBRE_ESTADO[e]}»" for e in services.FLUJO if e in n]
    avisos = [f"• {texto}" for _, texto, _ in services.alertas(db, rol)[:3]]
    texto = "Remesas sin terminar:\n" + "\n".join(lineas)
    if avisos:
        texto += "\n\nRevisa primero:\n" + "\n".join(avisos)
    return respuesta(texto, [("Ver remesas", url_for("remesas.lista"))], rol)


def saldos(db, rol):
    if rol == "publicista":
        return respuesta("Los saldos los ven el administrador, el operador y el socio.", rol=rol)
    lineas = [f"• {c['nombre']}: {dinero(c['saldo_c'])} {c['moneda']}"
              for c in services.cuentas_con_saldo(db) if c["activo"]]
    return respuesta("Dinero en cada cuenta:\n" + "\n".join(lineas), [("Ver caja", url_for("caja.inicio"))], rol)


def del_mes(db, rol, tema):
    mes = sello(ahora().replace(day=1, hour=0, minute=0, second=0))
    filtro, p = ("AND publicista_id=?", [g.user["id"]]) if rol == "publicista" else ("", [])
    k = uno(db, f"""SELECT COUNT(*) n, COALESCE(SUM(ganancia_usd_c),0) g, COALESCE(SUM(com_publicista_usd_c),0) c,
        COALESCE(SUM(part_socio_usd_c),0) s FROM remesa WHERE estado='entregada' AND creado_en>=? {filtro}""", mes, *p)
    base = f"Este mes van {k['n']} remesas entregadas"
    if tema == "comision":
        if rol == "operador":
            return respuesta("Las comisiones de publicistas las ven el administrador, el socio y cada publicista.", rol=rol)
        quien = "Tu comisión" if rol == "publicista" else "Las comisiones de publicistas suman"
        texto = f"{base}. {quien}: {dinero(k['c'])} USD."
        enlace = ("Ver comisiones", url_for("reportes.ver", nombre="comisiones")) if rol else None
    else:
        if rol not in ("administrador", "socio"):
            return respuesta("Las ganancias las ven el administrador y el socio.", rol=rol)
        texto = (f"{base}. Ganancia: {dinero(k['g'])} USD. Participación del socio: {dinero(k['s'])} USD.")
        enlace = ("Ver ganancias", url_for("reportes.ver", nombre="ganancias"))
    return respuesta(texto, [enlace], rol)


def buscar_cliente(db, rol, nombre):
    if rol == "socio":
        return respuesta("Tu rol no ve la lista de clientes.", rol=rol)
    filtro, p = ("AND publicista_id=?", [g.user["id"]]) if rol == "publicista" else ("", [])
    todas = todos(db, f"SELECT id, nombre FROM cliente WHERE activo=1 {filtro}", *p)
    palabras = nombre.split()
    hallados = [c for c in todas if all(x in normalizar(c["nombre"]) for x in palabras)][:4]
    if not hallados:
        return respuesta("No encontré un cliente con ese nombre.", [("Ir a Clientes", url_for("clientes.lista"))], rol)
    return respuesta("Encontré estos clientes. Toca uno para ver su historial.",
                     [(c["nombre"], url_for("clientes.detalle", cid=c["id"])) for c in hallados], rol)


def contestar(mensaje):
    t = normalizar(mensaje).strip()
    rol = g.user["rol"] if g.user else None
    if g.user is None or g.user["debe_cambiar"]:
        if re.search(r"olvid|recuper|clave|contrasen", t):
            return respuesta("Toca «¿Olvidó su contraseña?», escribe tu usuario y envía la solicitud. El administrador te dará una clave temporal.",
                             [("Recuperar contraseña", url_for("auth.recuperar"))])
        if re.search(r"ingres|entrar|bloque|no puedo|error", t):
            return respuesta("Revisa tu usuario y las mayúsculas de la clave. Tras 5 intentos fallidos la cuenta se bloquea 15 minutos. Si no tienes usuario, pídelo al administrador.")
        return respuesta("Hola. Antes de ingresar puedo ayudarte con el acceso a tu cuenta.")

    db = get_db()
    pares = monedas_en(t)
    monto = monto_en(t)
    codigo = re.search(r"rm-?\s*\d{4}-?\s*(\d+)", t) or re.search(r"remesa (?:numero |n )?(\d+)\b", t)
    if codigo:
        return estado_remesa(db, rol, int(codigo[1]))
    if re.fullmatch(r"(hola|buenas?|buenos dias|buenas tardes|ayuda|que puedes hacer)[\s!¡?¿.]*", t):
        return respuesta(f"Hola, {g.user['nombre']}. Puedo calcular cuánto llega un envío, decirte tasas, "
                         "ver en qué va una remesa y explicarte cómo hacer las cosas.", rol=rol)
    if monto and pares:
        return cotizar(db, rol, monto, pares)
    buscado = re.search(r"(?:buscar?|historial de|datos de)(?: al| a| el)?(?: cliente)? ([a-z ]{3,})$", t)
    if buscado:
        return buscar_cliente(db, rol, buscado[1])
    pregunta_como = bool(re.search(r"\bcomo\b|olvid|recuper|exportar|descargar", t))
    if not pregunta_como:
        if re.search(r"pendient|que falta|que tengo que|alerta|por hacer", t):
            return pendientes(db, rol)
        if re.search(r"saldo|cuanto (dinero|hay)|plata", t):
            return saldos(db, rol)
        if "comision" in t and not re.search(r"regla|cambiar", t):
            return del_mes(db, rol, "comision")
        if re.search(r"gananc|gane|ganamos|participacion", t):
            return del_mes(db, rol, "ganancia")
        if re.search(r"\btasas?\b|tipo de cambio|a como esta", t) and not re.search(r"actualiz|cambiar|registr", t):
            return tasas(db, rol, pares)
    for patron, roles, texto, pagina in GUIAS:
        if re.search(patron, t):
            if rol not in roles:
                return respuesta("Eso no está permitido para tu rol. Pide ayuda al administrador.", rol=rol)
            return respuesta(texto, [("Ir ahí", url_for(pagina))], rol)
    if "gracias" in t:
        return respuesta("¡De nada! Aquí estoy si necesitas algo más.", rol=rol)
    return respuesta("No entendí bien. Prueba con una de las opciones de abajo o escribe, por ejemplo, "
                     "«tasa de soles a bolívares» o «cómo registro un cliente».", rol=rol)


@bp.route("/asistente", methods=["POST"])
def responder():
    mensaje = request.form.get("mensaje", "")[:200]
    return jsonify(contestar(mensaje))
