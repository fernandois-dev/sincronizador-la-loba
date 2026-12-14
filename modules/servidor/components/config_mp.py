"""Diálogo para configurar Mercado Público desde la app: ticket de la API y comunas de despacho.

Se abre desde Configuración y desde Oportunidades (solo, si falta el ticket). Guarda en el .env
de la carpeta de datos, que las actualizaciones del programa no reemplazan.
"""
import asyncio

import flet as ft

from components.estilos import RADIO_BOTON
from modules.mercado_publico import revision
from modules.mercado_publico.zona import ZONA_TALCA
from utilities import servicios
from utilities.flet_compat import abrir_dialogo, abrir_unico, cerrar_dialogo, en_pagina

URL_TICKET = "https://www.chilecompra.cl/api/"
ANCHO = 520
OK = ft.Colors.GREEN_600
MAL = ft.Colors.RED_400


def ticket_oculto(ticket: str) -> str:
    """'ABCD-…-1234' → '••••1234' (para mostrar que hay uno sin mostrarlo)."""
    ticket = (ticket or "").strip()
    return f"••••{ticket[-4:]}" if len(ticket) > 4 else ("••••" if ticket else "")


class DialogoConfigMP(ft.AlertDialog):
    def __init__(self, page: ft.Page, al_guardar=None, motivo: str = ""):
        super().__init__()
        self._page = page
        self.al_guardar = al_guardar
        self.probar = revision.probar_ticket          # reemplazable en pruebas
        valores = revision.valores_config()
        self.modal = True
        self.title = ft.Row([ft.Icon(ft.Icons.GAVEL, color=ft.Colors.PRIMARY), ft.Text("Mercado Público")], spacing=10)
        borde = ft.OutlineInputBorder(border_radius=RADIO_BOTON)
        self.txt_ticket = ft.TextField(
            label="Ticket de la API", value=valores["MP_TICKET"], password=True, can_reveal_password=True,
            border=borde, autofocus=not valores["MP_TICKET"], on_change=lambda e: self._limpiar_estado(), width=ANCHO,
            hint_text="XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX")
        self.txt_comunas = ft.TextField(
            label="Comunas de despacho", value=valores["MP_COMUNAS"], border=borde, multiline=True, max_lines=3,
            width=ANCHO, hint_text=", ".join(c.title() for c in ZONA_TALCA[:4]) + "…",
            helper="Separadas por coma · vacío = Talca y alrededores · “todas” = sin filtro",
            tooltip="Vacío: " + ", ".join(c.title() for c in ZONA_TALCA))
        self.estado = ft.Row([], spacing=8, visible=False)
        self.btn_probar = ft.OutlinedButton("Probar", icon=ft.Icons.NETWORK_CHECK,
                                            on_click=lambda e: self._page.run_task(self.probar_ahora))
        aviso = [ft.Container(
            ft.Row([ft.Icon(ft.Icons.INFO_OUTLINE, size=18, color=ft.Colors.AMBER_800),
                    ft.Text(motivo, size=13, expand=True)], spacing=8),
            padding=10, border_radius=RADIO_BOTON, bgcolor=ft.Colors.with_opacity(0.10, ft.Colors.AMBER))] if motivo else []
        self.content = ft.Column([
            *aviso,
            ft.Text("El ticket es gratis y personal: se pide con Clave Única en el sitio de ChileCompra y llega "
                    "por correo. Conviene que lo pida alguien de la ferretería.", size=13),
            ft.TextButton("Pedir ticket en chilecompra.cl", icon=ft.Icons.OPEN_IN_NEW,
                          on_click=lambda e: servicios.abrir_url(page, URL_TICKET)),
            self.txt_ticket,
            self.txt_comunas,
            self.estado,
            ft.Text("Se guarda en esta computadora y se mantiene al actualizar el programa.", size=12,
                    color=ft.Colors.ON_SURFACE_VARIANT, italic=True),
        ], spacing=12, tight=True, width=ANCHO)
        self.actions = [
            self.btn_probar,
            ft.TextButton("Cancelar", on_click=lambda e: cerrar_dialogo(page, self)),
            ft.FilledButton("Guardar", icon=ft.Icons.SAVE, on_click=lambda e: self.guardar()),
        ]

    def _avisar(self, texto, color=None, cargando=False):
        self.estado.controls = [
            ft.ProgressRing(width=16, height=16, stroke_width=2) if cargando
            else ft.Icon(ft.Icons.CHECK_CIRCLE if color == OK else ft.Icons.ERROR_OUTLINE, size=18, color=color),
            ft.Text(texto, size=13, color=color, expand=True, selectable=True)]
        self.estado.visible = True
        if en_pagina(self.estado):
            self.estado.update()

    def _limpiar_estado(self):
        if self.estado.visible:
            self.estado.visible = False
            if en_pagina(self.estado):
                self.estado.update()

    async def probar_ahora(self):
        self._avisar("Consultando Mercado Público...", cargando=True)
        self.btn_probar.disabled = True
        if en_pagina(self.btn_probar):
            self.btn_probar.update()
        try:
            mensaje = await asyncio.to_thread(self.probar, self.txt_ticket.value)
            self._avisar(mensaje, OK)
        except Exception as e:  # noqa: BLE001
            texto = str(e)
            if "203" in texto or "no v" in texto.lower():
                texto = "Ticket no válido. Revisa que esté completo, tal como llegó en el correo."
            self._avisar(texto, MAL)
        self.btn_probar.disabled = False
        if en_pagina(self.btn_probar):
            self.btn_probar.update()

    def guardar(self):
        ticket = (self.txt_ticket.value or "").strip()
        if not ticket:
            self._avisar("Escribe el ticket antes de guardar.", MAL)
            return
        try:
            revision.guardar_config(ticket, self.txt_comunas.value or "")
        except Exception as e:  # noqa: BLE001
            self._avisar(f"No se pudo guardar: {e}", MAL)
            return
        cerrar_dialogo(self._page, self)
        abrir_unico(self._page, ft.SnackBar(ft.Text("Configuración de Mercado Público guardada")))
        if self.al_guardar:
            self.al_guardar()


def abrir(page, al_guardar=None, motivo: str = ""):
    abrir_dialogo(page, DialogoConfigMP(page, al_guardar, motivo))
