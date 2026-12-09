"""Cliente de las APIs oficiales de Mercado Público (ChileCompra).

Dos APIs, un mismo ticket:
  - v1  https://api.mercadopublico.cl   -> licitaciones (ticket en la URL)
  - v2  https://api2.mercadopublico.cl  -> Compra Ágil (ticket en la cabecera, beta)

Solo usa la biblioteca estándar para no sumar dependencias al Sincronizador.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Iterator

log = logging.getLogger(__name__)

URL_V1 = "https://api.mercadopublico.cl/servicios/v1/publico"
URL_V2 = "https://api2.mercadopublico.cl/v2"

# Segundos de espera ante un 429 (se duplica en cada reintento: 5, 10, 20, 40)
ESPERA_429 = 5

# Códigos de estado de licitaciones (v1)
ESTADOS_LICITACION = {5: "Publicada", 6: "Cerrada", 7: "Desierta", 8: "Adjudicada",
                      18: "Revocada", 19: "Suspendida"}


class ErrorMP(Exception):
    """Error devuelto por la API (con el código HTTP si lo hay)."""

    def __init__(self, mensaje: str, http: int | None = None):
        super().__init__(mensaje)
        self.http = http


class ClienteMP:
    """Consultas de lectura a Mercado Público.

    ticket: el personal, pedido con Clave Única en chilecompra.cl/api (llega por correo).
    El límite de v1 es 10.000 consultas diarias por ticket; aquí se cuentan.
    """

    def __init__(self, ticket: str, timeout: float = 40, reintentos: int = 4,
                 pausa: float = 1.0, abrir=urllib.request.urlopen):
        if not ticket:
            raise ValueError("Falta el ticket de Mercado Público (variable MP_TICKET).")
        self.ticket = ticket
        self.timeout = timeout
        self.reintentos = reintentos
        self.pausa = pausa          # respiro entre llamadas: más rápido gatilla el 429
        self._abrir = abrir         # reemplazable en las pruebas
        self.consultas = 0

    # ------------------------------------------------------------------ HTTP
    def _get(self, url: str, cabeceras: dict | None = None) -> dict:
        ultimo_error: Exception | None = None
        espera = 0.0
        for intento in range(self.reintentos + 1):
            if espera:
                time.sleep(espera)
            req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                       **(cabeceras or {})})
            try:
                self.consultas += 1
                with self._abrir(req, timeout=self.timeout) as r:
                    datos = json.loads(r.read().decode("utf-8"))
                time.sleep(self.pausa)
                return datos
            except urllib.error.HTTPError as e:
                cuerpo = _leer_error(e)
                # 400/401/403/404: no sirve reintentar
                if e.code in (400, 401, 403, 404):
                    raise ErrorMP(f"HTTP {e.code}: {cuerpo}", e.code) from None
                if e.code == 429:
                    # Casi siempre es "peticiones simultáneas" (consultas muy seguidas), no la
                    # cuota diaria: basta esperar unos segundos. Visto en v1 y v2 (9-dic-2026).
                    sugerida = e.headers.get("Retry-After") if e.headers else None
                    espera = min(float(sugerida), 60) if sugerida and sugerida.isdigit() \
                        else ESPERA_429 * 2 ** intento
                    ultimo_error = ErrorMP(
                        "Mercado Público pidió bajar la velocidad (429) y no respondió tras "
                        f"{intento + 1} intento(s). Prueba de nuevo en unos minutos; si sigue, "
                        f"puede ser la cuota diaria del ticket. Respuesta: {cuerpo[:150]}", 429)
                else:
                    espera = min(2 ** (intento + 1), 20)
                    ultimo_error = ErrorMP(f"HTTP {e.code}: {cuerpo}", e.code)
                log.warning("Mercado Público respondió %s, espero %.0f s (intento %s)",
                            e.code, espera, intento + 1)
            except (urllib.error.URLError, TimeoutError) as e:
                espera = min(2 ** (intento + 1), 20)
                ultimo_error = ErrorMP(f"Sin respuesta: {e}")
                log.warning("Sin respuesta de Mercado Público, reintento %s", intento + 1)
        raise ultimo_error or ErrorMP("Error desconocido")

    # ------------------------------------------------------- Licitaciones v1
    def _v1(self, recurso: str, **params) -> dict:
        params["ticket"] = self.ticket
        url = f"{URL_V1}/{recurso}.json?{urllib.parse.urlencode(params)}"
        for intento in range(self.reintentos + 1):
            datos = self._get(url)
            if "Codigo" not in datos or "Listado" in datos:
                return datos
            # v1 responde 200 con {"Codigo":..., "Mensaje":...} cuando hay error.
            # 10500 = "peticiones simultáneas": basta esperar y repetir.
            if datos.get("Codigo") == 10500 and intento < self.reintentos:
                log.info("Mercado Público pide esperar (10500), reintento %s", intento + 1)
                time.sleep(5 * (intento + 1))
                continue
            raise ErrorMP(f"{datos.get('Codigo')}: {datos.get('Mensaje')}")
        raise ErrorMP("Sin respuesta válida")

    def licitaciones_activas(self) -> list[dict]:
        """Todas las licitaciones publicadas a la fecha (solo código, nombre, estado y cierre)."""
        return self._v1("licitaciones", estado="activas").get("Listado", [])

    def licitaciones_del_dia(self, dia: date, estado: str = "publicada") -> list[dict]:
        return self._v1("licitaciones", fecha=dia.strftime("%d%m%Y"),
                        estado=estado).get("Listado", [])

    def licitacion(self, codigo: str) -> dict | None:
        """Detalle completo: organismo, región, monto, ítems pedidos, fechas."""
        listado = self._v1("licitaciones", codigo=codigo).get("Listado", [])
        return listado[0] if listado else None

    # -------------------------------------------------------- Compra Ágil v2
    def _v2(self, ruta: str, params: list[tuple[str, str]] | None = None) -> dict:
        url = f"{URL_V2}/{ruta}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        datos = self._get(url, {"ticket": self.ticket})
        if datos.get("success") != "OK":
            raise ErrorMP(f"Compra Ágil: {datos.get('errors')}")
        return datos.get("payload") or {}

    def compras_agiles(self, *, desde: datetime | None = None, hasta: datetime | None = None,
                       estados: tuple[str, ...] = ("publicada",), regiones: tuple[int, ...] = (),
                       q: str | None = None, por_pagina: int = 50,
                       max_paginas: int = 200) -> Iterator[dict]:
        """Recorre el listado de Compra Ágil página a página.

        desde/hasta filtran por fecha de publicación. regiones: 1 a 16 (13 = Metropolitana).
        """
        base: list[tuple[str, str]] = [("estado", ",".join(estados)),
                                       ("tamano_pagina", str(min(por_pagina, 50))),
                                       ("ordenar_por", "FechaPublicacion")]
        if desde:
            base.append(("publicado_desde", _iso(desde)))
        if hasta:
            base.append(("publicado_hasta", _iso(hasta)))
        base += [("region", str(r)) for r in regiones]
        if q:
            base.append(("q", q))

        pagina = 1
        while pagina <= max_paginas:
            payload = self._v2("compra-agil", base + [("numero_pagina", str(pagina))])
            yield from payload.get("items") or []
            total = (payload.get("paginacion") or {}).get("total_paginas") or 1
            if pagina >= total:
                break
            pagina += 1

    def compra_agil(self, codigo: str) -> dict | None:
        """Detalle: productos solicitados, dirección y plazo de entrega, cotizaciones."""
        try:
            return self._v2(f"compra-agil/{urllib.parse.quote(codigo)}")
        except ErrorMP as e:
            if e.http == 404:
                return None
            raise


def _iso(d: datetime) -> str:
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _leer_error(e: urllib.error.HTTPError) -> str:
    try:
        return e.read().decode("utf-8", "replace")[:300]
    except Exception:
        return str(e)


def hace(horas: float) -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=horas)
