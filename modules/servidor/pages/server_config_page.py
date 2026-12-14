"""
Sistema → Configuración: todos los parámetros del programa en una sola pantalla.

A la izquierda, los grupos (Archivos, Odoo, Google, Empresa, Impresora, Mercado Libre,
Mercado Público, Asistente IA, Reportes por correo, Sistema), cada uno con su estado.
A la derecha, los campos del grupo elegido, con una ayuda y el archivo donde se guarda.
Arriba, "Guardar cambios" guarda de una vez todo lo modificado en cualquier grupo.

Los parámetros se definen en utilities/parametros.py: la pantalla se arma sola desde ahí.
"""
import os

import flet as ft

from modules.mercado_publico import revision as revision_mp
from modules.servidor.components import config_mp
from modules.servidor.printer import get_impresoras_disponibles
from utilities import carpeta_datos, parametros as P
from utilities.flet_compat import PaginaFija, abrir_dialogo, en_pagina

ANCHO_CAMPO = 460
ANCHO_MENU = 240
VACIO = "__vacio__"                 # opción "sin definir" de las listas desplegables
GRIS = ft.Colors.ON_SURFACE_VARIANT
AMBAR = ft.Colors.AMBER_800
VERDE = ft.Colors.GREEN_700
ARCHIVOS = "archivos"


class ServerConfigPage(PaginaFija, ft.Container):
    titulo = "Configuración"

    def __init__(self, page=None, params={}):
        super().__init__()
        self.page = page
        self.expand = True
        self.originales = P.leer_todos()
        self.campos = {}                      # id → control
        self.avanzados_abiertos = set()       # grupos con "Opciones avanzadas" abiertas
        self.grupo_actual = params.get("grupo") if params.get("grupo") in self._ids_grupos() else ARCHIVOS
        for p in P.PARAMETROS.values():
            self.campos[p.id] = self._crear_campo(p)

        # Archivos
        self.txt_archivos = ft.Text("", size=12)
        self._actualizar_estado_archivos()
        # Mercado Público (filtro de palabras y prueba del ticket: diálogo aparte)
        self.txt_mp = ft.Text("", size=11, color=GRIS)
        self._actualizar_estado_mp()

        # barra superior
        self.txt_pendientes = ft.Text("", size=12, color=AMBAR)
        self.btn_descartar = ft.TextButton("Descartar", icon=ft.Icons.UNDO, on_click=self.descartar, disabled=True)
        self.btn_guardar = ft.Button(content="Guardar cambios", icon=ft.Icons.SAVE, on_click=self.save_config,
                                     disabled=True)
        barra = ft.Row(
            [ft.Text("Los cambios se guardan en la carpeta de datos del programa.", size=12, color=GRIS, expand=True),
             self.txt_pendientes, self.btn_descartar, self.btn_guardar],
            vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=10,
        )

        self.menu = ft.Column(spacing=2, width=ANCHO_MENU, scroll=ft.ScrollMode.AUTO)
        self.panel = ft.Column(spacing=14, expand=True, scroll=ft.ScrollMode.AUTO)
        self.content = ft.Column(
            expand=True, spacing=10,
            controls=[
                barra,
                ft.Divider(height=1),
                ft.Row([self.menu, ft.VerticalDivider(width=1), self.panel], expand=True,
                       vertical_alignment=ft.CrossAxisAlignment.START, spacing=16),
            ],
        )
        self._armar_menu()
        self._armar_panel()

    # ───────────────────────────── campos
    @staticmethod
    def _ids_grupos():
        return [ARCHIVOS] + [g.id for g in P.GRUPOS]

    def _crear_campo(self, p: P.Parametro):
        original = self.originales.get(p.id, "")
        if p.tipo == P.SI_NO:
            return ft.Switch(value=P.es_si(p, original), on_change=self._al_cambiar)
        if p.tipo in (P.OPCIONES, P.IMPRESORA):
            opciones = list(p.opciones)
            if p.tipo == P.IMPRESORA:
                nombres = get_impresoras_disponibles()
                if original and original not in nombres:
                    nombres.append(original)
                opciones = [(n, n) for n in nombres]
            textos = dict(opciones)
            vacio = (f"Por defecto ({textos.get(p.defecto, p.defecto)})" if p.defecto else "Sin definir")
            if original and original not in textos:
                opciones.append((original, original))
            return ft.Dropdown(
                label=p.etiqueta, width=ANCHO_CAMPO, value=original or VACIO,
                options=[ft.DropdownOption(key=VACIO, text=vacio)]
                + [ft.DropdownOption(key=k, text=t) for k, t in opciones],
                on_select=self._al_cambiar,
            )
        return ft.TextField(
            label=p.etiqueta + (" *" if p.obligatorio else ""), value=original, width=ANCHO_CAMPO,
            password=p.tipo == P.SECRETO, can_reveal_password=p.tipo == P.SECRETO,
            hint_text=f"Por defecto: {p.defecto}" if p.defecto else None,
            keyboard_type=ft.KeyboardType.NUMBER if p.tipo in (P.ENTERO, P.DECIMAL) else None,
            on_change=self._al_cambiar,
        )

    def valor(self, p: P.Parametro) -> str:
        """Lo que hay en el campo, como se escribiría en el archivo."""
        c = self.campos[p.id]
        if p.tipo == P.SI_NO:
            return p.valor_si if c.value else p.valor_no
        if isinstance(c, ft.Dropdown):
            return "" if c.value in (None, VACIO) else c.value
        return (c.value or "").strip()

    def _cambio(self, p: P.Parametro) -> bool:
        original = self.originales.get(p.id, "")
        if p.tipo == P.SI_NO:
            return P.es_si(p, original) != bool(self.campos[p.id].value)
        return self.valor(p) != original

    def cambios(self) -> dict:
        return {p.id: self.valor(p) for p in P.PARAMETROS.values() if self._cambio(p)}

    def _al_cambiar(self, e=None):
        p = next((p for p in P.PARAMETROS.values() if self.campos[p.id] is getattr(e, "control", None)), None)
        if p is not None and isinstance(self.campos[p.id], ft.TextField):
            self.campos[p.id].error = P.validar(p, self.valor(p)) or None
        self._refrescar_estado()

    def _refrescar_estado(self):
        n = len(self.cambios())
        self.txt_pendientes.value = "" if not n else ("1 cambio sin guardar" if n == 1 else f"{n} cambios sin guardar")
        self.btn_guardar.disabled = self.btn_descartar.disabled = n == 0
        self._armar_menu()
        if en_pagina(self):
            self.page.update()

    # ───────────────────────────── menú de grupos
    def _estado_grupo(self, grupo_id):
        """(texto, color) que se muestra bajo el nombre del grupo."""
        if grupo_id == ARCHIVOS:
            faltan = carpeta_datos.faltantes()
            return ("Falta " + ", ".join(faltan), AMBAR) if faltan else ("Listo", VERDE)
        grupo = next(g for g in P.GRUPOS if g.id == grupo_id)
        pendientes = sum(self._cambio(p) for p in grupo.parametros)
        if pendientes:
            return ("Sin guardar", AMBAR)
        faltan = [p for p in grupo.parametros if p.obligatorio and not self.originales.get(p.id)]
        if faltan:
            return (f"Falta completar ({len(faltan)})", AMBAR)
        basicos = [p for p in grupo.parametros if not p.avanzado]
        llenos = sum(1 for p in basicos if self.originales.get(p.id) or p.tipo == P.SI_NO or p.defecto)
        return (("Completo", VERDE) if llenos == len(basicos) else (f"{llenos} de {len(basicos)} definidos", GRIS))

    def _armar_menu(self):
        items = [(ARCHIVOS, "Archivos", ft.Icons.FOLDER_SPECIAL)] + \
                [(g.id, g.titulo, getattr(ft.Icons, g.icono)) for g in P.GRUPOS]
        self.menu.controls = []
        for gid, titulo, icono in items:
            texto, color = self._estado_grupo(gid)
            elegido = gid == self.grupo_actual
            self.menu.controls.append(ft.Container(
                padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                border_radius=8,
                bgcolor=ft.Colors.SECONDARY_CONTAINER if elegido else None,
                on_click=lambda e, g=gid: self.elegir_grupo(g),
                content=ft.Row([
                    ft.Icon(icono, size=20),
                    ft.Column([ft.Text(titulo, size=13, weight=ft.FontWeight.W_600 if elegido else None),
                               ft.Text(texto, size=11, color=color)], spacing=0, expand=True),
                ], spacing=10),
            ))

    def elegir_grupo(self, grupo_id):
        self.grupo_actual = grupo_id
        self._armar_menu()
        self._armar_panel()
        if en_pagina(self):
            self.page.update()

    # ───────────────────────────── panel del grupo
    def _encabezado(self, titulo, icono, descripcion):
        return [ft.Row([ft.Icon(icono, size=24), ft.Text(titulo, size=20, weight=ft.FontWeight.BOLD)], spacing=10),
                ft.Text(descripcion, size=13, color=GRIS)]

    @staticmethod
    def _nota(texto):
        return ft.Container(
            width=ANCHO_CAMPO, padding=10, border_radius=8, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGH,
            content=ft.Row([ft.Icon(ft.Icons.INFO_OUTLINE, size=16, color=GRIS),
                            ft.Text(texto, size=12, color=GRIS, expand=True)], spacing=8,
                           vertical_alignment=ft.CrossAxisAlignment.START),
        )

    def _fila_campo(self, p: P.Parametro):
        control = self.campos[p.id]
        pie = " · ".join(x for x in (p.ayuda, "Se aplica al reiniciar el programa." if p.reiniciar else "") if x)
        if isinstance(control, ft.Switch):
            arriba = ft.Row([ft.Text(p.etiqueta, size=14, expand=True), control], width=ANCHO_CAMPO,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER)
        else:
            arriba = control
        return ft.Column(spacing=2, controls=[
            arriba,
            *([ft.Text(pie, size=11, color=GRIS, width=ANCHO_CAMPO)] if pie else []),
            ft.Text(p.donde, size=10, color=ft.Colors.OUTLINE, italic=True, selectable=True),
        ])

    def _armar_panel(self):
        if self.grupo_actual == ARCHIVOS:
            self.panel.controls = self._panel_archivos()
            return
        grupo = next(g for g in P.GRUPOS if g.id == self.grupo_actual)
        controles = self._encabezado(grupo.titulo, getattr(ft.Icons, grupo.icono), grupo.descripcion)
        if grupo.nota:
            controles.append(self._nota(grupo.nota))
        controles += [self._fila_campo(p) for p in grupo.parametros if not p.avanzado]
        avanzados = [p for p in grupo.parametros if p.avanzado]
        if avanzados:
            abiertos = grupo.id in self.avanzados_abiertos
            controles.append(ft.TextButton(
                ("Ocultar" if abiertos else "Ver") + f" opciones avanzadas ({len(avanzados)})",
                icon=ft.Icons.EXPAND_LESS if abiertos else ft.Icons.TUNE,
                on_click=lambda e, g=grupo.id: self._alternar_avanzados(g)))
            if abiertos:
                controles += [self._fila_campo(p) for p in avanzados]
        if grupo.id == "mercado_publico":
            controles.append(ft.Row([
                ft.Button(content="Filtro y prueba del ticket…", icon=ft.Icons.GAVEL,
                          on_click=lambda e: config_mp.abrir(self.page, al_guardar=self._refrescar_mp)),
                ft.Container(self.txt_mp, expand=True),
            ], width=ANCHO_CAMPO, spacing=12))
        self.panel.controls = controles

    def _alternar_avanzados(self, grupo_id):
        self.avanzados_abiertos ^= {grupo_id}
        self._armar_panel()
        if en_pagina(self):
            self.page.update()

    def _panel_archivos(self):
        lineas = ft.Column(spacing=4, controls=[
            ft.Text(f"• {nombre}: {para}", size=12) for nombre, _, para in carpeta_datos.ARCHIVOS])
        return self._encabezado("Archivos", ft.Icons.FOLDER_SPECIAL,
                                "Dónde guarda el programa su configuración.") + [
            ft.Text("Carpeta de datos", size=13, weight=ft.FontWeight.W_600),
            ft.Text(str(carpeta_datos.carpeta()), size=12, selectable=True),
            lineas,
            self.txt_archivos,
            self._nota("credentials.json (la cuenta de servicio de Google) se importa como archivo. "
                       "Todo lo demás se puede completar en los otros grupos de esta pantalla; "
                       "también puedes importar un server_settings.cfg o un .env: se combina con el actual "
                       "y lo del archivo elegido manda."),
            ft.Row([
                ft.Button(content="Importar archivos…", icon=ft.Icons.UPLOAD_FILE,
                          tooltip="credentials.json, server_settings.cfg o .env",
                          on_click=self.importar_archivos),
                ft.Button(content="Abrir carpeta", icon=ft.Icons.FOLDER_OPEN,
                          on_click=lambda e: carpeta_datos.abrir_carpeta()),
            ], wrap=True),
        ]

    # ───────────────────────────── estados auxiliares
    def _actualizar_estado_mp(self):
        valores = revision_mp.valores_config()
        if valores["MP_TICKET"]:
            comunas = valores["MP_COMUNAS"] or "Talca y alrededores"
            self.txt_mp.value = f"Ticket {config_mp.ticket_oculto(valores['MP_TICKET'])} · comunas: {comunas}"
        else:
            self.txt_mp.value = "Sin ticket: la revisión de licitaciones y Compra Ágil no funciona"

    def _refrescar_mp(self):
        """El diálogo de Mercado Público guardó en el .env: se releen los valores."""
        pendientes = self.cambios()
        self._recargar_valores(conservar=pendientes)
        self._actualizar_estado_mp()
        self._armar_panel()
        self._refrescar_estado()

    def _actualizar_estado_archivos(self):
        partes = []
        for nombre, obligatorio, _ in carpeta_datos.ARCHIVOS:
            if not carpeta_datos.ruta(nombre).exists():
                estado = "falta" if obligatorio else "no está (opcional)"
            elif nombre == "server_settings.cfg" and carpeta_datos.odoo_incompleto():
                estado = "sin [ODOO] completo"
            else:
                estado = "ok"
            partes.append(f"{nombre}: {estado}")
        self.txt_archivos.value = "  ·  ".join(partes)

    def _recargar_valores(self, conservar=None):
        """Relee los archivos y pone esos valores en los campos (salvo los de `conservar`)."""
        conservar = conservar or {}
        self.originales = P.leer_todos()
        for p in P.PARAMETROS.values():
            if p.id in conservar:
                continue
            c = self.campos[p.id]
            original = self.originales.get(p.id, "")
            if p.tipo == P.SI_NO:
                c.value = P.es_si(p, original)
            elif isinstance(c, ft.Dropdown):
                if original and original not in {o.key for o in c.options}:
                    c.options.append(ft.DropdownOption(key=original, text=original))
                c.value = original or VACIO
            else:
                c.value = original
                c.error = None

    # ───────────────────────────── acciones
    def save_config(self, e=None):
        """Guarda todo lo modificado, en cualquier grupo."""
        cambios = self.cambios()
        if not cambios:
            return
        errores = [(p, P.validar(p, cambios[p.id])) for p in (P.PARAMETROS[i] for i in cambios)]
        errores = [(p, m) for p, m in errores if m]
        if errores:
            for p, m in errores:
                if isinstance(self.campos[p.id], ft.TextField):
                    self.campos[p.id].error = m
            primero = next(g.id for g in P.GRUPOS if errores[0][0] in g.parametros)
            if errores[0][0].avanzado:
                self.avanzados_abiertos.add(primero)
            self.elegir_grupo(primero)
            abrir_dialogo(self.page, ft.SnackBar(ft.Text(f"Revisa {errores[0][0].etiqueta}: {errores[0][1]}"),
                                                 bgcolor=ft.Colors.ERROR))
            return
        try:
            guardados = P.guardar(cambios)
        except Exception as exc:
            abrir_dialogo(self.page, ft.SnackBar(ft.Text(f"No se pudo guardar: {exc}"), bgcolor=ft.Colors.ERROR))
            return
        self._recargar_valores()
        self._actualizar_estado_archivos()
        self._actualizar_estado_mp()
        self._armar_panel()
        self._refrescar_estado()
        n = len(guardados)
        mensaje = "Guardado 1 cambio." if n == 1 else f"Guardados {n} cambios."
        if any(p.reiniciar for p in guardados):
            mensaje += " Algunos se aplican al reiniciar el programa."
        abrir_dialogo(self.page, ft.SnackBar(ft.Text(mensaje)))

    def descartar(self, e=None):
        self._recargar_valores()
        self._armar_panel()
        self._refrescar_estado()

    def importar_archivos(self, e=None):
        """Elige uno o más archivos y los copia a la carpeta de datos; luego recarga la página."""
        async def _elegir():
            archivos = await ft.FilePicker().pick_files(
                dialog_title="Elige credentials.json, server_settings.cfg y/o .env",
                allow_multiple=True,
            )
            rutas = [a.path for a in (archivos or []) if a.path]
            if not rutas:
                return
            guardados, errores = [], []
            for ruta in rutas:
                try:
                    guardados.append(carpeta_datos.importar(ruta))
                except Exception as exc:
                    errores.append(str(exc))
            if guardados:
                # Que Odoo y Google tomen los archivos nuevos en la próxima llamada.
                from modules.servidor import google_sheet, odoo
                odoo._connection.invalidate()
                google_sheet._conexion.clear()
                if ".env" in guardados:
                    from dotenv import dotenv_values
                    for k, v in dotenv_values(carpeta_datos.carpeta() / ".env").items():
                        if v is not None:
                            os.environ[k] = v
            mensaje = ("Guardado: " + ", ".join(guardados) + ". ") if guardados else ""
            mensaje += " ".join(errores)
            abrir_dialogo(self.page, ft.SnackBar(
                ft.Text(mensaje.strip()),
                bgcolor=ft.Colors.ERROR if errores else None,
            ))
            # Recarga la página para mostrar los valores nuevos.
            self.page.custom_go("/sistema/configuracion")

        self.page.run_task(_elegir)

    def atajos(self):
        return {"f8": lambda: self.page.custom_go("/"), "ctrl+s": self.save_config}

    def close_window(self, e=None):
        self.page.custom_go("/")
