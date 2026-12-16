-- SIGERI: modelo relacional normalizado (SQLite).
-- Los importes se guardan en céntimos (INTEGER) para evitar errores de redondeo.
PRAGMA foreign_keys = ON;

CREATE TABLE pais (
  id INTEGER PRIMARY KEY,
  codigo TEXT NOT NULL UNIQUE CHECK (length(codigo) = 2),
  nombre TEXT NOT NULL
);
CREATE TABLE moneda (
  id INTEGER PRIMARY KEY,
  codigo TEXT NOT NULL UNIQUE,
  nombre TEXT NOT NULL,
  usd_ref REAL NOT NULL CHECK (usd_ref > 0),   -- valor de 1 unidad en USD
  activo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE medio_pago (
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL UNIQUE,
  activo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE usuario (
  id INTEGER PRIMARY KEY,
  usuario TEXT NOT NULL UNIQUE,
  nombre TEXT NOT NULL,
  clave_hash TEXT NOT NULL,
  rol TEXT NOT NULL CHECK (rol IN ('administrador','operador','publicista','socio')),
  activo INTEGER NOT NULL DEFAULT 1,
  debe_cambiar INTEGER NOT NULL DEFAULT 0,
  pide_reset INTEGER NOT NULL DEFAULT 0,
  intentos INTEGER NOT NULL DEFAULT 0,
  bloqueado_hasta TEXT
);
CREATE TABLE cliente (
  id INTEGER PRIMARY KEY,
  tipo_doc TEXT NOT NULL CHECK (tipo_doc IN ('DNI','CE','PAS','CC','NIE')),
  num_doc TEXT NOT NULL,
  nombre TEXT NOT NULL,
  telefono TEXT,
  pais_id INTEGER NOT NULL REFERENCES pais(id),
  publicista_id INTEGER REFERENCES usuario(id),
  activo INTEGER NOT NULL DEFAULT 1,
  creado_en TEXT NOT NULL,
  UNIQUE (tipo_doc, num_doc)
);
CREATE TABLE destinatario (
  id INTEGER PRIMARY KEY,
  cliente_id INTEGER NOT NULL REFERENCES cliente(id),
  nombre TEXT NOT NULL,
  documento TEXT NOT NULL,
  pais_id INTEGER NOT NULL REFERENCES pais(id),
  banco TEXT NOT NULL,
  cuenta TEXT NOT NULL,
  activo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE cuenta (
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL UNIQUE,
  moneda_id INTEGER NOT NULL REFERENCES moneda(id),
  minimo_c INTEGER NOT NULL DEFAULT 0,
  activo INTEGER NOT NULL DEFAULT 1
);
-- Cada cambio de tasa crea una fila nueva: se conserva el historial.
CREATE TABLE tasa (
  id INTEGER PRIMARY KEY,
  origen_id INTEGER NOT NULL REFERENCES moneda(id),
  destino_id INTEGER NOT NULL REFERENCES moneda(id),
  tasa_ref REAL NOT NULL CHECK (tasa_ref > 0),   -- tasa de mercado (costo)
  tasa REAL NOT NULL CHECK (tasa > 0),           -- tasa ofrecida al cliente
  comision_pct REAL NOT NULL CHECK (comision_pct >= 0 AND comision_pct < 100),
  vigente INTEGER NOT NULL DEFAULT 1,
  creado_en TEXT NOT NULL,
  usuario_id INTEGER NOT NULL REFERENCES usuario(id),
  CHECK (origen_id <> destino_id),
  CHECK (tasa <= tasa_ref)
);
CREATE UNIQUE INDEX ux_tasa_vigente ON tasa(origen_id, destino_id) WHERE vigente = 1;

CREATE TABLE regla_comision (
  id INTEGER PRIMARY KEY,
  tipo TEXT NOT NULL CHECK (tipo IN ('publicista','socio')),
  usuario_id INTEGER REFERENCES usuario(id),     -- NULL = regla general
  base TEXT NOT NULL CHECK (base IN ('ganancia','monto')),
  porcentaje REAL NOT NULL CHECK (porcentaje >= 0 AND porcentaje <= 100),
  activo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE remesa (
  id INTEGER PRIMARY KEY,
  codigo TEXT NOT NULL UNIQUE,
  cliente_id INTEGER NOT NULL REFERENCES cliente(id),
  destinatario_id INTEGER NOT NULL REFERENCES destinatario(id),
  pais_origen_id INTEGER NOT NULL REFERENCES pais(id),
  pais_destino_id INTEGER NOT NULL REFERENCES pais(id),
  tasa_id INTEGER NOT NULL REFERENCES tasa(id),
  medio_pago_id INTEGER NOT NULL REFERENCES medio_pago(id),
  publicista_id INTEGER REFERENCES usuario(id),
  monto_c INTEGER NOT NULL CHECK (monto_c > 0),
  comision_c INTEGER NOT NULL CHECK (comision_c >= 0),
  tasa_aplicada REAL NOT NULL,
  destino_c INTEGER NOT NULL CHECK (destino_c > 0),
  ganancia_usd_c INTEGER NOT NULL,
  com_publicista_usd_c INTEGER NOT NULL DEFAULT 0,
  part_socio_usd_c INTEGER NOT NULL DEFAULT 0,
  estado TEXT NOT NULL DEFAULT 'cotizada' CHECK (estado IN
    ('cotizada','pago_recibido','convertida','enviada','entregada','anulada')),
  cuenta_origen_id INTEGER REFERENCES cuenta(id),
  cuenta_destino_id INTEGER REFERENCES cuenta(id),
  creado_en TEXT NOT NULL,
  actualizado_en TEXT NOT NULL
);
CREATE INDEX ix_remesa_fecha ON remesa(creado_en);
CREATE INDEX ix_remesa_cliente ON remesa(cliente_id);

CREATE TABLE remesa_historial (
  id INTEGER PRIMARY KEY,
  remesa_id INTEGER NOT NULL REFERENCES remesa(id),
  estado TEXT NOT NULL,
  usuario_id INTEGER NOT NULL REFERENCES usuario(id),
  fecha TEXT NOT NULL,
  nota TEXT
);
CREATE TABLE movimiento (
  id INTEGER PRIMARY KEY,
  cuenta_id INTEGER NOT NULL REFERENCES cuenta(id),
  tipo TEXT NOT NULL CHECK (tipo IN ('entrada','salida')),
  monto_c INTEGER NOT NULL CHECK (monto_c > 0),
  concepto TEXT NOT NULL,
  remesa_id INTEGER REFERENCES remesa(id),
  usuario_id INTEGER NOT NULL REFERENCES usuario(id),
  fecha TEXT NOT NULL
);
CREATE TABLE bitacora (
  id INTEGER PRIMARY KEY,
  usuario_id INTEGER REFERENCES usuario(id),
  accion TEXT NOT NULL,
  entidad TEXT NOT NULL,
  entidad_id INTEGER,
  detalle TEXT,
  fecha TEXT NOT NULL
);
