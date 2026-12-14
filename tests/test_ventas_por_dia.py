"""Reporte de ventas por día: mismo criterio que Odoo (con IVA, día de Chile)."""
from datetime import date


def test_agrupa_por_dia_de_chile_y_cuenta_ordenes():
    from modules.servidor.odoo import OdooService

    filas = [
        {"order_id": 1, "date_order": "2026-12-07 13:00:00", "monto": 11900},  # lunes 10:00 Chile
        {"order_id": 1, "date_order": "2026-12-07 13:00:00", "monto": 100},    # otra línea, misma orden
        {"order_id": 2, "date_order": "2026-12-10 01:30:00", "monto": 5000},   # miércoles 22:30 Chile (jueves en UTC)
        {"order_id": 3, "date_order": "2026-12-14 02:00:00", "monto": 999},    # domingo 23:00 Chile
        {"order_id": 4, "date_order": "2026-12-14 03:00:00", "monto": 777},    # lunes siguiente: fuera
    ]
    dias = OdooService.agrupar_ventas_por_dia(filas, date(2026, 12, 7), date(2026, 12, 13))

    assert len(dias) == 7
    assert dias[date(2026, 12, 7)] == {"total": 12000, "ventas": 1}
    assert dias[date(2026, 12, 9)] == {"total": 5000, "ventas": 1}
    assert dias[date(2026, 12, 10)] == {"total": 0, "ventas": 0}
    assert dias[date(2026, 12, 13)] == {"total": 999, "ventas": 1}


def test_ventas_por_dia_usa_total_con_iva_y_rango_de_chile(monkeypatch):
    from modules.servidor import odoo

    consultas = []

    class Falso:
        def execute_kw(self, *args, **kwargs):
            consultas.append(args)
            return [{"id": 7, "date_order": "2026-12-08 15:00:00", "amount_total": 11900}]

    monkeypatch.setattr(odoo, "models", Falso())
    dias = odoo.OdooService.get_ventas_por_dia(date(2026, 12, 7), date(2026, 12, 13))
    assert dias[date(2026, 12, 8)] == {"total": 11900, "ventas": 1}
    dominio = consultas[0][5][0]
    assert ["date_order", ">=", "2026-12-07 03:00:00"] in dominio
    assert ["date_order", "<", "2026-12-14 03:00:00"] in dominio
