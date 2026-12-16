"""Pruebas unitarias de las reglas de negocio."""
from datetime import datetime, timedelta

import pytest

from app import services
from app.services import ReglaNegocio

AHORA = datetime(2026, 12, 10, 18, 0)


def ids(db):
    m = {f["codigo"]: f["id"] for f in db.execute("SELECT * FROM moneda")}
    u = {f["usuario"]: f["id"] for f in db.execute("SELECT * FROM usuario")}
    dest = db.execute("SELECT d.id FROM destinatario d JOIN cliente c ON c.id=d.cliente_id "
                      "WHERE d.activo=1 ORDER BY d.id").fetchone()["id"]
    return m, u, dest


def cuenta(db, moneda_id):
    return db.execute("SELECT id FROM cuenta WHERE moneda_id=? ORDER BY id", (moneda_id,)).fetchone()["id"]


def nueva(db, monto="100", momento=AHORA):
    m, u, dest = ids(db)
    rid = services.crear_remesa(db, u["operador"], dest, m["PEN"], m["VES"], 1, monto, momento=momento)
    return rid, m, u


def fila(db, rid):
    return db.execute("SELECT * FROM remesa WHERE id=?", (rid,)).fetchone()


def avanzar(db, rid, m, u, hasta):
    cuentas = {"pago_recibido": cuenta(db, m["PEN"]), "convertida": cuenta(db, m["VES"])}
    for estado in services.FLUJO[1:services.FLUJO.index(hasta) + 1]:
        services.cambiar_estado(db, u["operador"], "operador", rid, estado, cuentas.get(estado),
                                "OP-1" if estado == "enviada" else "", momento=AHORA)


def test_calculo_de_comision_y_conversion(db):
    rid, m, _ = nueva(db, "100")
    t = services.tasa_vigente(db, m["PEN"], m["VES"])
    r = fila(db, rid)
    assert r["comision_c"] == round(10000 * t["comision_pct"] / 100)
    assert r["destino_c"] == pytest.approx((10000 - r["comision_c"]) * t["tasa"], abs=1)
    assert r["tasa_aplicada"] == t["tasa"]


def test_reparto_no_supera_la_ganancia(db):
    rid, _, _ = nueva(db, "500")
    r = fila(db, rid)
    assert r["com_publicista_usd_c"] + r["part_socio_usd_c"] <= r["ganancia_usd_c"]


@pytest.mark.parametrize("monto", ["0", "-5", "abc", "", "0.001", "nan", "inf", "1e12"])
def test_montos_invalidos(db, monto):
    with pytest.raises(ReglaNegocio):
        nueva(db, monto)


def test_flujo_completo_actualiza_saldos(db):
    rid, m, u = nueva(db)
    origen, destino = cuenta(db, m["PEN"]), cuenta(db, m["VES"])
    antes_o, antes_d = services.saldo(db, origen), services.saldo(db, destino)
    avanzar(db, rid, m, u, "entregada")
    r = fila(db, rid)
    assert r["estado"] == "entregada"
    assert services.saldo(db, origen) == antes_o + r["monto_c"]
    assert services.saldo(db, destino) == antes_d - r["destino_c"]
    n = db.execute("SELECT COUNT(*) FROM remesa_historial WHERE remesa_id=?", (rid,)).fetchone()[0]
    assert n == 5


def test_no_se_pueden_saltar_estados(db):
    rid, m, u = nueva(db)
    with pytest.raises(ReglaNegocio):
        services.cambiar_estado(db, u["operador"], "operador", rid, "enviada", nota="x", momento=AHORA)


def test_cotizacion_vencida(db):
    rid, m, u = nueva(db, momento=AHORA - timedelta(hours=25))
    with pytest.raises(ReglaNegocio, match="venció"):
        services.cambiar_estado(db, u["operador"], "operador", rid, "pago_recibido",
                                cuenta(db, m["PEN"]), momento=AHORA)


def test_cuenta_de_otra_moneda(db):
    rid, m, u = nueva(db)
    with pytest.raises(ReglaNegocio):
        services.cambiar_estado(db, u["operador"], "operador", rid, "pago_recibido",
                                cuenta(db, m["COP"]), momento=AHORA)


def test_saldo_nunca_negativo(db):
    m, u, _ = ids(db)
    cid = cuenta(db, m["PEN"])
    with pytest.raises(ReglaNegocio, match="Saldo insuficiente"):
        services.movimiento(db, u["admin"], cid, "salida", services.saldo(db, cid) + 1, "Prueba")


def test_anulacion_devuelve_el_dinero(db):
    rid, m, u = nueva(db)
    origen = cuenta(db, m["PEN"])
    antes = services.saldo(db, origen)
    avanzar(db, rid, m, u, "pago_recibido")
    with pytest.raises(ReglaNegocio):  # el operador no puede anular con pago recibido
        services.cambiar_estado(db, u["operador"], "operador", rid, "anulada", nota="x", momento=AHORA)
    services.cambiar_estado(db, u["admin"], "administrador", rid, "anulada", nota="Desistió",
                            momento=AHORA)
    assert services.saldo(db, origen) == antes


def test_no_se_anula_lo_enviado(db):
    rid, m, u = nueva(db)
    avanzar(db, rid, m, u, "enviada")
    with pytest.raises(ReglaNegocio):
        services.cambiar_estado(db, u["admin"], "administrador", rid, "anulada", nota="x", momento=AHORA)


def test_regla_especifica_de_publicista(db):
    _, u, _ = ids(db)
    assert services.regla(db, "publicista", u["publicista2"])["porcentaje"] == 25
    assert services.regla(db, "publicista", u["publicista"])["porcentaje"] == 20


def test_alerta_de_remesa_detenida(db):
    rid, m, u = nueva(db)
    avanzar(db, rid, m, u, "pago_recibido")
    textos = [a[1] for a in services.alertas(db, "operador", AHORA + timedelta(hours=7))]
    codigo = fila(db, rid)["codigo"]
    assert any(codigo in t for t in textos)
