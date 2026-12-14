"""Cuadre de caja: resumen de la planilla diaria, consulta a Odoo y pantalla."""
import asyncio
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
