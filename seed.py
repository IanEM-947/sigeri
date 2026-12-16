"""Crea la base de datos con datos FICTICIOS de demostración.

Uso:  python seed.py            (borra y vuelve a crear instance/sigeri.db)
Todos los nombres, documentos, cuentas y tasas son inventados.
"""
import random
from datetime import timedelta
from pathlib import Path

from werkzeug.security import generate_password_hash

from app import create_app, services
from app.db import ahora, conectar, crear_esquema, insertar, sello

USUARIOS = [
    ("admin", "Administrador Demo", "administrador", "Admin2026!"),
    ("operador", "Operador Demo", "operador", "Opera2026!"),
    ("publicista", "Publicista Demo Norte", "publicista", "Publi2026!"),
    ("publicista2", "Publicista Demo Sur", "publicista", "Publi2026!"),
    ("socio", "Socio Demo", "socio", "Socio2026!"),
]
PAISES = [("PE", "Perú"), ("VE", "Venezuela"), ("CO", "Colombia"), ("ES", "España")]
MONEDAS = [("PEN", "Sol peruano", 0.29), ("VES", "Bolívar", 0.0035), ("COP", "Peso colombiano", 0.00026),
           ("EUR", "Euro", 1.16), ("USDT", "Tether USD", 1.0)]
MEDIOS = ["Transferencia bancaria", "Yape", "Pago móvil", "Nequi", "Bizum", "USDT (red TRC20)", "Efectivo"]
MEDIOS_POR_MONEDA = {"PEN": [0, 1, 6], "COP": [0, 3], "EUR": [0, 4], "VES": [0, 2], "USDT": [5]}
CUENTAS = [("Banco Soles (Perú)", "PEN", 8000, 90000), ("Billetera móvil Soles", "PEN", 1000, 6000),
           ("Banco Bolívares (Venezuela)", "VES", 150000, 24000000),
           ("Banco Pesos (Colombia)", "COP", 4000000, 260000000),
           ("Banco Euros (España)", "EUR", 2000, 42000), ("Billetera USDT", "USDT", 3000, 52000)]
NOMBRES = ["Rosa", "Luis", "Carmen", "José", "Daniela", "Miguel", "Andrea", "Pedro", "Yelitza", "Carlos",
           "Mariana", "Javier", "Génesis", "Óscar", "Valeria", "Ramón", "Lucía", "Héctor", "Paola", "Iván"]
APELLIDOS = ["Rondón", "Pérez", "Guerrero", "Salcedo", "Villamizar", "Ortega", "Paredes", "Rivas",
             "Márquez", "Cárdenas", "Benítez", "Lozano", "Figueroa", "Montilla", "Serrano", "Castillo"]
BANCOS = {"PE": "Banco de ejemplo PE", "VE": "Banco de ejemplo VE", "CO": "Banco de ejemplo CO",
          "ES": "Banco de ejemplo ES"}
LOCAL = {"PE": "PEN", "VE": "VES", "CO": "COP", "ES": "EUR"}


def nombre(rng):
    return f"{rng.choice(NOMBRES)} {rng.choice(APELLIDOS)} {rng.choice(APELLIDOS)}"


def sembrar(ruta, momento_final=None, semilla=2026, total=360):
    rng = random.Random(semilla)
    fin = momento_final or ahora()
    inicio = fin - timedelta(days=100)
    Path(ruta).unlink(missing_ok=True)
    crear_esquema(ruta)
    db = conectar(ruta)

    uid = {u: insertar(db, "usuario", usuario=u, nombre=n, rol=r, clave_hash=generate_password_hash(c))
           for u, n, r, c in USUARIOS}
    pais = {c: insertar(db, "pais", codigo=c, nombre=n) for c, n in PAISES}
    mon = {c: insertar(db, "moneda", codigo=c, nombre=n, usd_ref=v) for c, n, v in MONEDAS}
    valor = {c: v for c, _, v in MONEDAS}
    medios = [insertar(db, "medio_pago", nombre=m) for m in MEDIOS]
    cuentas = {}
    for n, m, minimo, apertura in CUENTAS:
        cid = insertar(db, "cuenta", nombre=n, moneda_id=mon[m], minimo_c=minimo * 100)
        cuentas.setdefault(m, []).append(cid)
        services.movimiento(db, uid["admin"], cid, "entrada", apertura * 100, "Saldo de apertura",
                            momento=inicio - timedelta(days=1))

    for o in valor:
        for d in valor:
            if o == d:
                continue
            ref = float(f"{valor[o] / valor[d]:.8g}")
            tasa = float(f"{ref * (1 - rng.uniform(0.018, 0.035)):.8g}")
            antigua = (o, d) == ("EUR", "COP")
            insertar(db, "tasa", origen_id=mon[o], destino_id=mon[d], tasa_ref=ref, tasa=tasa,
                     comision_pct=rng.choice([2.0, 2.5, 3.0]), usuario_id=uid["admin"],
                     creado_en=sello(fin - timedelta(hours=30 if antigua else 2)))

    insertar(db, "regla_comision", tipo="publicista", base="ganancia", porcentaje=20)
    insertar(db, "regla_comision", tipo="publicista", usuario_id=uid["publicista2"], base="ganancia",
             porcentaje=25)
    insertar(db, "regla_comision", tipo="socio", base="ganancia", porcentaje=30)

    destinatarios = []
    for i in range(48):
        origen = rng.choices(["PE", "CO", "ES", "VE"], weights=[60, 14, 16, 10])[0]
        tipo = "DNI" if origen == "PE" else "CC" if origen == "CO" else "NIE" if origen == "ES" else "PAS"
        doc = {"DNI": f"{40000000 + i * 7919}", "CC": f"{10000000 + i * 6007}",
               "NIE": f"X{1000000 + i * 313}K", "PAS": f"AB{100000 + i * 97}"}[tipo]
        publi = rng.choices([None, uid["publicista"], uid["publicista2"]], weights=[40, 35, 25])[0]
        alta = inicio + timedelta(days=rng.randint(0, 20))
        cid = insertar(db, "cliente", tipo_doc=tipo, num_doc=doc, nombre=nombre(rng),
                       telefono=f"+00 900 {100 + i:03d} {200 + i:03d}", pais_id=pais[origen],
                       publicista_id=publi, creado_en=sello(alta))
        for _ in range(rng.choice([1, 1, 2])):
            posibles = [p for p in ["VE", "CO", "PE", "ES"] if p != origen]
            dest = rng.choices(posibles, weights=[{"VE": 60, "CO": 18, "PE": 14, "ES": 8}[p]
                                                  for p in posibles])[0]
            did = insertar(db, "destinatario", cliente_id=cid, nombre=nombre(rng),
                           documento=f"V-{12000000 + len(destinatarios) * 1013}", pais_id=pais[dest],
                           banco=BANCOS[dest], cuenta=f"0000-{rng.randint(10**9, 10**10 - 1)}")
            destinatarios.append((did, origen, dest, i))

    # Fechas crecientes hacia el final: la operación crece con el tiempo.
    fechas = sorted(inicio + (fin - inicio) * (rng.random() ** 0.8) for _ in range(total - 8))
    fechas += [fin - timedelta(hours=h) for h in (11, 9, 7.5, 5, 3, 2, 1, 0.3)]
    pesos = [6 if d[3] < 8 else 1 for d in destinatarios]
    for n, momento in enumerate(sorted(fechas)):
        did, origen, dest, _ = rng.choices(destinatarios, weights=pesos)[0]
        mo = "USDT" if rng.random() < 0.08 else LOCAL[origen]
        md = "USDT" if rng.random() < 0.05 and mo != "USDT" else LOCAL[dest]
        usd = rng.choice([25, 40, 50, 60, 80, 100, 120, 150, 200, 300, 450]) * rng.uniform(0.9, 1.1)
        monto = round(usd / valor[mo], 0 if mo in ("COP", "VES") else 2)
        rid = services.crear_remesa(db, uid["operador"], did, mon[mo], mon[md],
                                    medios[rng.choice(MEDIOS_POR_MONEDA[mo])], f"{monto:.2f}", momento=momento)
        edad = (fin - momento).total_seconds() / 3600
        suerte = rng.random()
        if edad > 24:
            pasos = 0 if suerte < 0.02 else 4
            anular = suerte < 0.05
        else:
            pasos = 0 if edad < 0.5 else min(4, int(rng.uniform(1, 5)))
            anular = False
        if anular:
            services.cambiar_estado(db, uid["admin"], "administrador", rid, "anulada",
                                    nota="El cliente desistió", momento=momento + timedelta(minutes=40))
            continue
        t = momento
        for estado in services.FLUJO[1:1 + pasos]:
            t = min(t + timedelta(minutes=rng.randint(4, 35)), fin)
            cuenta = None
            if estado == "pago_recibido":
                cuenta = rng.choice(cuentas[mo])
            elif estado == "convertida":
                cuenta = max(cuentas[md], key=lambda c: services.saldo(db, c))
                fila = db.execute("SELECT destino_c FROM remesa WHERE id=?", (rid,)).fetchone()
                if services.saldo(db, cuenta) < fila["destino_c"] * 3:
                    services.movimiento(db, uid["admin"], cuenta, "entrada", fila["destino_c"] * 40,
                                        "Reposición de liquidez", momento=t)
            nota = f"OP-{100000 + n}" if estado == "enviada" else ""
            services.cambiar_estado(db, uid["operador"], "operador", rid, estado, cuenta, nota, momento=t)
    db.commit()
    db.close()


if __name__ == "__main__":
    app = create_app()
    sembrar(app.config["DATABASE"])
    print("Base de datos de demostración creada en", app.config["DATABASE"])
    for u, _, r, c in USUARIOS:
        print(f"  {r:14s} usuario: {u:12s} contraseña: {c}")
