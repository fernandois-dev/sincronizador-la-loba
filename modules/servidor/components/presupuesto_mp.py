"""Ventana para revisar y ajustar el borrador de presupuesto de una oportunidad de Mercado Público.

Estructura (de arriba abajo):
  - Encabezado: qué se cotiza (tipo, código, organismo, comuna, cierre, entrega).
  - Indicadores siempre visibles: total de la oferta, ganancia, monto disponible y stock.
  - Barra de precios: margen sobre costo, "aplicar a todas" y "buscar precios de mercado".
  - Una tarjeta por línea: pedido → producto La Loba, cantidad, precio y subtotal; debajo,
    píldoras con stock, costo/margen, precio por unidad pedida y mercado (con sus acciones).
Los colores salen del tema (claro/oscuro); el verde/rojo/ámbar solo marcan significado.
"""
import asyncio
from datetime import datetime, timedelta

import flet as ft

from components.estilos import RADIO_BOTON, RADIO_CHIP, RADIO_TARJETA
from modules.mercado_publico import presupuesto as pres
from utilities import servicios
from utilities.flet_compat import abrir_dialogo, cerrar_dialogo, en_pagina

SIN_PRODUCTO = "-"

# Significado → color (tonos que se leen en tema claro y oscuro)
OK = ft.Colors.GREEN_600
MAL = ft.Colors.RED_400
ATENCION = ft.Colors.AMBER_700
MERCADO = ft.Colors.INDIGO_400
TENUE = ft.Colors.ON_SURFACE_VARIANT

_CONFIANZA = {"alta": ("Coincide", OK), "media": ("Equivalente", ATENCION), "baja": ("Revisar", MAL)}
_UNIDAD_TEXTO = {"litro": "litro", "galon": "galón", "unidad": "unidad", "kilo": "kilo", "metro": "metro"}

ANCHO = 1160
_BORDE_CAMPO = ft.OutlineInputBorder(border_radius=RADIO_BOTON)
# Los tres campos de una línea (producto, cantidad, precio) comparten alto, relleno y letra,
# con el rótulo arriba (no flotante) para que queden alineados arriba y abajo.
ALTO_CAMPO = 44
_CAMPO = dict(dense=True, height=ALTO_CAMPO, text_size=13, border=_BORDE_CAMPO,
              content_padding=ft.Padding.symmetric(horizontal=12, vertical=12))
COL_PEDIDO, COL_PRODUCTO, COL_CANT, COL_PRECIO, COL_SUBTOTAL = 240, 420, 95, 125, 120


# ─────────────────────────────────────────────────────────── piezas visuales
def _pesos(n) -> str:
    return f"${round(n or 0):,.0f}".replace(",", ".")


def _cant(n) -> str:
    return pres._fmt(n) if n is not None else ""


def _leer_numero(texto: str, defecto: float = 0.0) -> float:
    limpio = (texto or "").replace("$", "").replace(".", "").replace(" ", "").replace(",", ".").replace("%", "")
    try:
        return max(0.0, float(limpio))
    except ValueError:
        return defecto


def _etiqueta(texto):
    """Rótulo chico en mayúsculas sobre un dato."""
    return ft.Text(texto.upper(), size=10, weight=ft.FontWeight.W_600, color=TENUE)


def _chip(texto, color=None, icono=None, tooltip=None):
    """Píldora de metadato en el encabezado."""
    color = color or TENUE
    return ft.Container(
        ft.Row([*([ft.Icon(icono, size=13, color=color)] if icono else []),
                ft.Text(texto, size=12, color=color, weight=ft.FontWeight.W_500)], spacing=4, tight=True),
        bgcolor=ft.Colors.with_opacity(0.10, color), border_radius=RADIO_CHIP, tooltip=tooltip,
        padding=ft.Padding.symmetric(horizontal=10, vertical=3))


def _pildora(icono, color, *controles, tooltip=None):
    """Píldora de referencia bajo una línea: ícono + textos (+ botones)."""
    return ft.Container(
        ft.Row([ft.Icon(icono, size=14, color=color), *controles], spacing=6, tight=True,
               vertical_alignment=ft.CrossAxisAlignment.CENTER),
        bgcolor=ft.Colors.with_opacity(0.08, color), border_radius=RADIO_CHIP, tooltip=tooltip,
        border=ft.Border.all(1, ft.Colors.with_opacity(0.25, color)),
        padding=ft.Padding.only(left=10, right=4, top=2, bottom=2))


def _accion(texto, al_click, tooltip=None, icono=None):
    """Botón de texto compacto dentro de una píldora."""
    return ft.TextButton(texto, icon=icono, on_click=al_click, tooltip=tooltip, height=26,
                         style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=8, vertical=0),
                                              text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_600),
                                              shape=ft.RoundedRectangleBorder(radius=RADIO_CHIP)))


def textos(control) -> str:
    """Todo el texto visible bajo un control (para pruebas y búsquedas)."""
    partes = []
    if isinstance(control, ft.Text):
        partes += [control.value or ""] + [span.text or "" for span in control.spans or []]
    for hijo in (getattr(control, "controls", None) or []):
        partes.append(textos(hijo))
    contenido = getattr(control, "content", None)
    if contenido is not None and not isinstance(contenido, str):
        partes.append(textos(contenido))
    return " ".join(p for p in partes if p)


class _Indicador(ft.Container):
    """Tarjeta de indicador: rótulo, valor grande y una línea de detalle."""

    def __init__(self, titulo, icono):
        super().__init__()
        self.valor = ft.Text("", size=22, weight=ft.FontWeight.BOLD)
        self.detalle = ft.Text("", size=12, color=TENUE)
        self.icono = ft.Icon(icono, size=16, color=ft.Colors.PRIMARY)
        self.content = ft.Column([ft.Row([self.icono, _etiqueta(titulo)], spacing=6), self.valor, self.detalle],
                                 spacing=2)
        self.padding = ft.Padding.symmetric(horizontal=14, vertical=10)
        self.border_radius = RADIO_TARJETA
        self.bgcolor = ft.Colors.SURFACE_CONTAINER_LOW
        self.border = ft.Border.all(1, ft.Colors.OUTLINE_VARIANT)
        self.expand = True

    def poner(self, valor, detalle="", color=None, color_detalle=None):
        self.valor.value, self.valor.color = valor, color
        self.detalle.value, self.detalle.color = detalle, color_detalle or TENUE


# ─────────────────────────────────────────────────────────── ventana
class DialogoPresupuesto(ft.AlertDialog):
    def __init__(self, page: ft.Page, oportunidad, presupuesto: dict, al_guardar, al_rearmar,
                 buscar_referencias=None):
        super().__init__()
        self._page = page
        self.oportunidad = oportunidad
        self.p = presupuesto
        self.con_iva = presupuesto.get("precios_con_iva", True)
        self.al_guardar = al_guardar
        self.al_rearmar = al_rearmar
        self.buscar_referencias = buscar_referencias or pres.referencias
        self.buscar_producto = pres.buscar_producto
        self.modal = True
        self.content_padding = ft.Padding.only(left=24, right=24, top=20, bottom=8)
        self.actions_padding = ft.Padding.only(left=20, right=20, bottom=16, top=4)

        self.kpi = {
            "total": _Indicador("Total oferta", ft.Icons.REQUEST_QUOTE),
            "ganancia": _Indicador("Ganancia estimada", ft.Icons.TRENDING_UP),
            "monto": _Indicador("Monto disponible", ft.Icons.ACCOUNT_BALANCE_WALLET),
            "cobertura": _Indicador("Productos y stock", ft.Icons.INVENTORY_2),
        }
        self.estado = ft.Row([], spacing=8, visible=False)
        self.txt_margen = ft.TextField(
            value=_cant(presupuesto.get("margen", pres.MARGEN_POR_DEFECTO)), width=150, dense=True, text_size=13,
            label="Margen sobre costo", suffix="%", border=_BORDE_CAMPO, text_align=ft.TextAlign.RIGHT)
        self.btn_referencias = ft.FilledTonalButton(
            "Buscar precios de mercado", icon=ft.Icons.QUERY_STATS,
            on_click=lambda e: self._page.run_task(self.cargar_referencias),
            tooltip="Costo de la última compra en Odoo y lo que ofertaron otros proveedores en Compras Ágiles "
                    "parecidas ya cerradas. Puede tardar un par de minutos.")
        self._filas: dict[int, dict] = {}

        self.content = self._contenido()
        self.actions = [
            ft.Row([
                ft.TextButton("Copiar tabla (Excel)", icon=ft.Icons.CONTENT_COPY,
                              on_click=lambda e: servicios.copiar(page, pres.como_tabla(self.p),
                                                                  "Presupuesto copiado: pégalo en Excel")),
                ft.TextButton("Volver a armar con IA", icon=ft.Icons.AUTO_AWESOME, on_click=lambda e: self._rearmar(),
                              tooltip="Busca de nuevo los productos y descarta los cambios no guardados"),
            ], spacing=4, tight=True),
            ft.Row([
                ft.TextButton("Cerrar", on_click=lambda e: cerrar_dialogo(page, self)),
                ft.FilledButton("Guardar", icon=ft.Icons.SAVE, on_click=lambda e: self._guardar()),
            ], spacing=8, tight=True),
        ]
        self.actions_alignment = ft.MainAxisAlignment.SPACE_BETWEEN
        self._actualizar_totales()

    # ── armado ──
    def _encabezado(self):
        o = self.oportunidad
        chips = [_chip(o.fuente, ft.Colors.PRIMARY, ft.Icons.GAVEL), _chip(o.codigo, icono=ft.Icons.TAG)]
        if o.fecha_cierre:
            urgente = o.fecha_cierre - datetime.now() < timedelta(hours=48)
            chips.append(_chip(f"Cierra {o.fecha_cierre:%d-%m %H:%M}", MAL if urgente else None, ft.Icons.SCHEDULE,
                               "Cierra en menos de 48 horas" if urgente else None))
        if o.entrega:
            chips.append(_chip(f"Entrega {o.entrega}", icono=ft.Icons.LOCAL_SHIPPING))
        donde = " · ".join(x for x in (o.organismo, o.comuna) if x)
        return ft.Row([
            ft.Column([
                ft.Text("PRESUPUESTO", size=11, weight=ft.FontWeight.BOLD, color=ft.Colors.PRIMARY),
                # sin selectable: el texto seleccionable reserva el alto de max_lines aunque sea corto
                ft.Text(o.nombre, size=18, weight=ft.FontWeight.BOLD, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
                        tooltip=o.nombre),
                ft.Text(donde, size=13, color=TENUE),
                ft.Row(chips, spacing=6, wrap=True),
            ], spacing=4, expand=True),
            ft.IconButton(ft.Icons.CLOSE, tooltip="Cerrar sin guardar", on_click=lambda e: cerrar_dialogo(self._page, self)),
        ], vertical_alignment=ft.CrossAxisAlignment.START)

    def _barra_precios(self):
        iva = "Precios de Odoo con IVA" if self.con_iva else "Precios de Odoo netos"
        return ft.Container(
            ft.Column([
                ft.Row([
                    self.txt_margen,
                    ft.OutlinedButton("Costo + margen a todas", icon=ft.Icons.PERCENT,
                                      on_click=lambda e: self._aplicar_margen_todas(),
                                      tooltip="Precio = costo de la última compra + el margen, en las líneas con costo"),
                    ft.Container(expand=True),
                    ft.Text(f"{iva} · en Mercado Público se oferta en neto", size=12, color=TENUE, italic=True),
                    self.btn_referencias,
                ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                self.estado,
            ], spacing=6),
            padding=ft.Padding.symmetric(horizontal=12, vertical=10), border_radius=RADIO_TARJETA,
            bgcolor=ft.Colors.with_opacity(0.5, ft.Colors.SURFACE_CONTAINER_HIGHEST))

    def _avisos(self):
        avisos = self.p.get("avisos") or []
        if not avisos:
            return []
        return [ft.Container(
            ft.Row([ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=18, color=ATENCION),
                    ft.Column([ft.Text(a, size=12, selectable=True) for a in avisos], spacing=2, expand=True)],
                   spacing=8, vertical_alignment=ft.CrossAxisAlignment.START),
            padding=10, border_radius=RADIO_BOTON, bgcolor=ft.Colors.with_opacity(0.10, ATENCION),
            border=ft.Border.all(1, ft.Colors.with_opacity(0.35, ATENCION)))]

    def _contenido(self):
        lineas = self.p.get("lineas") or []
        tarjetas = [self._tarjeta(linea) for linea in lineas] or [ft.Container(
            ft.Text("La API no trajo productos para esta oportunidad: revisa la ficha o las bases.", italic=True,
                    color=TENUE), padding=24, alignment=ft.Alignment.CENTER)]
        creado = self.p.get("creado", "")[:16].replace("T", " ")
        return ft.Column(
            [self._encabezado(),
             ft.Row(list(self.kpi.values()), spacing=10),
             *self._avisos(),
             self._barra_precios(),
             ft.Row([ft.Text(f"{len(lineas)} línea{'s' if len(lineas) != 1 else ''} · revisa cada una antes de "
                             f"ofertar", size=12, color=TENUE),
                     ft.Text(f"Armado {creado}", size=11, color=TENUE)],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
             ft.Column(tarjetas, spacing=10, scroll=ft.ScrollMode.AUTO, expand=True)],
            width=ANCHO, height=680, spacing=12,
        )

    def _tarjeta(self, linea: dict):
        n = linea["n"]
        texto_conf, color_conf = _CONFIANZA.get(linea.get("confianza", "baja"), _CONFIANZA["baja"])
        producto = ft.Dropdown(
            value=str(linea["id"]) if linea.get("id") is not None else SIN_PRODUCTO, **_CAMPO,
            width=COL_PRODUCTO, menu_height=340, options=self._opciones_dropdown(linea),
            on_select=lambda e, n=n: self._cambiar_producto(n, e.control.value))
        cantidad = ft.TextField(value=_cant(linea.get("cantidad")), **_CAMPO, width=COL_CANT,
                                text_align=ft.TextAlign.RIGHT,
                                on_change=lambda e, n=n: self._cambiar_numero(n, "cantidad", e.control.value))
        precio = ft.TextField(value=str(linea.get("precio") or 0), prefix="$ ", **_CAMPO, width=COL_PRECIO,
                              text_align=ft.TextAlign.RIGHT,
                              on_change=lambda e, n=n: self._cambiar_numero(n, "precio", e.control.value))
        subtotal = ft.Text("", size=16, weight=ft.FontWeight.BOLD, text_align=ft.TextAlign.RIGHT)
        conf = ft.Row(self._conf(linea), spacing=6)
        pildoras = ft.Row([], spacing=6, wrap=True, run_spacing=6)
        ofertas = ft.Container(visible=False)
        busqueda = self._panel_busqueda(n)
        self._filas[n] = {"subtotal": subtotal, "precio": precio, "cantidad": cantidad, "pildoras": pildoras,
                          "ofertas": ofertas, "producto": producto, "conf": conf, **busqueda}
        self._refrescar_fila(n)

        # El color de la confianza va en el número y en el borde de la tarjeta (una franja lateral
        # necesitaría estirar el alto dentro de una lista con scroll, que Flutter no puede medir).
        numero = ft.Container(ft.Text(str(n), size=12, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE),
                              width=26, height=26, border_radius=13, bgcolor=color_conf,
                              alignment=ft.Alignment.CENTER, tooltip=f"Confianza: {texto_conf}")
        self._filas[n]["numero"] = numero
        pedido = ft.Column([
            _etiqueta("Pedido"),
            ft.Text(f"{_cant(linea.get('cantidad_pedida', linea['cantidad']))} {linea['unidad']}".strip(), size=15,
                    weight=ft.FontWeight.BOLD),
            ft.Text(linea["pedido"], size=12, max_lines=3, overflow=ft.TextOverflow.ELLIPSIS, tooltip=linea["pedido"],
                    selectable=True, color=ft.Colors.ON_SURFACE),
        ], spacing=2, width=COL_PEDIDO)
        cuerpo = ft.Column([
            ft.Row([
                numero, pedido,
                ft.Icon(ft.Icons.EAST, size=18, color=ft.Colors.OUTLINE),
                ft.Column([_etiqueta("Producto La Loba"), producto, conf], spacing=4, width=COL_PRODUCTO),
                ft.Column([_etiqueta("Cantidad"), cantidad], spacing=4, width=COL_CANT),
                ft.Column([_etiqueta("Precio unit. · " + ("con IVA" if self.con_iva else "neto")), precio],
                          spacing=4, width=COL_PRECIO),
                ft.Column([_etiqueta("Subtotal"), subtotal], spacing=2, width=COL_SUBTOTAL,
                          horizontal_alignment=ft.CrossAxisAlignment.END),
            ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.START),
            self._filas[n]["panel_busqueda"],
            ft.Container(pildoras, padding=ft.Padding.only(left=38)),
            ofertas,
        ], spacing=10)
        tarjeta = ft.Container(
            cuerpo, padding=ft.Padding.only(left=12, right=14, top=12, bottom=12),
            border_radius=RADIO_TARJETA, bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
            border=ft.Border.all(1.5, ft.Colors.with_opacity(0.45, color_conf)))
        self._filas[n]["tarjeta"] = tarjeta
        return tarjeta

    def _opciones_dropdown(self, linea):
        return [ft.DropdownOption(SIN_PRODUCTO, "— No cotizar esta línea —")] + [
            ft.DropdownOption(str(o["id"]), f"{o['codigo'] or 's/c'} · {o['nombre']} · {_pesos(o['precio'])}")
            for o in linea.get("opciones") or []]

    def _conf(self, linea):
        """Chip de confianza + nota + enlace para buscar otro producto."""
        n = linea["n"]
        texto_conf, color_conf = _CONFIANZA.get(linea.get("confianza", "baja"), _CONFIANZA["baja"])
        nota = linea.get("nota") or ""
        return [
            _chip(texto_conf, color_conf, ft.Icons.AUTO_AWESOME if linea.get("origen") == "ia" else
                  ft.Icons.TOUCH_APP if linea.get("origen") == "manual" else ft.Icons.SEARCH,
                  "Elegido por la IA" if linea.get("origen") == "ia" else
                  "Elegido a mano" if linea.get("origen") == "manual" else "Primer resultado de la búsqueda"),
            *([ft.Text(nota, size=12, italic=True, color=TENUE, selectable=True, expand=True)] if nota
              else [ft.Container(expand=True)]),
            _accion("Buscar otro", lambda e, n=n: self._abrir_busqueda(n), icono=ft.Icons.MANAGE_SEARCH,
                    tooltip="¿No está el producto? Búscalo por código de referencia o por nombre"),
        ]

    # ── búsqueda manual de producto ──
    def _panel_busqueda(self, n):
        campo = ft.TextField(hint_text="Código de referencia, código de barras o nombre", **_CAMPO, expand=True,
                             prefix_icon=ft.Icons.SEARCH, autofocus=True,
                             on_submit=lambda e, n=n: self._page.run_task(self._buscar, n, e.control.value))
        cargando = ft.ProgressRing(width=18, height=18, stroke_width=2, visible=False)
        resultados = ft.Column([], spacing=2)
        panel = ft.Container(
            ft.Column([
                ft.Row([campo,
                        ft.FilledTonalButton("Buscar", icon=ft.Icons.SEARCH, height=ALTO_CAMPO,
                                             on_click=lambda e, n=n: self._page.run_task(self._buscar, n, campo.value)),
                        cargando,
                        ft.IconButton(ft.Icons.CLOSE, tooltip="Cerrar búsqueda",
                                      on_click=lambda e, n=n: self._abrir_busqueda(n))],
                       spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                resultados,
            ], spacing=8),
            visible=False, padding=12, margin=ft.Margin.only(left=38), border_radius=RADIO_BOTON,
            bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.PRIMARY),
            border=ft.Border.all(1, ft.Colors.with_opacity(0.25, ft.Colors.PRIMARY)))
        return {"panel_busqueda": panel, "campo_busqueda": campo, "resultados": resultados,
                "cargando_busqueda": cargando}

    def _abrir_busqueda(self, n):
        f = self._filas[n]
        f["panel_busqueda"].visible = not f["panel_busqueda"].visible
        if en_pagina(f["panel_busqueda"]):
            f["panel_busqueda"].update()

    async def _buscar(self, n, texto):
        f = self._filas[n]
        if not (texto or "").strip():
            return
        f["cargando_busqueda"].visible = True
        f["resultados"].controls = [ft.Text(f"Buscando “{texto.strip()}”...", size=12, color=TENUE)]
        for c in (f["cargando_busqueda"], f["resultados"]):
            if en_pagina(c):
                c.update()
        try:
            opciones, aviso = await asyncio.to_thread(self.buscar_producto, texto)
        except Exception as e:  # noqa: BLE001
            opciones, aviso = [], f"No se pudo buscar: {e}"
        filas = []
        for o in opciones:
            stock = o.get("stock")
            filas.append(ft.Container(ft.Row([
                ft.Text(o["codigo"] or "s/c", size=12, weight=ft.FontWeight.BOLD, width=130, selectable=True),
                ft.Text(o["nombre"], size=12, expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                        tooltip=o["nombre"]),
                ft.Text(_pesos(o["precio"]), size=12, width=80, text_align=ft.TextAlign.RIGHT),
                ft.Text("stock sin dato" if stock is None else f"stock {_cant(stock)}", size=12, width=100,
                        color=TENUE if stock is None else OK if stock > 0 else MAL),
                ft.Text(f"costo {_pesos(o['costo'])}" if o.get("costo") else "", size=12, width=110, color=TENUE),
                _accion("Usar", lambda e, n=n, o=o: self._usar(n, o), icono=ft.Icons.CHECK),
            ], spacing=10), padding=ft.Padding.symmetric(horizontal=8, vertical=2), border_radius=RADIO_BOTON,
                bgcolor=ft.Colors.SURFACE_CONTAINER_LOW))
        if not filas:
            filas = [ft.Text("Sin resultados. Prueba con otra parte del código o con el nombre.", size=12,
                             color=TENUE)]
        if aviso:
            filas.append(ft.Text(aviso, size=12, color=ATENCION))
        f["resultados"].controls = filas
        f["cargando_busqueda"].visible = False
        for c in (f["cargando_busqueda"], f["resultados"]):
            if en_pagina(c):
                c.update()

    def _usar(self, n, opcion):
        linea, f = self._linea(n), self._filas[n]
        pres.usar_opcion(linea, opcion)
        f["producto"].options = self._opciones_dropdown(linea)
        f["producto"].value = str(linea["id"])
        f["precio"].value = str(linea["precio"])
        f["conf"].controls = self._conf(linea)
        _, color = _CONFIANZA["alta"]
        f["numero"].bgcolor = color
        f["tarjeta"].border = ft.Border.all(1.5, ft.Colors.with_opacity(0.45, color))
        f["panel_busqueda"].visible = False
        for c in (f["producto"], f["precio"], f["conf"], f["numero"], f["tarjeta"], f["panel_busqueda"]):
            if en_pagina(c):
                c.update()
        self._refrescar_fila(n)
        self._actualizar_totales(actualizar=True)

    # ── píldoras de referencia ──
    def _pildoras(self, n):
        linea = self._linea(n)
        o = pres.opcion(linea)
        if not o:
            return [_pildora(ft.Icons.BLOCK, TENUE, ft.Text("No se cotiza", size=12, color=TENUE))]
        u = pres.unidad_normal(linea["unidad"])
        por = _UNIDAD_TEXTO.get(u, u or "unidad")
        resultado = []

        # stock
        falta = pres.faltan(linea)
        if o.get("stock") is None:
            resultado.append(_pildora(ft.Icons.INVENTORY_2, TENUE, ft.Text("Stock sin dato", size=12)))
        elif falta:
            resultado.append(_pildora(ft.Icons.INVENTORY_2, MAL, ft.Text(
                f"Stock {_cant(max(o['stock'], 0))} · faltan {_cant(falta)}", size=12, weight=ft.FontWeight.W_600,
                color=MAL), tooltip="Hay que comprarle al proveedor antes de entregar"))
        else:
            resultado.append(_pildora(ft.Icons.INVENTORY_2, OK, ft.Text(f"Stock {_cant(o['stock'])} · alcanza",
                                                                       size=12, color=OK)))

        # costo y margen
        m = pres.margen(linea, self.con_iva)
        if o.get("costo"):
            color_m = MAL if m is not None and m < 10 else OK
            resultado.append(_pildora(
                ft.Icons.RECEIPT_LONG, color_m,
                ft.Text(f"Costo {_pesos(o['costo'])} neto", size=12),
                *([ft.Text(f"margen {m:.0f}%", size=12, weight=ft.FontWeight.BOLD, color=color_m)] if m is not None else []),
                _accion("Costo + margen", lambda e, n=n: self._aplicar_margen(n),
                        "Fija el precio en el costo más el margen de arriba"),
                tooltip=f"Última compra en Odoo: {o.get('costo_fecha', '')} · {o.get('costo_proveedor', '')}"))
        elif "costo" in o:
            resultado.append(_pildora(ft.Icons.RECEIPT_LONG, TENUE, ft.Text("Sin compras en Odoo", size=12, color=TENUE)))

        # tu precio por unidad pedida
        mio = pres.precio_neto_por_pedida(linea, self.con_iva)
        if mio:
            resultado.append(_pildora(ft.Icons.SELL, ft.Colors.PRIMARY,
                                      ft.Text(f"Tu precio {_pesos(mio)} neto / {por}", size=12, weight=ft.FontWeight.W_600),
                                      tooltip="Lo que cobras por cada unidad pedida, sin IVA: compáralo con el mercado"))

        # mercado
        mercado = (self.p.get("mercado") or {}).get(str(n))
        if not mercado:
            resultado.append(_pildora(ft.Icons.QUERY_STATS, TENUE, ft.Text("Mercado: sin buscar", size=12, color=TENUE)))
        else:
            r = mercado.get("resumen") or {}
            if r.get("n"):
                unidad = _UNIDAD_TEXTO.get(r["unidad"], r["unidad"] or "unidad")
                detalle = (f"{r['n']} oferta{'s' if r['n'] != 1 else ''} en {r['compras']} compra"
                           f"{'s' if r['compras'] != 1 else ''}" + (f" · {mercado['donde']}" if mercado.get("donde") else ""))
                negrita = ft.TextStyle(weight=ft.FontWeight.BOLD)
                controles = [ft.Text(size=12, color=MERCADO, spans=[
                    ft.TextSpan(f"Mercado / {unidad}:  {_pesos(r['min'])}  ·  "),
                    ft.TextSpan(_pesos(r["mediana"]), negrita),
                    ft.TextSpan(f"  ·  {_pesos(r['max'])}")])]
                if r.get("ganadora"):
                    controles.append(ft.Text(f"ganadora {_pesos(r['ganadora'])}", size=12, color=MERCADO,
                                             weight=ft.FontWeight.W_600))
                controles.append(_accion("Usar mediana", lambda e, n=n: self._aplicar_mediana(n),
                                         "Fija tu precio para quedar en la mediana del mercado"))
                resultado.append(_pildora(ft.Icons.QUERY_STATS, MERCADO, *controles,
                                          tooltip=f"mín · mediana · máx (neto) · {detalle}"))
            else:
                otras = r.get("otras_unidades")
                resultado.append(_pildora(ft.Icons.QUERY_STATS, TENUE, ft.Text(
                    f"Mercado: sin ofertas comparables" + (f" ({otras} en otra unidad)" if otras else ""),
                    size=12, color=TENUE), tooltip=f"Búsqueda: “{mercado.get('consulta', '')}”"))
            if mercado.get("ofertas"):
                abierto = self._filas.get(n, {}).get("ofertas") is not None and self._filas[n]["ofertas"].visible
                resultado.append(_accion("Ocultar ofertas" if abierto else "Ver ofertas",
                                         lambda e, n=n: self._ver_ofertas(n), icono=ft.Icons.LIST_ALT))
        return resultado

    def _ver_ofertas(self, n):
        f = self._filas[n]
        mercado = (self.p.get("mercado") or {}).get(str(n)) or {}
        filas = []
        for o in sorted(mercado.get("ofertas") or [], key=lambda o: o["precio_neto"])[:25]:
            filas.append(ft.Row([
                ft.Text(o["fecha"], size=12, width=80, color=TENUE),
                ft.Text(_pesos(o["precio_neto"]), size=12, width=80, weight=ft.FontWeight.BOLD,
                        text_align=ft.TextAlign.RIGHT, color=MERCADO),
                ft.Text(f"{_cant(o['cantidad'])} {o['unidad']}", size=12, width=90),
                ft.Text(o["producto"], size=12, expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                        tooltip=o["producto"]),
                ft.Text(o["organismo"], size=12, width=230, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                        color=TENUE, tooltip=o["organismo"]),
                ft.Text(o["proveedor"], size=12, width=190, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                        tooltip=o["proveedor"]),
                ft.Icon(ft.Icons.EMOJI_EVENTS, size=14, color=ATENCION, tooltip="Proveedor seleccionado")
                if o.get("seleccionado") else ft.Container(width=14),
            ], spacing=10))
        f["ofertas"].content = ft.Column([
            ft.Row([ft.Container(_etiqueta("Fecha"), width=80),
                    ft.Container(_etiqueta("Neto unit."), width=80, alignment=ft.Alignment.CENTER_RIGHT),
                    ft.Container(_etiqueta("Cantidad"), width=90),
                    ft.Container(_etiqueta("Producto pedido"), expand=True),
                    ft.Container(_etiqueta("Organismo"), width=230),
                    ft.Container(_etiqueta("Proveedor"), width=190),
                    ft.Container(width=14)], spacing=10),
            *filas], spacing=4)
        f["ofertas"].padding = ft.Padding.only(left=38, top=8, bottom=8, right=8)
        f["ofertas"].border_radius = RADIO_BOTON
        f["ofertas"].bgcolor = ft.Colors.with_opacity(0.06, MERCADO)
        f["ofertas"].visible = not f["ofertas"].visible
        self._refrescar_fila(n)
        if en_pagina(f["ofertas"]):
            f["ofertas"].update()

    # ── precios ──
    def _fijar_precio(self, n, precio):
        if precio is None:
            return
        f = self._filas[n]
        f["precio"].value = str(precio)
        if en_pagina(f["precio"]):
            f["precio"].update()
        self._cambiar_numero(n, "precio", str(precio))

    def _aplicar_margen(self, n):
        self.p["margen"] = _leer_numero(self.txt_margen.value, pres.MARGEN_POR_DEFECTO)
        self._fijar_precio(n, pres.precio_con_margen(self._linea(n), self.p["margen"], self.con_iva))

    def _aplicar_margen_todas(self):
        for linea in self.p.get("lineas") or []:
            self._aplicar_margen(linea["n"])

    def _aplicar_mediana(self, n):
        r = (((self.p.get("mercado") or {}).get(str(n)) or {}).get("resumen") or {})
        if r.get("mediana"):
            self._fijar_precio(n, pres.precio_desde_mercado(self._linea(n), r["mediana"], self.con_iva))

    def _avisar(self, texto, cargando=False, color=None):
        self.estado.controls = [ft.ProgressRing(width=16, height=16, stroke_width=2) if cargando
                                else ft.Icon(ft.Icons.INFO_OUTLINE, size=16, color=color),
                                ft.Text(texto, size=12, color=color, expand=True, selectable=True)]
        self.estado.visible = True
        if en_pagina(self.estado):
            self.estado.update()

    async def cargar_referencias(self):
        self.btn_referencias.disabled = True
        if en_pagina(self.btn_referencias):
            self.btn_referencias.update()
        self._avisar("Leyendo costos en Odoo y buscando Compras Ágiles parecidas...", cargando=True)

        def progreso(texto):            # desde el hilo: se lleva a la pantalla con run_task
            async def mostrar():
                self._avisar(texto, cargando=True)
            self._page.run_task(mostrar)

        try:
            avisos = await asyncio.to_thread(self.buscar_referencias, self.p, progreso=progreso)
        except Exception as e:  # noqa: BLE001
            avisos = [f"No se pudieron buscar los precios: {e}"]
        for linea in self.p.get("lineas") or []:
            self._refrescar_fila(linea["n"])
        self._actualizar_totales(actualizar=True)
        self.al_guardar(self.p)
        self._avisar(" · ".join(avisos) if avisos else "Precios de referencia actualizados y guardados.",
                     color=ATENCION if avisos else OK)
        self.btn_referencias.disabled = False
        if en_pagina(self.btn_referencias):
            self.btn_referencias.update()

    # ── cambios ──
    def _linea(self, n):
        return next(linea for linea in self.p["lineas"] if linea["n"] == n)

    def _cambiar_producto(self, n, valor):
        linea = self._linea(n)
        linea["id"] = None if valor in (None, SIN_PRODUCTO) else int(valor)
        o = pres.opcion(linea)
        linea["precio"] = int(round(o["precio"])) if o else 0
        linea["origen"] = "manual"
        self._filas[n]["precio"].value = str(linea["precio"])
        if en_pagina(self._filas[n]["precio"]):
            self._filas[n]["precio"].update()
        self._refrescar_fila(n)
        self._actualizar_totales(actualizar=True)

    def _cambiar_numero(self, n, campo, texto):
        linea = self._linea(n)
        valor = _leer_numero(texto, linea.get(campo) or 0)
        linea[campo] = int(round(valor)) if campo == "precio" else valor
        self._refrescar_fila(n)
        self._actualizar_totales(actualizar=True)

    def _refrescar_fila(self, n):
        linea, f = self._linea(n), self._filas[n]
        o = pres.opcion(linea)
        f["subtotal"].value = _pesos((linea.get("cantidad") or 0) * (linea.get("precio") or 0)) if o else "—"
        f["subtotal"].color = None if o else TENUE
        f["precio"].disabled = f["cantidad"].disabled = not o
        f["pildoras"].controls = self._pildoras(n)
        for control in (f["subtotal"], f["pildoras"], f["precio"], f["cantidad"]):
            if en_pagina(control):
                control.update()

    def _actualizar_totales(self, actualizar=False):
        t = pres.totales(self.p)
        lineas = self.p.get("lineas") or []
        con_producto = [linea for linea in lineas if linea.get("id") is not None]
        con_faltante = sum(1 for linea in con_producto if pres.faltan(linea))
        k = self.kpi

        k["total"].poner(_pesos(t["total"]), f"Neto {_pesos(t['neto'])} · IVA {_pesos(t['iva'])}")

        con_costo = [linea for linea in con_producto if (pres.opcion(linea) or {}).get("costo")]
        if con_costo:
            costo = sum(pres.opcion(linea)["costo"] * (linea.get("cantidad") or 0) for linea in con_costo)
            venta = sum(pres.neto((linea.get("cantidad") or 0) * (linea.get("precio") or 0), self.con_iva)
                        for linea in con_costo)
            ganancia = venta - costo
            detalle = (f"margen {ganancia / venta * 100:.0f}% · costo {_pesos(costo)}" if venta else f"costo {_pesos(costo)}")
            if len(con_costo) < len(con_producto):
                detalle += f" · {len(con_costo)} de {len(con_producto)} líneas"
            k["ganancia"].poner(_pesos(ganancia), detalle, OK if ganancia > 0 else MAL)
        else:
            k["ganancia"].poner("—", "Sin costo en Odoo para estos productos")

        monto = self.oportunidad.monto
        if monto:
            diferencia = monto - t["total"]
            k["monto"].poner(_pesos(monto), f"Quedan {_pesos(diferencia)}" if diferencia >= 0
                             else f"Te pasas por {_pesos(-diferencia)}", None, OK if diferencia >= 0 else MAL)
        else:
            k["monto"].poner("—", "El organismo no informó monto")

        if con_faltante:
            detalle, color = f"{con_faltante} sin stock suficiente", MAL
        elif con_producto:
            detalle, color = "El stock alcanza", OK
        else:
            detalle, color = "Ninguna línea con producto", MAL
        k["cobertura"].poner(f"{len(con_producto)} de {len(lineas)}", detalle, None, color)

        if actualizar:
            for indicador in k.values():
                if en_pagina(indicador):
                    indicador.update()

    def _guardar(self):
        self.p["margen"] = _leer_numero(self.txt_margen.value, pres.MARGEN_POR_DEFECTO)
        self.al_guardar(self.p)
        cerrar_dialogo(self._page, self)

    def _rearmar(self):
        cerrar_dialogo(self._page, self)
        self.al_rearmar()


def abrir(page, oportunidad, presupuesto, al_guardar, al_rearmar):
    abrir_dialogo(page, DialogoPresupuesto(page, oportunidad, presupuesto, al_guardar, al_rearmar))
