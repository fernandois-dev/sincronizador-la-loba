"""Diálogo para revisar y ajustar el borrador de presupuesto de una oportunidad de Mercado Público.

Cada línea: lo pedido · producto elegido (desplegable con los candidatos) · cantidad · precio ·
stock (y cuánto falta) · subtotal · nota de la IA. Abajo, neto/IVA/total contra el monto disponible.
"""
import flet as ft

from modules.mercado_publico import presupuesto as pres
from utilities import servicios
from utilities.flet_compat import abrir_dialogo, cerrar_dialogo, en_pagina

SIN_PRODUCTO = "-"
_COLOR_CONFIANZA = {"alta": ft.Colors.GREEN_600, "media": ft.Colors.AMBER_700, "baja": ft.Colors.RED_400}
_TEXTO_CONFIANZA = {"alta": "Coincide", "media": "Equivalente", "baja": "Revisar"}


def _pesos(n) -> str:
    return f"${round(n or 0):,.0f}".replace(",", ".")


def _cant(n) -> str:
    return pres._fmt(n) if n is not None else ""


def _leer_numero(texto: str, defecto: float = 0.0) -> float:
    limpio = (texto or "").replace("$", "").replace(".", "").replace(" ", "").replace(",", ".")
    try:
        return max(0.0, float(limpio))
    except ValueError:
        return defecto


class DialogoPresupuesto(ft.AlertDialog):
    def __init__(self, page: ft.Page, oportunidad, presupuesto: dict, al_guardar, al_rearmar):
        super().__init__()
        self._page = page
        self.oportunidad = oportunidad
        self.p = presupuesto
        self.al_guardar = al_guardar
        self.al_rearmar = al_rearmar
        self.modal = True
        self.title = ft.Text(f"Presupuesto · {oportunidad.codigo} · {oportunidad.nombre}"[:110], size=16)
        self.txt_totales = ft.Column(spacing=2, horizontal_alignment=ft.CrossAxisAlignment.END)
        self._filas: dict[int, dict] = {}
        self.content = self._contenido()
        self.actions = [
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
        iva = "Precios de Odoo con IVA incluido" if self.p.get("precios_con_iva", True) else "Precios netos"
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
        return ft.Column(
            [*avisos,
             ft.Text(f"Revisa cada línea antes de ofertar. {iva}. Creado {self.p.get('creado', '')[:16].replace('T', ' ')}.",
                     size=12, italic=True),
             encabezado, ft.Divider(height=1),
             ft.Column(filas, spacing=6, scroll=ft.ScrollMode.AUTO, expand=True),
             ft.Divider(height=1),
             self.txt_totales],
            width=1110, height=560, spacing=6,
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
            ft.Text(("IA: " if linea.get("origen") == "ia" else "") + (linea.get("nota") or ""), size=11,
                    italic=True, selectable=True, expand=True),
        ], spacing=6)
        self._filas[n] = {"stock": stock, "subtotal": subtotal, "precio": precio, "cantidad": cantidad}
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
            ft.Divider(height=1, color=ft.Colors.with_opacity(0.3, ft.Colors.OUTLINE)),
        ], spacing=4)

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
        for control in (f["stock"], f["subtotal"]):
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
        self.al_guardar(self.p)
        cerrar_dialogo(self._page, self)

    def _rearmar(self):
        cerrar_dialogo(self._page, self)
        self.al_rearmar()


def abrir(page, oportunidad, presupuesto, al_guardar, al_rearmar):
    abrir_dialogo(page, DialogoPresupuesto(page, oportunidad, presupuesto, al_guardar, al_rearmar))
