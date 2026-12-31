"""Cuadre de caja: resumen de la planilla diaria, consulta a Odoo y pantalla."""
import asyncio

import flet as ft
from datetime import date

from tests.apoyo import abrir_app, problemas_en_controles


def _odoo(total, n_ventas):
    """Odoo de un día sin ventas en la caja: solo el total de las órdenes de venta."""
    from modules.caja.odoo_caja import ResumenOdoo
    return ResumenOdoo(total=total, ventas=n_ventas, desglose=False)


def _fila(ferreteria=(), frenos=()):
    """Una fila de A:M: Ferretería en A:F, columna G vacía, Frenos en H:M."""
    izquierda = list(ferreteria) + [""] * (6 - len(ferreteria))
    return izquierda + [""] + list(frenos)


def test_resumen_de_la_planilla():
    from modules.caja.planilla import resumir

    filas = [
        _fila(["S001", 15000, 0, 10000, 5000, "B"], ["S101", 6000, "", 6000, "", "B"]),
        _fila(["S002", 30000, 30000, "", "", "F"]),
        _fila(["S003", "$8.200", "", "", "8.200", "b"]),          # montos escritos como texto
        _fila(["S004", 0, "", "", "", ""]),                       # anulada: no cuenta
        _fila(["S005", 4000, "", 3000, "", "B"]),                 # no suma: diferencia 1.000
        [],
        _fila(frenos=["S102", 2500, "", "", "dos mil", "B"]),     # texto que no es número
    ]
    res = resumir("10-12-26", filas, _cierre(20000, 50000, 13000, 6000))

    fer, fre = res.ferreteria, res.frenos
    assert (fer.total, fer.ventas, fer.klap, fer.ventas_klap) == (57200, 4, 13000, 2)
    assert (fer.efectivo, fer.transferencia, fer.boletas, fer.facturas) == (13200, 30000, 3, 1)
    assert fer.diferencia == 1000
    assert fer.ventas_transferencia == 1 and fre.ventas_transferencia == 0
    assert (fre.total, fre.ventas, fre.klap, fre.ventas_klap, fre.efectivo) == (8500, 2, 6000, 1, 0)
    assert res.total == 65700 and res.ventas == 6 and res.efectivo == 13200 and res.transferencia == 30000
    assert (res.efectivo_inicial, res.efectivo_contado, res.cierre_klap_ferreteria, res.cierre_klap_frenos) == (
        20000, 50000, 13000, 6000)
    assert res.avisos == ["L11"]


def _cierre(inicial="", contado="", klap_fer="", klap_fre="", retiro="", recibido="", odoo=""):
    """O1:S12 de la planilla desde el 22-12-2026."""
    return [["CIERRE DE CAJA", 46378, "", "INGRESO SISTEMA"],
            ["Resumen Planilla", "", "", "Cierre Klap Ferretería", klap_fer],
            ["Efectivo", 1, "", "Diferencia Klap Ferretería", 7],
            ["Transferencia", 2, "", "Cierre Klap Frenos", klap_fre],
            ["Klap Ferretería", 3, "", "Diferencia Klap Frenos", 7],
            ["Klap Frenos", 4, "", "Recepcion de efectivo", recibido],
            ["Total del día", 482500, "", "Diferencia Total", 7],
            ["Cuadratura Efectivo"],
            ["Efectivo inicial (apertura)", inicial, "", "Monto Odoo", odoo],
            ["Efectivo contado", contado, "", "Diferencia Odoo", 7],
            ["Retiro Caja (Gasto menor)", retiro],
            ["Diferencia efectivo", 7]]


def test_resumen_sin_cierre_anotado():
    from modules.caja.planilla import resumir, nombre_hoja

    res = resumir("01-01-27", [], [])
    assert res.total == 0 and res.ventas == 0
    assert res.efectivo_contado is None and res.cierre_klap_ferreteria is None and res.cierre_klap_frenos is None
    assert nombre_hoja(date(2026, 12, 9)) == "09-12-26"


def test_ventas_dia_en_odoo_usa_el_dia_de_chile(monkeypatch):
    from modules.servidor import odoo

    consultas = []

    class Falso:
        def execute_kw(self, *args, **kwargs):
            consultas.append(args)
            return [{"amount_total": 1000}, {"amount_total": 2500.5}]

    monkeypatch.setattr(odoo, "models", Falso())
    assert odoo.OdooService.get_ventas_dia(date(2026, 12, 10)) == {"total": 3500.5, "ventas": 2}
    dominio = consultas[0][5][0]
    # 10-12-2026 en Chile (UTC-3 en verano) = 03:00 UTC del 10 a 03:00 UTC del 11
    assert ["date_order", ">=", "2026-12-10 03:00:00"] in dominio
    assert ["date_order", "<", "2026-12-11 03:00:00"] in dominio


def _textos(c, acc):
    if isinstance(getattr(c, "value", None), str):
        acc.append(c.value)
    for nombre in ("_b", "content", "controls", "columns", "rows", "cells", "label"):
        hijo = getattr(c, nombre, None)
        for h in (hijo if isinstance(hijo, list) else [hijo]):
            if h is not None and hasattr(h, "_i"):
                _textos(h, acc)
    return acc


def test_pantalla_cuadre_de_caja(errores_log, monkeypatch):
    """Planilla y Odoo con total y número de ventas, la diferencia abajo y el detalle plegado."""
    from modules.caja import planilla
    from modules.servidor.odoo import OdooService

    res = planilla.resumir("10-12-26", [
        _fila(["S001", 15000, 0, 10000, 5000, "B"], ["S101", 6000, "", 6000, "", "B"]),
        _fila(["S002", 30000, 30000, "", "", "F"]),
    ], _cierre("", 5000, 10000))
    monkeypatch.setattr(planilla, "leer_dia", lambda fecha: res)
    monkeypatch.setattr(OdooService, "get_caja_dia", staticmethod(lambda fecha: _odoo(45000, 2)))

    async def prueba():
        app = await abrir_app()
        app.ir("/caja/cuadre")
        pagina = app.page.controls[0].control_page.content
        for _ in range(30):
            await app.esperar(0.1)
            if any(t.startswith("Diferencia") for t in _textos(pagina, [])):
                break
        vistos = _textos(pagina, [])
        texto = " | ".join(vistos)
        # Planilla: $51.000 en 3 ventas; Odoo: $45.000 en 2; diferencia $6.000 y +1 venta
        for esperado in ("Planilla de caja", "$51.000", "3 ventas", "Odoo", "$45.000", "2 ventas",
                         "Diferencia (planilla − Odoo)", "$6.000", "+1", "La planilla tiene 1 venta más"):
            assert esperado in texto, (esperado, vistos)
        # detalle: Ferretería, Frenos, efectivo y Klap por empresa, plegado al entrar
        assert pagina.detalle.visible is False
        for esperado in ("Ferretería", "Frenos", "Efectivo", "Transferencia", "$30.000", "Klap Ferretería", "Klap Frenos",
                         "contado: $5.000", "1 venta · cierre: $10.000", "1 venta · cierre: sin anotar"):
            assert esperado in texto, (esperado, vistos)
        await app.sesion.dispatch_event(pagina.btn_detalle._i, "click", None)
        await app.esperar(0.2)
        assert pagina.detalle.visible is True
        assert pagina.btn_detalle.content == "Ocultar detalle"
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio
        assert problemas_en_controles(app.page) == []

    asyncio.run(prueba())


def test_pantalla_cuadra(errores_log, monkeypatch):
    from modules.caja import planilla
    from modules.servidor.odoo import OdooService

    res = planilla.resumir("10-12-26", [_fila(["S001", 15000, 0, 15000, 0, "B"])], [])
    monkeypatch.setattr(planilla, "leer_dia", lambda fecha: res)
    monkeypatch.setattr(OdooService, "get_caja_dia", staticmethod(lambda fecha: _odoo(15000, 1)))

    async def prueba():
        app = await abrir_app()
        app.ir("/caja/cuadre")
        pagina = app.page.controls[0].control_page.content
        for _ in range(30):
            await app.esperar(0.1)
            if "La planilla y Odoo cuadran." in _textos(pagina, []):
                break
        vistos = _textos(pagina, [])
        assert "La planilla y Odoo cuadran." in vistos, vistos
        assert "$0" in vistos and "0" in vistos
        await app.terminar()

    asyncio.run(prueba())


def test_pantalla_sin_pestana_del_dia(errores_log, monkeypatch):
    from modules.caja import planilla
    from modules.servidor.odoo import OdooService

    def sin_hoja(fecha):
        raise planilla.HojaNoEncontrada("La planilla de caja no tiene la pestaña 10-12-26.")

    monkeypatch.setattr(planilla, "leer_dia", sin_hoja)
    monkeypatch.setattr(OdooService, "get_caja_dia", staticmethod(lambda fecha: _odoo(0, 0)))

    async def prueba():
        app = await abrir_app()
        app.ir("/caja/cuadre")
        pagina = app.page.controls[0].control_page.content
        for _ in range(30):
            await app.esperar(0.1)
            if any("no tiene la pestaña" in t for t in _textos(pagina, [])):
                break
        vistos = _textos(pagina, [])
        assert any("no tiene la pestaña" in t for t in vistos), vistos
        assert "Odoo" in vistos and "$0" in vistos
        assert not any(t.startswith("Diferencia") for t in vistos)
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio

    asyncio.run(prueba())


def _orden(nombre, monto, hora="12:00", sospechosos=()):
    return {"nombre": nombre, "monto": monto, "hora": hora, "cliente": "", "vendedor": "Ventas",
            "sospechosos": list(sospechosos)}


def test_cruce_venta_por_venta():
    """El caso real del 14-12-2026: 106 ventas en la planilla, 107 en Odoo, $5.167 de diferencia."""
    from modules.caja import planilla
    from modules.caja.cruce import cruzar

    res = planilla.resumir("14-12-26", [
        _fila(["197600", 8500, "", 8500, "", "B"], ["197086", 8000, "", 8000, "", "B"]),
        _fila(["197618", 6400, "", "", 6400, "B"], ["197093", 5500, "", 5500, "", "F"]),
        _fila(["197643", 39250, "", 39250, "", "B"], ["197099", 6200, "", "", 6200, "B"]),
        _fila(["197645", 6100, "", 6100, "", "B"]),
        _fila(["197660", 1300, "", 1300, "", "B"]),
        _fila(["197661", 0, "", "", "", ""]),                                   # anulada: no es venta
    ], [])
    assert [v.folio for v in res.detalle_ventas] == ["197600", "197086", "197618", "197093", "197643",
                                                     "197099", "197645", "197660"]
    assert res.detalle_ventas[1].empresa == "Frenos" and res.detalle_ventas[1].medio == "Klap"
    ordenes = [_orden("S1", 8500), _orden("S36560", 7900), _orden("S36587", 5000), _orden("S36591", 6188),
               _orden("S36598", 1, "14:33", [("GRATA CIRCULAR 3\"", 1.0)]), _orden("S36599", 39244),
               _orden("S36602", 6070), _orden("S36612", 1200), _orden("S36635", 1980, "17:36")]
    c = cruzar(res.detalle_ventas, ordenes)
    assert c.exactos == 1
    assert [(p.venta.folio, p.orden["nombre"], p.diferencia) for p in c.redondeos] == [
        ("197643", "S36599", 6), ("197099", "S36591", 12), ("197645", "S36602", 30)]
    assert [(p.venta.folio, p.orden["nombre"], p.diferencia) for p in c.distintos] == [
        ("197093", "S36587", 500), ("197086", "S36560", 100), ("197660", "S36612", 100)]
    assert [v.folio for v in c.solo_planilla] == ["197618"]          # el $1 no se empareja con $6.400
    assert [o["nombre"] for o in c.solo_odoo] == ["S36598", "S36635"]
    assert c.diferencia_total == res.total - sum(o["monto"] for o in ordenes) == 5167
    assert not c.cuadra


def test_cruce_que_cuadra():
    from modules.caja import planilla
    from modules.caja.cruce import cruzar

    res = planilla.resumir("x", [_fila(["1", 1000, "", 1000, "", "B"]), _fila(["2", 1000, "", "", 1000, "B"])], [])
    c = cruzar(res.detalle_ventas, [_orden("S2", 1000), _orden("S1", 1000)])
    assert c.cuadra and c.exactos == 2 and c.diferencia_total == 0


def test_cruce_deja_afuera_la_orden_creada_otro_dia():
    """El caso real del 16-12-2026: 6 ventas de $6.400 en la planilla y 7 en Odoo; la que sobra es
    la S36556, creada el 14-12 y confirmada el 16-12, aunque es la de hora más temprana."""
    from modules.caja import planilla
    from modules.caja.cruce import cruzar

    res = planilla.resumir("16-12-26", [_fila([str(197749 + i), 6400, "", 6400, "", "B"]) for i in range(6)]
                           + [_fila(["197800", 52000, "", 52000, "", "B"])], [])
    ordenes = [_orden("S36556", 6400, "09:35")] + [_orden(f"S3674{i}", 6400, f"1{i}:00") for i in range(6)]
    ordenes += [_orden("S36710", 52900, "09:25"), _orden("S36720", 52100, "10:00")]
    ordenes[0]["creada"] = "14-12"
    ordenes[-2]["creada"] = "15-12"
    c = cruzar(res.detalle_ventas, ordenes)
    assert [o["nombre"] for o in c.solo_odoo] == ["S36710", "S36556"]
    assert [(p.venta.folio, p.orden["nombre"]) for p in c.distintos] == [("197800", "S36720")]


def test_ordenes_dia_en_odoo(monkeypatch):
    from modules.servidor import odoo

    llamadas = []

    class Falso:
        def execute_kw(self, db, uid, pw, modelo, metodo, args, kw=None):
            if modelo == "pos.order":          # día sin caja: se usan las órdenes de venta
                return []
            llamadas.append((modelo, args))
            if modelo == "sale.order":
                return [{"id": 7, "name": "S7", "amount_total": 1.0, "date_order": "2026-12-14 17:33:00",
                         "create_date": "2026-12-14 02:10:00",      # 13-12 23:10 en Chile: otro día
                         "partner_id": [1, "Consumidor Final"], "user_id": [2, "ADMIN"]},
                        {"id": 8, "name": "S8", "amount_total": 1980.0, "date_order": "2026-12-14 20:36:27",
                         "create_date": "2026-12-14 20:36:27", "partner_id": False, "user_id": False}]
            return [
                {"order_id": [7, "S7"], "name": "GRATA CIRCULAR 3\"\nTRUPER", "product_uom_qty": 1.0,
                 "price_unit": 1.0, "price_total": 1.0, "display_type": False},
                {"order_id": [8, "S8"], "name": "Varios", "product_uom_qty": 0, "price_unit": 0,
                 "price_total": 0, "display_type": "line_section"},
                {"order_id": [8, "S8"], "name": "ELECTRODO E6011", "product_uom_qty": 0.44, "price_unit": 4500.0,
                 "price_total": 1980.0, "display_type": False},
            ]

    monkeypatch.setattr(odoo, "models", Falso())
    ordenes = odoo.OdooService.get_ordenes_dia(date(2026, 12, 14))
    assert ordenes == [
        {"nombre": "S7", "monto": 1.0, "hora": "14:33", "cliente": "Consumidor Final", "vendedor": "ADMIN",
         "productos": [{"nombre": "GRATA CIRCULAR 3\"", "cantidad": 1.0, "precio": 1.0, "total": 1.0}],
         "sospechosos": [("GRATA CIRCULAR 3\"", 1.0)], "creada": "13-12"},
        {"nombre": "S8", "monto": 1980.0, "hora": "17:36", "cliente": "", "vendedor": "",
         "productos": [{"nombre": "ELECTRODO E6011", "cantidad": 0.44, "precio": 4500.0, "total": 1980.0}],
         "sospechosos": [], "creada": None},
    ]
    assert llamadas[1][1][0] == [["order_id", "in", [7, 8]]]          # una sola consulta de líneas


def _orden_caja(nombre, monto, medio, empresa=None, hora="12:00"):
    return {**_orden(nombre, monto, hora), "medios": [medio], "empresa": empresa}


def test_cruce_prefiere_el_mismo_medio_de_pago():
    """El caso real del 19-12-2026: dos ventas de $30.000 en Frenos en la planilla (efectivo y Klap)
    y una sola en Odoo, con tarjeta. La que sobra es la de efectivo."""
    from modules.caja import planilla
    from modules.caja.cruce import cruzar

    res = planilla.resumir("19-12-26", [
        _fila([], ["197248", 30000, "", "", 30000, "B"]),
        _fila([], ["197271", 30000, "", 30000, "", "B"]),
    ], [])
    c = cruzar(res.detalle_ventas, [_orden_caja("Caja - 000181", 30000, "tarjeta", "frenos")])
    assert c.exactos == 1 and not c.medios_distintos
    assert [v.folio for v in c.solo_planilla] == ["197248"]


def test_cruce_empresa_y_medio_distinto():
    from modules.caja import planilla
    from modules.caja.cruce import cruzar

    res = planilla.resumir("x", [
        _fila(["1", 800, "", "", 800, "B"], ["2", 800, "", "", 800, "B"]),
        _fila(["3", 5000, "", "", 5000, "B"], ["4", 7000, 2000, 5000, "", "B"]),
    ], [])
    # a igual medio de pago, manda la empresa: sobra la de la Ferretería
    c = cruzar(res.detalle_ventas, [_orden_caja("F", 800, "efectivo", "frenos"),
                                    _orden_caja("T", 5000, "tarjeta", "ferreteria"),
                                    {**_orden("M", 7000), "medios": ["tarjeta", "transferencia"]}])
    assert [v.folio for v in c.solo_planilla] == ["1"]
    assert [(p.venta.folio, p.orden["nombre"], p.diferencia) for p in c.medios_distintos] == [("3", "T", 0)]
    assert c.exactos == 2 and not c.cuadra and c.diferencia_total == 800


def test_ordenes_dia_de_la_caja(monkeypatch):
    from modules.servidor import odoo

    class Falso:
        def execute_kw(self, db, uid, pw, modelo, metodo, args, kw=None):
            if modelo == "pos.order":
                return [{"id": 1, "name": "Caja - 000181", "amount_total": 30000, "user_id": [2, "ADMIN"],
                         "partner_id": [1, "Consumidor Final"], "date_order": "2026-12-19 16:10:00"},
                        {"id": 2, "name": "Caja - 000182", "amount_total": 800, "user_id": [2, "ADMIN"],
                         "partner_id": False, "date_order": "2026-12-19 16:20:00"},
                        {"id": 3, "name": "Caja - 000183", "amount_total": 0, "user_id": False,
                         "partner_id": False, "date_order": "2026-12-19 16:21:00"}]
            if modelo == "pos.order.line":
                return [{"order_id": [1, "x"], "full_product_name": "PASTILLAS", "qty": 1, "price_unit": 30000,
                         "price_subtotal_incl": 30000, "sale_order_origin_id": [11, "S11"]},
                        {"order_id": [2, "x"], "full_product_name": "PERNO", "qty": 1, "price_unit": 800,
                         "price_subtotal_incl": 800, "sale_order_origin_id": False}]
            if modelo == "sale.order":
                assert metodo == "read" and args[0] == [11]
                return [{"id": 11, "user_id": [7, "Venta Frenos"]}]
            if modelo == "pos.payment":
                return [{"pos_order_id": [1, "x"], "amount": 30000, "payment_method_id": [5, "Tarjeta"]},
                        {"pos_order_id": [2, "x"], "amount": 1000, "payment_method_id": [4, "Efectivo"]},
                        {"pos_order_id": [2, "x"], "amount": -200, "payment_method_id": [4, "Efectivo"]}]
            if modelo == "pos.payment.method":
                return [{"id": 4, "type": "cash"}, {"id": 5, "type": "bank"}]
            raise AssertionError(modelo)

    monkeypatch.setattr(odoo, "models", Falso())
    ordenes = odoo.OdooService.get_ordenes_dia(date(2026, 12, 19))
    assert [(o["nombre"], o["monto"], o["hora"], o["vendedor"], o["medios"], o["empresa"]) for o in ordenes] == [
        ("Caja - 000181", 30000, "13:10", "Venta Frenos", ["tarjeta"], "frenos"),
        ("Caja - 000182", 800, "13:20", "ADMIN", ["efectivo"], None)]
    assert ordenes[0]["productos"] == [{"nombre": "PASTILLAS", "cantidad": 1, "precio": 30000, "total": 30000}]


def test_dialogo_medio_de_pago_distinto():
    from modules.caja import planilla
    from modules.caja.cruce import cruzar
    from modules.servidor.pages.cuadre_caja_page import dialogo_diferencias

    res = planilla.resumir("x", [_fila(["3", 5000, "", "", 5000, "B"])], [])
    c = cruzar(res.detalle_ventas, [_orden_caja("Caja - 000200", 5000, "tarjeta", "ferreteria")])
    vistos = " | ".join(_textos(dialogo_diferencias(date(2026, 12, 19), c, lambda e: None), []))
    assert "Medio de pago distinto (1)" in vistos and "Folio 3  ·  Odoo Caja - 000200" in vistos
    assert "Efectivo · boleta" in vistos and "Tarjeta" in vistos and "cuadran una a una" not in vistos


def test_pantalla_ver_diferencias(errores_log, monkeypatch):
    from modules.caja import planilla
    from modules.servidor.odoo import OdooService

    res = planilla.resumir("14-12-26", [
        _fila(["197600", 8500, "", 8500, "", "B"], ["197093", 5500, "", 5500, "", "F"]),
        _fila(["197618", 6400, "", "", 6400, "B"]),
    ], [])
    ordenes = [_orden("S1", 8500), _orden("S36587", 5000), _orden("S36598", 1, "14:33", [("GRATA CIRCULAR", 1.0)]),
               _orden("S36635", 1980, "17:36")]
    ordenes[3]["productos"] = [{"nombre": "ELECTRODO E6011 3/32", "cantidad": 0.44, "precio": 4500.0,
                                "total": 1980.0}]
    ordenes[3]["creada"] = "12-12"
    monkeypatch.setattr(planilla, "leer_dia", lambda fecha: res)
    monkeypatch.setattr(OdooService, "get_caja_dia", staticmethod(lambda fecha: _odoo(sum(o["monto"] for o in ordenes), 4)))
    monkeypatch.setattr(OdooService, "get_ordenes_dia", staticmethod(lambda fecha: ordenes))

    async def prueba():
        app = await abrir_app()
        app.ir("/caja/cuadre")
        pagina = app.page.controls[0].control_page.content
        for _ in range(30):
            await app.esperar(0.1)
            if getattr(pagina, "btn_diferencias", None) is not None:
                break
        await app.sesion.dispatch_event(pagina.btn_diferencias._i, "click", None)
        for _ in range(30):
            await app.esperar(0.1)
            if getattr(pagina, "dialogo", None) is not None:
                break
        vistos = " | ".join(_textos(pagina.dialogo, []) + [pagina.dialogo.title.value])
        for esperado in ("Diferencias del", "1 venta con su par exacto", "Solo en Odoo (2)", "S36598",
                         "precio $1 en GRATA CIRCULAR", "S36635", "creada el 12-12: se confirmó en Odoo otro día", "Solo en la planilla (1)", "Folio 197618",
                         "Montos distintos (1)", "Folio 197093  ·  Odoo S36587", "+$500",
                         "Diferencia explicada: $4.919"):
            assert esperado in vistos, (esperado, vistos)
        # los productos de la orden S36635 están ocultos hasta apretar su botón
        boton = _buscar(pagina.dialogo, lambda c: isinstance(c, ft.TextButton) and c.content == "Ver 1 producto")
        caja = _buscar(pagina.dialogo, lambda c: isinstance(c, ft.Container) and c.visible is False
                       and "0,44 × ELECTRODO E6011 3/32" in _textos(c, []))
        assert "$4.500 c/u" in _textos(caja, [])
        await app.sesion.dispatch_event(boton._i, "click", None)
        await app.esperar(0.2)
        assert caja.visible is True and boton.content == "Ocultar 1 producto"
        assert problemas_en_controles(app.page) == []
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio

    asyncio.run(prueba())


def _buscar(c, condicion):
    if condicion(c):
        return c
    for nombre in ("content", "controls"):
        hijo = getattr(c, nombre, None)
        for h in (hijo if isinstance(hijo, list) else [hijo]):
            if h is not None and hasattr(h, "_i"):
                encontrado = _buscar(h, condicion)
                if encontrado is not None:
                    return encontrado
    return None


def test_pantalla_dia_anterior_y_siguiente(errores_log, monkeypatch):
    from datetime import timedelta
    from modules.caja import planilla
    from modules.servidor.odoo import OdooService

    pedidas = []

    def leer(fecha):
        pedidas.append(fecha)
        return planilla.resumir(planilla.nombre_hoja(fecha), [], [])

    monkeypatch.setattr(planilla, "leer_dia", leer)
    monkeypatch.setattr(OdooService, "get_caja_dia", staticmethod(lambda fecha: _odoo(0, 0)))

    async def prueba():
        hoy = date.today()
        app = await abrir_app()
        app.ir("/caja/cuadre")
        await app.esperar(0.3)
        pagina = app.page.controls[0].control_page.content
        assert pagina.btn_siguiente.disabled                      # hoy: no hay día siguiente
        pagina.mover_dia(-1)
        await app.esperar(0.3)
        assert pagina.fecha == hoy - timedelta(days=1) and pedidas[-1] == pagina.fecha
        assert pagina.txt_fecha.value == pagina.fecha.strftime("%d/%m/%Y")
        assert not pagina.btn_siguiente.disabled
        pagina.atajos()["alt+arrowright"]()
        await app.esperar(0.3)
        assert pagina.fecha == hoy and pagina.btn_siguiente.disabled
        pagina.mover_dia(1)                                       # no pasa de hoy
        assert pagina.fecha == hoy
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio

    asyncio.run(prueba())


# ───────────────────────────── caja de Odoo (Punto de Venta) por empresa y medio de pago
def test_resumen_caja_odoo():
    from modules.caja.odoo_caja import empresa_de_usuario, medio_de_pago, resumir

    assert empresa_de_usuario("Venta Frenos") == "frenos"
    assert empresa_de_usuario("Ventas Ferretería") == "ferreteria"
    assert empresa_de_usuario("ADMIN") is None
    assert medio_de_pago("Efectivo", "cash") == "efectivo"
    assert medio_de_pago("Caja chica", "cash") == "efectivo"
    assert medio_de_pago("Transferencia", "bank") == "transferencia"
    assert medio_de_pago("Tarjeta", "bank") == "tarjeta"
    assert medio_de_pago("Customer Account", "pay_later") is None

    ordenes = [
        {"id": 1, "monto": 10000, "usuario": "Ventas Ferreteria"},
        {"id": 2, "monto": 20000, "usuario": "Venta Frenos"},
        {"id": 3, "monto": 5000, "usuario": "Ventas Ferreteria"},
        {"id": 4, "monto": 3000, "usuario": "ADMIN"},
        {"id": 5, "monto": 0, "usuario": "Venta Frenos"},              # anulada: no es venta
    ]
    pagos = [
        {"orden": 1, "metodo": "Efectivo", "tipo": "cash", "monto": 12000},
        {"orden": 1, "metodo": "Efectivo", "tipo": "cash", "monto": -2000},     # vuelto
        {"orden": 2, "metodo": "Tarjeta", "tipo": "bank", "monto": 15000},
        {"orden": 2, "metodo": "Efectivo", "tipo": "cash", "monto": 5000},      # pago mixto
        {"orden": 3, "metodo": "Tarjeta", "tipo": "bank", "monto": 5000},
        {"orden": 4, "metodo": "Transferencia", "tipo": "bank", "monto": 3000},
        {"orden": 5, "metodo": "Efectivo", "tipo": "cash", "monto": 0},
    ]
    r = resumir(ordenes, pagos)
    assert (r.total, r.ventas) == (38000, 4)
    assert (r.ferreteria.total, r.ferreteria.ventas) == (15000, 2)
    assert (r.frenos.total, r.frenos.ventas) == (20000, 1)
    assert {k: (m.total, m.ventas) for k, m in r.otros_usuarios.items()} == {"ADMIN": (3000, 1)}
    assert (r.efectivo.total, r.efectivo.ventas) == (15000, 2)
    assert (r.transferencia.total, r.transferencia.ventas) == (3000, 1)
    assert (r.tarjeta.total, r.tarjeta.ventas) == (20000, 2)
    assert (r.tarjeta_ferreteria.total, r.tarjeta_ferreteria.ventas) == (5000, 1)
    assert (r.tarjeta_frenos.total, r.tarjeta_frenos.ventas) == (15000, 1)
    assert r.otros_medios == {}
    assert r.efectivo.total + r.transferencia.total + r.tarjeta.total == r.total


def test_caja_dia_en_odoo(monkeypatch):
    from modules.servidor import odoo

    class Falso:
        def execute_kw(self, db, uid, pw, modelo, metodo, args, kw=None):
            if modelo == "pos.order":
                assert ["state", "in", ["paid", "done", "invoiced"]] in args[0]
                return [{"id": 1, "amount_total": 10000, "user_id": [2, "ADMIN"], "date_order": "2026-12-19 14:00:00"},
                        {"id": 2, "amount_total": 6000, "user_id": [2, "ADMIN"], "date_order": "2026-12-19 15:00:00"},
                        {"id": 3, "amount_total": 800, "user_id": [2, "ADMIN"],        # sin cotización
                         "date_order": "2026-12-20 02:30:00"}]                         # 23:30 del 19 en Chile
            if modelo == "pos.order.line":
                return [{"order_id": [1, "Caja - 1"], "sale_order_origin_id": [10, "S10"]},
                        {"order_id": [1, "Caja - 1"], "sale_order_origin_id": [10, "S10"]},
                        {"order_id": [2, "Caja - 2"], "sale_order_origin_id": [11, "S11"]}]
            if modelo == "sale.order":
                assert args[0] == [10, 11]
                return [{"id": 10, "user_id": [8, "Ventas Ferreteria"]}, {"id": 11, "user_id": [7, "Venta Frenos"]}]
            if modelo == "pos.payment":
                return [{"pos_order_id": [1, "x"], "amount": 10000, "payment_method_id": [5, "Tarjeta"]},
                        {"pos_order_id": [2, "x"], "amount": 6000, "payment_method_id": [5, "Tarjeta"]},
                        {"pos_order_id": [3, "x"], "amount": 800, "payment_method_id": [4, "Efectivo"]}]
            if modelo == "pos.payment.method":
                return [{"id": 4, "type": "cash"}, {"id": 5, "type": "bank"}]
            if modelo == "pos.session":
                if ["state", "=", "opened"] in args[0]:
                    return []
                # 19-12 en Chile = 03:00 UTC del 19 a 03:00 UTC del 20
                assert ["stop_at", ">=", "2026-12-19 03:00:00"] in args[0]
                assert ["stop_at", "<", "2026-12-20 03:00:00"] in args[0]
                return [{"name": "POS/00122", "state": "closed", "start_at": "2026-12-19 12:00:00",
                         "stop_at": "2026-12-19 21:30:00", "cash_register_balance_start": 50000,
                         "cash_register_balance_end": 50800, "cash_register_balance_end_real": 50300}]
            raise AssertionError(modelo)

    monkeypatch.setattr(odoo, "models", Falso())
    r = odoo.OdooService.get_caja_dia(date(2026, 12, 19))
    assert r.desglose and (r.total, r.ventas) == (16800, 3)
    assert r.ferreteria.total == 10000 and r.frenos.total == 6000
    assert r.otros_usuarios["ADMIN"].total == 800
    assert (r.tarjeta_ferreteria.total, r.tarjeta_frenos.total, r.efectivo.total) == (10000, 6000, 800)
    [cierre] = r.cierres
    assert (cierre.sesion, cierre.apertura_hora, cierre.cierre_hora) == ("POS/00122", "19-12 09:00", "18:30")
    assert (cierre.apertura, cierre.esperado, cierre.contado, cierre.diferencia) == (50000, 50800, 50300, -500)
    assert (r.efectivo_contado, r.efectivo_esperado, r.caja_abierta) == (50300, 50800, None)


def test_caja_dia_sin_ventas_en_la_caja(monkeypatch):
    """Antes del 18-12-2026 no se usaba la caja: total de las órdenes de venta, sin desglose."""
    from modules.servidor import odoo

    class Falso:
        def execute_kw(self, db, uid, pw, modelo, metodo, args, kw=None):
            if modelo == "pos.session":
                return [{"name": "POS/00121", "start_at": "2026-05-16 14:48:49"}] if ["state", "=", "opened"] in args[0] else []
            return [] if modelo == "pos.order" else [{"amount_total": 1000, "date_order": "2026-12-16 13:00:00"},
                                                     {"amount_total": 2000, "date_order": "2026-12-16 20:00:00"},
                                                     {"amount_total": 9000, "date_order": "2026-12-17 13:00:00"}]

    monkeypatch.setattr(odoo, "models", Falso())
    r = odoo.OdooService.get_caja_dia(date(2026, 12, 16))
    assert not r.desglose and (r.total, r.ventas) == (3000, 2)
    assert r.cierres == [] and r.efectivo_contado is None
    assert r.caja_abierta == "POS/00121, abierta desde el 16-05"


def test_pantalla_con_desglose_de_odoo(errores_log, monkeypatch):
    from modules.caja import planilla
    from modules.caja.odoo_caja import resumir
    from modules.servidor.odoo import OdooService

    res = planilla.resumir("19-12-26", [
        _fila(["1", 10000, "", 10000, "", "B"], ["101", 6000, "", 6000, "", "B"]),
        _fila(["2", 5000, "", "", 5000, "B"]),
    ], _cierre(3000, 25000))             # inicial $3.000, contado $25.000
    odoo = resumir([{"id": 1, "monto": 10000, "usuario": "Ventas Ferreteria"},
                    {"id": 2, "monto": 4000, "usuario": "Ventas Ferreteria"},
                    {"id": 3, "monto": 6000, "usuario": "Venta Frenos"},
                    {"id": 4, "monto": 700, "usuario": "ADMIN"}],
                   [{"orden": 1, "metodo": "Tarjeta", "tipo": "bank", "monto": 10000},
                    {"orden": 2, "metodo": "Efectivo", "tipo": "cash", "monto": 4000},
                    {"orden": 3, "metodo": "Tarjeta", "tipo": "bank", "monto": 6000},
                    {"orden": 4, "metodo": "Efectivo", "tipo": "cash", "monto": 700}])
    monkeypatch.setattr(planilla, "leer_dia", lambda fecha: res)
    from modules.caja.odoo_caja import CierreCaja
    odoo.cierres = [CierreCaja("POS/00122", "19-12 09:00", "18:30", apertura=20000, esperado=24700, contado=24200)]
    monkeypatch.setattr(OdooService, "get_caja_dia", staticmethod(lambda fecha: odoo))

    async def prueba():
        app = await abrir_app()
        app.ir("/caja/cuadre")
        pagina = app.page.controls[0].control_page.content
        for _ in range(30):
            await app.esperar(0.1)
            if getattr(pagina, "detalle_odoo", None) is not None:
                break
        texto = " | ".join(_textos(pagina, []))
        for esperado in ("$20.700", "4 ventas", "Tarjeta (total)", "Tarjeta Ferretería", "Tarjeta Frenos",
                         "Usuario ADMIN", "no es de Ferretería ni de Frenos",
                         "Klap / tarjeta (total)", "Klap Ferretería", "Klap Frenos", "Planilla", "Diferencia",
                         "$300",              # efectivo: planilla $5.000 − Odoo $4.700
                         "la empresa es la del usuario que creó la cotización",
                         # cierre de caja de Odoo
                         "Cierre de caja", "Efectivo contado", "$24.200",
                         "POS/00122 · abrió 19-12 09:00, cerró 18:30 · apertura $20.000 · esperado $24.700 · dif. -$500",
                         "2 ventas · contado al cierre: $24.200 (dif. -$500)",
                         "Efectivo contado (cierre)", "$25.000", "$800",      # planilla $25.000 − Odoo $24.200
                         "Efectivo inicial (apertura)", "$3.000", "$20.000", "-$17.000",
                         # planilla: contado $25.000 − (inicial $3.000 + efectivo $5.000) = $17.000
                         "inicial: $3.000 · contado: $25.000 (dif. $17.000)"):
            assert esperado in texto, (esperado, texto)
        # los dos detalles se abren juntos
        assert pagina.detalle.visible is False and pagina.detalle_odoo.visible is False
        await app.sesion.dispatch_event(pagina.btn_detalle_odoo._i, "click", None)
        await app.esperar(0.2)
        assert pagina.detalle.visible is True and pagina.detalle_odoo.visible is True
        assert pagina.btn_detalle.content == pagina.btn_detalle_odoo.content == "Ocultar detalle"
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio
        assert problemas_en_controles(app.page) == []

    asyncio.run(prueba())


def test_tabla_con_caja_sin_cerrar(errores_log):
    """Sin cierre en Odoo ni contado en la planilla, la fila del contado no inventa una diferencia."""
    from modules.caja import planilla
    from modules.caja.odoo_caja import ResumenOdoo
    from modules.servidor.pages.cuadre_caja_page import detalle_odoo, tabla_por_medio

    res = planilla.resumir("21-12-26", [_fila(["1", 1000, "", "", 1000, "B"])], [])
    odoo = ResumenOdoo(total=1000, ventas=1, caja_abierta="POS/00121, abierta desde el 16-05")
    textos = _textos(tabla_por_medio(res, odoo), [])
    fila = textos[textos.index("Efectivo contado (cierre)"):][:4]
    assert fila == ["Efectivo contado (cierre)", "sin anotar", "sin cierre", "—"]
    textos = _textos(ft.Column(detalle_odoo(odoo)), [])
    assert "La caja no se cerró este día (POS/00121, abierta desde el 16-05)." in textos
    assert any("caja sin cerrar" in t for t in textos)


def test_caja_por_rango_en_odoo(monkeypatch):
    """Un rango de días se lee con una consulta por modelo y se reparte por día de Chile."""
    from modules.servidor import odoo

    llamadas = []

    class Falso:
        def execute_kw(self, db, uid, pw, modelo, metodo, args, kw=None):
            llamadas.append(modelo)
            if modelo == "pos.order":
                return [{"id": 1, "amount_total": 5000, "user_id": [8, "Ventas Ferreteria"],
                         "date_order": "2026-12-18 13:00:00"},
                        {"id": 2, "amount_total": 7000, "user_id": [7, "Venta Frenos"],
                         "date_order": "2026-12-19 02:00:00"},          # 23:00 del 18 en Chile
                        {"id": 3, "amount_total": 4000, "user_id": [7, "Venta Frenos"],
                         "date_order": "2026-12-19 13:00:00"}]
            if modelo == "pos.order.line":
                return []
            if modelo == "pos.payment":
                return [{"pos_order_id": [i, "x"], "amount": m, "payment_method_id": [4, "Efectivo"]}
                        for i, m in ((1, 5000), (2, 7000), (3, 4000))]
            if modelo == "pos.payment.method":
                return [{"id": 4, "type": "cash"}]
            if modelo == "sale.order":
                return [{"amount_total": 3000, "date_order": "2026-12-17 15:00:00"}]
            if modelo == "pos.session":
                if ["state", "=", "opened"] in args[0]:
                    return []
                return [{"name": "POS/00122", "start_at": "2026-12-19 11:00:00", "stop_at": "2026-12-19 22:00:00",
                         "cash_register_balance_start": 0, "cash_register_balance_end": 4000,
                         "cash_register_balance_end_real": 4000}]
            raise AssertionError(modelo)

    monkeypatch.setattr(odoo, "models", Falso())
    r = odoo.OdooService.get_caja_rango(date(2026, 12, 17), date(2026, 12, 19))
    assert list(r) == [date(2026, 12, 17), date(2026, 12, 18), date(2026, 12, 19)]
    assert not r[date(2026, 12, 17)].desglose and r[date(2026, 12, 17)].total == 3000
    assert (r[date(2026, 12, 18)].total, r[date(2026, 12, 18)].ventas) == (12000, 2)
    assert (r[date(2026, 12, 18)].ferreteria.total, r[date(2026, 12, 18)].frenos.total) == (5000, 7000)
    assert r[date(2026, 12, 19)].total == 4000 and r[date(2026, 12, 19)].efectivo_contado == 4000
    assert r[date(2026, 12, 18)].cierres == []
    assert llamadas.count("pos.order") == 1 and llamadas.count("pos.payment") == 1


# ───────────────────────────── regla de día cuadrado
def _res_dia(total=10000, efectivo=4000, klap_fer=6000, inicial=20000, contado=24000, recibido=""):
    from modules.caja import planilla
    return planilla.resumir("19-12-26", [
        _fila(["1", efectivo, "", "", efectivo, "B"]),
        _fila(["2", klap_fer, "", klap_fer, "", "B"]),
    ], _cierre(inicial, contado, recibido=recibido))


def _odoo_dia(efectivo=4000, tarjeta_fer=6000):
    from modules.caja.odoo_caja import resumir
    return resumir([{"id": 1, "monto": efectivo, "usuario": "Ventas Ferreteria"},
                    {"id": 2, "monto": tarjeta_fer, "usuario": "Ventas Ferreteria"}],
                   [{"orden": 1, "metodo": "Efectivo", "tipo": "cash", "monto": efectivo},
                    {"orden": 2, "metodo": "Tarjeta", "tipo": "bank", "monto": tarjeta_fer}])


def test_regla_dia_cuadrado():
    from modules.caja import estado_dia as ed

    assert ed.evaluar(None, None).estado == ed.SIN_DATOS
    e = ed.evaluar(_res_dia(), _odoo_dia(), 1000)
    assert e.estado == ed.CUADRADO and e.vendido == 10000
    assert [(c.clave, c.diferencia) for c in e.controles] == [("T", 0), ("E", 0)]
    # redondeo de $600 en Odoo: dentro de la tolerancia
    assert ed.evaluar(_res_dia(), _odoo_dia(efectivo=3400), 1000).estado == ed.CUADRADO
    # con tolerancia 0 ya no
    e = ed.evaluar(_res_dia(), _odoo_dia(efectivo=3400), 0)
    assert e.estado == ed.DIFERENCIA and e.controles[0].detalle in ("total", "efectivo")
    # falta plata: contado $20.000 con inicial $20.000 + efectivo $4.000 → −$4.000
    e = ed.evaluar(_res_dia(contado=20000), _odoo_dia(), 1000)
    assert e.estado == ed.DIFERENCIA and e.controles[1].diferencia == -4000 and e.diferencia_mayor == -4000
    # sin contado: incompleto
    e = ed.evaluar(_res_dia(contado=""), _odoo_dia(), 1000)
    assert e.estado == ed.INCOMPLETO and e.controles[1].diferencia is None
    # Odoo sin responder: incompleto; con una diferencia de efectivo manda la diferencia
    assert ed.evaluar(_res_dia(), None, 1000).estado == ed.INCOMPLETO
    assert ed.evaluar(_res_dia(contado=10000), None, 1000).estado == ed.DIFERENCIA


def test_montos_cortos():
    from modules.servidor.pages.resumen_mensual_page import corto
    assert corto(1_300_000) == "1,3 M"
    assert corto(2_000_000) == "2 M"
    assert corto(30_400) == "30 K"
    assert corto(-30_400, signo=True) == "−30 K"
    assert corto(4_000, signo=True) == "+4 K"
    assert corto(500) == "500"


def test_pantalla_resumen_mensual(errores_log, monkeypatch):
    from modules.caja import planilla
    from modules.servidor.odoo import OdooService

    hoy = date.today()
    mes = {date(hoy.year, hoy.month, 1): _res_dia()}
    if hoy.day >= 2:
        mes[date(hoy.year, hoy.month, 2)] = _res_dia(contado=20000)          # falta plata
    monkeypatch.setattr(planilla, "leer_mes", lambda anio, m: mes)
    monkeypatch.setattr(OdooService, "get_caja_rango",
                        staticmethod(lambda desde, hasta: {d: _odoo_dia() for d in mes}))

    async def prueba():
        app = await abrir_app()
        app.ir("/caja/mensual")
        pagina = app.page.controls[0].control_page.content
        for _ in range(40):
            await app.esperar(0.1)
            if pagina.datos:
                break
        texto = " | ".join(_textos(pagina, []))
        for esperado in ("Lun", "Dom", "10 K", "Vendido (planilla)", "Días cuadrados", "Cuadrado",
                         "T: planilla vs Odoo · E: efectivo contado · R: efectivo recibido"):
            assert esperado in texto, (esperado, texto)
        if hoy.day >= 2:
            assert "−4 K" in texto and "1 de 2" in texto
        # vista tabla
        pagina.selector.selected = ["tabla"]
        pagina.cambiar_vista()
        await app.esperar(0.2)
        texto = " | ".join(_textos(pagina, []))
        for esperado in ("Planilla", "Dif. efectivo", "Klap Fren.", "Total", "$10.000"):
            assert esperado in texto, (esperado, texto)
        # clic en el día 1 → cuadre de ese día, con "Volver al mes"
        monkeypatch.setattr(planilla, "leer_dia", lambda fecha: _res_dia())
        monkeypatch.setattr(OdooService, "get_caja_dia", staticmethod(lambda fecha: _odoo_dia()))
        pagina.abrir_dia(date(hoy.year, hoy.month, 1))
        await app.esperar(0.5)
        dia = app.page.controls[0].control_page.content
        assert dia.fecha == date(hoy.year, hoy.month, 1) and dia.btn_volver.visible
        dia.btn_volver.on_click(None)
        await app.esperar(0.3)
        assert app.page.controls[0].control_page.content.vista == "tabla"
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio
        assert problemas_en_controles(app.page) == []

    asyncio.run(prueba())


def test_cierre_con_retiro_y_recepcion():
    """Formato desde el 22-12-2026: retiro de caja y el efectivo que cuenta Janina."""
    from modules.caja import estado_dia as ed
    from modules.caja.planilla import resumir

    filas = [_fila(["1", 4000, "", "", 4000, "B"])]
    res = resumir("22-12-26", filas, _cierre(20000, 21500, 0, 0, "$2.500", 21000, 4000))
    assert (res.total_gastos, res.efectivo_esperado, res.efectivo_recibido) == (2500, 21500, 21000)
    assert (res.cierre_klap_ferreteria, res.cierre_klap_frenos, res.avisos) == (0, 0, [])
    assert res.efectivo == 4000 and res.total == 4000                 # el retiro no toca las ventas
    assert [(c.clave, c.diferencia) for c in ed.evaluar(res, None, 0).controles] == [
        ("T", None), ("E", 0), ("R", -500)]                           # faltan $500 entre la caja y Janina
    # sin conteo de la caja, lo recibido se compara con lo que debe haber
    res = resumir("x", filas, _cierre(20000, "", recibido=24000))
    assert [(c.clave, c.diferencia) for c in ed.evaluar(res, None, 0).controles] == [
        ("T", None), ("E", None), ("R", 0)]
    assert resumir("x", filas, _cierre(20000, "mil")).avisos == ["P10"]


def test_cierre_formato_anterior():
    """El 21-12-2026: cierres Klap en O:P, y retiro y ajuste anotados debajo a mano."""
    from modules.caja import estado_dia as ed
    from modules.caja.planilla import resumir

    antes = [["CIERRE DE CAJA", 46377, "", "GASTOS MENORES"], ["Total del día", 1362570, "", "Total gastos del día", 1500],
             ["Efectivo", 789070, "", "Caja chica"], ["Transferencia", 8700, "", "Detalle", "Monto"],
             ["Klap Ferretería", 467200, "", "Bolsas", 1500], ["Klap Frenos", 97600],
             ["Efectivo inicial (apertura)", 116000], ["Efectivo contado", 900450], ["Diferencia efectivo", -4620],
             ["Cierre Klap Ferretería", 467200], ["Diferencia Klap Ferretería", 0], ["Cierre Klap Frenos", 97600],
             ["Diferencia Klap Frenos", 0], ["RETIRO CAJA", 5600, "", "PAGO TRANSP. CARBONES"], ["AJUSTE FINAL", 980]]
    filas = [_fila(["1", 789070, "", "", 789070, "B"])]
    res = resumir("21-12-26", filas, antes)
    assert (res.efectivo_inicial, res.efectivo_contado, res.cierre_klap_ferreteria, res.cierre_klap_frenos) == (
        116000, 900450, 467200, 97600)
    assert [(g.detalle, g.monto) for g in res.gastos] == [("Bolsas", 1500), ("Retiro de caja", 5600)]
    antes[4] = ["Klap Ferretería", 467200]                            # como está de verdad: solo el retiro
    res = resumir("21-12-26", filas, antes)
    assert ed.evaluar(res, None, 0).controles[1].diferencia == 980    # igual al "AJUSTE FINAL"
    assert res.efectivo_recibido is None and res.avisos == []


def test_detalle_muestra_gastos_y_recibido():
    from modules.caja.planilla import resumir
    from modules.servidor.pages.cuadre_caja_page import CuadreCajaPage

    res = resumir("22-12-26", [_fila(["1", 4000, "", "", 4000, "B"])],
                  _cierre(20000, 22500, retiro=1500, recibido=22000))
    pagina = CuadreCajaPage.__new__(CuadreCajaPage)
    pagina.alternar_detalle = None
    vistos = " | ".join(t for c in pagina.construir(res, Exception("sin red")) for t in _textos(c, []))
    for esperado in ("gastos: -$1.500", "Gastos menores (caja chica)", "Retiro de caja $1.500", "contado: $22.500",
                     "Efectivo recibido (Janina)", "debe haber $22.500 (dif. -$500) · la caja contó $22.500 (dif. -$500)"):
        assert esperado in vistos, (esperado, vistos)


def test_cierre_formato_31_12_2026():
    """Resumen ordenado por Klap y efectivo (datos del 28-12-2026): mismos nombres de fila, otras posiciones."""
    from modules.caja import estado_dia as ed
    from modules.caja.planilla import resumir

    cierre = [["CIERRE DE CAJA", 46384, "", "INGRESO SISTEMA"], ["Resumen Planilla"], ["Total Transferencia", 0],
              ["Klap Ferretería", 267250, "", "Cierre Klap Ferretería", 306400],
              ["", "", "", "Diferencia Klap Ferretería", 39150],
              ["Klap Frenos", 104250, "", "Cierre Klap Frenos", 131750], ["", "", "", "Diferencia Klap Frenos", 27500],
              ["Klap Total", 371500, "", "Total Klap", 438150], ["", "", "", "Diferencia Klap Total", 66650],
              ["Efectivo inicial (apertura)", 115000, "", "Efectivo contado por Cajero", 522250],
              ["Retiro Caja (Gasto menor)", 4500, "", "Diferencia entre conteos", -9950],
              ["Efectivo en Ventas", 472240], ["Total Efectivo", 582740, "", "Recepcion de efectivo", 512300],
              ["", "", "", "Diferencia Efectivo", -70440], ["", "", "", "Diferencia General", -3790],
              ["", "", "", "Monto Odoo", ""], ["", "", "", "Diferencia Odoo", ""],
              ["Total Ventas del día", 843740, "", "Total del día (menos apertura)", 839950], [],
              ["Amarillo: se anota a mano · Verde: cuadra · Rojo: no cuadra · Negativo: falta plata"]]
    res = resumir("28-12-26", [_fila(["1", 472240, "", "", 472240, "B"])], cierre)
    assert (res.efectivo_inicial, res.efectivo_contado, res.efectivo_recibido, res.total_gastos) == (
        115000, 522250, 512300, 4500)
    assert (res.cierre_klap_ferreteria, res.cierre_klap_frenos, res.efectivo_esperado, res.avisos) == (
        306400, 131750, 582740, [])
    assert ed.evaluar(res, None, 0).controles[2].diferencia == -9950
