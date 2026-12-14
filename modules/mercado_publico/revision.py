"""Revisión de Mercado Público: busca, filtra y guarda en OportunidadMP.

Configuración en el .env (se lee cada vez, así un cambio no exige reiniciar):

    MP_TICKET=...                      ticket personal (Clave Única en chilecompra.cl/api)
    MP_COMUNAS=Talca,San Clemente,...  opcional; por defecto Talca y alrededores.
                                       "todas" = sin filtro de comuna.
    MP_REGION=7                        opcional; por defecto 7 (Maule). "todas" = todo Chile.

``revisar()`` es bloqueante (llamarla con ``asyncio.to_thread``).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from logger_config import get_logger

from .cliente import ClienteMP, ErrorMP, hace
from .filtros import Filtro, normalizar
from .zona import REGION_MAULE, ZONA_TALCA, Zona, comunas_en

logger = get_logger(__name__)

CHILE = ZoneInfo("America/Santiago")

REGIONES = {1: "tarapaca", 2: "antofagasta", 3: "atacama", 4: "coquimbo", 5: "valparaiso",
            6: "libertador", 7: "maule", 8: "biobio", 9: "araucania", 10: "los lagos",
            11: "aysen", 12: "magallanes", 13: "metropolitana", 14: "los rios",
            15: "arica", 16: "nuble"}

URL_LICITACION = ("https://www.mercadopublico.cl/Procurement/Modules/RFB/"
                  "DetailsAcquisition.aspx?idlicitacion={}")
URL_COMPRA_AGIL = "https://buscador.mercadopublico.cl/ficha?code={}"   # verificar con una real

LICITACION = "Licitación"
COMPRA_AGIL = "Compra Ágil"
NOMBRE_FUENTE = {LICITACION: LICITACION, COMPRA_AGIL: COMPRA_AGIL}
HORAS_COMPRA_AGIL = 7 * 24   # las Compras Ágiles duran pocos días: con una semana alcanza


# ─────────────────────────────────────────────────────────────── configuración
class ConfigMPError(Exception):
    """Falta el ticket u otro dato de configuración."""


@dataclass
class ConfigMP:
    ticket: str
    regiones: list[int] = field(default_factory=lambda: [REGION_MAULE])
    comunas: list[str] = field(default_factory=lambda: list(ZONA_TALCA))

    @property
    def zona(self) -> Zona | None:
        return Zona(self.comunas) if self.comunas else None


def leer_config() -> ConfigMP:
    """Lee MP_* del .env de la carpeta de datos (las variables de entorno mandan)."""
    from dotenv import dotenv_values
    from modules.mercadolibre.rutas import raiz

    valores = {k: v for k, v in dotenv_values(raiz() / ".env").items() if v is not None}
    valores.update({k: v for k, v in os.environ.items() if k.startswith("MP_")})

    ticket = (valores.get("MP_TICKET") or "").strip()
    if not ticket:
        raise ConfigMPError("Falta MP_TICKET en el archivo .env. El ticket se pide con Clave Única "
                            "en https://www.chilecompra.cl/api/ y llega por correo.")
    region = (valores.get("MP_REGION") or "").strip().lower()
    comunas = (valores.get("MP_COMUNAS") or "").strip()
    return ConfigMP(
        ticket=ticket,
        regiones=[] if region == "todas" else [int(r) for r in region.split(",") if r.strip()] or [REGION_MAULE],
        comunas=[] if comunas.lower() == "todas" else
                [c.strip() for c in comunas.split(",") if c.strip()] or list(ZONA_TALCA),
    )


# ─────────────────────────────────────────────────────────────── entrega
def entrega(fuente: str, datos: dict) -> tuple[str, str]:
    """(plazo, dirección) de entrega según lo que trae la API.

    Compra Ágil trae `entrega.plazo_entrega_dias`. Las licitaciones no traen el plazo
    (está en las bases, en los adjuntos): se muestra la adjudicación estimada.
    """
    datos = datos or {}
    if fuente == COMPRA_AGIL:
        e = datos.get("entrega") or {}
        dias = e.get("plazo_entrega_dias")
        plazo = f"{dias} día{'s' if str(dias) != '1' else ''}" if dias not in (None, "") else ""
        return plazo, e.get("direccion_entrega") or ""
    f = datos.get("Fechas") or {}
    adj = _fecha(f.get("FechaEstimadaAdjudicacion") or f.get("FechaAdjudicacion"))
    plazo = f"Ver bases · adj. {adj:%d-%m-%Y}" if adj else ("Ver bases" if datos else "")
    return plazo, datos.get("DireccionEntrega") or ""


def _archivo_env():
    from modules.mercadolibre.rutas import raiz
    return raiz() / ".env"


def valores_config() -> dict:
    """MP_TICKET / MP_COMUNAS / MP_REGION tal como están (sin validar), para mostrarlos en pantalla."""
    from dotenv import dotenv_values
    ruta = _archivo_env()
    valores = {k: v for k, v in (dotenv_values(ruta) if ruta.exists() else {}).items() if v is not None}
    valores.update({k: v for k, v in os.environ.items() if k.startswith("MP_")})
    return {k: (valores.get(k) or "").strip() for k in ("MP_TICKET", "MP_COMUNAS", "MP_REGION")}


def guardar_config(ticket: str, comunas: str | None = None) -> None:
    """Guarda el ticket (y las comunas) en el .env de la carpeta de datos, sin tocar las demás
    claves. Ese archivo no lo reemplazan las actualizaciones del programa."""
    from dotenv import set_key, unset_key
    ruta = _archivo_env()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.touch(exist_ok=True)
    cambios = {"MP_TICKET": (ticket or "").strip()}
    if comunas is not None:
        cambios["MP_COMUNAS"] = ", ".join(c.strip() for c in comunas.split(",") if c.strip())
    for clave, valor in cambios.items():
        if valor:
            set_key(str(ruta), clave, valor, quote_mode="never")
            os.environ[clave] = valor            # el .env ya cargado al abrir no se relee solo
        else:
            unset_key(str(ruta), clave, quote_mode="never")
            os.environ.pop(clave, None)


# ── filtro de palabras (no es secreto: va en un JSON aparte en la carpeta de datos) ──
ARCHIVO_FILTRO = "mercado_publico_filtro.json"


def _archivo_filtro():
    from modules.mercadolibre.rutas import raiz
    return raiz() / ARCHIVO_FILTRO


def cargar_filtro() -> Filtro:
    """El filtro guardado desde la app; si no hay (o está dañado), el que viene por defecto."""
    ruta = _archivo_filtro()
    if not ruta.exists():
        return Filtro()
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        return Filtro.desde_textos(datos.get("palabras", ""), datos.get("excluir", ""),
                                   datos.get("excluir_siempre", "")) if datos.get("palabras") else Filtro()
    except (ValueError, OSError) as e:
        logger.warning("No se pudo leer %s (%s): se usa el filtro por defecto.", ruta.name, e)
        return Filtro()


def guardar_filtro(filtro: Filtro | None) -> None:
    """Guarda el filtro; None vuelve al de por defecto (borra el archivo)."""
    ruta = _archivo_filtro()
    if filtro is None:
        if ruta.exists():
            ruta.unlink()
        return
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(filtro.a_textos(), ensure_ascii=False, indent=2), encoding="utf-8")


def filtro_personalizado() -> bool:
    return _archivo_filtro().exists()


# Licitación conocida para probar el ticket con una sola consulta liviana
CODIGO_PRUEBA = "1080936-53-LP26"


def probar_ticket(ticket: str, cliente: ClienteMP | None = None) -> str:
    """Hace una consulta para confirmar que el ticket funciona. Lanza ErrorMP si no."""
    if not (ticket or "").strip():
        raise ErrorMP("Escribe el ticket.")
    mp = cliente or ClienteMP(ticket.strip(), reintentos=2, pausa=0)
    mp.licitacion(CODIGO_PRUEBA)
    return "El ticket funciona: Mercado Público respondió."


# ─────────────────────────────────────────────────────────────── guardado
def _fecha(valor) -> datetime | None:
    """Fechas de la API → hora de Chile sin zona (la base usa USE_TZ = False)."""
    if not valor:
        return None
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone(CHILE).replace(tzinfo=None) if d.tzinfo else d


def _monto(valor) -> int | None:
    try:
        return int(round(float(valor))) if valor not in (None, "") else None
    except (TypeError, ValueError):
        return None


class AlmacenDjango:
    """Guarda en el modelo OportunidadMP."""

    def __init__(self):
        from modules.servidor.models import OportunidadMP
        self.modelo = OportunidadMP

    def existe(self, fuente: str, codigo: str) -> bool:
        return self.modelo.objects.filter(fuente=fuente, codigo=codigo).exists()

    def guardar(self, op: dict) -> bool:
        """Crea o actualiza. No pisa el seguimiento que puso el usuario. True si es nueva."""
        ahora = datetime.now()
        valores = {
            "nombre": (op.get("nombre") or "")[:500],
            "organismo": (op.get("organismo") or "")[:255],
            "region": (op.get("region") or "")[:100],
            "comuna": (op.get("comuna") or "")[:100],
            "monto": _monto(op.get("monto")),
            "moneda": (op.get("moneda") or "")[:10],
            "fecha_publicacion": _fecha(op.get("fecha_publicacion")),
            "fecha_cierre": _fecha(op.get("fecha_cierre")),
            "estado": (op.get("estado") or "")[:50],
            "coincidencias": ", ".join(p.rstrip("*") for p in op.get("coincidencias") or [])[:255],
            "productos": (op.get("productos") or "")[:4000],
            "url": (op.get("url") or "")[:300],
            "entrega": entrega(op["fuente"], op.get("datos"))[0][:60],
            "datos": json.dumps(op["datos"], ensure_ascii=False) if op.get("datos") else "",
            "ultima_vez": ahora,
        }
        obj, nueva = self.modelo.objects.get_or_create(
            fuente=op["fuente"], codigo=op["codigo"],
            defaults={**valores, "primera_vez": ahora,
                      "seguimiento": op.get("seguimiento") or self.modelo.SEGUIMIENTO_NUEVA})
        if not nueva:
            for k, v in valores.items():
                setattr(obj, k, v)
            if op.get("seguimiento"):
                obj.seguimiento = op["seguimiento"]
            obj.save()
        return nueva


# ─────────────────────────────────────────────────────────────── licitaciones
def _nada(texto: str) -> None:
    pass


def revisar_licitaciones(mp: ClienteMP, filtro: Filtro, almacen, regiones: list[int],
                         zona: Zona | None = None, progreso=_nada) -> list[dict]:
    """1 consulta para el listado + 1 por cada licitación nueva que calce por nombre."""
    fuera_zona = "fuera_region"
    encontradas = []
    progreso("Licitaciones: leyendo el listado de activas...")
    candidatas = [lic for lic in mp.licitaciones_activas()
                  if lic.get("CodigoExterno") and filtro.coincidencias(lic.get("Nombre", ""))
                  and not almacen.existe(LICITACION, lic["CodigoExterno"])]   # conocidas: no gastar consulta
    for n, lic in enumerate(candidatas, 1):
        progreso(f"Licitaciones: {n} de {len(candidatas)} por revisar "
                 f"({len(encontradas)} en tu zona)")
        codigo, nombre = lic["CodigoExterno"], lic.get("Nombre", "")
        det = mp.licitacion(codigo) or lic
        comprador = det.get("Comprador") or {}
        region = comprador.get("RegionUnidad") or ""
        comuna = comprador.get("ComunaUnidad") or ""
        fuera = bool(regiones) and not any(REGIONES[r] in normalizar(region) for r in regiones)
        if not fuera and zona:
            fuera = zona.evaluar(comuna, det.get("DireccionEntrega") or "") == "fuera"
        if fuera:
            # se guarda igual para no volver a gastar una consulta en ella
            almacen.guardar({"fuente": LICITACION, "codigo": codigo, "nombre": nombre,
                             "region": region, "comuna": comuna, "seguimiento": fuera_zona})
            continue
        items = ((det.get("Items") or {}).get("Listado")) or []
        # El nombre del ítem suele ser genérico ("Construcción de obras civiles");
        # lo que piden de verdad viene en su Descripcion.
        productos = "; ".join(
            f"{i.get('Cantidad', '')} {i.get('UnidadMedida', '')} "
            f"{i.get('Descripcion') or i.get('NombreProducto', '')}".strip()[:200]
            for i in items[:15])
        textos = [nombre, det.get("Descripcion", "")] + \
                 [f"{i.get('NombreProducto', '')} {i.get('Descripcion', '')}" for i in items]
        fechas = det.get("Fechas") or {}
        op = {
            "fuente": LICITACION, "codigo": codigo, "nombre": nombre,
            "organismo": comprador.get("NombreOrganismo"), "region": region, "comuna": comuna,
            "monto": det.get("MontoEstimado"), "moneda": det.get("Moneda"),
            "fecha_publicacion": fechas.get("FechaPublicacion"),
            "fecha_cierre": fechas.get("FechaCierre") or det.get("FechaCierre")
                            or lic.get("FechaCierre"),
            "estado": det.get("Estado") or str(lic.get("CodigoEstado", "")),
            "coincidencias": filtro.coincidencias(*textos) or filtro.coincidencias(nombre),
            "productos": productos, "url": URL_LICITACION.format(codigo), "datos": det,
        }
        almacen.guardar(op)
        encontradas.append(op)
    return encontradas


# ─────────────────────────────────────────────────────────────── Compra Ágil
def revisar_compras_agiles(mp: ClienteMP, filtro: Filtro, almacen, regiones: list[int],
                           horas: float = 24, zona: Zona | None = None, progreso=_nada) -> list[dict]:
    """Recorre las publicadas en las últimas `horas` (50 por consulta) y pide detalle
    solo de las nuevas que calzan."""
    encontradas = []
    vistas = 0
    progreso("Compra Ágil: leyendo las publicadas...")
    for ca in mp.compras_agiles(desde=hace(horas), regiones=tuple(regiones)):
        vistas += 1
        codigo, nombre = ca.get("codigo"), ca.get("nombre", "")
        if not codigo or not filtro.coincidencias(nombre):
            continue
        if almacen.existe(COMPRA_AGIL, codigo):
            continue
        progreso(f"Compra Ágil: {vistas} leídas ({len(encontradas)} en tu zona)")
        det = mp.compra_agil(codigo) or ca
        prods = det.get("productos_solicitados") or []
        productos = "; ".join(
            f"{p.get('cantidad', '')} {p.get('unidad_medida', '')} {p.get('nombre', '')}".strip()
            for p in prods[:15])
        inst = det.get("institucion") or ca.get("institucion") or {}
        montos = det.get("presupuesto") or ca.get("montos") or {}
        fechas = det.get("fechas") or ca.get("fechas") or {}
        textos = [nombre, det.get("descripcion", "")] + \
                 [f"{p.get('nombre', '')} {p.get('descripcion', '')}" for p in prods]
        # Compra Ágil no trae comuna: se busca en la dirección de entrega y la unidad que compra
        donde = [(det.get("entrega") or {}).get("direccion_entrega") or "",
                 inst.get("unidad_compra") or "", inst.get("organismo_comprador") or ""]
        comunas = ", ".join(c.title() for c in sorted(comunas_en(*donde)))
        if zona:
            estado_zona = zona.evaluar(None, *donde)
            if estado_zona == "fuera":
                almacen.guardar({"fuente": COMPRA_AGIL, "codigo": codigo, "nombre": nombre,
                                 "region": inst.get("nombre_region"), "comuna": comunas,
                                 "seguimiento": "fuera_region"})
                continue
            if estado_zona == "sin_comuna":
                comunas = "¿? revisar dirección"
        op = {
            "fuente": COMPRA_AGIL, "codigo": codigo, "nombre": nombre,
            "organismo": inst.get("organismo_comprador"), "region": inst.get("nombre_region"),
            "comuna": comunas, "monto": montos.get("monto_disponible_clp") or montos.get("monto_disponible"),
            "moneda": montos.get("moneda"),
            "fecha_publicacion": fechas.get("fecha_publicacion"),
            "fecha_cierre": fechas.get("fecha_cierre"),
            "estado": (det.get("estado") or ca.get("estado") or {}).get("glosa"),
            "coincidencias": filtro.coincidencias(*textos) or filtro.coincidencias(nombre),
            "productos": productos, "url": URL_COMPRA_AGIL.format(codigo), "datos": det,
        }
        almacen.guardar(op)
        encontradas.append(op)
    return encontradas


# ─────────────────────────────────────────────────────────────── todo junto
@dataclass
class Resumen:
    nuevas: dict = field(default_factory=lambda: {LICITACION: 0, COMPRA_AGIL: 0})
    errores: dict = field(default_factory=dict)
    consultas: int = 0

    @property
    def total(self) -> int:
        return sum(self.nuevas.values())

    def texto(self) -> str:
        partes = [f"{NOMBRE_FUENTE[f]}: {n} nueva(s)" for f, n in self.nuevas.items() if f not in self.errores]
        partes += [f"{NOMBRE_FUENTE[f]}: error ({e})" for f, e in self.errores.items()]
        return " · ".join(partes) + f"  ({self.consultas} consultas a la API)"


def revisar(config: ConfigMP | None = None, horas: float = HORAS_COMPRA_AGIL, cliente: ClienteMP | None = None,
            almacen=None, filtro: Filtro | None = None, progreso=_nada) -> Resumen:
    """progreso(texto) se llama desde este hilo; quien lo pasa debe llevarlo a la pantalla."""
    """Revisa licitaciones y Compras Ágiles; un error en una no impide la otra."""
    config = config or leer_config()
    mp = cliente or ClienteMP(config.ticket)
    almacen = almacen or AlmacenDjango()
    filtro = filtro or cargar_filtro()
    resumen = Resumen()
    pasos = (
        (LICITACION, lambda: revisar_licitaciones(mp, filtro, almacen, config.regiones, config.zona,
                                                 progreso)),
        (COMPRA_AGIL, lambda: revisar_compras_agiles(mp, filtro, almacen, config.regiones, horas,
                                                     config.zona, progreso)),
    )
    for fuente, paso in pasos:
        try:
            resumen.nuevas[fuente] = len(paso())
        except ErrorMP as e:
            logger.warning("Mercado Público (%s): %s", fuente, e)
            resumen.errores[fuente] = str(e)
        except Exception as e:  # noqa: BLE001 — se informa en pantalla y en el log
            logger.exception("Error inesperado revisando %s", fuente)
            resumen.errores[fuente] = str(e)
    resumen.consultas = mp.consultas
    logger.info("Revisión Mercado Público: %s", resumen.texto())
    return resumen
