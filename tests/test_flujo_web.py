"""Pruebas de extremo a extremo de los formularios web."""


def _ids(db):
    dest = db.execute("SELECT d.id did, d.cliente_id cid FROM destinatario d JOIN cliente c "
                      "ON c.id=d.cliente_id JOIN usuario u ON u.id=c.publicista_id "
                      "WHERE u.usuario='publicista' AND d.activo=1").fetchone()
    mon = {f["codigo"]: f["id"] for f in db.execute("SELECT * FROM moneda")}
    cta = {f["moneda_id"]: f["id"] for f in db.execute("SELECT * FROM cuenta ORDER BY id DESC")}
    return dest["did"], dest["cid"], mon, cta


def test_flujo_de_remesa_desde_la_web(ingresar, db):
    did, _, mon, cta = _ids(db)
    c = ingresar("operador")
    datos = {"destinatario_id": did, "origen_id": mon["PEN"], "destino_id": mon["VES"],
             "medio_id": 1, "monto": "200"}
    vista = c.get(f"/remesas/cotizar?destinatario={did}&origen={mon['PEN']}&destino={mon['VES']}&monto=200")
    assert vista.get_json()["destino"] > 0
    url = c.post("/remesas/nueva", data=datos).headers["Location"]
    assert c.post(url + "/editar", data={"monto": "250", "medio_id": 2}).status_code == 302
    for estado, extra in [("pago_recibido", {"cuenta_id": cta[mon["PEN"]]}),
                          ("convertida", {"cuenta_id": cta[mon["VES"]]}),
                          ("enviada", {"nota": "OP-55"}), ("entregada", {})]:
        assert c.post(url + "/estado", data={"nuevo": estado, **extra}).status_code == 302
    pagina = c.get(url).get_data(as_text=True)
    assert "Entregada" in pagina and "250.00" in pagina and "OP-55" in pagina


def test_vista_previa_informa_errores(ingresar, db):
    did, _, mon, _ = _ids(db)
    r = ingresar("operador").get(f"/remesas/cotizar?destinatario={did}&origen={mon['PEN']}"
                                 f"&destino={mon['PEN']}&monto=10")
    assert "tasa vigente" in r.get_json()["error"]


def test_publicista_cotiza_solo_para_sus_clientes(ingresar, db):
    did, _, mon, _ = _ids(db)
    datos = {"origen_id": mon["PEN"], "destino_id": mon["VES"], "medio_id": 1, "monto": "100"}
    c = ingresar("publicista")
    assert c.post("/remesas/nueva", data={**datos, "destinatario_id": did}).status_code == 302
    ajeno = db.execute("SELECT d.id FROM destinatario d JOIN cliente c ON c.id=d.cliente_id "
                       "JOIN usuario u ON u.id=c.publicista_id WHERE u.usuario='publicista2'").fetchone()[0]
    assert c.post("/remesas/nueva", data={**datos, "destinatario_id": ajeno}).status_code == 403


def test_alta_de_cliente_y_destinatario(ingresar, db):
    c = ingresar("operador")
    r = c.post("/clientes/nuevo", data={"tipo_doc": "DNI", "num_doc": "70000001",
                                         "nombre": "Prueba Registro", "pais_id": 1})
    url = r.headers["Location"]
    r = c.post(url + "/destinatarios/nuevo", data={"nombre": "Dest Uno", "documento": "V-1",
                                                    "banco": "B", "cuenta": "123", "pais_id": 2})
    assert r.status_code == 302 and "Dest Uno" in c.get(url).get_data(as_text=True)
    assert c.get("/clientes/?q=70000001").status_code == 200


def test_formato_de_documento_invalido(ingresar):
    r = ingresar("operador").post("/clientes/nuevo", data={"tipo_doc": "DNI", "num_doc": "12",
                                                            "nombre": "Prueba Mala", "pais_id": 1})
    assert "no cumple el formato" in r.get_data(as_text=True)


def test_movimientos_y_transferencia(ingresar, db):
    c = ingresar("admin")
    antes = db.execute("SELECT COUNT(*) FROM movimiento").fetchone()[0]
    c.post("/caja/movimiento", data={"cuenta_id": 1, "tipo": "entrada", "monto": "10", "concepto": "Ajuste"})
    c.post("/caja/transferencia", data={"desde": 1, "hacia": 6, "sale": "10", "entra": "2.8",
                                        "concepto": "Compra de USDT"})
    assert db.execute("SELECT COUNT(*) FROM movimiento").fetchone()[0] == antes + 3
    assert c.get("/caja/?cuenta=1").status_code == 200


def test_catalogos_y_reglas(ingresar, db):
    c = ingresar("admin")
    c.post("/catalogos", data={"catalogo": "medios", "nombre": "Plin"})
    c.post("/catalogos", data={"catalogo": "monedas", "codigo": "usd", "nombre": "Dólar", "usd_ref": "1"})
    c.post("/catalogos", data={"catalogo": "monedas", "accion": "alternar", "id": 1})
    c.post("/reglas", data={"tipo": "socio", "base": "ganancia", "porcentaje": "35"})
    assert db.execute("SELECT activo FROM moneda WHERE id=1").fetchone()[0] == 0
    assert db.execute("SELECT 1 FROM medio_pago WHERE nombre='Plin'").fetchone()
    assert db.execute("SELECT porcentaje FROM regla_comision WHERE tipo='socio' AND activo=1").fetchone()[0] == 35


def test_recuperacion_de_contrasena(app, db):
    app.test_client().post("/recuperar", data={"usuario": "operador"})
    assert db.execute("SELECT pide_reset FROM usuario WHERE usuario='operador'").fetchone()[0] == 1
