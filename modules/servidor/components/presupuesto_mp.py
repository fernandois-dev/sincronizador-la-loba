"""Diálogo para revisar y ajustar el borrador de presupuesto de una oportunidad de Mercado Público.

Cada línea: lo pedido · producto elegido (desplegable con los candidatos) · cantidad · precio ·
stock (y cuánto falta) · subtotal · nota de la IA. Debajo, las referencias de precio:
  costo (última compra en Odoo) · mercado (lo ofertado en Compras Ágiles parecidas ya cerradas) ·
  tu precio neto por unidad pedida · margen, con botones para fijar el precio.
Abajo, neto/IVA/total contra el monto disponible.
"""
import asyncio

import flet as ft

from modules.mercado_publico import presupuesto as pres
from utilities import servicios
from utilities.flet_compat import abrir_dialogo, cerrar_dialogo, en_pagina

SIN_PRODUCTO = "-"
_COLOR_CONFIANZA = {"alta": ft.Colors.GREEN_600, "media": ft.Colors.AMBER_700, "baja": ft.Colors.RED_400}
_TEXTO_CONFIANZA = {"alta": "Coincide", "media": "Equivalente", "baja": "Revisar"}
_UNIDAD_TEXTO = {"litro": "litro", "galon": "galón", "unidad": "unidad", "kilo": "kilo", "metro": "metro"}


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


def _boton_chico(texto, al_click, tooltip=None):
    return ft.TextButton(texto, on_click=al_click, tooltip=tooltip,
                         style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=6, vertical=0),
                                              text_style=ft.TextStyle(size=11)))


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
        self.modal = True
        self.title = ft.Text(f"Presupuesto · {oportunidad.codigo} · {oportunidad.nombre}"[:110], size=16)
        self.txt_totales = ft.Column(spacing=2, horizontal_alignment=ft.CrossAxisAlignment.END)
        self.estado = ft.Row([], spacing=8, visible=False)
        self.txt_margen = ft.TextField(value=str(presupuesto.get("margen", pres.MARGEN_POR_DEFECTO)), width=100,
                                       dense=True, text_size=12, suffix="%", label="Margen")
        self._filas: dict[int, dict] = {}
        self.content = self._contenido()
        self.btn_referencias = ft.TextButton("Buscar precios de mercado", icon=ft.Icons.QUERY_STATS,
                                             on_click=lambda e: self._page.run_task(self.cargar_referencias),
                                             tooltip="Costo de la última compra en Odoo y lo que ofertaron otros "
                                                     "en Compras Ágiles parecidas ya cerradas (toma ~1 min)")
        self.actions = [
            self.btn_referencias,
            ft.TextButton("Copiar tabla (Excel)", icon=ft.Icons.CONTENT_COPY,
                          on_click=lambda e: servicios.copiar(page, pres.como_tabla(self.p),
                                                              "Presupuesto copiado: pégalo en Excel")),
            ft.TextButton("Volver a armar con IA", icon=ft.Icons.AUTO_AWESOME,
                          on_click=lambda e: self._rearmar()),
            ft.FilledButton("Guardar", icon=ft.Icons.SAVE, on_click=lambda e: self._guardar()),
            ft.TextButton("Cerrar", on_click=lambda e: cerrar_dialogo(page, self)),
        ]
        self._actualizar_totales()

    # ── armado ──
    def _contenido(self):
        avisos = [ft.Text(f"⚠ {a}", size=12, color=ft.Colors.AMBER_900, selectable=True)
                  for a in self.p.get("avisos") or []]
        iva = "Precios de Odoo con IVA incluido" if self.con_iva else "Precios netos"
        encabezado = ft.Row([
            ft.Text("N°", width=28, weight=ft.FontWeight.BOLD, size=12),
            ft.Text("Pedido", width=250, weight=ft.FontWeight.BOLD, size=12),
            ft.Text("Producto La Loba", width=360, weight=ft.FontWeight.BOLD, size=12),
            ft.Text("Cantidad", width=80, weight=ft.FontWeight.BOLD, size=12),
            ft.Text("Precio unit.", width=100, weight=ft.FontWeight.BOLD, size=12),
            ft.Text("Stock", width=110, weight=ft.FontWeight.BOLD, size=12),
            ft.Text("Subtotal", width=100, weight=ft.FontWeight.BOLD, size=12, text_align=ft.TextAlign.RIGHT),
        ], spacing=8)
        filas = [self._fila(linea) for linea in self.p.get("lineas") or []]
        if not filas:
            filas = [ft.Text("No hay productos que cotizar.", italic=True)]
        margen = ft.Row([
            self.txt_margen,
            _boton_chico("Aplicar costo + margen a todas", lambda e: self._aplicar_margen_todas(),
                         "Precio = costo de la última compra + este margen, en las líneas con costo"),
            ft.Text("En Mercado Público se oferta en neto: compara con el mercado en neto.", size=11, italic=True),
        ], spacing=8)
        return ft.Column(
            [*avisos,
             ft.Text(f"Revisa cada línea antes de ofertar. {iva}. Creado {self.p.get('creado', '')[:16].replace('T', ' ')}.",
                     size=12, italic=True),
             self.estado, margen,
             encabezado, ft.Divider(height=1),
             ft.Column(filas, spacing=6, scroll=ft.ScrollMode.AUTO, expand=True),
             ft.Divider(height=1),
             self.txt_totales],
            width=1110, height=600, spacing=6,
        )

    def _fila(self, linea: dict):
        n = linea["n"]
        opciones = [ft.DropdownOption(SIN_PRODUCTO, "— Sin producto (no cotizar) —")] + [
            ft.DropdownOption(str(o["id"]), f"{o['codigo'] or 's/c'} · {o['nombre']} · {_pesos(o['precio'])}")
            for o in linea.get("opciones") or []]
        producto = ft.Dropdown(
            value=str(linea["id"]) if linea.get("id") is not None else SIN_PRODUCTO, options=opciones,
            dense=True, text_size=12, width=360, menu_height=320,
            on_select=lambda e, n=n: self._cambiar_producto(n, e.control.value))
        cantidad = ft.TextField(value=_cant(linea.get("cantidad")), dense=True, text_size=12, width=80,
                                on_change=lambda e, n=n: self._cambiar_numero(n, "cantidad", e.control.value))
        precio = ft.TextField(value=str(linea.get("precio") or 0), dense=True, text_size=12, width=100, prefix="$",
                              on_change=lambda e, n=n: self._cambiar_numero(n, "precio", e.control.value))
        stock = ft.Text("", size=12, width=110)
        subtotal = ft.Text("", size=12, width=100, text_align=ft.TextAlign.RIGHT, weight=ft.FontWeight.BOLD)
        confianza = linea.get("confianza", "baja")
        nota = ft.Row([
            ft.Container(ft.Text(_TEXTO_CONFIANZA.get(confianza, confianza), size=11, color=ft.Colors.WHITE),
                         bgcolor=_COLOR_CONFIANZA.get(confianza, ft.Colors.GREY), border_radius=8,
                         padding=ft.Padding.symmetric(horizontal=6, vertical=1)),
            ft.Text(("IA: " if linea.get("origen") == "ia" and linea.get("nota") else "") + (linea.get("nota") or ""),
                    size=11,
                    italic=True, selectable=True, expand=True),
        ], spacing=6)
        referencias = ft.Row([], spacing=4, wrap=True)
        ofertas = ft.Column([], spacing=1, visible=False)
        self._filas[n] = {"stock": stock, "subtotal": subtotal, "precio": precio, "cantidad": cantidad,
                          "referencias": referencias, "ofertas": ofertas}
        self._refrescar_fila(n)
        pedido = ft.Column([
            ft.Text(f"{_cant(linea.get('cantidad_pedida', linea['cantidad']))} {linea['unidad']}".strip(),
                    size=12, weight=ft.FontWeight.BOLD),
            ft.Text(linea["pedido"], size=12, max_lines=3, overflow=ft.TextOverflow.ELLIPSIS,
                    tooltip=linea["pedido"], selectable=True),
        ], spacing=0, width=250)
        return ft.Column([
            ft.Row([ft.Text(str(n), width=28, size=12), pedido,
                    ft.Column([producto, nota], spacing=2, width=360),
                    cantidad, precio, stock, subtotal], spacing=8, vertical_alignment=ft.CrossAxisAlignment.START),
            ft.Row([ft.Container(width=36), ft.Column([referencias, ofertas], spacing=2, expand=True)]),
            ft.Divider(height=1, color=ft.Colors.with_opacity(0.3, ft.Colors.OUTLINE)),
        ], spacing=2)

    # ── referencias de precio ──
    def _referencias(self, n):
        """Textos y botones de la fila de referencias de la línea n."""
        linea = self._linea(n)
        o = pres.opcion(linea)
        if not o:
            return []
        u = pres.unidad_normal(linea["unidad"])
        por = _UNIDAD_TEXTO.get(u, u or "unidad")
        controles = []
        if o.get("costo"):
            controles.append(ft.Text(f"Costo {_pesos(o['costo'])} neto (compra {o.get('costo_fecha', '')}"
                                     f"{', ' + o['costo_proveedor'][:30] if o.get('costo_proveedor') else ''})",
                                     size=11, tooltip="Última compra confirmada en Odoo"))
        elif "costo" in o:
            controles.append(ft.Text("Sin compras en Odoo", size=11, color=ft.Colors.GREY))
        m = pres.margen(linea, self.con_iva)
        if m is not None:
            controles.append(ft.Text(f"· margen {m:.0f}%", size=11, weight=ft.FontWeight.BOLD,
                                     color=ft.Colors.RED_600 if m < 10 else ft.Colors.GREEN_700))
        mio = pres.precio_neto_por_pedida(linea, self.con_iva)
        if mio:
            controles.append(ft.Text(f"· tu precio {_pesos(mio)} neto por {por}", size=11))
        if o.get("costo"):
            controles.append(_boton_chico("costo + margen", lambda e, n=n: self._aplicar_margen(n)))

        mercado = (self.p.get("mercado") or {}).get(str(n))
        if mercado:
            r = mercado.get("resumen") or {}
            if r.get("n"):
                texto = (f"· Mercado por {_UNIDAD_TEXTO.get(r['unidad'], r['unidad'] or 'unidad')}: "
                         f"mín {_pesos(r['min'])} · mediana {_pesos(r['mediana'])} · máx {_pesos(r['max'])} "
                         f"({r['n']} oferta{'s' if r['n'] != 1 else ''} en {r['compras']} compra"
                         f"{'s' if r['compras'] != 1 else ''}"
                         + (f", {mercado['donde']}" if mercado.get("donde") else "") + ")")
                if r.get("ganadora"):
                    texto += f" · ganadora {_pesos(r['ganadora'])}"
                controles.append(ft.Text(texto, size=11, color=ft.Colors.INDIGO_700, weight=ft.FontWeight.BOLD))
                controles.append(_boton_chico("= mediana", lambda e, n=n: self._aplicar_mediana(n),
                                              "Fija tu precio para quedar en la mediana del mercado"))
            else:
                otras = r.get("otras_unidades")
                controles.append(ft.Text(
                    f"· Mercado: sin ofertas comparables para “{mercado.get('consulta', '')}”"
                    + (f" ({otras} en otra unidad)" if otras else ""), size=11, color=ft.Colors.GREY))
            if mercado.get("ofertas"):
                controles.append(_boton_chico("ver ofertas", lambda e, n=n: self._ver_ofertas(n)))
        return controles

    def _ver_ofertas(self, n):
        f = self._filas[n]
        mercado = (self.p.get("mercado") or {}).get(str(n)) or {}
        f["ofertas"].controls = [
            ft.Text(f"{o['fecha']} · {o['organismo'][:40]} · {_cant(o['cantidad'])} {o['unidad']} "
                    f"{o['producto'][:50]} · {_pesos(o['precio_neto'])} neto · {o['proveedor'][:30]}"
                    + (" ✓ seleccionado" if o.get("seleccionado") else ""), size=11, selectable=True)
            for o in sorted(mercado.get("ofertas") or [], key=lambda o: o["precio_neto"])[:25]]
        f["ofertas"].visible = not f["ofertas"].visible
        if en_pagina(f["ofertas"]):
            f["ofertas"].update()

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
        self.al_guardar(self.p)
        self._avisar(" · ".join(avisos) if avisos else "Precios de referencia actualizados y guardados.",
                     color=ft.Colors.AMBER_900 if avisos else ft.Colors.GREEN_700)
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
        if not o:
            f["stock"].value, f["stock"].color = "", None
            f["subtotal"].value = "—"
        else:
            falta = pres.faltan(linea)
            if o.get("stock") is None:
                f["stock"].value, f["stock"].color = "sin dato", ft.Colors.GREY
            elif falta:
                f["stock"].value = f"{_cant(max(o['stock'], 0))} · faltan {_cant(falta)}"
                f["stock"].color = ft.Colors.RED_600
            else:
                f["stock"].value, f["stock"].color = f"{_cant(o['stock'])} · alcanza", ft.Colors.GREEN_700
            f["subtotal"].value = _pesos((linea.get("cantidad") or 0) * (linea.get("precio") or 0))
        f["referencias"].controls = self._referencias(n)
        for control in (f["stock"], f["subtotal"], f["referencias"]):
            if en_pagina(control):
                control.update()

    def _actualizar_totales(self, actualizar=False):
        t = pres.totales(self.p)
        monto = self.oportunidad.monto
        con_producto = sum(1 for linea in self.p.get("lineas") or [] if linea.get("id") is not None)
        con_faltante = sum(1 for linea in self.p.get("lineas") or [] if pres.faltan(linea))
        controles = [
            ft.Text(f"{con_producto} de {len(self.p.get('lineas') or [])} líneas con producto"
                    + (f" · {con_faltante} sin stock suficiente" if con_faltante else ""), size=12),
            ft.Text(f"Neto {_pesos(t['neto'])}   ·   IVA {_pesos(t['iva'])}   ·   Total {_pesos(t['total'])}",
                    size=14, weight=ft.FontWeight.BOLD),
        ]
        con_costo = [linea for linea in self.p.get("lineas") or []
                     if linea.get("id") is not None and (pres.opcion(linea) or {}).get("costo")]
        if con_costo:
            costo = sum(pres.opcion(linea)["costo"] * (linea.get("cantidad") or 0) for linea in con_costo)
            venta = sum(pres.neto((linea.get("cantidad") or 0) * (linea.get("precio") or 0), self.con_iva)
                        for linea in con_costo)
            ganancia = venta - costo
            parcial = f" (en {len(con_costo)} de {con_producto} líneas con costo)" if len(con_costo) < con_producto else ""
            controles.append(ft.Text(
                f"Costo {_pesos(costo)} neto → ganancia {_pesos(ganancia)}"
                + (f" ({ganancia / venta * 100:.0f}% del neto)" if venta else "") + parcial,
                size=12, color=ft.Colors.GREEN_700 if ganancia > 0 else ft.Colors.RED_600))
        if monto:
            diferencia = monto - t["total"]
            controles.append(ft.Text(
                f"Monto disponible {_pesos(monto)} → " + (f"quedan {_pesos(diferencia)}" if diferencia >= 0
                                                         else f"te pasas por {_pesos(-diferencia)}"),
                size=12, color=ft.Colors.GREEN_700 if diferencia >= 0 else ft.Colors.RED_600))
        self.txt_totales.controls = controles
        if actualizar and en_pagina(self.txt_totales):
            self.txt_totales.update()

    def _guardar(self):
        self.p["margen"] = _leer_numero(self.txt_margen.value, pres.MARGEN_POR_DEFECTO)
        self.al_guardar(self.p)
        cerrar_dialogo(self._page, self)

    def _rearmar(self):
        cerrar_dialogo(self._page, self)
        self.al_rearmar()


def abrir(page, oportunidad, presupuesto, al_guardar, al_rearmar):
    abrir_dialogo(page, DialogoPresupuesto(page, oportunidad, presupuesto, al_guardar, al_rearmar))
