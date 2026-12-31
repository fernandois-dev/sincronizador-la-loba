"""REF INTERNA repetida en una misma hoja: no se sincroniza (caso real ESP0092, 31-12-2026)."""
import asyncio

import flet as ft

from tests.apoyo import abrir_app


def _item(fila, ref, producto, precio=1000, barcode=""):
    return {"_FILA": fila, "REF INTERNA": ref, "PRODUCTO": producto, "VENTA FLB": precio, "CODIGO BARRAS": barcode}


def test_marcar():
    from modules.servidor.refs_repetidas import marcar

    filas = marcar([_item(19, "ESP0092", "Espuma 7 cm D 15"), _item(20, "ESP0018", "Espuma 8 cm D 15"),
                    _item(42, " esp0092 ", "ESPUMA 11 CM D 21"), _item(50, "", "Sin ref"), _item(51, "", "Sin ref 2"),
                    _item(60, "ESP0100", "Con producto"), _item(61, "ESP0100", ""),      # correlativo sin usar
                    _item(70, 20220, "A"), _item(71, "20220", "B"), _item(72, 20220.0, "C")], "ESPUMA BASE 2026")
    assert {f["_FILA"]: f["REF_REPETIDA"] for f in filas if f.get("REF_REPETIDA")} == {
        19: "ESPUMA BASE 2026: filas 19 y 42", 42: "ESPUMA BASE 2026: filas 19 y 42",
        **{n: "ESPUMA BASE 2026: filas 70, 71 y 72" for n in (70, 71, 72)}}


def test_get_data_trae_el_numero_de_fila(monkeypatch):
    from modules.servidor import google_sheet

    class Hoja:
        def get(self, rango, value_render_option=None):
            return [["REF INTERNA", "PRODUCTO"], ["A1", "Uno"], [], ["A2"]]

    class Libro:
        def worksheet(self, nombre):
            return Hoja()

    monkeypatch.setattr(google_sheet, "_get_workbook", lambda nombre: Libro())
    assert google_sheet.GoogleService.get_data("X") == [
        {"REF INTERNA": "A1", "PRODUCTO": "Uno", "_FILA": 4}, {"REF INTERNA": "A2", "PRODUCTO": "", "_FILA": 6}]


def _cargar(monkeypatch, hojas):
    from modules.servidor.business_logic import TablaBaseManager
    from modules.servidor.google_sheet import GoogleService
    monkeypatch.setattr(GoogleService, "get_proveedor", staticmethod(lambda h: {"id": None, "nombre": None}))
    monkeypatch.setattr(GoogleService, "get_data", staticmethod(lambda h: [dict(f) for f in hojas[h]]))
    TablaBaseManager.leer_tabla_base(list(hojas))


def test_carga_solo_marca_dentro_de_la_misma_hoja(monkeypatch):
    from modules.servidor.models import Comparativa

    _cargar(monkeypatch, {"H1": [_item(4, "R1", "UNO"), _item(5, "R2", "DOS"), _item(9, "R2", "TRES", precio=0)],
                          "H2": [_item(4, "R1", "UNO")]})
    # la fila sin precio no se carga, pero igual deja repetida a la otra
    assert sorted(Comparativa.objects.values_list("ref_interna", "ref_repetida")) == [
        ("R1", ""), ("R1", ""), ("R2", "H1: filas 5 y 9")]


def test_no_se_sincronizan_ni_se_ofrecen_como_duplicado(monkeypatch):
    from modules.servidor.components.dlg_confirmacion_sincronizacion import DlgConfirmacionSincronizacion
    from modules.servidor.duplicados import DuplicadosManager
    from modules.servidor.models import Comparativa
    from modules.servidor.odoo import OdooService

    _cargar(monkeypatch, {"ESPUMA": [_item(19, "ESP0092", "ESPUMA 7 CM D 15", barcode="LL04889"),
                                     _item(20, "ESP0018", "ESPUMA 8 CM D 15", barcode="LL02964"),
                                     _item(42, "ESP0092", "ESPUMA 11 CM D 21", barcode="LL04864")]})
    filas = list(Comparativa.objects.order_by("id"))
    # el código de barras ya existe en Odoo: antes ofrecía vincular ("siguiente, siguiente")
    monkeypatch.setattr(OdooService, "get_productos_por_barcodes", staticmethod(
        lambda codigos: [{"id": 7, "barcode": "LL04864", "name": "X", "default_code": "ESP0092"}]))
    conflictos, limpias = DuplicadosManager.detectar_conflictos(filas)
    assert conflictos == [] and len(limpias) == 3

    async def prueba():
        app = await abrir_app()
        enviadas = []

        def enviar(fila):
            enviadas.append(fila.producto)
            return {"state": "S", "msg": "ok"}

        dlg = DlgConfirmacionSincronizacion(app.page, limpias, ["producto"], enviar, lambda: None)
        app.page.show_dialog(dlg)
        await app.esperar(0.2)
        textos = [c.content.value for c in dlg.content.content.controls
                  if isinstance(c, ft.Container) and isinstance(c.content, ft.Text)]
        assert "• ESP0092 (ESPUMA: filas 19 y 42)" in textos[0]
        assert not dlg.btn_sincronizar.disabled
        await app.sesion.dispatch_event(dlg.btn_sincronizar._i, "click", None)
        for _ in range(30):
            await app.esperar(0.1)
            if not dlg.btn_continuar.disabled:
                break
        assert enviadas == ["ESPUMA 8 CM D 15"]
        # si solo quedan repetidas, no hay nada que sincronizar
        assert DlgConfirmacionSincronizacion(app.page, [f for f in filas if f.ref_repetida], ["producto"],
                                             enviar, lambda: None).btn_sincronizar.disabled
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio

    asyncio.run(prueba())
