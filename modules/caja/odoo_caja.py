"""Resumen de la caja de Odoo (Punto de Venta) de un día, para el cuadre de caja.

Desde el 18-12-2026 las ventas se cobran en el Punto de Venta "Caja" de Odoo: los vendedores
crean la cotización con su usuario ("Ventas Ferreteria" o "Venta Frenos") y la caja la cobra
con Efectivo, Tarjeta o Transferencia. Por eso:

- la empresa de una venta es la del usuario que creó la cotización (por su nombre: contiene
  "freno" → Frenos, "ferret" → Ferretería; cualquier otro usuario queda aparte con su nombre);
- el medio de pago es el método de pago de la caja (cada empresa tiene su máquina Klap, así que
  la tarjeta de una venta de Frenos es la máquina de Frenos).

Puro (sin red): OdooService.get_caja_dia lee Odoo y llama a `resumir`.
"""
import unicodedata
from dataclasses import dataclass, field


@dataclass
class Monto:
    total: float = 0
    ventas: int = 0


@dataclass
class ResumenOdoo:
    total: float = 0
    ventas: int = 0
    desglose: bool = True              # False: día sin ventas en la caja (solo órdenes de venta)
    ferreteria: Monto = field(default_factory=Monto)
    frenos: Monto = field(default_factory=Monto)
    otros_usuarios: dict = field(default_factory=dict)     # {nombre: Monto}
    efectivo: Monto = field(default_factory=Monto)
    transferencia: Monto = field(default_factory=Monto)
    tarjeta: Monto = field(default_factory=Monto)
    tarjeta_ferreteria: Monto = field(default_factory=Monto)
    tarjeta_frenos: Monto = field(default_factory=Monto)
    otros_medios: dict = field(default_factory=dict)       # {nombre del método: Monto}

    def empresa(self, clave: str) -> Monto:
        return getattr(self, clave)


def _normal(texto) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return texto.lower()


def empresa_de_usuario(nombre) -> str | None:
    """"Venta Frenos" → "frenos"; "Ventas Ferreteria" → "ferreteria"; otro → None."""
    texto = _normal(nombre)
    if "freno" in texto:
        return "frenos"
    if "ferret" in texto:
        return "ferreteria"
    return None


def medio_de_pago(nombre, tipo=None) -> str | None:
    """Método de pago de la caja → "efectivo", "transferencia", "tarjeta" o None (otro)."""
    texto = _normal(nombre)
    if tipo == "cash" or "efectivo" in texto:
        return "efectivo"
    if "transfer" in texto:
        return "transferencia"
    if "tarjeta" in texto or "klap" in texto or "debito" in texto or "credito" in texto:
        return "tarjeta"
    return None


def resumir(ordenes: list, pagos: list) -> ResumenOdoo:
    """
    `ordenes`: [{"id", "monto", "usuario"}] (usuario = quien creó la cotización).
    `pagos`: [{"orden" (id), "metodo" (nombre), "tipo" ("cash", "bank"...), "monto"}].
    Una venta = una orden con monto distinto de 0. Las ventas por medio de pago cuentan las
    órdenes con un pago positivo en ese medio (el vuelto llega como pago negativo en efectivo).
    """
    r = ResumenOdoo()
    empresa_de = {}
    for o in ordenes:
        if not round(o["monto"] or 0):
            continue
        r.total += o["monto"]
        r.ventas += 1
        clave = empresa_de_usuario(o.get("usuario"))
        empresa_de[o["id"]] = clave
        destino = r.empresa(clave) if clave else r.otros_usuarios.setdefault(o.get("usuario") or "Sin usuario", Monto())
        destino.total += o["monto"]
        destino.ventas += 1

    contadas = set()
    for p in pagos:
        if p["orden"] not in empresa_de:
            continue
        medio = medio_de_pago(p.get("metodo"), p.get("tipo"))
        destinos = [r.otros_medios.setdefault(p.get("metodo") or "Otro", Monto())] if medio is None \
            else [getattr(r, medio)]
        if medio == "tarjeta" and empresa_de[p["orden"]]:
            destinos.append(r.empresa(f"tarjeta_{empresa_de[p['orden']]}"))
        for i, destino in enumerate(destinos):
            destino.total += p["monto"]
            clave_conteo = (p["orden"], medio or p.get("metodo"), i)
            if p["monto"] > 0 and clave_conteo not in contadas:
                contadas.add(clave_conteo)
                destino.ventas += 1
    return r
