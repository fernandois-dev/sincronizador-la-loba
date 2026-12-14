"""
Pantalla "Caja · Cuadre de caja": compara la planilla de caja del día con Odoo.

Lo principal es la comparación: Planilla y Odoo muestran lo mismo (total y número de ventas)
y abajo va la diferencia (planilla − Odoo). El detalle de la planilla (Ferretería, Frenos,
efectivo, transferencia y Klap por empresa) queda plegado bajo "Ver detalle". Odoo todavía no separa
Ferretería de Frenos; cuando lo haga, se compara también por empresa.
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

ANCHO_RECUADRO = 330
ESPACIO = 12
VERDE = ft.Colors.GREEN_700
ROJO = ft.Colors.RED_700
ACENTO_PLANILLA = ft.Colors.BLUE_700
ACENTO_ODOO = ft.Colors.PURPLE_700
GRIS = ft.Colors.ON_SURFACE_VARIANT


def pesos(valor) -> str:
    """15000 → "$15.000"; -2500 → "-$2.500"."""
    valor = round(valor or 0)
    texto = f"${abs(valor):,.0f}".replace(",", ".")
    return f"-{texto}" if valor < 0 else texto


def cantidad(valor) -> str:
    return f"{int(valor or 0):,}".replace(",", ".")


def ventas(n) -> str:
    return "1 venta" if n == 1 else f"{cantidad(n)} ventas"


def _con_signo(n) -> str:
    return f"+{cantidad(n)}" if n > 0 else cantidad(n)


def _contra_cierre(calculado, anotado, que):
    """Lo anotado en el cuadro CIERRE DE CAJA y la diferencia, o "sin anotar"."""
    if anotado is None:
        return f"{que}: sin anotar"
    dif = anotado - calculado
    return f"{que}: {pesos(anotado)}" + ("" if round(dif) == 0 else f" (dif. {pesos(dif)})")


def mensaje(texto, color=GRIS, icono=ft.Icons.INFO_OUTLINE):
    return ft.Row([ft.Icon(icono, size=18, color=color),
                   ft.Text(texto, size=12, color=color, expand=True)], spacing=8)


def recuadro(contenido, ancho=ANCHO_RECUADRO, borde=ft.Colors.OUTLINE_VARIANT):
    return ft.Container(
        width=ancho,
        padding=ft.Padding.symmetric(horizontal=16, vertical=14),
        border=ft.Border.all(1, borde),
        border_radius=10,
        bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
        content=contenido,
    )


def titulo_recuadro(texto, icono, acento):
    return ft.Row([ft.Icon(icono, size=18, color=acento),
                   ft.Text(texto, size=14, weight=ft.FontWeight.BOLD, color=acento)], spacing=6)


def total_y_ventas(total, n_ventas):
    return [ft.Text(pesos(total), size=28, weight=ft.FontWeight.BOLD),
            ft.Text(ventas(n_ventas), size=12, color=GRIS)]


def linea_detalle(etiqueta, monto, pie):
    """Una línea del detalle: etiqueta y monto, con el número de ventas en pequeño."""
    return ft.Column(spacing=0, controls=[
        ft.Row([ft.Text(etiqueta, size=13), ft.Text(pesos(monto), size=13, weight=ft.FontWeight.W_600)],
               alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        ft.Text(pie, size=11, color=GRIS),
    ])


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
        hay_planilla = isinstance(res, planilla.ResumenPlanilla)
        hay_odoo = isinstance(odoo, dict)

        # Planilla de caja
        cuerpo = [titulo_recuadro("Planilla de caja", ft.Icons.TABLE_CHART, ACENTO_PLANILLA)]
        if hay_planilla:
            fer, fre = res.ferreteria, res.frenos
            self.detalle = ft.Column(spacing=8, visible=False, controls=[
                ft.Divider(height=8),
                linea_detalle("Ferretería", fer.total, ventas(fer.ventas)),
                linea_detalle("Frenos", fre.total, ventas(fre.ventas)),
                linea_detalle("Efectivo", res.efectivo, _contra_cierre(res.efectivo, res.efectivo_contado,
                                                                        "contado")),
                linea_detalle("Transferencia", res.transferencia,
                              ventas(fer.ventas_transferencia + fre.ventas_transferencia)),
                linea_detalle("Klap Ferretería", fer.klap,
                              f"{ventas(fer.ventas_klap)} · "
                              + _contra_cierre(fer.klap, res.cierre_klap_ferreteria, "cierre")),
                linea_detalle("Klap Frenos", fre.klap,
                              f"{ventas(fre.ventas_klap)} · "
                              + _contra_cierre(fre.klap, res.cierre_klap_frenos, "cierre")),
            ])
            self.btn_detalle = ft.TextButton("Ver detalle", icon=ft.Icons.EXPAND_MORE,
                                             on_click=self.alternar_detalle)
            cuerpo += total_y_ventas(res.total, res.ventas) + [self.btn_detalle, self.detalle]
        elif isinstance(res, planilla.HojaNoEncontrada):
            cuerpo.append(mensaje(str(res), ft.Colors.AMBER_800, ft.Icons.EVENT_BUSY))
        else:
            cuerpo.append(mensaje(f"No se pudo leer la planilla de caja: {res}", ROJO, ft.Icons.ERROR_OUTLINE))
        caja_planilla = recuadro(ft.Column(cuerpo, spacing=4))

        # Odoo
        cuerpo = [titulo_recuadro("Odoo", ft.Icons.STORE, ACENTO_ODOO)]
        if hay_odoo:
            cuerpo += total_y_ventas(odoo["total"], odoo["ventas"])
        else:
            cuerpo.append(mensaje(f"No se pudo consultar Odoo: {odoo}", ROJO, ft.Icons.ERROR_OUTLINE))
        caja_odoo = recuadro(ft.Column(cuerpo, spacing=4))

        controles = [ft.Row([caja_planilla, caja_odoo], spacing=ESPACIO, wrap=True, run_spacing=ESPACIO,
                            vertical_alignment=ft.CrossAxisAlignment.START)]

        # Diferencia
        if hay_planilla and hay_odoo:
            dif_total = res.total - odoo["total"]
            dif_ventas = res.ventas - odoo["ventas"]
            cuadra = round(dif_total) == 0 and dif_ventas == 0
            color = VERDE if cuadra else ROJO
            if cuadra:
                explicacion = "La planilla y Odoo cuadran."
            elif dif_ventas > 0:
                explicacion = f"La planilla tiene {ventas(dif_ventas)} más que Odoo (¿cobradas sin pasar por Odoo?)."
            elif dif_ventas < 0:
                explicacion = f"Odoo tiene {ventas(-dif_ventas)} más que la planilla (¿ventas sin anotar?)."
            else:
                explicacion = "Mismo número de ventas, pero los totales no coinciden."
            controles.append(recuadro(ft.Column(spacing=4, controls=[
                titulo_recuadro("Diferencia (planilla − Odoo)",
                                ft.Icons.CHECK_CIRCLE if cuadra else ft.Icons.ERROR, color),
                ft.Row([
                    ft.Column(spacing=0, controls=[ft.Text("Total", size=12, color=GRIS),
                                                   ft.Text(pesos(dif_total), size=24, weight=ft.FontWeight.BOLD,
                                                           color=VERDE if round(dif_total) == 0 else ROJO)]),
                    ft.Column(spacing=0, controls=[ft.Text("Número de ventas", size=12, color=GRIS),
                                                   ft.Text(_con_signo(dif_ventas), size=24,
                                                           weight=ft.FontWeight.BOLD,
                                                           color=VERDE if dif_ventas == 0 else ROJO)]),
                ], spacing=48),
                ft.Text(explicacion, size=12, color=color),
            ]), ancho=ANCHO_RECUADRO * 2 + ESPACIO, borde=color))
            controles.append(ft.Text("Odoo todavía no separa Ferretería de Frenos: por ahora se compara el total "
                                     "del día.", size=11, italic=True, color=GRIS))

        # Avisos de la planilla
        if hay_planilla:
            for clave in planilla.EMPRESAS:
                dif = res.empresa(clave).diferencia
                if round(dif):
                    controles.append(mensaje(
                        f"{planilla.NOMBRES[clave]}: los medios de pago no suman el total del día "
                        f"(diferencia {pesos(dif)}). Revisa las filas en rojo de la planilla.",
                        ROJO, ft.Icons.WARNING_AMBER))
            if res.avisos:
                controles.append(mensaje(
                    f"Montos que no son números (se contaron como 0): {', '.join(res.avisos[:12])}"
                    + ("..." if len(res.avisos) > 12 else ""), ft.Colors.AMBER_800, ft.Icons.WARNING_AMBER))
        return controles

    def alternar_detalle(self, e=None):
        self.detalle.visible = not self.detalle.visible
        self.btn_detalle.content = "Ocultar detalle" if self.detalle.visible else "Ver detalle"
        self.btn_detalle.icon = ft.Icons.EXPAND_LESS if self.detalle.visible else ft.Icons.EXPAND_MORE
        self.page.update()
