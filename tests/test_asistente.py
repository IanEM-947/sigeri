"""Pruebas del asistente de ayuda: entiende preguntas y respeta los roles."""
import pytest


def preguntar(cliente, texto):
    return cliente.post("/asistente", data={"mensaje": texto}).get_json()


def test_calcula_un_envio(ingresar, db):
    r = preguntar(ingresar("operador"), "¿Cuánto llega si envío 200 soles a Venezuela?")
    assert "200.00 soles" in r["texto"] and "bolívares" in r["texto"]
    assert r["enlaces"][0]["url"] == "/remesas/nueva"


def test_estado_de_una_remesa(ingresar, db):
    codigo = db.execute("SELECT codigo FROM remesa WHERE id=1").fetchone()["codigo"]
    r = preguntar(ingresar("admin"), f"en qué va la {codigo}")
    assert codigo in r["texto"] and r["enlaces"]


def test_publicista_no_ve_remesas_ajenas(ingresar, db):
    ajena = db.execute("SELECT r.id FROM remesa r JOIN usuario u ON u.id=r.publicista_id "
                       "WHERE u.usuario='publicista2' LIMIT 1").fetchone()["id"]
    r = preguntar(ingresar("publicista"), f"remesa {ajena}")
    assert "No encontré" in r["texto"] and not r["enlaces"]


@pytest.mark.parametrize("usuario,pregunta,contiene", [
    ("operador", "¿cómo registro un cliente?", "Nuevo cliente"),
    ("operador", "¿cómo anulo una remesa?", "motivo"),
    ("operador", "¿qué tengo pendiente?", "Remesas sin terminar"),
    ("operador", "saldos", "Dinero en cada cuenta"),
    ("operador", "ganancia del mes", "administrador y el socio"),
    ("publicista", "saldos", "los ven el administrador"),
    ("publicista", "mi comisión del mes", "Tu comisión"),
    ("socio", "mi participación del mes", "Participación del socio"),
    ("socio", "¿cómo registro un cliente?", "no está permitido"),
    ("admin", "tasa de soles a bolivares", "1 PEN ="),
    ("admin", "¿cómo creo un usuario?", "Usuarios"),
    ("admin", "cómo exporto un reporte a excel", "Exportar"),
    ("admin", "asdfgh", "No entendí"),
])
def test_respuestas_por_rol(ingresar, usuario, pregunta, contiene):
    assert contiene in preguntar(ingresar(usuario), pregunta)["texto"]


def test_sin_sesion_solo_ayuda_con_el_acceso(app):
    c = app.test_client()
    assert "contraseña" in preguntar(c, "olvidé mi clave")["texto"]
    assert "Dinero en cada cuenta" not in preguntar(c, "saldos")["texto"]


def test_buscar_cliente(ingresar, db):
    nombre = db.execute("SELECT nombre FROM cliente WHERE id=1").fetchone()["nombre"]
    r = preguntar(ingresar("admin"), f"buscar cliente {nombre}")
    assert any(e["url"] == "/clientes/1" for e in r["enlaces"])


def test_no_modifica_datos(ingresar, db):
    antes = db.execute("SELECT COUNT(*) FROM remesa").fetchone()[0]
    preguntar(ingresar("operador"), "envía 500 soles a colombia")
    assert db.execute("SELECT COUNT(*) FROM remesa").fetchone()[0] == antes
