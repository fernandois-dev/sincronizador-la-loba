"""Lectura y resumen de la planilla de caja diaria.

Estructura (v2) de cada pestaña de día, con nombre dd-mm-aa:
- Ferretería en A:F y Frenos en H:M, encabezados en la fila 4, ventas desde la fila 5:
  Folio (n° de boleta o factura) | Monto total | Transferencia | Klap | Efectivo | Documento (B/F).
- Cada empresa tiene su propia máquina Klap.
- Cuadros de cierre en O1:S30. Cada monto se busca por el nombre de su fila (columna O → monto en
  P, columna R → monto en S), así que las filas pueden moverse:
  - CIERRE DE CAJA (lo anota la caja): efectivo inicial, efectivo contado y, desde el 22-12-2026,
    retiro de caja (gastos menores).
  - INGRESO SISTEMA (lo anota Janina, desde el 22-12-2026): cierre de lote de cada máquina Klap y
    recepción de efectivo (lo que ella cuenta, incluido el inicial). Antes los cierres Klap estaban
    en CIERRE DE CAJA. El "Monto Odoo" anotado no se lee: la app lo saca de Odoo.
  - GASTOS MENORES en R1:S30 (solo días anteriores al 22-12-2026): un gasto por fila desde la 5.
  Efectivo que debe haber = inicial + efectivo del día − gastos menores.

`resumir()` no toca Google: recibe las filas ya leídas, así se puede probar sin red.
"""
import unicodedata
from dataclasses import dataclass, field
from datetime import date

from logger_config import get_logger

logger = get_logger(__name__)

PRIMERA_FILA = 5
ULTIMA_FILA = 1000
RANGO_VENTAS = f"A{PRIMERA_FILA}:M{ULTIMA_FILA}"
RANGO_CIERRE = "O1:S30"
# comienzo del nombre de la fila (sin acentos, en minúsculas) → atributo de ResumenPlanilla
_FILAS_CIERRE = {
    "efectivo inicial": "efectivo_inicial",
    "efectivo contado": "efectivo_contado",
    "retiro caja": "retiro",
    "cierre klap ferreteria": "cierre_klap_ferreteria",
    "cierre klap frenos": "cierre_klap_frenos",
    "recepcion de efectivo": "efectivo_recibido",
}

# Posición de cada bloque dentro de las filas leídas desde la columna A
EMPRESAS = {"ferreteria": 0, "frenos": 7}            # A y H
NOMBRES = {"ferreteria": "Ferretería", "frenos": "Frenos"}
# columnas dentro del bloque
_FOLIO, _MONTO, _TRANSFERENCIA, _KLAP, _EFECTIVO, _DOCUMENTO = range(6)
_LETRAS = "ABCDEFGHIJKLM"


class HojaNoEncontrada(Exception):
    """No existe la pestaña del día en la planilla de caja."""


def nombre_hoja(fecha: date) -> str:
    return fecha.strftime("%d-%m-%y")


def _numero(valor):
    """Monto de una celda: número, vacío (0) o texto con formato chileno ("$15.000").

    Devuelve None si no se puede leer como número.
    """
    if valor is None or valor == "":
        return 0
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return valor
    texto = str(valor).strip().replace("$", "").replace(" ", "").replace(".", "").replace(",", ".")
    if texto in ("", "-"):
        return 0
    try:
        return float(texto)
    except ValueError:
        return None


@dataclass
class ResumenEmpresa:
    total: float = 0
    ventas: int = 0
    klap: float = 0
    ventas_klap: int = 0
    efectivo: float = 0
    transferencia: float = 0
    ventas_transferencia: int = 0
    boletas: int = 0
    facturas: int = 0

    @property
    def diferencia(self) -> float:
        """Total − (transferencia + Klap + efectivo). Debería ser 0."""
        return self.total - self.transferencia - self.klap - self.efectivo


@dataclass
class VentaPlanilla:
    """Una venta (fila) de la planilla, para cruzarla con Odoo."""
    fila: int
    empresa: str          # "Ferretería" | "Frenos"
    folio: str
    monto: float
    medio: str            # "Klap", "Efectivo", "Transferencia" o varios separados por " + "
    documento: str        # "B", "F" o ""


@dataclass
class Gasto:
    """Un gasto menor (caja chica) pagado con efectivo de la caja."""
    fila: int
    detalle: str
    monto: float


@dataclass
class ResumenPlanilla:
    hoja: str
    ferreteria: ResumenEmpresa = field(default_factory=ResumenEmpresa)
    frenos: ResumenEmpresa = field(default_factory=ResumenEmpresa)
    # Cuadros de cierre: None si la celda está vacía
    efectivo_inicial: float | None = None
    efectivo_contado: float | None = None         # lo que cuenta la caja
    efectivo_recibido: float | None = None        # lo que cuenta Janina al recibirlo (con el inicial)
    cierre_klap_ferreteria: float | None = None
    cierre_klap_frenos: float | None = None
    gastos: list = field(default_factory=list)      # [Gasto], caja chica
    # celdas con texto donde iba un monto ("F8", ...), contadas como 0
    avisos: list = field(default_factory=list)
    # cada venta con su fila y folio, para "Ver diferencias"
    detalle_ventas: list = field(default_factory=list)

    def empresa(self, clave: str) -> ResumenEmpresa:
        return getattr(self, clave)

    @property
    def total(self) -> float:
        return self.ferreteria.total + self.frenos.total

    @property
    def ventas(self) -> int:
        return self.ferreteria.ventas + self.frenos.ventas

    @property
    def efectivo(self) -> float:
        return self.ferreteria.efectivo + self.frenos.efectivo

    @property
    def total_gastos(self) -> float:
        return sum(g.monto for g in self.gastos)

    @property
    def efectivo_esperado(self) -> float:
        """El efectivo que debe haber al cerrar: inicial + efectivo del día − gastos menores."""
        return (self.efectivo_inicial or 0) + self.efectivo - self.total_gastos

    @property
    def transferencia(self) -> float:
        return self.ferreteria.transferencia + self.frenos.transferencia


def resumir(hoja: str, filas: list, cierre: list | None = None) -> ResumenPlanilla:
    """Suma las ventas de la pestaña del día.

    `filas`: valores de A5:M1000 (lista de filas, cada una lista de celdas; pueden
    venir cortas). `cierre`: valores de O1:S30.

    Una venta es una fila con Monto total distinto de 0 (las anuladas quedan en 0).
    Una venta con Klap es una fila con monto en la columna Klap.
    """
    resumen = ResumenPlanilla(hoja=hoja)
    for i, fila in enumerate(filas or []):
        numero_fila = PRIMERA_FILA + i
        for clave, inicio in EMPRESAS.items():
            celdas = list(fila[inicio:inicio + 6]) + [""] * 6
            montos = {}
            for col in (_MONTO, _TRANSFERENCIA, _KLAP, _EFECTIVO):
                valor = _numero(celdas[col])
                if valor is None:
                    resumen.avisos.append(f"{_LETRAS[inicio + col]}{numero_fila}")
                    valor = 0
                montos[col] = valor
            if not any(montos.values()):
                continue
            emp = resumen.empresa(clave)
            emp.total += montos[_MONTO]
            emp.transferencia += montos[_TRANSFERENCIA]
            emp.klap += montos[_KLAP]
            emp.efectivo += montos[_EFECTIVO]
            if montos[_MONTO]:
                emp.ventas += 1
            if montos[_KLAP]:
                emp.ventas_klap += 1
            if montos[_TRANSFERENCIA]:
                emp.ventas_transferencia += 1
            documento = str(celdas[_DOCUMENTO] or "").strip().upper()
            if montos[_MONTO]:
                medios = [nombre for col, nombre in ((_KLAP, "Klap"), (_EFECTIVO, "Efectivo"),
                                                     (_TRANSFERENCIA, "Transferencia")) if montos[col]]
                folio = celdas[_FOLIO]
                if isinstance(folio, float) and folio.is_integer():
                    folio = int(folio)
                resumen.detalle_ventas.append(VentaPlanilla(
                    fila=numero_fila, empresa=NOMBRES[clave], folio=str(folio or "").strip(),
                    monto=montos[_MONTO], medio=" + ".join(medios), documento=documento[:1]))
            if documento.startswith("F"):
                emp.facturas += 1
            elif documento.startswith("B"):
                emp.boletas += 1

    _leer_cierre(resumen, cierre or [])
    return resumen


def _leer_cierre(resumen: ResumenPlanilla, filas: list) -> None:
    """Los montos anotados a mano en O1:S30, buscados por el nombre de su fila."""
    def nombre(celda):
        texto = unicodedata.normalize("NFKD", str(celda or "")).encode("ascii", "ignore").decode()
        return " ".join(texto.lower().split())

    filas = [(list(f) + [""] * 5)[:5] for f in filas]
    leidos = set()

    def leer(celda, donde):
        """El monto, o None si está vacía o no es un número (con aviso)."""
        if celda in ("", None):
            return None
        valor = _numero(celda)
        if valor is None:
            resumen.avisos.append(donde)
        return valor

    con_gastos = bool(filas) and nombre(filas[0][3]) == "gastos menores"
    for i, fila in enumerate(filas):
        numero = i + 1
        for col, letra in ((0, "P"), (3, "S")):
            if col == 3 and con_gastos:
                continue
            etiqueta = nombre(fila[col])
            atributo = next((a for n, a in _FILAS_CIERRE.items() if etiqueta.startswith(n)), None)
            if atributo is None or atributo in leidos:
                continue
            leidos.add(atributo)
            valor = leer(fila[col + 1], f"{letra}{numero}")
            if valor is None:
                continue
            if atributo == "retiro":
                if valor:
                    resumen.gastos.append(Gasto(numero, "Retiro de caja", valor))
            else:
                setattr(resumen, atributo, valor)
        if con_gastos and numero >= PRIMERA_FILA:
            valor = leer(fila[4], f"S{numero}")
            if valor:
                resumen.gastos.append(Gasto(numero, str(fila[3] or "").strip(), valor))


def leer_dia(fecha: date) -> ResumenPlanilla:
    """Lee la pestaña del día desde Google y devuelve su resumen."""
    import gspread
    from gspread.utils import ValueRenderOption
    from modules.servidor import google_sheet

    hoja = nombre_hoja(fecha)
    libro = google_sheet._get_workbook("workbook_caja")
    try:
        ws = libro.worksheet(hoja)
    except gspread.exceptions.WorksheetNotFound:
        raise HojaNoEncontrada(
            f"La planilla de caja no tiene la pestaña {hoja}. Créala con el menú Caja → Nuevo día.")
    ventas, cierre = google_sheet._reintentar_si_se_corta(
        lambda: ws.batch_get([RANGO_VENTAS, RANGO_CIERRE], value_render_option=ValueRenderOption.unformatted))
    resumen = resumir(hoja, ventas, cierre)
    if resumen.avisos:
        logger.warning("Planilla de caja %s: montos que no son números en %s", hoja, ", ".join(resumen.avisos))
    return resumen


def leer_mes(anio: int, mes: int) -> dict:
    """
    Las pestañas de los días del mes que existen, leídas todas en una sola consulta a Google:
    {date: ResumenPlanilla}. Los días sin pestaña (domingos, feriados, días futuros) no aparecen.
    """
    import calendar
    from modules.servidor import google_sheet

    libro = google_sheet._get_workbook("workbook_caja")
    titulos = {ws.title for ws in google_sheet._reintentar_si_se_corta(libro.worksheets)}
    dias = [date(anio, mes, d) for d in range(1, calendar.monthrange(anio, mes)[1] + 1)]
    dias = [d for d in dias if nombre_hoja(d) in titulos]
    if not dias:
        return {}
    rangos = []
    for d in dias:
        rangos += [f"'{nombre_hoja(d)}'!{rango}" for rango in (RANGO_VENTAS, RANGO_CIERRE)]
    respuesta = google_sheet._reintentar_si_se_corta(
        lambda: libro.values_batch_get(rangos, params={"valueRenderOption": "UNFORMATTED_VALUE"}))
    bloques = [r.get("values", []) for r in respuesta.get("valueRanges", [])]
    resultado = {}
    for i, d in enumerate(dias):
        resultado[d] = resumir(nombre_hoja(d), *bloques[2 * i:2 * i + 2])
    return resultado
