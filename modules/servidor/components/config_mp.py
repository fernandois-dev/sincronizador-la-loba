"""Diálogo para configurar Mercado Público desde la app: ticket de la API y comunas de despacho.

Se abre desde Configuración y desde Oportunidades (solo, si falta el ticket). Guarda en el .env
de la carpeta de datos, que las actualizaciones del programa no reemplazan.
"""
import asyncio

import flet as ft

from components.estilos import RADIO_BOTON
from modules.mercado_publico import revision
from modules.mercado_publico.filtros import Filtro
from modules.mercado_publico.zona import ZONA_TALCA
from utilities import servicios
from utilities.flet_compat import abrir_dialogo, abrir_unico, cerrar_dialogo, en_pagina

URL_TICKET = "https://www.chilecompra.cl/api/"
ANCHO = 720
ALTO_LISTA = 8         # líneas visibles en cada lista de palabras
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
        self.btn_probar = ft.OutlinedButton("Probar ticket", icon=ft.Icons.NETWORK_CHECK,
                                            on_click=lambda e: self._page.run_task(self.probar_ahora))
        aviso = [ft.Container(
            ft.Row([ft.Icon(ft.Icons.INFO_OUTLINE, size=18, color=ft.Colors.AMBER_800),
                    ft.Text(motivo, size=13, expand=True)], spacing=8),
            padding=10, border_radius=RADIO_BOTON, bgcolor=ft.Colors.with_opacity(0.10, ft.Colors.AMBER))] if motivo else []
        # ── qué buscar ──
        textos = revision.cargar_filtro().a_textos()
        self.txt_palabras = self._lista("Palabras del rubro", textos["palabras"],
                                        "Una por línea. pintur* = cualquier terminación. "
                                        "+ al inicio = entra siempre.")
        self.txt_excluir = self._lista("Excluir", textos["excluir"],
                                       "No entra si aparecen… salvo que diga suministro, adquisición o compra.")
        self.txt_excluir_siempre = self._lista("Excluir siempre", textos["excluir_siempre"],
                                               "No entra nunca si aparecen (salvo una palabra con +).")
        self.txt_prueba = ft.TextField(
            label="Probar con un nombre", border=borde, width=ANCHO, prefix_icon=ft.Icons.SCIENCE_OUTLINED,
            hint_text="Ej.: SUMINISTRO DE PINTURAS Y BROCHAS PARA ESCUELAS",
            on_change=lambda e: self._probar_filtro())
        self.txt_resultado_prueba = ft.Text("", size=13)
        self.txt_origen_filtro = ft.Text(
            "Listas personalizadas" if revision.filtro_personalizado() else "Listas por defecto",
            size=12, color=ft.Colors.ON_SURFACE_VARIANT, italic=True)

        def titulo(texto, icono):
            return ft.Row([ft.Icon(icono, size=18, color=ft.Colors.PRIMARY),
                           ft.Text(texto, size=15, weight=ft.FontWeight.W_600)], spacing=8)

        self.content = ft.Column([
            *aviso,
            titulo("Conexión", ft.Icons.KEY),
            ft.Row([
                ft.Text("El ticket es gratis y personal: se pide con Clave Única en el sitio de ChileCompra y "
                        "llega por correo. Conviene que lo pida alguien de la ferretería.", size=13, expand=True),
                ft.TextButton("Pedir ticket", icon=ft.Icons.OPEN_IN_NEW,
                              on_click=lambda e: servicios.abrir_url(page, URL_TICKET)),
            ], spacing=8),
            self.txt_ticket,
            self.txt_comunas,
            self.estado,
            ft.Divider(height=8),
            ft.Row([titulo("Qué buscar", ft.Icons.FILTER_ALT_OUTLINED), ft.Container(expand=True),
                    self.txt_origen_filtro,
                    ft.TextButton("Volver a las de por defecto", icon=ft.Icons.RESTORE,
                                  on_click=lambda e: self._restaurar_filtro())],
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Text("Se revisa el nombre de cada licitación y Compra Ágil. Entra si tiene alguna palabra del "
                    "rubro y ninguna de las excluidas. Sin tildes ni mayúsculas: “cañería” = “CANERIA”.",
                    size=12, color=ft.Colors.ON_SURFACE_VARIANT),
            ft.Row([self.txt_palabras, self.txt_excluir, self.txt_excluir_siempre], spacing=12,
                   vertical_alignment=ft.CrossAxisAlignment.START),
            self.txt_prueba,
            self.txt_resultado_prueba,
            ft.Text("Se guarda en esta computadora y se mantiene al actualizar el programa.", size=12,
                    color=ft.Colors.ON_SURFACE_VARIANT, italic=True),
        ], spacing=12, tight=True, width=ANCHO, height=640, scroll=ft.ScrollMode.AUTO)
        self.actions = [
            self.btn_probar,
            ft.TextButton("Cancelar", on_click=lambda e: cerrar_dialogo(page, self)),
            ft.FilledButton("Guardar", icon=ft.Icons.SAVE, on_click=lambda e: self.guardar()),
        ]

    @staticmethod
    def _lista(titulo, valor, ayuda):
        return ft.TextField(label=titulo, value=valor, multiline=True, min_lines=ALTO_LISTA, max_lines=ALTO_LISTA,
                            text_size=13, expand=True, helper=ayuda, helper_max_lines=3,
                            border=ft.OutlineInputBorder(border_radius=RADIO_BOTON))

    def filtro_editado(self) -> Filtro:
        return Filtro.desde_textos(self.txt_palabras.value, self.txt_excluir.value, self.txt_excluir_siempre.value)

    def _probar_filtro(self):
        texto = (self.txt_prueba.value or "").strip()
        if not texto:
            self.txt_resultado_prueba.value = ""
        else:
            entra, motivo = self.filtro_editado().explicar(texto)
            self.txt_resultado_prueba.value = ("✓ " if entra else "✗ ") + motivo
            self.txt_resultado_prueba.color = OK if entra else MAL
        if en_pagina(self.txt_resultado_prueba):
            self.txt_resultado_prueba.update()

    def _restaurar_filtro(self):
        textos = Filtro().a_textos()
        for campo, clave in ((self.txt_palabras, "palabras"), (self.txt_excluir, "excluir"),
                             (self.txt_excluir_siempre, "excluir_siempre")):
            campo.value = textos[clave]
            if en_pagina(campo):
                campo.update()
        self.txt_origen_filtro.value = "Listas por defecto (sin guardar)"
        if en_pagina(self.txt_origen_filtro):
            self.txt_origen_filtro.update()
        self._probar_filtro()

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
        filtro = self.filtro_editado()
        if not filtro.palabras:
            self._avisar("La lista de palabras del rubro no puede quedar vacía.", MAL)
            return
        try:
            revision.guardar_config(ticket, self.txt_comunas.value or "")
            # Igual a las de por defecto → no se guarda copia, así toma las mejoras de futuras versiones.
            revision.guardar_filtro(None if filtro.a_textos() == Filtro().a_textos() else filtro)
        except Exception as e:  # noqa: BLE001
            self._avisar(f"No se pudo guardar: {e}", MAL)
            return
        cerrar_dialogo(self._page, self)
        abrir_unico(self._page, ft.SnackBar(ft.Text("Configuración de Mercado Público guardada")))
        if self.al_guardar:
            self.al_guardar()


def abrir(page, al_guardar=None, motivo: str = ""):
    abrir_dialogo(page, DialogoConfigMP(page, al_guardar, motivo))
