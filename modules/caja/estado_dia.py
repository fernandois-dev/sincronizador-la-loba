"""¿Cuadró la caja de un día? Regla del resumen mensual (Caja → Resumen mensual).

Un día está CUADRADO cuando, con una tolerancia (Configuración → Caja, $1.000 por defecto, para
los redondeos de productos a granel):

- T, planilla vs Odoo: el total del día y, si Odoo trae el desglose de la caja, también
  Ferretería, Frenos, Efectivo, Transferencia, Klap Ferretería y Klap Frenos.
- E, el efectivo existe: contado = efectivo inicial + efectivo del día (lo más importante).
- K, Klap: lo que Janina anota del portal de Klap = lo anotado en la planilla, por máquina.

Estado del día: "diferencia" si algún control pasa la tolerancia; si no, "incompleto" si falta un
dato (sin efectivo contado, sin Klap del portal, Odoo sin responder); si no, "cuadrado". Sin pestaña
en la planilla: "sin_datos".

Puro (sin red ni pantalla).
"""
from dataclasses import dataclass, field

CUADRADO = "cuadrado"
DIFERENCIA = "diferencia"
INCOMPLETO = "incompleto"
SIN_DATOS = "sin_datos"

TOLERANCIA_DEFECTO = 1000


@dataclass
class Control:
    clave: str                      # "T", "E" o "K"
    nombre: str
    diferencia: float | None        # None: falta un dato para calcularla
    detalle: str = ""               # qué parte no cuadra o qué falta

    def estado(self, tolerancia: float) -> str:
        if self.diferencia is None:
            return INCOMPLETO
        return DIFERENCIA if abs(self.diferencia) > tolerancia else CUADRADO


@dataclass
class EstadoDia:
    estado: str
    vendido: float = 0                                 # total de la planilla
    controles: list = field(default_factory=list)      # [Control]

    @property
    def diferencia_mayor(self) -> float:
        """La diferencia más grande (en valor absoluto) de los controles, con su signo."""
        difs = [c.diferencia for c in self.controles if c.diferencia is not None]
        return max(difs, key=abs) if difs else 0


def tolerancia() -> float:
    """La tolerancia de Configuración → Caja (server_settings.cfg [CAJA] tolerancia)."""
    try:
        from utilities import parametros
        valor = parametros.leer_todos().get("CAJA.tolerancia", "")
        return float(str(valor).replace(".", "").replace(",", ".")) if str(valor).strip() else TOLERANCIA_DEFECTO
    except Exception:
        return TOLERANCIA_DEFECTO


def _mayor(pares):
    """De [(nombre, diferencia)], la de mayor valor absoluto."""
    return max(pares, key=lambda p: abs(p[1]))


def evaluar(res, odoo, tol: float = TOLERANCIA_DEFECTO) -> EstadoDia:
    """`res`: planilla.ResumenPlanilla o None (sin pestaña); `odoo`: odoo_caja.ResumenOdoo o None."""
    if res is None:
        return EstadoDia(SIN_DATOS)
    fer, fre = res.ferreteria, res.frenos
    controles = []

    if odoo is None:
        controles.append(Control("T", "Planilla vs Odoo", None, "no se pudo leer Odoo"))
    else:
        pares = [("total", res.total - odoo.total)]
        if odoo.desglose:
            pares += [
                ("Ferretería", fer.total - odoo.ferreteria.total),
                ("Frenos", fre.total - odoo.frenos.total),
                ("efectivo", res.efectivo - odoo.efectivo.total),
                ("transferencia", res.transferencia - odoo.transferencia.total),
                ("Klap Ferretería", fer.klap - odoo.tarjeta_ferreteria.total),
                ("Klap Frenos", fre.klap - odoo.tarjeta_frenos.total),
            ]
        nombre, dif = _mayor(pares)
        controles.append(Control("T", "Planilla vs Odoo", dif, "" if abs(dif) <= tol else nombre))

    if res.efectivo_contado is None:
        controles.append(Control("E", "Efectivo contado", None, "sin efectivo contado"))
    else:
        dif = res.efectivo_contado - ((res.efectivo_inicial or 0) + res.efectivo)
        controles.append(Control("E", "Efectivo contado", dif,
                                 "" if res.efectivo_inicial is not None else "sin efectivo inicial"))

    faltan, pares = [], []
    for nombre, portal, planilla in (("Ferretería", res.klap_portal_ferreteria, fer.klap),
                                     ("Frenos", res.klap_portal_frenos, fre.klap)):
        if portal is None:
            if round(planilla):                    # una máquina sin ventas no necesita el portal
                faltan.append(nombre)
        else:
            pares.append((nombre, portal - planilla))
    nombre, dif = _mayor(pares) if pares else ("", 0)
    if faltan and abs(dif) <= tol:                 # una diferencia ya vista manda sobre lo que falta
        controles.append(Control("K", "Klap portal", None, "falta el portal de " + " y ".join(faltan)))
    else:
        controles.append(Control("K", "Klap portal", dif, "" if abs(dif) <= tol else nombre))

    estados = [c.estado(tol) for c in controles]
    estado = DIFERENCIA if DIFERENCIA in estados else INCOMPLETO if INCOMPLETO in estados else CUADRADO
    return EstadoDia(estado, res.total, controles)
