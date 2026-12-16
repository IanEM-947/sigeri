"""Reglas de negocio de SIGERI (independientes de la interfaz web).

Todas las operaciones validan antes de escribir y no confirman la
transacción: el llamador hace commit() o rollback().
"""
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .db import ahora, insertar, registrar, sello, todos, uno

FLUJO = ["cotizada", "pago_recibido", "convertida", "enviada", "entregada"]
NOMBRE_ESTADO = {
    "cotizada": "Cotizada", "pago_recibido": "Pago recibido", "convertida": "Convertida",
    "enviada": "Enviada", "entregada": "Entregada", "anulada": "Anulada",
}
ANULABLES = ("cotizada", "pago_recibido", "convertida")
HORAS_COTIZACION = 24
HORAS_PENDIENTE = 6


class ReglaNegocio(Exception):
    """Error de validación que se muestra al usuario."""


def a_centimos(valor):
    try:
        numero = Decimal(str(valor).strip().replace(",", "."))
    except InvalidOperation:
        raise ReglaNegocio("El importe no es un número válido.")
    if not numero.is_finite() or numero <= 0:
        raise ReglaNegocio("El importe debe ser mayor que cero.")
    if numero > Decimal("1000000000"):
        raise ReglaNegocio("El importe supera el máximo permitido.")
    centimos = int((numero * 100).quantize(Decimal("1"), ROUND_HALF_UP))
    if centimos <= 0:
        raise ReglaNegocio("El importe mínimo es 0,01.")
    return centimos


def _red(valor):
    return int(Decimal(str(valor)).quantize(Decimal("1"), ROUND_HALF_UP))


def tasa_vigente(con, origen_id, destino_id):
    return uno(con, "SELECT * FROM tasa WHERE origen_id=? AND destino_id=? AND vigente=1",
               origen_id, destino_id)


def regla(con, tipo, usuario_id=None):
    """Regla específica del usuario si existe; si no, la general."""
    return uno(con, "SELECT * FROM regla_comision WHERE tipo=? AND activo=1 "
                    "AND (usuario_id=? OR usuario_id IS NULL) "
                    "ORDER BY usuario_id IS NULL, id DESC LIMIT 1", tipo, usuario_id)


def calcular(con, monto_c, origen_id, destino_id, publicista_id=None):
    """Calcula comisión, monto convertido, ganancia y repartos."""
    t = tasa_vigente(con, origen_id, destino_id)
    if t is None:
        raise ReglaNegocio("No existe una tasa vigente para ese par de monedas.")
    comision = _red(Decimal(monto_c) * Decimal(str(t["comision_pct"])) / 100)
    neto = monto_c - comision
    destino = _red(Decimal(neto) * Decimal(str(t["tasa"])))
    if destino <= 0:
        raise ReglaNegocio("El monto es demasiado pequeño para convertirse.")
    # Margen cambiario: diferencia entre la tasa de mercado y la ofrecida.
    margen = Decimal(neto) * (1 - Decimal(str(t["tasa"])) / Decimal(str(t["tasa_ref"])))
    usd = Decimal(str(uno(con, "SELECT usd_ref FROM moneda WHERE id=?", origen_id)["usd_ref"]))
    ganancia = _red((Decimal(comision) + margen) * usd)

    com_pub = 0
    if publicista_id:
        r = regla(con, "publicista", publicista_id)
        if r:
            base = ganancia if r["base"] == "ganancia" else _red(Decimal(monto_c) * usd)
            com_pub = min(ganancia, _red(Decimal(base) * Decimal(str(r["porcentaje"])) / 100))
    part = 0
    r = regla(con, "socio")
    if r:
        base = ganancia - com_pub if r["base"] == "ganancia" else _red(Decimal(monto_c) * usd)
        part = min(ganancia - com_pub, _red(Decimal(base) * Decimal(str(r["porcentaje"])) / 100))
    return {"tasa_id": t["id"], "tasa_aplicada": t["tasa"], "comision_c": comision,
            "destino_c": destino, "ganancia_usd_c": ganancia,
            "com_publicista_usd_c": com_pub, "part_socio_usd_c": part}


def crear_remesa(con, usuario_id, destinatario_id, origen_id, destino_id, medio_id, monto,
                 pais_origen_id=None, momento=None):
    d = uno(con, "SELECT d.*, c.pais_id AS pais_cliente, c.publicista_id, c.activo AS cliente_activo "
                 "FROM destinatario d JOIN cliente c ON c.id=d.cliente_id WHERE d.id=?",
            destinatario_id)
    if d is None or not d["activo"] or not d["cliente_activo"]:
        raise ReglaNegocio("El cliente o el destinatario no está activo.")
    for moneda_id in (origen_id, destino_id):
        if uno(con, "SELECT 1 FROM moneda WHERE id=? AND activo=1", moneda_id) is None:
            raise ReglaNegocio("La moneda seleccionada no está activa.")
    if uno(con, "SELECT 1 FROM medio_pago WHERE id=? AND activo=1", medio_id) is None:
        raise ReglaNegocio("El medio de pago no está activo.")
    monto_c = a_centimos(monto)
    datos = calcular(con, monto_c, origen_id, destino_id, d["publicista_id"])
    momento = momento or ahora()
    siguiente = uno(con, "SELECT COALESCE(MAX(id),0)+1 AS n FROM remesa")["n"]
    codigo = f"RM-{momento:%Y}-{siguiente:05d}"
    rid = insertar(con, "remesa", codigo=codigo, cliente_id=d["cliente_id"],
                   destinatario_id=destinatario_id,
                   pais_origen_id=pais_origen_id or d["pais_cliente"],
                   pais_destino_id=d["pais_id"], medio_pago_id=medio_id,
                   publicista_id=d["publicista_id"], monto_c=monto_c,
                   creado_en=sello(momento), actualizado_en=sello(momento), **datos)
    insertar(con, "remesa_historial", remesa_id=rid, estado="cotizada",
             usuario_id=usuario_id, fecha=sello(momento), nota="Cotización registrada")
    registrar(con, usuario_id, "crear", "remesa", rid, codigo, momento)
    return rid


def saldo(con, cuenta_id):
    return uno(con, "SELECT COALESCE(SUM(CASE tipo WHEN 'entrada' THEN monto_c ELSE -monto_c END),0) s "
                    "FROM movimiento WHERE cuenta_id=?", cuenta_id)["s"]


def movimiento(con, usuario_id, cuenta_id, tipo, monto_c, concepto, remesa_id=None, momento=None):
    cuenta = uno(con, "SELECT * FROM cuenta WHERE id=? AND activo=1", cuenta_id)
    if cuenta is None:
        raise ReglaNegocio("La cuenta no existe o está inactiva.")
    if tipo == "salida" and saldo(con, cuenta_id) < monto_c:
        raise ReglaNegocio(f"Saldo insuficiente en la cuenta «{cuenta['nombre']}».")
    mid = insertar(con, "movimiento", cuenta_id=cuenta_id, tipo=tipo, monto_c=monto_c,
                   concepto=concepto, remesa_id=remesa_id, usuario_id=usuario_id,
                   fecha=sello(momento))
    registrar(con, usuario_id, tipo, "movimiento", mid, concepto, momento)
    return mid


def transferir(con, usuario_id, desde_id, hacia_id, monto_sale, monto_entra, concepto, momento=None):
    """Cambio de divisa o traslado entre cuentas propias (p. ej., USDT → VES)."""
    if desde_id == hacia_id:
        raise ReglaNegocio("Las cuentas deben ser distintas.")
    if not concepto.strip():
        raise ReglaNegocio("Indique el concepto de la operación.")
    movimiento(con, usuario_id, desde_id, "salida", a_centimos(monto_sale), concepto, momento=momento)
    movimiento(con, usuario_id, hacia_id, "entrada", a_centimos(monto_entra), concepto, momento=momento)


def _cuenta_de_moneda(con, cuenta_id, moneda_id):
    c = uno(con, "SELECT * FROM cuenta WHERE id=? AND activo=1", cuenta_id or 0)
    if c is None or c["moneda_id"] != moneda_id:
        raise ReglaNegocio("Seleccione una cuenta activa de la moneda correspondiente.")
    return c


def cambiar_estado(con, usuario_id, rol, remesa_id, nuevo, cuenta_id=None, nota="", momento=None):
    r = uno(con, "SELECT r.*, t.origen_id, t.destino_id FROM remesa r "
                 "JOIN tasa t ON t.id=r.tasa_id WHERE r.id=?", remesa_id)
    if r is None:
        raise ReglaNegocio("La remesa no existe.")
    if rol not in ("administrador", "operador"):
        raise ReglaNegocio("Su rol no puede cambiar el estado de una remesa.")
    actual = r["estado"]
    momento = momento or ahora()
    nota = (nota or "").strip()
    cambios = {}

    if nuevo == "anulada":
        if actual not in ANULABLES:
            raise ReglaNegocio("Solo se anula una remesa que aún no fue enviada.")
        if actual != "cotizada" and rol != "administrador":
            raise ReglaNegocio("Con el pago recibido, solo el administrador puede anular.")
        if not nota:
            raise ReglaNegocio("Indique el motivo de la anulación.")
        if actual != "cotizada":
            movimiento(con, usuario_id, r["cuenta_origen_id"], "salida", r["monto_c"],
                       f"Devolución por anulación {r['codigo']}", remesa_id, momento)
    else:
        if actual not in FLUJO[:-1] or nuevo != FLUJO[FLUJO.index(actual) + 1]:
            raise ReglaNegocio("Transición de estado no permitida.")
        if nuevo == "pago_recibido":
            vence = r["creado_en"]
            if vence < sello(momento - timedelta(hours=HORAS_COTIZACION)):
                raise ReglaNegocio("La cotización venció (24 h). Anúlela y registre una nueva.")
            _cuenta_de_moneda(con, cuenta_id, r["origen_id"])
            movimiento(con, usuario_id, cuenta_id, "entrada", r["monto_c"],
                       f"Pago del cliente {r['codigo']}", remesa_id, momento)
            cambios["cuenta_origen_id"] = cuenta_id
        elif nuevo == "convertida":
            _cuenta_de_moneda(con, cuenta_id, r["destino_id"])
            if saldo(con, cuenta_id) < r["destino_c"]:
                raise ReglaNegocio("La cuenta de destino no tiene saldo para cubrir la remesa.")
            cambios["cuenta_destino_id"] = cuenta_id
        elif nuevo == "enviada":
            if not nota:
                raise ReglaNegocio("Registre el número de operación del envío.")
            movimiento(con, usuario_id, r["cuenta_destino_id"], "salida", r["destino_c"],
                       f"Envío al destinatario {r['codigo']}", remesa_id, momento)

    cambios.update(estado=nuevo, actualizado_en=sello(momento))
    asignaciones = ", ".join(f"{k}=?" for k in cambios)
    con.execute(f"UPDATE remesa SET {asignaciones} WHERE id=?", [*cambios.values(), remesa_id])
    insertar(con, "remesa_historial", remesa_id=remesa_id, estado=nuevo,
             usuario_id=usuario_id, fecha=sello(momento), nota=nota)
    registrar(con, usuario_id, "estado", "remesa", remesa_id,
              f"{r['codigo']}: {NOMBRE_ESTADO[actual]} → {NOMBRE_ESTADO[nuevo]}", momento)


def cuentas_con_saldo(con):
    return todos(con, """
        SELECT c.id, c.nombre, c.activo, c.minimo_c, m.codigo AS moneda, m.usd_ref,
               COALESCE(SUM(CASE WHEN v.tipo='entrada' THEN v.monto_c END),0) AS entradas_c,
               COALESCE(SUM(CASE WHEN v.tipo='salida' THEN v.monto_c END),0) AS salidas_c,
               COALESCE(SUM(CASE v.tipo WHEN 'entrada' THEN v.monto_c ELSE -v.monto_c END),0) AS saldo_c
        FROM cuenta c JOIN moneda m ON m.id=c.moneda_id
        LEFT JOIN movimiento v ON v.cuenta_id=c.id
        GROUP BY c.id ORDER BY m.codigo, c.nombre""")


def alertas(con, rol, momento=None):
    """Notificaciones internas calculadas a partir del estado actual."""
    momento = momento or ahora()
    salida = []
    if rol in ("administrador", "operador"):
        limite = sello(momento - timedelta(hours=HORAS_PENDIENTE))
        for r in todos(con, "SELECT id, codigo, estado FROM remesa WHERE estado IN "
                            "('pago_recibido','convertida','enviada') AND actualizado_en < ? "
                            "ORDER BY actualizado_en", limite):
            salida.append(("danger", f"{r['codigo']} lleva más de {HORAS_PENDIENTE} h en "
                                     f"«{NOMBRE_ESTADO[r['estado']]}».", ("remesa", r["id"])))
        limite = sello(momento - timedelta(hours=HORAS_COTIZACION))
        n = uno(con, "SELECT COUNT(*) n FROM remesa WHERE estado='cotizada' AND creado_en < ?", limite)["n"]
        if n:
            salida.append(("warn", f"{n} cotización(es) vencida(s) sin pago.", ("vencidas", None)))
        for c in cuentas_con_saldo(con):
            if c["activo"] and c["saldo_c"] < c["minimo_c"]:
                salida.append(("warn", f"Saldo bajo en «{c['nombre']}».", ("caja", None)))
    if rol == "administrador":
        limite = sello(momento - timedelta(hours=24))
        for t in todos(con, "SELECT o.codigo o, d.codigo d FROM tasa t JOIN moneda o ON o.id=t.origen_id "
                            "JOIN moneda d ON d.id=t.destino_id WHERE t.vigente=1 AND t.creado_en < ?", limite):
            salida.append(("info", f"La tasa {t['o']} → {t['d']} no se actualiza hace más de 24 h.",
                           ("tasas", None)))
        for u in todos(con, "SELECT usuario FROM usuario WHERE pide_reset=1 AND activo=1"):
            salida.append(("danger", f"«{u['usuario']}» solicita restablecer su contraseña.",
                           ("usuarios", None)))
    return salida
