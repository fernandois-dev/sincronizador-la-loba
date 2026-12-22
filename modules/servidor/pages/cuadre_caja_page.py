"""
Pantalla "Caja · Cuadre de caja": compara la planilla de caja del día con Odoo.

Lo principal es la comparación: Planilla y Odoo muestran lo mismo (total y número de ventas)
y abajo va la diferencia (planilla − Odoo). El detalle de la planilla (Ferretería, Frenos,
efectivo, transferencia y Klap por empresa) queda plegado bajo "Ver detalle", y Odoo trae el mismo
detalle desde la caja (Punto de Venta): la empresa es la del usuario que creó la cotización y la
tarjeta de cada empresa es su máquina Klap (modules/caja/odoo_caja.py). Con ese desglose, la
diferencia se muestra también por empresa y medio de pago.
"""
import asyncio
import datetime

import flet as ft

from components.custom_buttons import boton_cargar_datos
from logger_config import get_logger
from modules.caja import cruce as cruce_caja, estado_dia, odoo_caja, planilla
from modules.servidor.odoo import OdooService
from utilities.flet_compat import PaginaFija, abrir_dialogo, cerrar_dialogo, en_pagina, tarea_async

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


def linea_detalle(etiqueta, monto, pie, color=None):
    """Una línea del detalle: etiqueta y monto, con el número de ventas en pequeño."""
    return ft.Column(spacing=0, controls=[
        ft.Row([ft.Text(etiqueta, size=13, color=color),
                ft.Text(pesos(monto), size=13, weight=ft.FontWeight.W_600, color=color)],
               alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        ft.Text(pie, size=11, color=GRIS),
    ])


def _dif(dif):
    return f" (dif. {pesos(dif)})" if round(dif) else " ✓"


def detalle_odoo(odoo):
    """El detalle de la caja de Odoo, en el mismo orden que el de la planilla."""
    lineas = [
        linea_detalle("Ferretería", odoo.ferreteria.total, ventas(odoo.ferreteria.ventas)),
        linea_detalle("Frenos", odoo.frenos.total, ventas(odoo.frenos.ventas)),
        linea_detalle("Efectivo", odoo.efectivo.total,
                      f"{ventas(odoo.efectivo.ventas)} · "
                      + ("caja sin cerrar" if odoo.efectivo_contado is None else
                         _contra_cierre(odoo.efectivo_esperado, odoo.efectivo_contado, "contado al cierre"))),
        linea_detalle("Transferencia", odoo.transferencia.total, ventas(odoo.transferencia.ventas)),
        linea_detalle("Tarjeta (total)", odoo.tarjeta.total, ventas(odoo.tarjeta.ventas)),
        linea_detalle("Tarjeta Ferretería", odoo.tarjeta_ferreteria.total, ventas(odoo.tarjeta_ferreteria.ventas)),
        linea_detalle("Tarjeta Frenos", odoo.tarjeta_frenos.total, ventas(odoo.tarjeta_frenos.ventas)),
    ]
    lineas.append(ft.Divider(height=4))
    lineas.append(ft.Text("Cierre de caja", size=12, weight=ft.FontWeight.W_600, color=ACENTO_ODOO))
    for c in odoo.cierres:
        dif = c.diferencia
        lineas.append(linea_detalle(
            "Efectivo contado", c.contado,
            f"{c.sesion} · abrió {c.apertura_hora}, cerró {c.cierre_hora} · apertura {pesos(c.apertura)} · "
            f"esperado {pesos(c.esperado)}" + ("" if round(dif) == 0 else f" · dif. {pesos(dif)}"),
            None if round(dif) == 0 else ROJO))
    if not odoo.cierres:
        lineas.append(ft.Text("La caja no se cerró este día"
                              + (f" ({odoo.caja_abierta})." if odoo.caja_abierta else "."), size=11, color=GRIS))
    for nombre, m in odoo.otros_usuarios.items():
        lineas.append(linea_detalle(f"Usuario {nombre}", m.total,
                                    f"{ventas(m.ventas)} · no es de Ferretería ni de Frenos", ft.Colors.AMBER_800))
    for nombre, m in odoo.otros_medios.items():
        lineas.append(linea_detalle(f"Pago {nombre}", m.total, ventas(m.ventas), ft.Colors.AMBER_800))
    return lineas


def tabla_por_medio(res, odoo, tol=0):
    """Planilla, Odoo y diferencia por empresa y medio de pago."""
    fer, fre = res.ferreteria, res.frenos
    filas = [
        ("Ferretería", fer.total, odoo.ferreteria.total),
        ("Frenos", fre.total, odoo.frenos.total),
        ("Efectivo", res.efectivo, odoo.efectivo.total),
        ("Transferencia", res.transferencia, odoo.transferencia.total),
        ("Klap / tarjeta (total)", fer.klap + fre.klap, odoo.tarjeta.total),
        ("Klap Ferretería", fer.klap, odoo.tarjeta_ferreteria.total),
        ("Klap Frenos", fre.klap, odoo.tarjeta_frenos.total),
    ]

    filas.append(("Efectivo inicial (apertura)", res.efectivo_inicial, odoo.efectivo_apertura))
    filas.append(("Efectivo contado (cierre)", res.efectivo_contado, odoo.efectivo_contado))

    def celda(texto, ancho, negrita=False, color=None, alinear=ft.TextAlign.RIGHT):
        return ft.Text(texto, width=ancho, size=12, text_align=alinear, color=color,
                       weight=ft.FontWeight.W_600 if negrita else None)

    controles = [ft.Row([celda("", 190, alinear=ft.TextAlign.LEFT), celda("Planilla", 120, color=GRIS),
                         celda("Odoo", 120, color=GRIS), celda("Diferencia", 120, color=GRIS)], spacing=8)]
    for etiqueta, de_planilla, de_odoo in filas:
        if de_planilla is None or de_odoo is None:      # cierre sin anotar en la planilla o caja sin cerrar
            controles.append(ft.Row([
                celda(etiqueta, 190, alinear=ft.TextAlign.LEFT),
                celda("sin anotar" if de_planilla is None else pesos(de_planilla), 120,
                      color=GRIS if de_planilla is None else None),
                celda("sin cierre" if de_odoo is None else pesos(de_odoo), 120,
                      color=GRIS if de_odoo is None else None),
                celda("—", 120, color=GRIS)], spacing=8))
            continue
        dif = de_planilla - de_odoo
        color = VERDE if not round(dif) else (GRIS if abs(dif) <= tol else ROJO)   # gris: dentro de la tolerancia
        controles.append(ft.Row([
            celda(etiqueta, 190, alinear=ft.TextAlign.LEFT), celda(pesos(de_planilla), 120),
            celda(pesos(de_odoo), 120), celda(pesos(dif) if round(dif) else "✓", 120, True, color)], spacing=8))
    return ft.Column(controles, spacing=3)


class CuadreCajaPage(PaginaFija, ft.Column):
    titulo = "Cuadre de caja"

    def __init__(self, page: ft.Page, params={}):
        super().__init__()
        self.page = page
        self.expand = True
        self.scroll = ft.ScrollMode.AUTO
        self.spacing = 16
        self.fecha = datetime.date.today()
        try:
            if params.get("fecha"):
                self.fecha = min(datetime.date.fromisoformat(str(params["fecha"])), datetime.date.today())
        except ValueError:
            pass
        self.tolerancia = estado_dia.TOLERANCIA_DEFECTO
        self.volver_mes = params.get("volver_mes")
        self.volver_vista = params.get("volver_vista") or "calendario"

        self.txt_fecha = ft.TextField(value=self.fecha.strftime("%d/%m/%Y"), label="Día", width=130, height=38,
                                      text_size=13, read_only=True)
        self.btn_siguiente = ft.IconButton(ft.Icons.CHEVRON_RIGHT, tooltip="Día siguiente (Alt+→)",
                                           on_click=lambda e: self.mover_dia(1),
                                           disabled=self.fecha >= datetime.date.today())
        self.date_picker = ft.DatePicker(
            first_date=datetime.datetime(2025, 1, 1),
            last_date=datetime.datetime(datetime.date.today().year + 1, 12, 31),
            on_change=self.cambiar_fecha,
        )
        self.page.overlay.append(self.date_picker)
        self.txt_estado = ft.Text("", size=11, color=ft.Colors.ON_SURFACE_VARIANT)
        self.progreso = ft.ProgressBar(visible=False)
        self.contenido = ft.Column(spacing=20)

        self.btn_volver = ft.TextButton(
            "Volver al mes", icon=ft.Icons.ARROW_BACK, visible=bool(self.volver_mes),
            tooltip="Vuelve al resumen mensual",
            on_click=lambda e: self.page.custom_go("/caja/mensual", {"mes": self.volver_mes,
                                                                     "vista": self.volver_vista}))
        self.controls = [
            ft.Row([
                self.btn_volver,
                ft.IconButton(ft.Icons.CHEVRON_LEFT, tooltip="Día anterior (Alt+←)",
                              on_click=lambda e: self.mover_dia(-1)),
                self.txt_fecha,
                self.btn_siguiente,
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
        return {"f5": self.cargar, "alt+arrowleft": lambda: self.mover_dia(-1),
                "alt+arrowright": lambda: self.mover_dia(1)}

    # ── fecha ──
    def poner_fecha(self, fecha):
        self.fecha = fecha
        self.txt_fecha.value = fecha.strftime("%d/%m/%Y")
        self.btn_siguiente.disabled = fecha >= datetime.date.today()
        self.cargar()

    def mover_dia(self, dias):
        """Día anterior (-1) o siguiente (+1); no pasa de hoy."""
        nueva = self.fecha + datetime.timedelta(days=dias)
        if nueva > datetime.date.today():
            return
        self.poner_fecha(nueva)

    def abrir_calendario(self, e=None):
        self.date_picker.value = self.fecha
        self.date_picker.open = True
        self.page.update()

    def cambiar_fecha(self, e):
        if not e.control.value:
            return
        self.poner_fecha(e.control.value.date() if isinstance(e.control.value, datetime.datetime)
                         else e.control.value)

    # ── carga ──
    @tarea_async
    async def cargar(self):
        fecha = self.fecha
        self.tolerancia = estado_dia.tolerancia()
        self.progreso.visible = True
        self.txt_estado.value = f"Leyendo la pestaña {planilla.nombre_hoja(fecha)} y Odoo..."
        self.page.update()
        resultado_planilla, resultado_odoo = await asyncio.gather(
            asyncio.to_thread(planilla.leer_dia, fecha),
            asyncio.to_thread(OdooService.get_caja_dia, fecha),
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
        hay_odoo = isinstance(odoo, odoo_caja.ResumenOdoo)
        desglose = hay_odoo and odoo.desglose
        self.resumen = res if hay_planilla else None

        # Planilla de caja
        cuerpo = [titulo_recuadro("Planilla de caja", ft.Icons.TABLE_CHART, ACENTO_PLANILLA)]
        self.detalle = self.btn_detalle = None
        if hay_planilla:
            fer, fre = res.ferreteria, res.frenos
            self.detalle = ft.Column(spacing=8, visible=False, controls=[
                ft.Divider(height=8),
                linea_detalle("Ferretería", fer.total, ventas(fer.ventas)),
                linea_detalle("Frenos", fre.total, ventas(fre.ventas)),
                linea_detalle("Efectivo", res.efectivo,
                              ("" if res.efectivo_inicial is None else f"inicial: {pesos(res.efectivo_inicial)} · ")
                              + ("" if not res.gastos else f"gastos: -{pesos(res.total_gastos)} · ")
                              + _contra_cierre(res.efectivo_esperado, res.efectivo_contado, "contado")),
                *([linea_detalle("Gastos menores (caja chica)", res.total_gastos,
                                 " · ".join(f"{g.detalle or 'sin detalle'} {pesos(g.monto)}" for g in res.gastos))]
                  if res.gastos else []),
                *([linea_detalle("Efectivo recibido (Janina)", res.efectivo_recibido,
                                 "debe haber " + pesos(res.efectivo_esperado) + _dif(
                                     res.efectivo_recibido - res.efectivo_esperado)
                                 + ("" if res.efectivo_contado is None else
                                    f" · la caja contó {pesos(res.efectivo_contado)}"
                                    + _dif(res.efectivo_recibido - res.efectivo_contado)))]
                  if res.efectivo_recibido is not None else []),
                linea_detalle("Transferencia", res.transferencia,
                              ventas(fer.ventas_transferencia + fre.ventas_transferencia)),
                linea_detalle("Klap (total)", fer.klap + fre.klap, ventas(fer.ventas_klap + fre.ventas_klap)),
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
        self.detalle_odoo = self.btn_detalle_odoo = None
        if hay_odoo:
            cuerpo += total_y_ventas(odoo.total, odoo.ventas)
            if desglose:
                self.detalle_odoo = ft.Column([ft.Divider(height=8)] + detalle_odoo(odoo), spacing=8, visible=False)
                self.btn_detalle_odoo = ft.TextButton("Ver detalle", icon=ft.Icons.EXPAND_MORE,
                                                      on_click=self.alternar_detalle)
                cuerpo += [self.btn_detalle_odoo, self.detalle_odoo]
            else:
                cuerpo.append(ft.Text("Órdenes de venta: este día no hubo ventas en la caja de Odoo.",
                                      size=11, color=GRIS))
        else:
            cuerpo.append(mensaje(f"No se pudo consultar Odoo: {odoo}", ROJO, ft.Icons.ERROR_OUTLINE))
        caja_odoo = recuadro(ft.Column(cuerpo, spacing=4))

        controles = [ft.Row([caja_planilla, caja_odoo], spacing=ESPACIO, wrap=True, run_spacing=ESPACIO,
                            vertical_alignment=ft.CrossAxisAlignment.START)]

        # Diferencia
        if hay_planilla and hay_odoo:
            dif_total = res.total - odoo.total
            dif_ventas = res.ventas - odoo.ventas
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
                *([ft.Divider(height=12), tabla_por_medio(res, odoo, self.tolerancia)] if desglose else []),
                ft.Row([self._boton_diferencias()], alignment=ft.MainAxisAlignment.END),
            ]), ancho=ANCHO_RECUADRO * 2 + ESPACIO, borde=color))
            controles.append(ft.Text(
                "En Odoo, la empresa es la del usuario que creó la cotización y la tarjeta de cada empresa es "
                "su máquina Klap." if desglose else
                "Este día se vendió sin la caja de Odoo: solo se compara el total del día.",
                size=11, italic=True, color=GRIS))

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

    # ── ver diferencias venta por venta ──
    def _boton_diferencias(self):
        self.btn_diferencias = ft.Button(content="Ver diferencias", icon=ft.Icons.COMPARE_ARROWS,
                                         tooltip="Cruza venta por venta la planilla con las órdenes de Odoo",
                                         on_click=lambda e: self.ver_diferencias())
        return self.btn_diferencias

    @tarea_async
    async def ver_diferencias(self):
        if self.resumen is None:
            return
        fecha, resumen = self.fecha, self.resumen
        self.btn_diferencias.disabled = True
        self.progreso.visible = True
        self.page.update()
        try:
            ordenes = await asyncio.to_thread(OdooService.get_ordenes_dia, fecha)
        except Exception as exc:
            logger.warning("Cuadre de caja: no se pudieron leer las órdenes de Odoo", exc_info=exc)
            abrir_dialogo(self.page, ft.SnackBar(ft.Text(f"No se pudo consultar Odoo: {exc}"),
                                                 bgcolor=ft.Colors.ERROR))
            return
        finally:
            self.btn_diferencias.disabled = False
            self.progreso.visible = False
            if en_pagina(self):
                self.page.update()
        resultado = cruce_caja.cruzar(resumen.detalle_ventas, ordenes)
        self.dialogo = dialogo_diferencias(fecha, resultado, lambda e: cerrar_dialogo(self.page, self.dialogo))
        abrir_dialogo(self.page, self.dialogo)

    def alternar_detalle(self, e=None):
        """Abre o cierra juntos el detalle de la planilla y el de Odoo, para compararlos lado a lado."""
        abierto = not any(d.visible for d in (self.detalle, self.detalle_odoo) if d is not None)
        for detalle, boton in ((self.detalle, self.btn_detalle), (self.detalle_odoo, self.btn_detalle_odoo)):
            if detalle is None:
                continue
            detalle.visible = abierto
            boton.content = "Ocultar detalle" if abierto else "Ver detalle"
            boton.icon = ft.Icons.EXPAND_LESS if abierto else ft.Icons.EXPAND_MORE
        self.page.update()


# ───────────────────────────────────────────── ventana "Ver diferencias"
def _cantidad_producto(c) -> str:
    """2.0 → "2"; 0.35 → "0,35"."""
    return f"{c:g}".replace(".", ",") if c != int(c) else str(int(c))


def lista_productos(productos):
    """Productos de una orden de Odoo: cantidad × nombre, precio unitario y total de la línea."""
    filas = []
    for prod in productos:
        unidad = f"{pesos(prod['precio']) if prod['precio'] >= 1 else prod['precio']} c/u"
        filas.append(ft.Row([
            ft.Text(f"{_cantidad_producto(prod['cantidad'])} × {prod['nombre']}", size=11, expand=True),
            ft.Text(unidad, size=11, color=GRIS),
            ft.Text(pesos(prod["total"]), size=11, weight=ft.FontWeight.W_600, width=80,
                    text_align=ft.TextAlign.RIGHT),
        ], spacing=10))
    if not filas:
        filas.append(ft.Text("La orden no tiene productos.", size=11, color=GRIS))
    return ft.Container(
        visible=False,
        margin=ft.Margin.only(top=4),
        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
        border_radius=6,
        bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
        content=ft.Column(filas, spacing=3),
    )


def _aviso(icono, texto):
    return ft.Row([ft.Icon(icono, size=14, color=ft.Colors.AMBER_800),
                   ft.Text(texto, size=11, color=ft.Colors.AMBER_800, expand=True)], spacing=4)


def _creada(o):
    """Aviso para una orden de Odoo creada otro día (cotización confirmada después)."""
    if not o.get("creada"):
        return None
    return f"creada el {o['creada']}: se confirmó en Odoo otro día; la venta puede estar en la planilla de ese día"


def _fila_diferencia(titulo, detalle, monto, extra=None, color_monto=None, productos=None, creada=None):
    """Una fila de la ventana. Con `productos` (orden de Odoo) agrega el botón para verlos;
    `creada` agrega el aviso de orden creada otro día."""
    caja_productos = None
    boton = None
    if productos is not None:
        caja_productos = lista_productos(productos)
        n = len(productos)
        texto = "1 producto" if n == 1 else f"{n} productos"

        def alternar(e):
            caja_productos.visible = not caja_productos.visible
            boton.content = ("Ocultar " if caja_productos.visible else "Ver ") + texto
            boton.icon = ft.Icons.EXPAND_LESS if caja_productos.visible else ft.Icons.EXPAND_MORE
            e.control.page.update()

        boton = ft.TextButton("Ver " + texto, icon=ft.Icons.EXPAND_MORE, on_click=alternar,
                              style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=6),
                                                   text_style=ft.TextStyle(size=11)))
    fila = ft.Container(
        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
        border=ft.Border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
        content=ft.Column(spacing=1, controls=[
            ft.Row([ft.Text(titulo, size=13, weight=ft.FontWeight.W_600, expand=True),
                    ft.Text(monto, size=13, weight=ft.FontWeight.BOLD, color=color_monto)]),
            ft.Row([ft.Text(detalle, size=11, color=GRIS, expand=True), *([boton] if boton else [])],
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            *([_aviso(ft.Icons.EVENT, creada)] if creada else []),
            *([_aviso(ft.Icons.WARNING_AMBER, extra)] if extra else []),
            *([caja_productos] if caja_productos else []),
        ]),
    )
    return fila


def _seccion_diferencias(titulo, ayuda, icono, color, filas, subtotal):
    if not filas:
        return []
    return [
        ft.Row([ft.Icon(icono, size=18, color=color),
                ft.Text(f"{titulo} ({len(filas)})", size=14, weight=ft.FontWeight.BOLD, color=color, expand=True),
                ft.Text(subtotal, size=13, weight=ft.FontWeight.BOLD, color=color)], spacing=6),
        ft.Text(ayuda, size=11, color=GRIS),
        ft.Column(filas, spacing=0),
    ]


def _venta(v):
    partes = [v.empresa, f"fila {v.fila}", v.medio or "sin medio de pago"]
    if v.documento:
        partes.append("factura" if v.documento == "F" else "boleta")
    return " · ".join(partes)


def _orden(o):
    return " · ".join(x for x in (o.get("hora"), o.get("vendedor"), _medios(o)) if x)


def _medios(o):
    return " + ".join(m.capitalize() for m in o.get("medios") or ())


def _sospechosos(o):
    lineas = o.get("sospechosos") or []
    return "; ".join(f"precio {pesos(precio) if precio >= 1 else precio} en {producto[:60]}"
                     for producto, precio in lineas) or None


def dialogo_diferencias(fecha, c, al_cerrar):
    """Ventana con el cruce venta por venta (modules/caja/cruce.py)."""
    def suma(valores):
        return pesos(sum(valores))

    solo_odoo = [_fila_diferencia(o["nombre"], _orden(o), pesos(o["monto"]), _sospechosos(o), ROJO,
                                  o.get("productos"), _creada(o))
                 for o in c.solo_odoo]
    solo_planilla = [_fila_diferencia(f"Folio {v.folio or 'sin folio'}", _venta(v), pesos(v.monto), None, ROJO)
                     for v in c.solo_planilla]

    def par(p):
        signo = "+" if p.diferencia > 0 else ""
        return _fila_diferencia(
            f"Folio {p.venta.folio or 'sin folio'}  ·  Odoo {p.orden['nombre']}",
            f"{_venta(p.venta)}  ·  planilla {pesos(p.venta.monto)} / Odoo {pesos(p.orden['monto'])}"
            + (f"  ·  {p.orden['hora']}" if p.orden.get("hora") else "")
            + (f"  ·  pagada con {_medios(p.orden)} en Odoo" if p.medio_distinto else ""),
            f"{signo}{pesos(p.diferencia)}", _sospechosos(p.orden), productos=p.orden.get("productos"),
            creada=_creada(p.orden))

    def par_medio(p):
        return _fila_diferencia(
            f"Folio {p.venta.folio or 'sin folio'}  ·  Odoo {p.orden['nombre']}",
            f"Planilla: {_venta(p.venta)}  ·  Odoo: {_orden(p.orden)}",
            pesos(p.venta.monto), _sospechosos(p.orden), productos=p.orden.get("productos"),
            creada=_creada(p.orden))

    controles = [ft.Text(f"{ventas(c.exactos)} con su par exacto en Odoo.", size=13)]
    if c.cuadra:
        controles.append(mensaje("Todas las ventas cuadran una a una con Odoo.", VERDE, ft.Icons.CHECK_CIRCLE))
    controles += _seccion_diferencias(
        "Solo en Odoo", "Órdenes sin una venta de la planilla con un monto parecido: ¿ventas sin anotar?",
        ft.Icons.STORE, ROJO, solo_odoo, suma(o["monto"] for o in c.solo_odoo))
    controles += _seccion_diferencias(
        "Solo en la planilla", "Ventas sin una orden de Odoo con un monto parecido: ¿cobradas sin pasar por Odoo?",
        ft.Icons.TABLE_CHART, ROJO, solo_planilla, suma(v.monto for v in c.solo_planilla))
    controles += _seccion_diferencias(
        "Medio de pago distinto", "Mismo monto, pero la planilla y Odoo tienen otro medio de pago. No cambia el "
                                  "total del día, pero descuadra el efectivo o la máquina.",
        ft.Icons.PAYMENTS, ft.Colors.AMBER_800, [par_medio(p) for p in c.medios_distintos],
        suma(p.venta.monto for p in c.medios_distintos))
    controles += _seccion_diferencias(
        "Montos distintos", "Probablemente la misma venta, con otro precio en la caja que en Odoo "
                            "(diferencia = planilla − Odoo).",
        ft.Icons.COMPARE_ARROWS, ft.Colors.AMBER_800, [par(p) for p in c.distintos],
        suma(p.diferencia for p in c.distintos))
    controles += _seccion_diferencias(
        "Redondeos", f"Diferencias de hasta {pesos(cruce_caja.REDONDEO)}: productos a granel (kilos, metros).",
        ft.Icons.MORE_HORIZ, GRIS, [par(p) for p in c.redondeos], suma(p.diferencia for p in c.redondeos))
    controles += [
        ft.Divider(height=8),
        ft.Text(f"Diferencia explicada: {pesos(c.diferencia_total)} (planilla − Odoo).", size=13,
                weight=ft.FontWeight.BOLD),
        ft.Text("Se empareja por monto, medio de pago y empresa, porque Odoo no guarda el folio de la boleta.", size=11, italic=True,
                color=GRIS),
    ]
    return ft.AlertDialog(
        modal=False,
        title=ft.Text(f"Diferencias del {fecha.strftime('%d-%m-%Y')}"),
        content=ft.Container(width=640, height=520,
                             content=ft.Column(controles, spacing=10, scroll=ft.ScrollMode.AUTO)),
        actions=[ft.TextButton("Cerrar", on_click=al_cerrar)],
    )
