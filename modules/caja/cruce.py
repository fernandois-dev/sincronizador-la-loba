"""Cruce venta por venta entre la planilla de caja y las órdenes de Odoo del día.

Odoo no guarda el folio de la boleta (sus facturas solo tienen el número INV/...), así
que se empareja por monto:

1. Pares exactos: mismo monto en la planilla y en Odoo.
2. Con lo que queda, pares cercanos: se toma siempre la pareja de menor diferencia,
   mientras la diferencia sea chica (hasta $500 o el 15 % del monto de la planilla).
   - Hasta $50 se cuenta como redondeo (productos a granel: 0,76 kg, 0,35 m...).
   - Más que eso, "montos distintos": precio cobrado distinto al de Odoo.
3. Lo que no tiene pareja queda "solo en la planilla" o "solo en Odoo".

Las órdenes creadas otro día (cotizaciones confirmadas después: Odoo les cambia la fecha al
confirmarlas) se emparejan al final, así que si sobra una de un monto repetido, sobra esa.

Además se marcan las órdenes de Odoo con algún producto de precio muy bajo (ej. $1),
que casi siempre es un precio mal puesto.

No usa red: recibe las ventas de la planilla (planilla.VentaPlanilla) y las órdenes de
Odoo como diccionarios (OdooService.get_ordenes_dia).
"""
from dataclasses import dataclass, field

REDONDEO = 50              # diferencias hasta aquí: redondeo
DIFERENCIA_MAXIMA = 500    # para emparejar dos ventas de monto distinto...
PROPORCION_MAXIMA = 0.15   # ...o hasta este porcentaje del monto de la planilla, lo que sea mayor


@dataclass
class Par:
    venta: object          # planilla.VentaPlanilla
    orden: dict            # orden de Odoo

    @property
    def diferencia(self) -> float:
        """Planilla − Odoo."""
        return self.venta.monto - self.orden["monto"]


@dataclass
class Cruce:
    exactos: int = 0
    redondeos: list = field(default_factory=list)          # [Par]
    distintos: list = field(default_factory=list)          # [Par]
    solo_planilla: list = field(default_factory=list)      # [VentaPlanilla]
    solo_odoo: list = field(default_factory=list)          # [orden]

    @property
    def diferencia_total(self) -> float:
        return (sum(p.diferencia for p in self.redondeos + self.distintos)
                + sum(v.monto for v in self.solo_planilla) - sum(o["monto"] for o in self.solo_odoo))

    @property
    def cuadra(self) -> bool:
        return not (self.redondeos or self.distintos or self.solo_planilla or self.solo_odoo)


def _cercanos(monto_planilla: float, monto_odoo: float) -> bool:
    return abs(monto_planilla - monto_odoo) <= max(DIFERENCIA_MAXIMA, PROPORCION_MAXIMA * monto_planilla)


def cruzar(ventas: list, ordenes: list) -> Cruce:
    """Empareja las ventas de la planilla con las órdenes de Odoo (ver el comentario del módulo)."""
    resultado = Cruce()
    # 1. exactos (en orden de hora, para que los pares sean estables; las creadas otro día al final)
    pendientes_odoo = sorted(ordenes, key=lambda o: (bool(o.get("creada")), o.get("hora") or ""))
    pendientes_planilla = []
    for venta in ventas:
        i = next((i for i, o in enumerate(pendientes_odoo) if round(o["monto"]) == round(venta.monto)), None)
        if i is None:
            pendientes_planilla.append(venta)
        else:
            pendientes_odoo.pop(i)
            resultado.exactos += 1

    # 2. cercanos: siempre la pareja con menor diferencia
    candidatos = sorted(
        ((abs(v.monto - o["monto"]), iv, io) for iv, v in enumerate(pendientes_planilla)
         for io, o in enumerate(pendientes_odoo) if _cercanos(v.monto, o["monto"])),
        key=lambda c: (c[0], bool(pendientes_odoo[c[2]].get("creada")), c[1], c[2]),
    )
    usadas_v, usadas_o = set(), set()
    for dif, iv, io in candidatos:
        if iv in usadas_v or io in usadas_o:
            continue
        usadas_v.add(iv)
        usadas_o.add(io)
        par = Par(pendientes_planilla[iv], pendientes_odoo[io])
        (resultado.redondeos if dif <= REDONDEO else resultado.distintos).append(par)

    resultado.solo_planilla = [v for i, v in enumerate(pendientes_planilla) if i not in usadas_v]
    resultado.solo_odoo = [o for i, o in enumerate(pendientes_odoo) if i not in usadas_o]
    resultado.distintos.sort(key=lambda p: -abs(p.diferencia))
    resultado.solo_planilla.sort(key=lambda v: -v.monto)
    resultado.solo_odoo.sort(key=lambda o: o.get("hora") or "")
    return resultado
