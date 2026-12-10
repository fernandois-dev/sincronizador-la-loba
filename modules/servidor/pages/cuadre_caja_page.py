"""
Pantalla "Caja · Cuadre de caja": resumen del día de la planilla de caja comparado con Odoo.

Planilla (Google Sheets, pestaña dd-mm-aa): total general, Ferretería y Frenos, cantidad de
ventas, Klap por empresa (monto y cantidad, para comparar con el portal de Klap), efectivo
(una sola caja) y transferencias. Odoo: total y cantidad de órdenes de venta del día; todavía
no separa Ferretería de Frenos, así que se compara contra el total general.
"""
import asyncio
import datetime

import flet as ft

from components.custom_buttons import boton_cargar_datos
from logger_config import get_logger
from modules.caja import planilla
from modules.servidor.odoo import OdooService
from utilities.flet_compat import PaginaFija, en_pagina, tarea_async

logger = get_logger(__name__)

ANCHO_TARJETA = 230
VERDE = ft.Colors.GREEN_700
ROJO = ft.Colors.RED_700
ACENTO_PLANILLA = ft.Colors.BLUE_700
ACENTO_KLAP = ft.Colors.DEEP_ORANGE_700
ACENTO_ODOO = ft.Colors.PURPLE_700


def pesos(valor) -> str:
    """15000 → "$15.000"; -2500 → "-$2.500"."""
    valor = round(valor or 0)
    texto = f"${abs(valor):,.0f}".replace(",", ".")
    return f"-{texto}" if valor < 0 else texto


def cantidad(valor) -> str:
    return f"{int(valor or 0):,}".replace(",", ".")


def _ventas(n) -> str:
    return "1 venta" if n == 1 else f"{cantidad(n)} ventas"


def tarjeta(titulo, valor, detalle="", icono=ft.Icons.PAID, acento=ACENTO_PLANILLA, color_valor=None):
    return ft.Container(
        width=ANCHO_TARJETA,
        padding=ft.Padding.symmetric(horizontal=14, vertical=12),
        border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
        border_radius=10,
        bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
        content=ft.Column(
            spacing=4,
            controls=[
                ft.Row([ft.Icon(icono, size=16, color=acento),
                        ft.Text(titulo, size=12, weight=ft.FontWeight.W_600, color=acento)], spacing=6),
                ft.Text(valor, size=22, weight=ft.FontWeight.BOLD, color=color_valor or ft.Colors.ON_SURFACE),
                ft.Text(detalle, size=11, color=ft.Colors.ON_SURFACE_VARIANT),
            ],
        ),
    )


def _diferencia(titulo, valor, es_monto=True, detalle=""):
    texto = pesos(valor) if es_monto else (f"+{cantidad(valor)}" if valor > 0 else cantidad(valor))
    ok = round(valor or 0) == 0
    return tarjeta(titulo, texto, detalle or ("Cuadra" if ok else "No cuadra"),
                   icono=ft.Icons.CHECK_CIRCLE if ok else ft.Icons.ERROR,
                   acento=VERDE if ok else ROJO, color_valor=VERDE if ok else ROJO)


def _contra_cierre(calculado, anotado, que):
    """Texto de detalle: lo anotado en el cuadro CIERRE DE CAJA y la diferencia."""
    if anotado is None:
        return f"{que}: sin anotar"
    dif = anotado - calculado
    return f"{que}: {pesos(anotado)}" + ("" if round(dif) == 0 else f" (dif. {pesos(dif)})")


def seccion(titulo, controles, nota=None):
    return ft.Column(
        spacing=8,
        controls=[
            ft.Text(titulo, size=15, weight=ft.FontWeight.BOLD),
            *([ft.Text(nota, size=11, italic=True, color=ft.Colors.ON_SURFACE_VARIANT)] if nota else []),
            ft.Row(controles, wrap=True, spacing=12, run_spacing=12),
        ],
    )


def mensaje(texto, color=ft.Colors.ON_SURFACE_VARIANT, icono=ft.Icons.INFO_OUTLINE):
    return ft.Row([ft.Icon(icono, size=18, color=color), ft.Text(texto, size=12, color=color)], spacing=8)


class CuadreCajaPage(PaginaFija, ft.Column):
    titulo = "Cuadre de caja"

    def __init__(self, page: ft.Page, params={}):
        super().__init__()
        self.page = page
        self.expand = True
        self.scroll = ft.ScrollMode.AUTO
        self.spacing = 16
        self.fecha = datetime.date.today()

        self.txt_fecha = ft.TextField(value=self.fecha.strftime("%d/%m/%Y"), label="Día", width=130, height=38,
                                      text_size=13, read_only=True)
        self.date_picker = ft.DatePicker(
            first_date=datetime.datetime(2025, 1, 1),
            last_date=datetime.datetime(datetime.date.today().year + 1, 12, 31),
            on_change=self.cambiar_fecha,
        )
        self.page.overlay.append(self.date_picker)
        self.txt_estado = ft.Text("", size=11, color=ft.Colors.ON_SURFACE_VARIANT)
        self.progreso = ft.ProgressBar(visible=False)
        self.contenido = ft.Column(spacing=20)

        self.controls = [
            ft.Row([
                self.txt_fecha,
                ft.IconButton(ft.Icons.DATE_RANGE, tooltip="Elegir el día", on_click=self.abrir_calendario),
                boton_cargar_datos(lambda e: self.cargar(), text="Actualizar",
                                   tooltip="Vuelve a leer la planilla de caja y Odoo (F5)"),
                self.txt_estado,
            ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            self.progreso,
            self.contenido,
        ]

    def did_mount(self):
        self.cargar()

    def atajos(self):
        return {"f5": self.cargar}

    # ── fecha ──
    def abrir_calendario(self, e=None):
        self.date_picker.value = self.fecha
        self.date_picker.open = True
        self.page.update()

    def cambiar_fecha(self, e):
        if not e.control.value:
            return
        self.fecha = e.control.value.date() if isinstance(e.control.value, datetime.datetime) else e.control.value
        self.txt_fecha.value = self.fecha.strftime("%d/%m/%Y")
        self.cargar()

    # ── carga ──
    @tarea_async
    async def cargar(self):
        fecha = self.fecha
        self.progreso.visible = True
        self.txt_estado.value = f"Leyendo la pestaña {planilla.nombre_hoja(fecha)} y Odoo..."
        self.page.update()
        resultado_planilla, resultado_odoo = await asyncio.gather(
            asyncio.to_thread(planilla.leer_dia, fecha),
            asyncio.to_thread(OdooService.get_ventas_dia, fecha),
            return_exceptions=True,
        )
        if fecha != self.fecha:      # cambiaron el día mientras cargaba
            return
        for nombre, resultado in (("planilla de caja", resultado_planilla), ("Odoo", resultado_odoo)):
            if isinstance(resultado, Exception) and not isinstance(resultado, planilla.HojaNoEncontrada):
                logger.warning("Cuadre de caja: no se pudo leer %s", nombre, exc_info=resultado)
        self.contenido.controls = self.construir(resultado_planilla, resultado_odoo)
        self.progreso.visible = False
        self.txt_estado.value = f"Pestaña {planilla.nombre_hoja(fecha)} · actualizado a las " \
                                f"{datetime.datetime.now().strftime('%H:%M')}"
        if en_pagina(self):
            self.page.update()

    # ── pantalla ──
    def construir(self, res, odoo):
        secciones = []
        hay_planilla = isinstance(res, planilla.ResumenPlanilla)
        hay_odoo = isinstance(odoo, dict)

        if hay_planilla:
            secciones.append(seccion("Planilla de caja", [
                tarjeta("Total general", pesos(res.total), _ventas(res.ventas), ft.Icons.SUMMARIZE),
                tarjeta("Ferretería", pesos(res.ferreteria.total), _ventas(res.ferreteria.ventas),
                        ft.Icons.HARDWARE),
                tarjeta("Frenos", pesos(res.frenos.total), _ventas(res.frenos.ventas), ft.Icons.TIRE_REPAIR),
                tarjeta("Cantidad de ventas", cantidad(res.ventas),
                        f"Ferretería {cantidad(res.ferreteria.ventas)} · Frenos {cantidad(res.frenos.ventas)}",
                        ft.Icons.RECEIPT_LONG),
            ]))
            secciones.append(seccion("Medios de pago", [
                tarjeta("Klap Ferretería", pesos(res.ferreteria.klap),
                        f"{_ventas(res.ferreteria.ventas_klap)} · "
                        + _contra_cierre(res.ferreteria.klap, res.cierre_klap_ferreteria, "cierre"),
                        ft.Icons.CREDIT_CARD, ACENTO_KLAP),
                tarjeta("Klap Frenos", pesos(res.frenos.klap),
                        f"{_ventas(res.frenos.ventas_klap)} · "
                        + _contra_cierre(res.frenos.klap, res.cierre_klap_frenos, "cierre"),
                        ft.Icons.CREDIT_CARD, ACENTO_KLAP),
                tarjeta("Efectivo", pesos(res.efectivo), _contra_cierre(res.efectivo, res.efectivo_contado,
                                                                         "contado"),
                        ft.Icons.PAYMENTS, ACENTO_KLAP),
                tarjeta("Transferencia", pesos(res.transferencia), "Ferretería y Frenos",
                        ft.Icons.ACCOUNT_BALANCE, ACENTO_KLAP),
            ], nota="Klap por empresa (cada una tiene su máquina) para comparar con el portal de Klap. "
                    "El efectivo va junto: hay una sola caja."))
            avisos = []
            for clave in planilla.EMPRESAS:
                dif = res.empresa(clave).diferencia
                if round(dif):
                    avisos.append(mensaje(
                        f"{planilla.NOMBRES[clave]}: los medios de pago no suman el total del día "
                        f"(diferencia {pesos(dif)}). Revisa las filas en rojo de la planilla.",
                        ROJO, ft.Icons.WARNING_AMBER))
            if res.avisos:
                avisos.append(mensaje(
                    f"Montos que no son números (se contaron como 0): {', '.join(res.avisos[:12])}"
                    + ("..." if len(res.avisos) > 12 else ""), ft.Colors.AMBER_800, ft.Icons.WARNING_AMBER))
            secciones.extend(avisos)
        elif isinstance(res, planilla.HojaNoEncontrada):
            secciones.append(mensaje(str(res), ft.Colors.AMBER_800, ft.Icons.EVENT_BUSY))
        else:
            secciones.append(mensaje(f"No se pudo leer la planilla de caja: {res}", ROJO, ft.Icons.ERROR_OUTLINE))

        if hay_odoo:
            tarjetas_odoo = [
                tarjeta("Total Odoo", pesos(odoo["total"]), _ventas(odoo["ventas"]), ft.Icons.STORE, ACENTO_ODOO),
                tarjeta("Cantidad de ventas Odoo", cantidad(odoo["ventas"]), "Órdenes de venta confirmadas",
                        ft.Icons.RECEIPT_LONG, ACENTO_ODOO),
            ]
            if hay_planilla:
                tarjetas_odoo += [
                    _diferencia("Diferencia total", res.total - odoo["total"],
                                detalle=None if round(res.total - odoo["total"]) else "Planilla y Odoo cuadran"),
                    _diferencia("Diferencia en cantidad", res.ventas - odoo["ventas"], es_monto=False,
                                detalle=None if res.ventas == odoo["ventas"] else
                                ("La planilla tiene más ventas" if res.ventas > odoo["ventas"]
                                 else "Odoo tiene más ventas")),
                ]
            secciones.append(seccion("Odoo", tarjetas_odoo,
                                     nota="Odoo todavía no separa Ferretería de Frenos: se compara contra el "
                                          "total general de la planilla. Diferencia = planilla − Odoo."))
        else:
            secciones.append(seccion("Odoo", [mensaje(f"No se pudo consultar Odoo: {odoo}", ROJO,
                                                      ft.Icons.ERROR_OUTLINE)]))
        return secciones
