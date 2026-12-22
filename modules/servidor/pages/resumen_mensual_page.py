"""
Pantalla "Caja · Resumen mensual": cómo cuadró la caja cada día del mes.

Dos vistas de lo mismo:
- Calendario: un cuadro por día, con color según la regla de modules/caja/estado_dia.py (azul
  cuadrado, rojo con diferencia, ámbar si falta un dato, gris sin pestaña), lo vendido en corto
  (1,3 M), la diferencia más grande (−30 K) y las letras de los controles: T planilla vs Odoo y
  E efectivo contado.
- Tabla: una fila por día con los montos y una fila de totales.

Arriba, los totales del mes. Al hacer clic en un día se abre su cuadre (Caja → Cuadre de caja),
con un botón para volver al mes. Todo el mes se lee con una consulta a Google y unas pocas a Odoo.
"""
import asyncio
import calendar
import datetime

import flet as ft

from components.custom_buttons import boton_cargar_datos
from logger_config import get_logger
from modules.caja import estado_dia, planilla
from modules.servidor.odoo import OdooService
from modules.servidor.pages.cuadre_caja_page import GRIS, ROJO, pesos
from utilities.flet_compat import PaginaFija, tarea_async

logger = get_logger(__name__)

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre")
DIAS_SEMANA = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")

# estado → (fondo, borde, texto)
COLORES = {
    estado_dia.CUADRADO: (ft.Colors.BLUE_50, ft.Colors.BLUE_600, "Cuadrado"),
    estado_dia.DIFERENCIA: (ft.Colors.RED_50, ft.Colors.RED_600, "Con diferencia"),
    estado_dia.INCOMPLETO: (ft.Colors.AMBER_50, ft.Colors.AMBER_700, "Falta un dato"),
    estado_dia.SIN_DATOS: (ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE), ft.Colors.OUTLINE_VARIANT,
                           "Sin planilla"),
}
COLOR_CONTROL = {estado_dia.CUADRADO: ft.Colors.BLUE_700, estado_dia.DIFERENCIA: ft.Colors.RED_700,
                 estado_dia.INCOMPLETO: ft.Colors.AMBER_800}

ANCHO_DIA = 118
ALTO_DIA = 92


def corto(valor, signo=False) -> str:
    """1_300_000 → "1,3 M"; 30_000 → "30 K"; 500 → "500". Con `signo`, +/− adelante."""
    valor = round(valor or 0)
    a = abs(valor)
    if a >= 1_000_000:
        texto = f"{a / 1_000_000:.1f}".replace(".", ",").replace(",0", "") + " M"
    elif a >= 1_000:
        texto = f"{a / 1_000:.0f} K"
    else:
        texto = f"{a}"
    if valor < 0:
        return "−" + texto
    return ("+" + texto) if signo and valor > 0 else texto


def nombre_mes(anio, mes) -> str:
    return f"{MESES[mes - 1].capitalize()} {anio}"


class ResumenMensualPage(PaginaFija, ft.Column):
    titulo = "Resumen mensual de caja"

    def __init__(self, page: ft.Page, params={}):
        super().__init__()
        self.page = page
        self.expand = True
        self.scroll = ft.ScrollMode.AUTO
        self.spacing = 14
        hoy = datetime.date.today()
        self.anio, self.mes = hoy.year, hoy.month
        try:
            if params.get("mes"):
                self.anio, self.mes = (int(x) for x in str(params["mes"]).split("-")[:2])
        except ValueError:
            pass
        self.vista = params.get("vista") or "calendario"
        self.datos = {}            # {date: (ResumenPlanilla | None, ResumenOdoo | None, EstadoDia)}

        self.txt_mes = ft.Text(nombre_mes(self.anio, self.mes), size=18, weight=ft.FontWeight.W_600, width=180,
                               text_align=ft.TextAlign.CENTER)
        self.btn_siguiente = ft.IconButton(ft.Icons.CHEVRON_RIGHT, tooltip="Mes siguiente (Alt+→)",
                                           on_click=lambda e: self.mover_mes(1))
        self.selector = ft.SegmentedButton(
            selected=[self.vista], allow_empty_selection=False, allow_multiple_selection=False,
            segments=[ft.Segment(value="calendario", label=ft.Text("Calendario"), icon=ft.Icon(ft.Icons.CALENDAR_MONTH)),
                      ft.Segment(value="tabla", label=ft.Text("Tabla"), icon=ft.Icon(ft.Icons.TABLE_ROWS))],
            on_change=self.cambiar_vista,
        )
        self.txt_estado = ft.Text("", size=11, color=GRIS)
        self.progreso = ft.ProgressBar(visible=False)
        self.totales = ft.Row(wrap=True, spacing=10, run_spacing=10)
        self.contenido = ft.Column(spacing=10)
        self.controls = [
            ft.Row([
                ft.IconButton(ft.Icons.CHEVRON_LEFT, tooltip="Mes anterior (Alt+←)",
                              on_click=lambda e: self.mover_mes(-1)),
                self.txt_mes,
                self.btn_siguiente,
                self.selector,
                boton_cargar_datos(lambda e: self.cargar(), text="Actualizar",
                                   tooltip="Vuelve a leer la planilla de caja y Odoo (F5)"),
                self.txt_estado,
            ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER, wrap=True),
            self.progreso,
            self.totales,
            self.contenido,
        ]
        self._actualizar_flechas()

    def did_mount(self):
        self.cargar()

    def atajos(self):
        return {"f5": self.cargar, "alt+arrowleft": lambda: self.mover_mes(-1),
                "alt+arrowright": lambda: self.mover_mes(1)}

    # ── mes y vista ──
    def _actualizar_flechas(self):
        hoy = datetime.date.today()
        self.btn_siguiente.disabled = (self.anio, self.mes) >= (hoy.year, hoy.month)
        self.txt_mes.value = nombre_mes(self.anio, self.mes)

    def mover_mes(self, n):
        mes = self.mes + n
        anio = self.anio + (mes - 1) // 12
        mes = (mes - 1) % 12 + 1
        hoy = datetime.date.today()
        if (anio, mes) > (hoy.year, hoy.month):
            return
        self.anio, self.mes = anio, mes
        self._actualizar_flechas()
        self.cargar()

    def cambiar_vista(self, e=None):
        seleccion = list(self.selector.selected or [])
        self.vista = seleccion[0] if seleccion else "calendario"
        self.mostrar()

    # ── carga ──
    @tarea_async
    async def cargar(self):
        anio, mes = self.anio, self.mes
        primero = datetime.date(anio, mes, 1)
        ultimo = min(datetime.date(anio, mes, calendar.monthrange(anio, mes)[1]), datetime.date.today())
        self.progreso.visible = True
        self.txt_estado.value = f"Leyendo {nombre_mes(anio, mes).lower()} en la planilla y en Odoo..."
        self.page.update()
        resultado_planilla, resultado_odoo = await asyncio.gather(
            asyncio.to_thread(planilla.leer_mes, anio, mes),
            asyncio.to_thread(OdooService.get_caja_rango, primero, ultimo),
            return_exceptions=True,
        )
        if (anio, mes) != (self.anio, self.mes):       # cambiaron de mes mientras cargaba
            return
        avisos = []
        if isinstance(resultado_planilla, Exception):
            logger.error("Resumen mensual: no se pudo leer la planilla: %s", resultado_planilla)
            avisos.append(f"No se pudo leer la planilla de caja: {resultado_planilla}")
            resultado_planilla = {}
        if isinstance(resultado_odoo, Exception):
            logger.error("Resumen mensual: no se pudo leer Odoo: %s", resultado_odoo)
            avisos.append(f"No se pudo leer Odoo: {resultado_odoo}")
            resultado_odoo = {}
        tol = estado_dia.tolerancia()
        self.tolerancia = tol
        self.datos = {}
        for d in range(1, calendar.monthrange(anio, mes)[1] + 1):
            fecha = datetime.date(anio, mes, d)
            res, odoo = resultado_planilla.get(fecha), resultado_odoo.get(fecha)
            self.datos[fecha] = (res, odoo, estado_dia.evaluar(res, odoo, tol))
        self.avisos = avisos
        self.progreso.visible = False
        self.txt_estado.value = (f"Tolerancia {pesos(tol)} · actualizado a las "
                                 f"{datetime.datetime.now().strftime('%H:%M')}")
        self.mostrar()

    # ── dibujo ──
    def mostrar(self):
        self.totales.controls = self._totales()
        avisos = [ft.Row([ft.Icon(ft.Icons.ERROR_OUTLINE, color=ROJO, size=18),
                          ft.Text(a, color=ROJO, size=12, expand=True)]) for a in getattr(self, "avisos", [])]
        cuerpo = self._calendario() if self.vista == "calendario" else self._tabla()
        self.contenido.controls = avisos + [cuerpo, self._leyenda()]
        self.page.update()

    def _con_datos(self):
        return [(f, res, odoo, est) for f, (res, odoo, est) in sorted(self.datos.items()) if res is not None]

    def _totales(self):
        dias = self._con_datos()
        if not dias:
            return []
        vendido = sum(res.total for _, res, _, _ in dias)
        en_odoo = sum(odoo.total for _, _, odoo, _ in dias if odoo is not None)
        difs = [res.total - odoo.total for _, res, odoo, _ in dias if odoo is not None]
        efectivo = sum(res.efectivo for _, res, _, _ in dias)
        transf = sum(res.transferencia for _, res, _, _ in dias)
        klap_fer = sum(res.ferreteria.klap for _, res, _, _ in dias)
        klap_fre = sum(res.frenos.klap for _, res, _, _ in dias)
        dif_efectivo = [est.controles[1].diferencia for _, _, _, est in dias if est.controles[1].diferencia is not None]
        cuadrados = sum(1 for *_, est in dias if est.estado == estado_dia.CUADRADO)

        def tarjeta(titulo, valor, pie="", color=None):
            return ft.Container(
                width=165, padding=ft.Padding.symmetric(horizontal=12, vertical=8), border_radius=8,
                border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
                content=ft.Column([ft.Text(titulo, size=11, color=GRIS),
                                   ft.Text(valor, size=17, weight=ft.FontWeight.W_600, color=color),
                                   ft.Text(pie, size=10, color=GRIS)], spacing=1))

        neta = sum(difs)
        absoluta = sum(abs(d) for d in difs)
        return [
            tarjeta("Vendido (planilla)", pesos(vendido), f"{len(dias)} días con planilla"),
            tarjeta("En Odoo", pesos(en_odoo)),
            tarjeta("Planilla − Odoo", pesos(neta), f"suma de diferencias: {pesos(absoluta)}",
                    ROJO if round(absoluta) > 0 else None),
            tarjeta("Efectivo", pesos(efectivo),
                    f"faltante/sobrante contado: {pesos(sum(dif_efectivo))}" if dif_efectivo else "sin contado"),
            tarjeta("Transferencias", pesos(transf)),
            tarjeta("Klap Ferretería", pesos(klap_fer)),
            tarjeta("Klap Frenos", pesos(klap_fre)),
            tarjeta("Días cuadrados", f"{cuadrados} de {len(dias)}",
                    color=ft.Colors.BLUE_700 if cuadrados == len(dias) else None),
        ]

    def _leyenda(self):
        items = []
        for est in (estado_dia.CUADRADO, estado_dia.DIFERENCIA, estado_dia.INCOMPLETO, estado_dia.SIN_DATOS):
            fondo, borde, texto = COLORES[est]
            items.append(ft.Row([ft.Container(width=14, height=14, bgcolor=fondo, border=ft.Border.all(2, borde),
                                              border_radius=3), ft.Text(texto, size=11, color=GRIS)], spacing=4))
        items.append(ft.Text("T: planilla vs Odoo · E: efectivo contado · R: efectivo recibido", size=11, color=GRIS))
        return ft.Row(items, spacing=16)

    def _letras(self, est):
        letras = []
        for c in est.controles:
            estado = c.estado(self.tolerancia)
            letras.append(ft.Container(
                content=ft.Text(c.clave, size=10, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE),
                bgcolor=COLOR_CONTROL[estado], width=16, height=16, border_radius=8,
                alignment=ft.Alignment.CENTER,
                tooltip=f"{c.nombre}: " + ("falta un dato" if c.diferencia is None else pesos(c.diferencia))
                        + (f" ({c.detalle})" if c.detalle else "")))
        return ft.Row(letras, spacing=3)

    def _calendario(self):
        filas = [ft.Row([ft.Text(d, width=ANCHO_DIA, size=11, color=GRIS, text_align=ft.TextAlign.CENTER)
                         for d in DIAS_SEMANA], spacing=6)]
        hoy = datetime.date.today()
        for semana in calendar.Calendar(firstweekday=0).monthdatescalendar(self.anio, self.mes):
            celdas = []
            for fecha in semana:
                if fecha.month != self.mes:
                    celdas.append(ft.Container(width=ANCHO_DIA, height=ALTO_DIA))
                    continue
                res, odoo, est = self.datos.get(fecha, (None, None, estado_dia.EstadoDia(estado_dia.SIN_DATOS)))
                fondo, borde, _ = COLORES[est.estado]
                contenido = [ft.Row([ft.Text(str(fecha.day), size=12, weight=ft.FontWeight.W_600,
                                             color=GRIS if est.estado == estado_dia.SIN_DATOS else None),
                                     *([] if fecha != hoy else [ft.Text("hoy", size=10, color=GRIS)])],
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN)]
                if res is not None:
                    dif = est.diferencia_mayor
                    contenido += [
                        ft.Text(corto(est.vendido), size=18, weight=ft.FontWeight.BOLD),
                        ft.Row([self._letras(est),
                                ft.Text(corto(dif, signo=True) if est.estado == estado_dia.DIFERENCIA else "",
                                        size=12, weight=ft.FontWeight.W_600, color=ROJO)],
                               alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                    ]
                celdas.append(ft.Container(
                    width=ANCHO_DIA, height=ALTO_DIA, bgcolor=fondo, border=ft.Border.all(2, borde),
                    border_radius=8, padding=ft.Padding.symmetric(horizontal=8, vertical=6),
                    content=ft.Column(contenido, spacing=2),
                    on_click=(lambda e, f=fecha: self.abrir_dia(f)) if res is not None else None,
                    ink=res is not None,
                    tooltip=None if res is None else f"{fecha.strftime('%d-%m-%Y')} · {COLORES[est.estado][2]} · "
                                                     "clic para ver el cuadre del día"))
            filas.append(ft.Row(celdas, spacing=6))
        return ft.Column(filas, spacing=6)

    def _tabla(self):
        columnas = ["Día", "Planilla", "Odoo", "Dif.", "Ventas", "Efectivo", "Inicial", "Gastos", "Contado", "Dif. efectivo", "Recibido",
                    "Transf.", "Klap Ferr.", "Klap Fren.", "Estado"]

        def monto(v, color=None, negrita=False):
            return ft.DataCell(ft.Text("—" if v is None else pesos(v), size=12, color=GRIS if v is None else color,
                                       weight=ft.FontWeight.W_600 if negrita else None))

        def dif(v):
            if v is None:
                return monto(None)
            fuera = abs(v) > self.tolerancia
            return monto(v, ROJO if fuera else (GRIS if round(v) else ft.Colors.BLUE_700), fuera)

        filas = []
        suma = dict.fromkeys(("plan", "odoo", "ventas", "efe", "gastos", "tr", "kfe", "kfr"), 0)
        for fecha, res, odoo, est in self._con_datos():
            fer, fre = res.ferreteria, res.frenos
            dif_efe = est.controles[1].diferencia
            fondo, borde, texto = COLORES[est.estado]
            suma["plan"] += res.total
            suma["odoo"] += odoo.total if odoo else 0
            suma["ventas"] += res.ventas
            suma["efe"] += res.efectivo
            suma["gastos"] += res.total_gastos
            suma["tr"] += res.transferencia
            suma["kfe"] += fer.klap
            suma["kfr"] += fre.klap
            filas.append(ft.DataRow(
                on_select_change=lambda e, f=fecha: self.abrir_dia(f),
                cells=[
                    ft.DataCell(ft.Text(f"{DIAS_SEMANA[fecha.weekday()]} {fecha.day:02d}", size=12,
                                        weight=ft.FontWeight.W_600)),
                    monto(res.total), monto(odoo.total if odoo else None),
                    dif(None if odoo is None else res.total - odoo.total),
                    ft.DataCell(ft.Text(str(res.ventas), size=12)),
                    monto(res.efectivo), monto(res.efectivo_inicial),
                    monto(res.total_gastos or None), monto(res.efectivo_contado), dif(dif_efe), monto(res.efectivo_recibido),
                    monto(res.transferencia), monto(fer.klap), monto(fre.klap),
                    ft.DataCell(ft.Container(ft.Text(texto, size=11, color=borde, weight=ft.FontWeight.W_600),
                                             bgcolor=fondo, border_radius=10,
                                             padding=ft.Padding.symmetric(horizontal=8, vertical=2))),
                ]))
        if filas:
            filas.append(ft.DataRow(cells=[
                ft.DataCell(ft.Text("Total", size=12, weight=ft.FontWeight.BOLD)),
                monto(suma["plan"], negrita=True), monto(suma["odoo"], negrita=True),
                dif(suma["plan"] - suma["odoo"]), ft.DataCell(ft.Text(str(suma["ventas"]), size=12)),
                monto(suma["efe"], negrita=True), monto(None), monto(suma["gastos"] or None, negrita=True),
                monto(None), monto(None), monto(None),
                monto(suma["tr"], negrita=True), monto(suma["kfe"], negrita=True),
                monto(suma["kfr"], negrita=True), ft.DataCell(ft.Text("")),
            ]))
        tabla = ft.DataTable(
            columns=[ft.DataColumn(ft.Text(c, size=12, weight=ft.FontWeight.W_600),
                                   numeric=c not in ("Día", "Estado")) for c in columnas],
            rows=filas, column_spacing=18, data_row_min_height=32, data_row_max_height=36, heading_row_height=36,
            show_checkbox_column=False,
        )
        if not filas:
            return ft.Text("Este mes no tiene pestañas en la planilla de caja.", color=GRIS)
        return ft.Row([tabla], scroll=ft.ScrollMode.AUTO)

    # ── ir al día ──
    def abrir_dia(self, fecha):
        self.page.custom_go("/caja/cuadre", {
            "fecha": fecha.isoformat(),
            "volver_mes": f"{self.anio}-{self.mes:02d}", "volver_vista": self.vista,
        })
