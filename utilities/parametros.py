"""Catálogo de los parámetros del programa y su lectura/escritura.

Cada parámetro vive en uno de dos archivos de la carpeta de datos:
- server_settings.cfg (sección y clave): Odoo, IDs de Google, empresa, impresora...
- .env (clave): claves secretas y opciones del asistente IA, Mercado Libre, Mercado Público y Gmail.

La pantalla Sistema → Configuración se arma sola a partir de GRUPOS: para agregar un
parámetro nuevo basta con sumarlo aquí. Al guardar se cambian solo las líneas de esas
claves (los comentarios y lo demás del archivo se mantienen) y los valores del .env
se aplican de inmediato a os.environ, porque el programa los lee de ahí.

No están aquí (se editan en el archivo): las tablas [MERCADOLIBRE_CATEGORIAS] y
[MERCADOLIBRE_COLUMNAS], y credentials.json, que se importa entero.
"""
import os
import re
from dataclasses import dataclass, field

from utilities import carpeta_datos

CFG = "cfg"
ENV = "env"

# tipos de campo
TEXTO = "texto"
SECRETO = "secreto"
ENTERO = "entero"
DECIMAL = "decimal"
SI_NO = "si_no"
OPCIONES = "opciones"
IMPRESORA = "impresora"

_SI = ("1", "true", "si", "sí", "yes", "on")


@dataclass(frozen=True)
class Parametro:
    clave: str                       # clave en el archivo (en .cfg, dentro de `seccion`)
    etiqueta: str
    archivo: str = CFG
    seccion: str = ""                # solo .cfg
    tipo: str = TEXTO
    ayuda: str = ""
    defecto: str = ""                # valor que usa el programa si queda vacío
    opciones: tuple = ()             # ((valor, texto), ...) para OPCIONES
    obligatorio: bool = False
    avanzado: bool = False           # se muestra bajo "Opciones avanzadas"
    reiniciar: bool = False          # el cambio se aplica al volver a abrir el programa
    valor_si: str = "true"           # cómo se escribe "sí" en SI_NO
    valor_no: str = "false"

    @property
    def id(self) -> str:
        return f"{self.seccion}.{self.clave}" if self.archivo == CFG else self.clave

    @property
    def donde(self) -> str:
        """Dónde vive, para mostrarlo en pantalla: "server_settings.cfg [ODOO] url" o ".env IA_MODELO"."""
        return f"server_settings.cfg [{self.seccion}] {self.clave}" if self.archivo == CFG else f".env {self.clave}"


@dataclass(frozen=True)
class Grupo:
    id: str
    titulo: str
    icono: str                       # nombre de ft.Icons
    descripcion: str
    parametros: tuple = field(default_factory=tuple)
    nota: str = ""


def _cfg(seccion, clave, etiqueta, **kw):
    return Parametro(clave=clave, etiqueta=etiqueta, archivo=CFG, seccion=seccion, **kw)


def _env(clave, etiqueta, **kw):
    return Parametro(clave=clave, etiqueta=etiqueta, archivo=ENV, **kw)


_AYUDA_ID = "ID de la planilla: lo que va entre /d/ y /edit en su enlace."
_PROVEEDORES_IA = (("nvidia", "NVIDIA"), ("groq", "Groq"), ("cerebras", "Cerebras"), ("gemini", "Google Gemini"),
                   ("openrouter", "OpenRouter"), ("siliconflow", "SiliconFlow"), ("ollama", "Ollama (local)"))

GRUPOS = (
    Grupo("odoo", "Odoo", "STORE", "Conexión con Odoo: ventas, productos, stock y compras.", (
        _cfg("ODOO", "url", "Dirección de Odoo", obligatorio=True, ayuda="Ejemplo: https://mi-empresa.odoo.com/"),
        _cfg("ODOO", "db", "Base de datos", obligatorio=True),
        _cfg("ODOO", "username", "Usuario", obligatorio=True, ayuda="Correo con el que se entra a Odoo."),
        _cfg("ODOO", "password", "Contraseña o clave de API", tipo=SECRETO, obligatorio=True),
    )),
    Grupo("google", "Google", "TABLE_CHART",
          "Planillas y carpetas de Google Drive que usa el programa.", (
        _cfg("GOOGLE", "tabla_base", "Tabla Base", ayuda=_AYUDA_ID),
        _cfg("GOOGLE", "principal", "Planilla principal", ayuda=_AYUDA_ID),
        _cfg("GOOGLE", "gestor", "Planilla del gestor", ayuda=_AYUDA_ID),
        _cfg("GOOGLE", "propuesta_compras", "Propuesta de compras", ayuda=_AYUDA_ID),
        _cfg("GOOGLE", "correlativos", "Correlativos", ayuda=_AYUDA_ID),
        _cfg("GOOGLE", "conteo", "Conteo de inventario", ayuda=_AYUDA_ID),
        _cfg("GOOGLE", "caja", "Caja: ventas diarias", ayuda=_AYUDA_ID + " Planilla \"Caja La Loba - Ventas "
             "diarias\", para la pantalla Caja → Cuadre de caja."),
        _cfg("GOOGLE", "carpeta_proveedores", "Carpeta de proveedores",
             ayuda="ID de la carpeta de Drive con un archivo por proveedor (órdenes de compra): "
                   "lo que va después de /folders/ en su enlace."),
    ), nota="La cuenta de servicio de credentials.json tiene que tener acceso a cada planilla y carpeta: "
            "compártelas con el correo que aparece en ese archivo (client_email)."),
    Grupo("caja", "Caja", "POINT_OF_SALE", "Cuadre de caja y resumen mensual.", (
        _cfg("CAJA", "tolerancia", "Tolerancia de cuadre", tipo=ENTERO, defecto="1000",
             ayuda="Pesos de diferencia que se aceptan como cuadrado (redondeos de productos a granel). "
                   "0 = tienen que ser iguales."),
    )),
    Grupo("empresa", "Empresa", "BUSINESS", "Datos que aparecen en las órdenes de compra.", (
        _cfg("EMPRESA", "nombre", "Nombre"),
        _cfg("EMPRESA", "ciudad", "Ciudad", ayuda="Ejemplo: Talca, Chile"),
        _cfg("EMPRESA", "correo", "Correo de contacto"),
    )),
    Grupo("impresora", "Impresora", "PRINT", "Impresora de etiquetas con código de barras.", (
        _cfg("IMPRESORA", "nombre", "Impresora de códigos de barra", tipo=IMPRESORA,
             ayuda="Se muestran las impresoras instaladas en este computador."),
    )),
    Grupo("mercadolibre", "Mercado Libre", "SHOPPING_BAG",
          "Conexión con Mercado Libre y cómo se publican los productos.", (
        _env("ML_CLIENT_ID", "ID de la aplicación (Client ID)",
             ayuda="Se obtiene en developers.mercadolibre.cl, en tu aplicación."),
        _env("ML_CLIENT_SECRET", "Clave secreta (Client Secret)", tipo=SECRETO),
        _env("ML_REDIRECT_URI", "URL de redirección", ayuda="La misma que está registrada en la aplicación.",
             defecto="https://example.com/"),
        _env("ML_TOKENS_DRIVE_FOLDER", "Carpeta de Drive para compartir la conexión",
             ayuda="ID de la carpeta donde se guarda ml_tokens.json, para usar la misma conexión "
                   "en varios computadores. Vacío: la conexión queda solo en este computador."),
        _cfg("MERCADOLIBRE", "carpeta_fotos_id", "Carpeta de fotos",
             ayuda="ID de la carpeta compartida de Drive con las fotos (REF-1.jpg, REF-2.jpg...)."),
        _cfg("MERCADOLIBRE", "tipo_publicacion", "Tipo de publicación", tipo=OPCIONES, defecto="gold_special",
             opciones=(("gold_special", "Clásica"), ("gold_pro", "Premium"))),
        _cfg("MERCADOLIBRE", "stock_reserva", "Stock de reserva", tipo=ENTERO, defecto="0",
             ayuda="Unidades que no se publican: se descuentan del stock de Odoo."),
        _cfg("MERCADOLIBRE", "descripcion_ia", "Estilo de las descripciones con IA", tipo=OPCIONES,
             defecto="comercial",
             opciones=(("comercial", "Comercial con usos típicos"), ("datos", "Solo datos conocidos"))),
        _cfg("MERCADOLIBRE", "umbral_envio_gratis", "Precio desde el que el envío es gratis", tipo=ENTERO,
             avanzado=True, ayuda="Vacío: el valor de Mercado Libre que trae el programa."),
        _cfg("MERCADOLIBRE", "marcas", "Marcas adicionales", avanzado=True,
             ayuda="Separadas por coma. Se suman a las marcas que el programa ya reconoce."),
        _env("ML_USAR_PKCE", "Usar PKCE al conectar", tipo=SI_NO, valor_si="1", valor_no="0", defecto="0",
             avanzado=True, ayuda="Solo si la aplicación de Mercado Libre lo tiene activado."),
    ), nota="Las tablas de categorías por pestaña y de columnas por categoría ([MERCADOLIBRE_CATEGORIAS] y "
            "[MERCADOLIBRE_COLUMNAS]) se siguen editando en server_settings.cfg."),
    Grupo("mercado_publico", "Mercado Público", "GAVEL", "Revisión de licitaciones y Compra Ágil.", (
        _env("MP_TICKET", "Ticket de la API", tipo=SECRETO,
             ayuda="Gratis, se pide con Clave Única en chilecompra.cl/api y llega por correo."),
        _env("MP_COMUNAS", "Comunas", ayuda="Separadas por coma. Vacío: Talca y alrededores. "
                                            "\"todas\": sin filtro de comuna."),
        _env("MP_REGION", "Región", ayuda="Número de la región. Vacío: región del Maule (7). "
                                          "\"todas\": todo Chile."),
        _env("MP_PRECIOS_CON_IVA", "El precio de venta de Odoo incluye IVA", tipo=SI_NO,
             valor_si="1", valor_no="0", defecto="1"),
    ), nota="Las palabras del filtro y la prueba del ticket están en \"Filtro y prueba del ticket…\"."),
    Grupo("ia", "Asistente IA", "AUTO_AWESOME",
          "Modelo de lenguaje para el asistente, las descripciones y la búsqueda por significado.", (
        _env("IA_PROVEEDOR", "Proveedor", tipo=OPCIONES, defecto="nvidia", opciones=_PROVEEDORES_IA),
        _env("IA_API_KEY", "Clave de API", tipo=SECRETO),
        _env("IA_MODELO", "Modelo", ayuda="Ejemplo: deepseek-ai/deepseek-v3.2"),
        _env("IA_MODELO_DESCRIPCION", "Modelo para descripciones de Mercado Libre",
             ayuda="Vacío: usa el modelo principal."),
        _env("IA_MODELO_EMBEDDINGS", "Modelo de embeddings (búsqueda por significado)",
             defecto="nvidia/nemotron-3-embed-1b"),
        _env("IA_EMB_PROVEEDOR", "Proveedor de embeddings", tipo=OPCIONES, opciones=_PROVEEDORES_IA, avanzado=True,
             ayuda="Vacío: el mismo proveedor del chat."),
        _env("IA_EMB_API_KEY", "Clave de API de embeddings", tipo=SECRETO, avanzado=True,
             ayuda="Solo si los embeddings son de otro proveedor."),
        _env("IA_EMB_DIMENSIONES", "Dimensiones de los embeddings", tipo=ENTERO, avanzado=True,
             ayuda="Vacío: las del modelo. Gemini: 768."),
        _env("IA_EMB_POR_MINUTO", "Embeddings por minuto", tipo=ENTERO, avanzado=True,
             ayuda="Pausa entre lotes. 0: sin pausa (planes pagados)."),
        _env("IA_RESPALDO_PROVEEDOR", "Proveedor de respaldo", tipo=OPCIONES, opciones=_PROVEEDORES_IA,
             avanzado=True, ayuda="Se usa si el principal falla o llega a su límite."),
        _env("IA_RESPALDO_MODELO", "Modelos de respaldo", avanzado=True, ayuda="Separados por coma."),
        _env("IA_RESPALDO_API_KEY", "Clave de API del respaldo", tipo=SECRETO, avanzado=True,
             ayuda="Solo si el respaldo es de otro proveedor."),
        _env("IA_MAX_PASOS", "Pasos máximos por respuesta", tipo=ENTERO, defecto="6", avanzado=True),
        _env("IA_TEMPERATURA", "Temperatura", tipo=DECIMAL, defecto="0.2", avanzado=True,
             ayuda="Entre 0 y 1. Más baja: respuestas más predecibles."),
        _env("IA_BASE_URL", "URL del proveedor", avanzado=True,
             ayuda="Solo si el proveedor no está en la lista."),
    )),
    Grupo("reportes", "Reportes por correo", "MAIL", "Reporte semanal de bajo stock, enviado por Gmail.", (
        _cfg("REPORTES", "reporte_bajo_stock_activo", "Enviar el reporte de bajo stock cada lunes", tipo=SI_NO,
             defecto="false"),
        _env("GMAIL_USER", "Cuenta de Gmail que envía"),
        _env("GMAIL_APP_PASSWORD", "Contraseña de aplicación de Gmail", tipo=SECRETO,
             ayuda="No es la contraseña normal: se crea en la cuenta de Google → Seguridad → "
                   "Contraseñas de aplicaciones."),
        _env("REPORT_RECIPIENTS", "Destinatarios", ayuda="Correos separados por coma. Vacío: la misma cuenta."),
    )),
    Grupo("sistema", "Sistema", "SETTINGS", "Funcionamiento interno del programa.", (
        _cfg("SERVER", "fastapi_port", "Puerto del servidor local", tipo=ENTERO, defecto="3500", reiniciar=True),
    )),
)

PARAMETROS = {p.id: p for g in GRUPOS for p in g.parametros}


# ─────────────────────────────────────────────────────────────── lectura
def _ruta_cfg():
    return carpeta_datos.ruta("server_settings.cfg")


def _ruta_env():
    return carpeta_datos.carpeta() / ".env"


def leer_todos() -> dict:
    """{id: valor} de todos los parámetros, tal como están en los archivos ("" si no están).
    En el .env, una variable de entorno ya definida manda (es lo que usa el programa)."""
    import configparser
    from dotenv import dotenv_values

    cfg = configparser.ConfigParser(interpolation=None)
    try:
        carpeta_datos.leer_ini(cfg, str(_ruta_cfg()))
    except (configparser.Error, OSError):
        pass
    ruta_env = _ruta_env()
    env = {k: v for k, v in (dotenv_values(ruta_env) if ruta_env.exists() else {}).items() if v is not None}
    valores = {}
    for p in PARAMETROS.values():
        if p.archivo == CFG:
            valores[p.id] = cfg.get(p.seccion, p.clave, fallback="").strip()
        else:
            valores[p.id] = (os.environ.get(p.clave) or env.get(p.clave) or "").strip()
    return valores


def es_si(parametro: Parametro, valor: str) -> bool:
    return (valor or parametro.defecto or "").strip().lower() in _SI


def validar(parametro: Parametro, valor: str) -> str:
    """Mensaje de error ("" si el valor sirve)."""
    valor = (valor or "").strip()
    if not valor:
        return "Este dato es obligatorio." if parametro.obligatorio else ""
    if parametro.tipo == ENTERO:
        try:
            int(valor)
        except ValueError:
            return "Escribe un número entero, sin puntos."
    if parametro.tipo == DECIMAL:
        try:
            float(valor.replace(",", "."))
        except ValueError:
            return "Escribe un número (por ejemplo 0.2)."
    return ""


# ─────────────────────────────────────────────────────────────── escritura
_SECCION = re.compile(r"^\s*\[([^\]]+)\]\s*$")


def _clave_de_linea(linea: str):
    texto = linea.strip()
    if not texto or texto[0] in "#;[":
        return None
    for sep in ("=", ":"):
        if sep in texto:
            return texto.split(sep, 1)[0].strip().lower()
    return None


def escribir_ini(ruta, cambios: dict) -> None:
    """Cambia `{(seccion, clave): valor}` en el .cfg sin tocar el resto (comentarios incluidos).

    La clave se reemplaza donde esté; si no está, se agrega al final de su sección, y si la
    sección no existe, se agrega al final del archivo.
    """
    lineas = []
    if ruta.exists():
        try:
            lineas = ruta.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:          # guardado antes por Windows (ver carpeta_datos.leer_ini)
            lineas = ruta.read_text(encoding="cp1252").splitlines()
    pendientes = {(s.upper(), c.lower()): (c, v) for (s, c), v in cambios.items()}
    seccion = None
    ultima_de_seccion = {}               # sección → índice de su última línea con contenido
    for i, linea in enumerate(lineas):
        m = _SECCION.match(linea)
        if m:
            seccion = m.group(1).strip().upper()
            ultima_de_seccion[seccion] = i
            continue
        if seccion is None:
            continue
        if linea.strip():
            ultima_de_seccion[seccion] = i
        clave = _clave_de_linea(linea)
        if clave and (seccion, clave) in pendientes:
            nombre, valor = pendientes.pop((seccion, clave))
            lineas[i] = f"{nombre} = {valor}"
    # claves que no estaban: al final de su sección (de abajo hacia arriba, para no correr índices)
    por_seccion = {}
    for (seccion, _), (nombre, valor) in pendientes.items():
        por_seccion.setdefault(seccion, []).append(f"{nombre} = {valor}")
    nuevas_secciones = []
    for seccion in sorted((s for s in por_seccion if s in ultima_de_seccion),
                          key=lambda s: ultima_de_seccion[s], reverse=True):
        i = ultima_de_seccion[seccion] + 1
        lineas[i:i] = por_seccion[seccion]
    for seccion, nuevas in por_seccion.items():
        if seccion not in ultima_de_seccion:
            nuevas_secciones += ["", f"[{seccion}]", *nuevas]
    if nuevas_secciones:
        while lineas and not lineas[-1].strip():
            lineas.pop()
        lineas += nuevas_secciones
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")


def escribir_env(ruta, cambios: dict) -> None:
    """Cambia `{clave: valor}` en el .env (un valor vacío borra la clave) y en os.environ."""
    from dotenv import set_key, unset_key

    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.touch(exist_ok=True)
    for clave, valor in cambios.items():
        if valor:
            set_key(str(ruta), clave, valor, quote_mode="never")
            os.environ[clave] = valor
        else:
            unset_key(str(ruta), clave, quote_mode="never")
            os.environ.pop(clave, None)


def guardar(cambios: dict) -> list:
    """Guarda `{id: valor}` en el archivo que corresponda a cada parámetro.

    Devuelve los parámetros guardados. Después reconecta Odoo y Google si cambió algo suyo.
    """
    ini, env, guardados = {}, {}, []
    for pid, valor in cambios.items():
        p = PARAMETROS[pid]
        valor = (valor or "").strip()
        if p.tipo == DECIMAL:
            valor = valor.replace(",", ".")
        if p.archivo == CFG:
            ini[(p.seccion, p.clave)] = valor
        else:
            env[p.clave] = valor
        guardados.append(p)
    if ini:
        escribir_ini(_ruta_cfg(), ini)
    if env:
        escribir_env(_ruta_env(), env)
    secciones = {p.seccion for p in guardados}
    if "ODOO" in secciones:
        from modules.servidor import odoo
        odoo._connection.invalidate()
    if "GOOGLE" in secciones:
        from modules.servidor import google_sheet
        google_sheet._conexion.clear()
    return guardados
