import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app          # noqa: E402
from app.db import conectar         # noqa: E402
from seed import sembrar            # noqa: E402

CLAVES = {"admin": "Admin2026!", "operador": "Opera2026!", "publicista": "Publi2026!",
          "publicista2": "Publi2026!", "socio": "Socio2026!"}


@pytest.fixture(scope="session")
def base_modelo(tmp_path_factory):
    ruta = tmp_path_factory.mktemp("db") / "modelo.db"
    sembrar(str(ruta), momento_final=datetime(2026, 12, 10, 18, 0), total=60)
    return ruta


@pytest.fixture
def ruta(base_modelo, tmp_path):
    copia = tmp_path / "prueba.db"
    copia.write_bytes(base_modelo.read_bytes())
    return str(copia)


@pytest.fixture
def db(ruta):
    con = conectar(ruta)
    yield con
    con.close()


@pytest.fixture
def app(ruta):
    return create_app({"DATABASE": ruta, "TESTING": True, "CSRF": False, "SECRET_KEY": "pruebas"})


@pytest.fixture
def ingresar(app):
    def _ingresar(usuario, clave=None):
        cliente = app.test_client()
        cliente.post("/login", data={"usuario": usuario, "clave": clave or CLAVES[usuario]})
        return cliente
    return _ingresar
