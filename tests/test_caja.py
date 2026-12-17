"""Cuadre de caja: resumen de la planilla diaria, consulta a Odoo y pantalla."""
import asyncio

import flet as ft
from datetime import date

from tests.apoyo import abrir_app, problemas_en_controles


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
    res = resumir("10-12-26", filas, [[50000], [], [13000], [], [6000]])

    fer, fre = res.ferreteria, res.frenos
    assert (fer.total, fer.ventas, fer.klap, fer.ventas_klap) == (57200, 4, 13000, 2)
    assert (fer.efectivo, fer.transferencia, fer.boletas, fer.facturas) == (13200, 30000, 3, 1)
    assert fer.diferencia == 1000
    assert fer.ventas_transferencia == 1 and fre.ventas_transferencia == 0
    assert (fre.total, fre.ventas, fre.klap, fre.ventas_klap, fre.efectivo) == (8500, 2, 6000, 1, 0)
    assert res.total == 65700 and res.ventas == 6 and res.efectivo == 13200 and res.transferencia == 30000
    assert (res.efectivo_contado, res.cierre_klap_ferreteria, res.cierre_klap_frenos) == (50000, 13000, 6000)
    assert res.avisos == ["L11"]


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
    for nombre in ("_b", "content", "controls"):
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
    ], [[5000], [], [10000], [], []])
    monkeypatch.setattr(planilla, "leer_dia", lambda fecha: res)
    monkeypatch.setattr(OdooService, "get_ventas_dia", staticmethod(lambda fecha: {"total": 45000, "ventas": 2}))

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
    monkeypatch.setattr(OdooService, "get_ventas_dia", staticmethod(lambda fecha: {"total": 15000, "ventas": 1}))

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
    monkeypatch.setattr(OdooService, "get_ventas_dia", staticmethod(lambda fecha: {"total": 0, "ventas": 0}))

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
    monkeypatch.setattr(OdooService, "get_ventas_dia",
                        staticmethod(lambda fecha: {"total": sum(o["monto"] for o in ordenes), "ventas": 4}))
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
    monkeypatch.setattr(OdooService, "get_ventas_dia", staticmethod(lambda fecha: {"total": 0, "ventas": 0}))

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
