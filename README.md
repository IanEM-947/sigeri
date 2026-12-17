# SIGERI — Sistema Integrado de Gestión y Control de Remesas Internacionales

Aplicación web (Python + Flask + SQLite) para registrar y controlar remesas entre Perú,
Venezuela, Colombia y España, incluido USDT.

## Requisitos
Python 3.10 o superior.

## Instalación y ejecución
```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Linux/macOS:  source .venv/bin/activate
pip install -r requirements.txt
python seed.py     # crea la base de datos con datos ficticios (borra la anterior)
python run.py      # abre http://127.0.0.1:5000
python run.py --red   # igual, pero también abierto a celulares del mismo Wi-Fi (el QR usa la dirección de la red)
```

## Usuarios de demostración
| Rol | Usuario | Contraseña |
|---|---|---|
| Administrador | admin | Admin2026! |
| Operador | operador | Opera2026! |
| Publicista | publicista / publicista2 | Publi2026! |
| Socio (consulta) | socio | Socio2026! |

Son claves de demostración: cámbielas antes de cualquier uso real.

> Antes de la sustentación vuelva a ejecutar `python seed.py` ese mismo día para que
> el panel y las alertas muestren datos recientes.

## Asistente de ayuda
El botón **Ayuda** (abajo a la derecha) abre un chat que calcula envíos, muestra tasas, el estado de
una remesa, los pendientes y los pasos de cada tarea. Funciona con reglas fijas (no es una inteligencia
artificial), usa solo los datos del sistema, no modifica nada y respeta los permisos de cada usuario.
El código está en `app/asistente.py`.

## Seguimiento con código QR
Cada remesa muestra un código QR. Al escanearlo con el celular se abre una página pública que dice en qué
paso va el envío y se actualiza sola cada pocos segundos. No muestra nombres, montos ni cuentas. El enlace
lleva una clave que el sistema calcula con su clave secreta, así que no se puede adivinar. Para probarlo con un
celular, encienda el sistema con `python run.py --red` (el celular y el computador deben estar en el mismo
Wi-Fi); el QR usará la dirección del computador en esa red. El código está en `app/seguimiento.py`
(usa la librería `segno` para dibujar el QR).

## Atajos para el trabajo diario
- **Buscador** arriba (para administrador, operador y publicista): busca remesas por código o cliente, y clientes por nombre o documento.
- **Comprobante en PDF** de cada remesa, sin ganancias ni datos internos y con la cuenta tapada salvo las últimas cuatro cifras.
- **Repetir esta remesa**: abre una cotización nueva con el mismo cliente, destinatario y medio de pago.

## Pruebas
```bash
python -m pytest -q
```

## Estructura
```
app/            código de la aplicación (blueprints, reglas de negocio, plantillas)
  schema.sql    modelo relacional con claves foráneas y restricciones
  services.py   reglas de negocio
  asistente.py  asistente de ayuda
  seguimiento.py  página pública y código QR
seed.py         datos ficticios
tests/          pruebas automatizadas
```

## Librerías de terceros
Flask (con Jinja2 y Werkzeug), openpyxl (Excel), ReportLab (PDF), pytest (pruebas), tzdata.
Tipos de letra incluidos en `app/static/fonts` (licencia SIL OFL): Figtree y Bricolage Grotesque.

## Datos
Todos los nombres, documentos, cuentas y tasas son ficticios. No usar datos personales reales.

## Uso de IA
Se usó Claude (Anthropic) como apoyo en la generación de código, pruebas y documentación.

## Video de demostración
El video de la demostración (4 min 27 s, con voz) está en este mismo repositorio: [video/SIGERI_demo.mp4](video/SIGERI_demo.mp4). GitHub lo descarga al abrirlo; se reproduce con cualquier reproductor de video.

## Equipo
Proyecto del curso Gestión de Proyectos (070182), Universidad Nacional de Juliaca, 2026-2.

Integrante: Hugo Arturo Yancachajlla Larico — Apoyo en el diseño del frontend.
Jefferson Omar Cartagena Quispe - 
Younel Alvaro Churata Callata - 
Alfredo Ivan Gonzalo Ito - Sprint
