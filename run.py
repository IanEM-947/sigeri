"""Punto de entrada de SIGERI.

  python run.py          solo se abre en esta computadora (http://127.0.0.1:5000)
  python run.py --red    también se abre desde celulares conectados al mismo Wi-Fi
"""
import os
import socket
import sys

from app import create_app


def ip_local():
    """Dirección de esta computadora en la red (sin enviar nada)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


if __name__ == "__main__":
    en_red = "--red" in sys.argv
    if en_red and not os.environ.get("SIGERI_URL_PUBLICA"):
        os.environ["SIGERI_URL_PUBLICA"] = f"http://{ip_local()}:5000"
    app = create_app()
    if en_red:
        print(f"\nEn la red: {os.environ['SIGERI_URL_PUBLICA']}  (el código QR usará esta dirección)\n")
    app.run(host="0.0.0.0" if en_red else "127.0.0.1", port=5000, debug=False)
