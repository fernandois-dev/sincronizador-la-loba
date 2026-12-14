"""
Página "Oportunidades" de Mercado Público: licitaciones y Compras Ágiles que calzan con
productos de ferretería en la zona de despacho (Talca y alrededores por defecto).

"Revisar ahora" (F5) consulta las APIs de ChileCompra y agrega las nuevas; las ya
conocidas no se vuelven a consultar. El seguimiento (nueva / vista / postular /
descartada) es solo local: la API no permite postular, eso se hace en mercadopublico.cl.
"""
import asyncio
import json
from datetime import datetime, timedelta

import flet as ft

from components.custom_buttons import boton_cargar_datos
from components.loading import Loading
from logger_config import get_logger
from modules.mercado_publico import presupuesto as pres
from modules.mercado_publico import revision
from modules.servidor.components import config_mp, presupuesto_mp
from modules.servidor.models import OportunidadMP
from pages.generic_page import GenericPage
from utilities import pendientes, servicios
from utilities.conditions import Conditions
from utilities.flet_compat import abrir_unico, abrir_dialogo, cerrar_dialogo, en_pagina, tarea_async

logger = get_logger(__name__)

_COLOR_SEGUIMIENTO = {
    OportunidadMP.SEGUIMIENTO_NUEVA: ft.Colors.AMBER_100,
    OportunidadMP.SEGUIMIENTO_POSTULAR: ft.Colors.GREEN_100,
    OportunidadMP.SEGUIMIENTO_DESCARTADA: ft.Colors.BLUE_GREY_100,
}
_COLOR_TIPO = {revision.LICITACION: ft.Colors.INDIGO_50, revision.COMPRA_AGIL: ft.Colors.TEAL_50}
_OCULTAS = (OportunidadMP.SEGUIMIENTO_DESCARTADA, OportunidadMP.SEGUIMIENTO_FUERA)


def _cierre(obj):
    """Rojo si cierra en menos de 48 horas."""
    if obj.fecha_cierre and obj.fecha_cierre - datetime.now() < timedelta(hours=48):
        return {"bgcolor": ft.Colors.RED_100}
    return {}


def vigentes():
    """Oportunidades abiertas que no fueron descartadas ni quedaron fuera de zona."""
    from django.db.models import Q
    return OportunidadMP.objects.exclude(seguimiento__in=_OCULTAS).filter(
        Q(fecha_cierre__isnull=True) | Q(fecha_cierre__gte=datetime.now()))


class MercadoPublicoPage(GenericPage):
    def __init__(self, page: ft.Page, params={}, _model=OportunidadMP):
        super().__init__(page=page, params=params, _model=_model)
        self.titulo = "Oportunidades Mercado Público"
        self.ver_todas = False
        self.custom_queryset = self.get_queryset()
        self.custom_buttons = self.build_custom_buttons()
        self.display_btn_edit = False
        self.display_btn_delete = False
        self.display_btn_new = False
        self.display_btn_desactivar = False
        self.loading = Loading(self.page, open=False)
        self.conditions = Conditions(
            fields_order=["seguimiento", "fuente", "codigo", "fecha_cierre", "entrega", "nombre", "organismo", "comuna",
                          "monto", "coincidencias", "productos", "primera_vez"],
            fields_conditions_display={
                "seguimiento": lambda obj: {"bgcolor": _COLOR_SEGUIMIENTO.get(obj.seguimiento,
                                                                              ft.Colors.TRANSPARENT)},
                "fuente": lambda obj: {"bgcolor": _COLOR_TIPO.get(obj.fuente, ft.Colors.TRANSPARENT)},
                "fecha_cierre": _cierre,
                "comuna": lambda obj: {"bgcolor": ft.Colors.AMBER_50} if obj.comuna.startswith("¿") else {},
            },
        )
        self.custom_actions = self.build_custom_actions()
        self.page.update()
        self.build_page()

    # ── consultas ──
    def get_queryset(self):
        if self.ver_todas:
            return OportunidadMP.objects.exclude(seguimiento=OportunidadMP.SEGUIMIENTO_FUERA)
        return vigentes()

    def update_filtered_view(self):
        self.table.clear_cache()
        self.set_custom_queryset(self.get_queryset())

    # ── botones y acciones ──
    def build_custom_buttons(self):
        self.switch_todas = ft.Switch(
            label="Solo activas",
            value=not self.ver_todas,
            on_change=lambda e: self.toggle_todas(),
            label_position=ft.LabelPosition.LEFT,
            tooltip="Encendido: oculta las que ya cerraron y las descartadas",
        )
        return [
            boton_cargar_datos(lambda e: self.revisar_ahora(), text="Revisar ahora",
                               tooltip="Busca licitaciones y Compras Ágiles nuevas en Mercado Público (F5)"),
            self.switch_todas,
            ft.IconButton(ft.Icons.SETTINGS, tooltip="Configurar Mercado Público (ticket y comunas)",
                          on_click=lambda e: config_mp.abrir(self.page)),
        ]

    def build_custom_actions(self):
        return [
            {"text": "Armar presupuesto", "icon": ft.Icons.REQUEST_QUOTE,
             "function": lambda seleccion: self.armar_presupuesto(seleccion)},
            {"text": "Ver detalle", "icon": ft.Icons.PREVIEW,
             "function": lambda seleccion: self.ver_detalle(seleccion)},
            {"text": "Abrir en Mercado Público", "icon": ft.Icons.OPEN_IN_NEW,
             "function": lambda seleccion: self.abrir_ficha(seleccion)},
            {"text": "Copiar código", "icon": ft.Icons.CONTENT_COPY,
             "function": lambda seleccion: servicios.copiar(
                 self.page, "\n".join(o.codigo for o in seleccion), f"{len(seleccion)} código(s) copiado(s)")},
            {"text": "Marcar: postular", "icon": ft.Icons.THUMB_UP_ALT_OUTLINED,
             "function": lambda seleccion: self.marcar(seleccion, OportunidadMP.SEGUIMIENTO_POSTULAR)},
            {"text": "Marcar: vista", "icon": ft.Icons.VISIBILITY_OUTLINED,
             "function": lambda seleccion: self.marcar(seleccion, OportunidadMP.SEGUIMIENTO_VISTA)},
            {"text": "Descartar", "icon": ft.Icons.DO_NOT_DISTURB_ON_OUTLINED,
             "function": lambda seleccion: self.marcar(seleccion, OportunidadMP.SEGUIMIENTO_DESCARTADA)},
        ]

    def atajos(self):
        return {**super().atajos(), "f5": self.revisar_ahora}

    def toggle_todas(self):
        self.ver_todas = not self.ver_todas
        self.update_filtered_view()

    # ── revisión ──
    @tarea_async
    async def revisar_ahora(self):
        try:
            config = revision.leer_config()
        except revision.ConfigMPError:
            # Sin ticket (p. ej. programa recién actualizado en otra computadora): se pide aquí mismo.
            config_mp.abrir(self.page, al_guardar=lambda: self.revisar_ahora(),
                            motivo="Para revisar Mercado Público falta el ticket de la API en esta computadora.")
            return
        except ValueError as e:
            abrir_unico(self.page, ft.SnackBar(ft.Text(f"Revisa la configuración de Mercado Público: {e}"),
                                               bgcolor=ft.Colors.ERROR, duration=10000))
            config_mp.abrir(self.page)
            return
        self.cancel_selection()
        zona = ", ".join(c.title() for c in config.comunas[:3]) + (" y alrededores" if len(config.comunas) > 3
                                                                    else "") if config.comunas else "todo Chile"
        inicio = datetime.now()
        self.loading.show(f"Revisando Mercado Público ({zona})...")

        async def mostrar(texto):
            segundos = int((datetime.now() - inicio).total_seconds())
            self.loading.txt_message.value = f"{texto}\n{segundos // 60}:{segundos % 60:02d} min"
            if en_pagina(self.loading.txt_message):
                self.loading.txt_message.update()

        def progreso(texto):            # se llama desde el hilo de la revisión
            self.page.run_task(mostrar, texto)

        try:
            resumen = await asyncio.to_thread(revision.revisar, config, progreso=progreso)
        except Exception as e:  # noqa: BLE001
            logger.error("Error al revisar Mercado Público.", exc_info=True)
            self.loading.hide()
            abrir_unico(self.page, ft.SnackBar(ft.Text(f"Error: {e}"), bgcolor=ft.Colors.ERROR))
            return
        self.loading.hide()
        self.update_filtered_view()
        pendientes.refrescar(self.page)
        abrir_unico(self.page, ft.SnackBar(
            ft.Text(resumen.texto()), duration=10000,
            bgcolor=ft.Colors.ERROR if resumen.errores and not resumen.total else None))

    # ── presupuesto ──
    def armar_presupuesto(self, seleccion):
        """Abre el presupuesto guardado; si no hay, lo arma (búsqueda + IA + Odoo)."""
        if not seleccion:
            return
        o = OportunidadMP.objects.get(id=seleccion[0].id)
        try:
            guardado = json.loads(o.presupuesto) if o.presupuesto else None
        except ValueError:
            guardado = None
        if guardado:
            self._abrir_presupuesto(o, guardado)
        else:
            self._armar(o)

    @tarea_async
    async def _armar(self, o):
        self.loading.show(f"Buscando en el catálogo los productos pedidos en {o.codigo}...")
        try:
            borrador = await asyncio.to_thread(pres.armar, o)
            o.presupuesto = json.dumps(borrador, ensure_ascii=False)
            await asyncio.to_thread(o.save, update_fields=["presupuesto"])
        except Exception as e:  # noqa: BLE001
            logger.error("Error al armar el presupuesto de %s.", o.codigo, exc_info=True)
            self.loading.hide()
            abrir_unico(self.page, ft.SnackBar(ft.Text(f"No se pudo armar el presupuesto: {e}"),
                                               bgcolor=ft.Colors.ERROR))
            return
        self.loading.hide()
        self._marcar_vistas([o])
        self._abrir_presupuesto(o, borrador)

    def _abrir_presupuesto(self, o, borrador):
        def guardar(p):
            o.presupuesto = json.dumps(p, ensure_ascii=False)
            o.save(update_fields=["presupuesto"])
            abrir_unico(self.page, ft.SnackBar(ft.Text(f"Presupuesto de {o.codigo} guardado")))

        presupuesto_mp.abrir(self.page, o, borrador, guardar, lambda: self._armar(o))

    # ── seguimiento ──
    def marcar(self, seleccion, seguimiento):
        ids = [o.id for o in seleccion]
        OportunidadMP.objects.filter(id__in=ids).update(seguimiento=seguimiento)
        self.cancel_selection()
        self.update_filtered_view()
        pendientes.refrescar(self.page)
        abrir_unico(self.page, ft.SnackBar(ft.Text(f"{len(ids)} oportunidad(es): {seguimiento}")))

    def abrir_ficha(self, seleccion, maximo=5):
        for o in seleccion[:maximo]:
            if o.url:
                servicios.abrir_url(self.page, o.url)
        self._marcar_vistas(seleccion[:maximo])

    def _marcar_vistas(self, seleccion):
        nuevas = [o.id for o in seleccion if o.seguimiento == OportunidadMP.SEGUIMIENTO_NUEVA]
        if nuevas:
            OportunidadMP.objects.filter(id__in=nuevas).update(seguimiento=OportunidadMP.SEGUIMIENTO_VISTA)
            self.update_filtered_view()
            pendientes.refrescar(self.page)

    # ── detalle ──
    def ver_detalle(self, seleccion):
        if not seleccion:
            return
        o = seleccion[0]
        monto = f"${o.monto:,.0f}".replace(",", ".") if o.monto else "sin monto informado"
        cierre = o.fecha_cierre.strftime("%d-%m-%Y %H:%M") if o.fecha_cierre else "?"
        lineas = [p.strip() for p in (o.productos or "").split(";") if p.strip()]
        try:
            datos = json.loads(o.datos) if o.datos else {}
        except ValueError:
            datos = {}
        plazo, direccion = revision.entrega(o.fuente, datos)
        if o.fuente == revision.LICITACION:
            plazo = (plazo + " (el plazo de entrega está en las bases, en los adjuntos de la ficha)").strip()

        def fila(etiqueta, valor):
            return ft.Row([ft.Text(etiqueta, weight=ft.FontWeight.BOLD, width=110),
                           ft.Text(valor or "-", selectable=True, expand=True)])

        contenido = ft.Column(
            [
                ft.Text(o.nombre, size=16, weight=ft.FontWeight.BOLD, selectable=True),
                fila("Tipo", revision.NOMBRE_FUENTE.get(o.fuente, o.fuente)),
                fila("Código", o.codigo),
                fila("Organismo", o.organismo),
                fila("Comuna", o.comuna or o.region),
                fila("Monto", monto),
                fila("Cierre", cierre),
                fila("Entrega", plazo),
                fila("Dirección", direccion),
                fila("Palabras", o.coincidencias),
                ft.Divider(),
                ft.Text(f"Productos pedidos ({len(lineas)})", weight=ft.FontWeight.BOLD),
                *[ft.Text(f"• {linea}", selectable=True, size=13) for linea in lineas],
                *([] if lineas else [ft.Text("La API no trajo el detalle de productos; revísalo en la ficha.",
                                             italic=True, size=13)]),
            ],
            tight=True, scroll=ft.ScrollMode.AUTO, width=640, height=480,
        )
        dialogo = ft.AlertDialog(
            title=ft.Text(f"{revision.NOMBRE_FUENTE.get(o.fuente, '')} · {o.codigo}"),
            content=contenido,
            actions=[
                ft.TextButton("Copiar productos", icon=ft.Icons.CONTENT_COPY,
                              on_click=lambda e: servicios.copiar(self.page, "\n".join(lineas) or o.nombre)),
                ft.TextButton("Abrir en Mercado Público", icon=ft.Icons.OPEN_IN_NEW,
                              on_click=lambda e: self.abrir_ficha([o])),
                ft.TextButton("Cerrar", on_click=lambda e: cerrar_dialogo(self.page, dialogo)),
            ],
        )
        abrir_dialogo(self.page, dialogo)
        self._marcar_vistas([o])
