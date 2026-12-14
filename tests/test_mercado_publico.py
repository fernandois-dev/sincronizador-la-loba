"""
Mercado Público (modules/mercado_publico y la página Oportunidades).

Sin red: las respuestas de la API se simulan con la forma de la documentación oficial
y de consultas reales (9-dic-2026).
"""
import asyncio
import io
import json
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest

from modules.mercado_publico import revision
from modules.mercado_publico.cliente import ClienteMP, ErrorMP
from modules.mercado_publico.filtros import Filtro
from modules.mercado_publico.zona import ZONA_TALCA, Zona, comunas_en


# ─────────────────────────────────────────────────────────── API simulada
class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def falsa_api(rutas: dict, llamadas: list):
    """rutas: {fragmento_de_url: dict | int(código HTTP)}; el primero que calce responde."""
    def abrir(req, timeout=None):
        url = req.full_url
        llamadas.append((url, dict(req.header_items())))
        for frag, resp in rutas.items():
            if frag in url:
                if isinstance(resp, int):
                    raise urllib.error.HTTPError(url, resp, "err", {}, io.BytesIO(b"{}"))
                return Resp(json.dumps(resp).encode())
        raise AssertionError(f"URL no esperada: {url}")
    return abrir


def cliente(rutas, llamadas=None, **kw):
    return ClienteMP("T", pausa=0, abrir=falsa_api(rutas, llamadas if llamadas is not None else []), **kw)


def _lic(codigo, nombre, comuna, items=()):
    return {"Listado": [{
        "CodigoExterno": codigo, "Nombre": nombre, "Estado": "Publicada", "FechaCierre": None,
        "Fechas": {"FechaCierre": "2099-12-20T15:00:00", "FechaPublicacion": "2026-12-01T10:00:00"},
        "MontoEstimado": 2500000.0, "Moneda": "CLP",
        "Comprador": {"NombreOrganismo": f"I. Municipalidad de {comuna}", "ComunaUnidad": comuna,
                      "RegionUnidad": "Región del Maule"},
        "Items": {"Listado": [{"NombreProducto": "Construcción de obras civiles", "Cantidad": c,
                               "UnidadMedida": u, "Descripcion": d} for c, u, d in items]}}]}


def _ca(codigo, nombre, direccion, productos=()):
    return {"success": "OK", "payload": {
        "codigo": codigo, "nombre": nombre, "descripcion": "",
        "estado": {"glosa": "Publicada"}, "fechas": {"fecha_cierre": "2099-12-12T18:00:00Z"},
        "presupuesto": {"moneda": "CLP", "monto_disponible_clp": 800000},
        "entrega": {"direccion_entrega": direccion},
        "institucion": {"organismo_comprador": "Servicio de Salud del Maule", "nombre_region": "Maule"},
        "productos_solicitados": [{"nombre": n, "cantidad": c, "unidad_medida": "Unidad"} for n, c in productos]}}


def _lista_ca(*codigos_nombres):
    return {"success": "OK", "payload": {
        "items": [{"codigo": c, "nombre": n} for c, n in codigos_nombres],
        "paginacion": {"total_paginas": 1}}}


class AlmacenMemoria:
    def __init__(self):
        self.ops = {}

    def existe(self, fuente, codigo):
        return (fuente, codigo) in self.ops

    def guardar(self, op):
        nueva = (op["fuente"], op["codigo"]) not in self.ops
        self.ops[(op["fuente"], op["codigo"])] = op
        return nueva


# ─────────────────────────────────────────────────────────── filtro
def test_filtro_casos_reales():
    f = Filtro()
    assert "pintur*" in f.coincidencias("Adquisición de PINTURAS")
    assert f.coincidencias("Cañería de cobre")
    assert f.coincidencias("Arriendo de herramientas") == []
    assert f.coincidencias("Servicio de alimentación") == []
    assert f.coincidencias("Servicio de Suministro de Pinturas para los inmuebles")
    assert f.coincidencias("SERVICIO DE MANTENCIÓN DE INFRAESTRUCTURA ELÉCTRICA") == []
    assert f.coincidencias("CONVENIO SUMINISTRO DE ARTICULOS DE FERRETERIA PARA HOSPITAL")
    assert f.coincidencias("SUMINISTRO DE CLAVOS ENDOMEDULARES PLACAS Y TORNILLOS") == []
    assert f.coincidencias("SUMINISTRO DE PALAS RASTRILLOS Y AZADONES")
    assert f.coincidencias("Plan comunal Palena") == []
    assert f.coincidencias("CAPACITACIÓN EN HERRAMIENTAS DE OFIMÁTICA") == []


# ─────────────────────────────────────────────────────────── zona
def test_zona_talca():
    z = Zona(ZONA_TALCA)
    assert z.evaluar("Talca") == "dentro"
    assert z.evaluar("Curicó") == "fuera"
    assert z.evaluar(None, "1 Norte 1990, Talca") == "dentro"
    assert z.evaluar(None, "Linares") == "fuera"
    assert z.evaluar(None, "Ilustre Municipalidad de Pencahue") == "dentro"
    assert z.evaluar(None, "Bodega central") == "sin_comuna"
    assert comunas_en("Servicio de Salud del Maule") == set()     # región, no la comuna
    assert comunas_en("I. Municipalidad de Maule") == {"maule"}


# ─────────────────────────────────────────────────────────── cliente
def test_cliente_tickets_paginacion_y_errores(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    llamadas = []
    mp = cliente({"estado=activas": {"Listado": []}}, llamadas)
    mp.licitaciones_activas()
    assert "ticket=T" in llamadas[0][0]                     # v1: ticket en la URL

    paginas = []

    def abrir(req, timeout=None):
        n = int(urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)["numero_pagina"][0])
        paginas.append((n, {k.lower(): v for k, v in req.header_items()}["ticket"]))
        return Resp(json.dumps({"success": "OK", "payload": {
            "items": [{"codigo": f"c{n}"}], "paginacion": {"total_paginas": 3}}}).encode())
    assert [c["codigo"] for c in ClienteMP("T", pausa=0, abrir=abrir).compras_agiles()] == ["c1", "c2", "c3"]
    assert paginas == [(1, "T"), (2, "T"), (3, "T")]          # v2: ticket en la cabecera

    with pytest.raises(ErrorMP) as e:
        list(cliente({"compra-agil": 403}).compras_agiles())
    assert e.value.http == 403
    llamadas = []
    with pytest.raises(ErrorMP):
        list(cliente({"compra-agil": 504}, llamadas, reintentos=2).compras_agiles())
    assert len(llamadas) == 3                                  # 504 de la beta: reintenta
    assert cliente({"compra-agil/NO": 404}).compra_agil("NO") is None

    respuestas = [{"Codigo": 10500, "Mensaje": "peticiones simultáneas"}, {"Listado": [{"CodigoExterno": "X"}]}]
    mp = ClienteMP("T", pausa=0, abrir=lambda req, timeout=None: Resp(json.dumps(respuestas.pop(0)).encode()))
    assert len(mp.licitaciones_activas()) == 1                 # 10500: espera y repite


def test_429_por_consultas_seguidas_espera_y_reintenta(monkeypatch):
    """Caso real (9-dic-2026): v1 responde 429 {"Codigo":10500,"peticiones simultáneas"}
    y a los 2 segundos responde bien. No es la cuota diaria."""
    esperas = []
    monkeypatch.setattr("time.sleep", lambda s: esperas.append(s))
    cuerpo = b'{"Codigo":10500,"Mensaje":"Lo sentimos. Hemos detectado que existen peticiones simult\xc3\xa1neas."}'
    respuestas = [429, 429, {"Listado": [{"CodigoExterno": "X"}]}]

    def abrir(req, timeout=None):
        r = respuestas.pop(0)
        if isinstance(r, int):
            raise urllib.error.HTTPError(req.full_url, r, "Too Many Requests", {}, io.BytesIO(cuerpo))
        return Resp(json.dumps(r).encode())
    mp = ClienteMP("T", pausa=0, abrir=abrir)
    assert len(mp.licitaciones_activas()) == 1
    assert esperas[:2] == [4, 8]                               # espera creciente

    llamadas = []
    with pytest.raises(ErrorMP) as e:
        cliente({"compra-agil": 429}, llamadas, reintentos=2).compra_agil("X")
    assert len(llamadas) == 3 and e.value.http == 429 and "velocidad" in str(e.value)


# ─────────────────────────────────────────────────────────── revisión
def test_licitaciones_por_comuna_y_sin_repetir_consultas():
    activas = {"Listado": [{"CodigoExterno": c, "Nombre": n} for c, n in (
        ("A-1", "Materiales de ferretería"), ("B-1", "Materiales de ferretería"),
        ("C-1", "Adquisición de pinturas"), ("D-1", "Servicio de alimentación"))]}
    llamadas = []
    mp = cliente({"codigo=A-1": _lic("A-1", "Materiales de ferretería", "Talca",
                                     [(40, "Galón", "Pintura látex blanca")]),
                  "codigo=B-1": _lic("B-1", "Materiales de ferretería", "Curicó"),
                  "codigo=C-1": _lic("C-1", "Adquisición de pinturas", "San Clemente"),
                  "estado=activas": activas}, llamadas)
    almacen = AlmacenMemoria()
    avance = []
    nuevas = revision.revisar_licitaciones(mp, Filtro(), almacen, [7], Zona(ZONA_TALCA), avance.append)
    assert "Licitaciones: 3 de 3 por revisar (1 en tu zona)" in avance
    assert [o["codigo"] for o in nuevas] == ["A-1", "C-1"]
    assert "40 Galón Pintura látex blanca" in nuevas[0]["productos"]
    assert nuevas[0]["fecha_cierre"] == "2099-12-20T15:00:00"
    assert almacen.ops[(revision.LICITACION, "B-1")]["seguimiento"] == "fuera_region"
    assert not any("D-1" in u for u, _ in llamadas)            # alimentación ni se consultó
    llamadas.clear()
    assert revision.revisar_licitaciones(mp, Filtro(), almacen, [7], Zona(ZONA_TALCA)) == []
    assert len(llamadas) == 1                                  # solo el listado


def test_compras_agiles_por_comuna():
    llamadas = []
    mp = cliente({"compra-agil/X": _ca("X", "Candados y cerraduras", "1 Norte 1990, Talca", [("Candado 50 mm", 20)]),
                  "compra-agil/Y": _ca("Y", "Candados y cerraduras", "Linares"),
                  "compra-agil/Z": _ca("Z", "Candados y cerraduras", "Bodega"),
                  "compra-agil?": _lista_ca(("X", "Candados y cerraduras"), ("Y", "Candados y cerraduras"),
                                            ("Z", "Candados y cerraduras"), ("W", "Arriendo de buses"))},
                 llamadas)
    nuevas = revision.revisar_compras_agiles(mp, Filtro(), AlmacenMemoria(), [7], 24, Zona(ZONA_TALCA))
    assert [(o["codigo"], o["comuna"]) for o in nuevas] == [("X", "Talca"), ("Z", "¿? revisar dirección")]
    assert "20 Unidad Candado 50 mm" in nuevas[0]["productos"]
    q = urllib.parse.parse_qs(urllib.parse.urlparse(llamadas[0][0]).query)
    assert q["region"] == ["7"] and q["estado"] == ["publicada"] and "publicado_desde" in q


def test_leer_config(monkeypatch, tmp_path):
    monkeypatch.setenv("GESTOR_ROOT", str(tmp_path))
    for k in ("MP_TICKET", "MP_COMUNAS", "MP_REGION"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(revision.ConfigMPError):
        revision.leer_config()
    (tmp_path / ".env").write_text("MP_TICKET=abc\n", encoding="utf-8")
    c = revision.leer_config()
    assert c.ticket == "abc" and c.regiones == [7] and "san clemente" in c.zona.comunas
    (tmp_path / ".env").write_text("MP_TICKET=abc\nMP_COMUNAS=Talca, Molina\nMP_REGION=todas\n", encoding="utf-8")
    c = revision.leer_config()
    assert c.comunas == ["Talca", "Molina"] and c.regiones == []
    monkeypatch.setenv("MP_COMUNAS", "todas")
    assert revision.leer_config().zona is None


def test_revisar_guarda_en_la_base_y_respeta_seguimiento():
    from modules.servidor.models import OportunidadMP

    OportunidadMP.objects.all().delete()
    mp = cliente({"codigo=A-1": _lic("A-1", "Materiales de ferretería", "Talca", [(5, "Unidad", "Martillo")]),
                  "estado=activas": {"Listado": [{"CodigoExterno": "A-1", "Nombre": "Materiales de ferretería"}]},
                  "compra-agil": 504}, reintentos=0)
    config = revision.ConfigMP(ticket="T")
    r = revision.revisar(config, cliente=mp)
    assert r.nuevas[revision.LICITACION] == 1 and revision.COMPRA_AGIL in r.errores   # un error no frena lo demás
    o = OportunidadMP.objects.get(codigo="A-1")
    assert (o.comuna, o.monto, o.seguimiento) == ("Talca", 2500000, "nueva")
    assert o.fecha_cierre == datetime(2099, 12, 20, 15, 0)
    assert json.loads(o.datos)["CodigoExterno"] == "A-1"
    assert o.entrega == "Ver bases"                     # la licitación de prueba no trae adjudicación

    o.seguimiento = "postular"
    o.save()
    revision.AlmacenDjango().guardar({"fuente": revision.LICITACION, "codigo": "A-1", "nombre": "otro"})
    o.refresh_from_db()
    assert o.seguimiento == "postular" and o.nombre == "otro"
    # la fecha de Compra Ágil viene en UTC: se guarda en hora de Chile
    assert revision._fecha("2026-12-12T18:00:00Z") == datetime(2026, 12, 12, 15, 0)


def test_entrega():
    assert revision.entrega(revision.COMPRA_AGIL, {"entrega": {"plazo_entrega_dias": 5,
                                                               "direccion_entrega": "1 Norte, Talca"}}) \
        == ("5 días", "1 Norte, Talca")
    assert revision.entrega(revision.COMPRA_AGIL, {"entrega": {"plazo_entrega_dias": 1}})[0] == "1 día"
    assert revision.entrega(revision.COMPRA_AGIL, {})[0] == ""
    lic = {"Fechas": {"FechaEstimadaAdjudicacion": "2027-01-27T20:00:00"}, "DireccionEntrega": ""}
    assert revision.entrega(revision.LICITACION, lic) == ("Ver bases · adj. 27-01-2027", "")


def test_compra_agil_mira_una_semana():
    llamadas = []
    mp = cliente({"compra-agil?": _lista_ca()}, llamadas)
    revision.revisar_compras_agiles(mp, Filtro(), AlmacenMemoria(), [7], revision.HORAS_COMPRA_AGIL)
    desde = urllib.parse.parse_qs(urllib.parse.urlparse(llamadas[0][0]).query)["publicado_desde"][0]
    dias = (datetime.now(timezone.utc).replace(tzinfo=None) - datetime.strptime(desde, "%Y-%m-%dT%H:%M:%SZ")).total_seconds() / 86400
    assert 6.9 < dias < 7.1


# ─────────────────────────────────────────────────────────── pantalla
def _oportunidad(**kw):
    from modules.servidor.models import OportunidadMP
    base = dict(fuente=revision.COMPRA_AGIL, codigo="1-1-COT26", nombre="Candados y cerraduras bodega",
                organismo="Hospital Regional de Talca", comuna="Talca", monto=800000,
                fecha_cierre=datetime.now() + timedelta(days=3), productos="20 Unidad Candado 50 mm; 4 Unidad Cerradura",
                url="https://example.invalid/ficha", primera_vez=datetime.now())
    base.update(kw)
    return OportunidadMP.objects.create(**base)


def test_pantalla_oportunidades(monkeypatch, errores_log):
    from modules.servidor.models import OportunidadMP
    from modules.servidor.pages import mercado_publico_page as pagina_mp
    from tests.apoyo import abrir_app, problemas_en_controles
    from utilities import pendientes

    OportunidadMP.objects.all().delete()
    abierta = _oportunidad()
    _oportunidad(codigo="2-2-COT26", fecha_cierre=datetime.now() - timedelta(days=1))      # cerrada
    _oportunidad(codigo="3-3-COT26", seguimiento="fuera_region")
    assert pendientes.oportunidades_mp() == 1

    def revisar_falso(config, horas=48, progreso=None):
        progreso("Licitaciones: 1 de 2 por revisar (0 en tu zona)")
        _oportunidad(codigo="4-4-COT26", nombre="Pinturas látex", fecha_cierre=datetime.now() + timedelta(hours=5))
        r = revision.Resumen()
        r.nuevas[revision.COMPRA_AGIL] = 1
        return r

    monkeypatch.setattr(pagina_mp.revision, "leer_config", lambda: revision.ConfigMP(ticket="T"))
    monkeypatch.setattr(pagina_mp.revision, "revisar", revisar_falso)
    abiertas = []
    monkeypatch.setattr(pagina_mp.servicios, "abrir_url", lambda page, url: abiertas.append(url))

    async def prueba():
        app = await abrir_app()
        app.ir("/mercado_publico/oportunidades")
        await app.esperar()
        pagina = app.page.controls[0].control_page.content
        assert [o.codigo for o in pagina.get_queryset()] == ["1-1-COT26"]

        await pagina.revisar_ahora.ahora(pagina)
        await app.esperar()
        assert [o.codigo for o in pagina.get_queryset()] == ["4-4-COT26", "1-1-COT26"]   # cierra antes

        pagina.ver_detalle([abierta])
        await app.esperar()
        assert any(d.open for d in app.page._dialogs.controls), "no se abrió el detalle"
        abierta.refresh_from_db()
        assert abierta.seguimiento == "vista"

        pagina.marcar([abierta], "descartada")
        assert [o.codigo for o in pagina.get_queryset()] == ["4-4-COT26"]
        pagina.toggle_todas()
        assert {o.codigo for o in pagina.get_queryset()} == {"1-1-COT26", "2-2-COT26", "4-4-COT26"}

        pagina.abrir_ficha([abierta])
        assert abiertas == ["https://example.invalid/ficha"]

        await app.terminar()
        assert app.errores_envio == [], app.errores_envio
        assert problemas_en_controles(app.page) == []

    asyncio.run(prueba())
    assert [r.getMessage() for r in errores_log] == []


def test_pantalla_sin_ticket_avisa(monkeypatch, errores_log):
    from modules.servidor.pages import mercado_publico_page as pagina_mp
    from tests.apoyo import abrir_app

    def sin_ticket():
        raise revision.ConfigMPError("Falta MP_TICKET")

    llamado = []
    monkeypatch.setattr(pagina_mp.revision, "leer_config", sin_ticket)
    monkeypatch.setattr(pagina_mp.revision, "revisar", lambda *a, **k: llamado.append(1))

    async def prueba():
        app = await abrir_app()
        app.ir("/mercado_publico/oportunidades")
        await app.esperar()
        pagina = app.page.controls[0].control_page.content
        await pagina.revisar_ahora.ahora(pagina)
        await app.terminar()
        assert app.errores_envio == []

    asyncio.run(prueba())
    assert llamado == []


# ─────────────────────────────────────────────────────────── presupuesto
from types import SimpleNamespace

from modules.mercado_publico import presupuesto as pres

CATALOGO = {
    "diluyente": [(101, "DILUYENTE SINTETICO 1 GL", "DIL-1GL", 8990), (102, "DILUYENTE SINTETICO 1/4 GL", "DIL-025", 2990)],
    "candado": [(201, "CANDADO BRONCE 50 MM", "CAN-50", 6990), (202, "CANDADO BRONCE 40 MM", "CAN-40", 4990)],
    "brocha": [],
}


def buscar_falso(texto, limite):
    clave = next((k for k in CATALOGO if k in texto.lower()), None)
    cands = [SimpleNamespace(id=i, nombre=n, codigo=c, precio=p, similitud=0.8)
             for i, n, c, p in CATALOGO.get(clave, [])]
    return SimpleNamespace(candidatos=cands[:limite], relevancia_baja=not cands)


def respuesta_ia(lineas):
    def completar(mensajes):
        return SimpleNamespace(content="```json\n" + json.dumps({"lineas": lineas}) + "\n```"), None
    return completar


DATOS_CA = {"productos_solicitados": [
    {"nombre": "Diluyente para pintura", "descripcion": "Diluyente sintético", "cantidad": 300, "unidad_medida": "Litro"},
    {"nombre": "Candado 50 mm", "descripcion": "", "cantidad": 20, "unidad_medida": "Unidad"},
    {"nombre": "Brocha 2 pulgadas", "descripcion": "", "cantidad": 10, "unidad_medida": "Unidad"}]}


def leer_falso(ids):
    stock = {101: 40, 102: 5, 201: 25, 202: 0}
    return [{"id": i, "qty_available": stock.get(i, 0), "list_price": {101: 9490}.get(i, None)} for i in ids]


def test_lineas_pedidas():
    ca = pres.lineas_pedidas(revision.COMPRA_AGIL, DATOS_CA)
    assert [(l["n"], l["cantidad"], l["unidad"]) for l in ca] == [(1, 300, "Litro"), (2, 20, "Unidad"), (3, 10, "Unidad")]
    assert ca[0]["pedido"] == "Diluyente para pintura. Diluyente sintético"
    lic = pres.lineas_pedidas(revision.LICITACION, {"Items": {"Listado": [
        {"NombreProducto": "Construcción de obras civiles", "Descripcion": "Pintura látex blanca", "Cantidad": "40",
         "UnidadMedida": "Galón"}]}})
    assert lic[0]["pedido"] == "Pintura látex blanca" and lic[0]["cantidad"] == 40
    assert pres.lineas_pedidas(revision.LICITACION, {}) == []


def test_ia_elige_convierte_y_se_valida():
    lineas = pres.buscar_opciones(pres.lineas_pedidas(revision.COMPRA_AGIL, DATOS_CA), buscar_falso)
    assert [len(l["opciones"]) for l in lineas] == [2, 2, 0] and lineas[2]["relevancia_baja"]
    pres.elegir_con_ia(lineas, respuesta_ia([
        {"n": 1, "id": 101, "cantidad": 80, "confianza": "alta", "nota": "300 L = 80 galones"},
        {"n": 2, "id": 999, "cantidad": 20, "confianza": "alta", "nota": ""},      # id inventado
    ]))
    assert (lineas[0]["id"], lineas[0]["cantidad"], lineas[0]["cantidad_pedida"], lineas[0]["origen"]) == (101, 80, 300, "ia")
    assert lineas[1]["id"] == 201 and lineas[1]["confianza"] == "baja" and "no estaba" in lineas[1]["nota"]
    assert lineas[2]["id"] is None                                            # sin candidatos


def test_si_la_ia_falla_queda_la_busqueda():
    def falla(mensajes):
        raise RuntimeError("sin red")
    lineas = pres.buscar_opciones(pres.lineas_pedidas(revision.COMPRA_AGIL, DATOS_CA), buscar_falso)
    _, aviso = pres.elegir_con_ia(lineas, falla)
    assert "falló" in aviso
    assert [(l["id"], l["origen"], l["confianza"]) for l in lineas] == [
        (101, "busqueda", "baja"), (201, "busqueda", "baja"), (None, "busqueda", "baja")]


def test_odoo_totales_faltantes_y_tabla():
    lineas = pres.buscar_opciones(pres.lineas_pedidas(revision.COMPRA_AGIL, DATOS_CA), buscar_falso)
    pres.elegir_con_ia(lineas, respuesta_ia([{"n": 1, "id": 101, "cantidad": 80, "confianza": "alta"},
                                             {"n": 2, "id": 201, "cantidad": 20, "confianza": "alta"}]))
    assert pres.completar_odoo(lineas, leer_falso) == ""
    assert lineas[0]["precio"] == 9490                     # precio en vivo de Odoo
    assert lineas[1]["precio"] == 6990                     # sin precio en Odoo: el del catálogo
    assert pres.faltan(lineas[0]) == 40 and pres.faltan(lineas[1]) == 0
    p = {"lineas": lineas, "precios_con_iva": True}
    total = 80 * 9490 + 20 * 6990
    assert pres.totales(p) == {"neto": round(total / 1.19), "iva": total - round(total / 1.19), "total": total}
    p["precios_con_iva"] = False
    assert pres.totales(p)["total"] == total + round(total * 0.19)
    tabla = pres.como_tabla(p)
    assert "DIL-1GL\tDILUYENTE SINTETICO 1 GL\t80\t9490\t759200\t40\t40" in tabla
    assert "(sin producto)" in tabla

    def odoo_caido(ids):
        raise ConnectionError("sin conexión")
    assert "No se pudo consultar Odoo" in pres.completar_odoo(lineas, odoo_caido)
    assert pres.faltan(lineas[0]) == 0                    # sin dato de stock no se inventa faltante


def test_pantalla_armar_presupuesto(monkeypatch, errores_log):
    from modules.servidor.components.presupuesto_mp import DialogoPresupuesto
    from modules.servidor.models import OportunidadMP
    from modules.servidor.pages import mercado_publico_page as pagina_mp
    from tests.apoyo import abrir_app, problemas_en_controles

    OportunidadMP.objects.all().delete()
    o = _oportunidad(datos=json.dumps(DATOS_CA), monto=500000)
    real = pres.armar
    monkeypatch.setattr(pagina_mp.pres, "armar", lambda op: real(
        op, buscar=buscar_falso, leer=leer_falso,
        completar=respuesta_ia([{"n": 1, "id": 101, "cantidad": 80, "confianza": "alta", "nota": "300 L = 80 GL"}])))

    async def prueba():
        app = await abrir_app()
        app.ir("/mercado_publico/oportunidades")
        await app.esperar()
        pagina = app.page.controls[0].control_page.content
        pagina.armar_presupuesto([o])
        await app.esperar(0.5)
        dlg = next(d for d in app.page._dialogs.controls if d.open and isinstance(d, DialogoPresupuesto))
        assert problemas_en_controles(app.page) == []
        assert "Te pasas" in dlg.kpi["monto"].detalle.value                # 80 × 9.490 > 500.000

        dlg._cambiar_numero(1, "cantidad", "50")
        dlg._cambiar_producto(2, "-")                                      # 50 × 9.490 = 474.500
        assert "Quedan" in dlg.kpi["monto"].detalle.value
        assert dlg.kpi["cobertura"].valor.value == "1 de 3"
        dlg._guardar()
        await app.esperar()
        guardado = json.loads(OportunidadMP.objects.get(id=o.id).presupuesto)
        assert guardado["lineas"][0]["cantidad"] == 50

        pagina.armar_presupuesto([o])                                      # reabre el guardado
        await app.esperar()
        dlg2 = next(d for d in app.page._dialogs.controls if d.open and isinstance(d, DialogoPresupuesto))
        assert dlg2.p["lineas"][0]["cantidad"] == 50

        await app.terminar()
        assert app.errores_envio == [], app.errores_envio

    asyncio.run(prueba())
    assert [r.getMessage() for r in errores_log] == []


# ─────────────────────────────────────────────────────────── precios de referencia
DETALLE_CERRADA = {
    "codigo": "999-1-COT26", "fechas": {"fecha_cierre": "2026-11-20T15:00:00Z"},
    "institucion": {"organismo_comprador": "Municipalidad de Talca", "nombre_region": "Maule"},
    "productos_solicitados": [
        {"codigo_producto": 1, "nombre": "Diluyente sintético", "cantidad": 100, "unidad_medida": "Litro"},
        {"codigo_producto": 2, "nombre": "Brocha 2 pulgadas", "cantidad": 10, "unidad_medida": "Unidad"}],
    "proveedores_cotizando": [
        {"razon_social": "Ferretería A", "seleccion": {"proveedor_seleccionado": True},
         "productos_cotizados": [{"codigo_producto": 1, "precio_unitario": 2100, "cantidad": 100},
                                 {"codigo_producto": 2, "precio_unitario": 1500, "cantidad": 10}]},
        {"razon_social": "Ferretería B", "estado_por_comprador": "No seleccionada",
         "productos_cotizados": [{"codigo_producto": 1, "precio_unitario": None, "monto_total_producto": 250000,
                                  "cantidad": 100}]},
        {"razon_social": "Ferretería C",
         "productos_cotizados": [{"codigo_producto": 1, "precio_unitario": 0, "cantidad": 100}]},   # sin precio
    ]}


def test_claves_y_unidades():
    assert pres.palabras_clave("Diluyente para pintura sintética 1 litro") == ["diluyente", "pintura"]
    assert pres.palabras_clave("Adquisición de 2 x 4") == []
    assert pres.palabras_clave("Diluyentes para pinturas. Diluyente acrilico DP-85") == ["diluyente", "pintura"]
    assert [pres.singular(p) for p in ("galones", "pinturas", "llaves", "tornillos", "gas")] == \
        ["galon", "pintura", "llave", "tornillo", "gas"]
    assert [pres.unidad_normal(u) for u in ("Litros", "LT", "LTR", "Galón", "c/u", "Unidad", "Bolsa")] == \
        ["litro", "litro", "litro", "galon", "unidad", "unidad", "bolsa"]


def test_ofertas_y_resumen_de_mercado():
    ofertas = pres.ofertas_de(DETALLE_CERRADA, ["diluyente"])
    assert [(o["proveedor"], o["precio_neto"], o["unidad"], o["seleccionado"]) for o in ofertas] == [
        ("Ferretería A", 2100, "litro", True), ("Ferretería B", 2500, "litro", False)]
    r = pres.resumen_mercado(ofertas, "Litros")
    assert (r["n"], r["min"], r["mediana"], r["max"], r["ganadora"], r["compras"]) == (2, 2100, 2300, 2500, 2100, 1)
    assert pres.resumen_mercado(ofertas, "Galón")["n"] == 0 and pres.resumen_mercado(ofertas, "Galón")["otras_unidades"] == 2


def test_buscar_mercado_consulta_cerradas_con_palabras():
    llamadas = []
    mp = cliente({"compra-agil/999-1-COT26": {"success": "OK", "payload": DETALLE_CERRADA},
                  "compra-agil?": _lista_ca(("999-1-COT26", "Diluyente"))}, llamadas)
    linea = {"n": 1, "pedido": "Diluyente para pintura", "unidad": "Litro", "cantidad": 300}
    m = pres.buscar_mercado(linea, mp)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(llamadas[0][0]).query)
    assert q["q"] == ["diluyente pintura"] and q["estado"] == ["proveedor_seleccionado"]
    assert m["resumen"]["mediana"] == 2300 and len(m["ofertas"]) == 2


def test_mercado_504_prueba_busquedas_mas_livianas(monkeypatch):
    """Caso real (9-dic-2026): la beta corta con 504 la consulta de 180 días en todo Chile."""
    monkeypatch.setattr("time.sleep", lambda s: None)
    pedidas = []

    def abrir(req, timeout=None):
        url = req.full_url
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if "/compra-agil/" in url:
            return Resp(json.dumps({"success": "OK", "payload": DETALLE_CERRADA}).encode())
        pedidas.append((q.get("region"), q["q"][0]))
        if q.get("region"):                                   # la región responde 504
            raise urllib.error.HTTPError(url, 504, "timeout", {}, io.BytesIO(b'{"message": "Endpoint request timed out"}'))
        return Resp(json.dumps(_lista_ca(("999-1-COT26", "Diluyente"))).encode())

    mp = ClienteMP("T", pausa=0, reintentos=0, abrir=abrir)
    linea = {"n": 1, "pedido": "Diluyentes para pinturas", "unidad": "LTR", "cantidad": 300}
    m = pres.buscar_mercado(linea, mp, regiones=(7,))
    assert m["resumen"]["mediana"] == 2300 and m["donde"] == "todo Chile, 60 días"
    assert pedidas[:4] == [(["7"], "diluyente pintura"), (["7"], "diluyente"),
                           (["7"], "diluyente pintura"), (["7"], "diluyente")]

    def siempre_504(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 504, "timeout", {}, io.BytesIO(b"{}"))
    with pytest.raises(ErrorMP) as e:
        pres.buscar_mercado(linea, ClienteMP("T", pausa=0, reintentos=0, abrir=siempre_504), regiones=(7,))
    assert "beta" in str(e.value)
    # respondió pero sin nada parecido: no es error
    vacio = ClienteMP("T", pausa=0, abrir=lambda req, timeout=None: Resp(json.dumps(_lista_ca()).encode()))
    assert pres.buscar_mercado(linea, vacio, regiones=(7,))["resumen"]["n"] == 0


def test_costo_margen_y_precios():
    lineas = pres.buscar_opciones(pres.lineas_pedidas(revision.COMPRA_AGIL, DATOS_CA), buscar_falso)
    pres.elegir_con_ia(lineas, respuesta_ia([{"n": 1, "id": 101, "cantidad": 80, "confianza": "alta"}]))
    pres.completar_odoo(lineas, leer_falso)
    assert pres.completar_costos(lineas, lambda ids: {101: {"costo": 6000, "fecha": "2026-10-01", "proveedor": "X"}}) == ""
    l1 = lineas[0]
    assert pres.opcion(l1)["costo"] == 6000 and pres.opcion(lineas[1])["costo"] is None
    # precio 9.490 con IVA → 7.975 neto → margen (7.975-6.000)/7.975 ≈ 24,8 %
    assert round(pres.margen(l1, True)) == 25
    assert pres.precio_con_margen(l1, 25, True) == round(6000 * 1.25 * 1.19)
    assert pres.precio_con_margen(l1, 25, False) == 7500
    # 80 galones por 300 litros pedidos: para quedar en $2.300 neto por litro → 300×2.300/80 neto por galón
    assert pres.precio_desde_mercado(l1, 2300, False) == round(300 * 2300 / 80)
    l1["precio"] = round(300 * 2300 / 80)
    assert round(pres.precio_neto_por_pedida(l1, False)) == 2300
    assert "No se pudo leer el costo" in pres.completar_costos(lineas, lambda ids: 1 / 0)


def test_ultimas_compras_desde_odoo(monkeypatch):
    from modules.ia import herramientas

    def odoo(modelo, metodo, *args, **kwargs):
        if modelo == "purchase.order.line":
            assert ("product_id.product_tmpl_id", "in", [101, 102]) in args[0]
            return [{"product_id": [5, "x"], "price_unit": 6100.0, "date_order": "2026-11-02 10:00:00", "partner_id": [9, "Prov Uno"]},
                    {"product_id": [5, "x"], "price_unit": 5800.0, "date_order": "2026-06-01 10:00:00", "partner_id": [9, "Prov Uno"]},
                    {"product_id": [6, "y"], "price_unit": 1900.0, "date_order": "2026-09-01 10:00:00", "partner_id": False}]
        return [{"id": 5, "product_tmpl_id": [101, "a"]}, {"id": 6, "product_tmpl_id": [102, "b"]}]
    monkeypatch.setattr(herramientas, "_odoo", odoo)
    assert pres._ultimas_compras([101, 102]) == {
        101: {"costo": 6100.0, "fecha": "2026-11-02", "proveedor": "Prov Uno"},     # la más reciente
        102: {"costo": 1900.0, "fecha": "2026-09-01", "proveedor": ""}}


def test_dialogo_precios_de_referencia(monkeypatch, errores_log):
    from modules.servidor.components.presupuesto_mp import DialogoPresupuesto
    from modules.servidor.models import OportunidadMP
    from modules.servidor.pages import mercado_publico_page as pagina_mp
    from tests.apoyo import abrir_app, problemas_en_controles

    OportunidadMP.objects.all().delete()
    o = _oportunidad(datos=json.dumps(DATOS_CA), monto=2000000)
    real = pres.armar
    monkeypatch.setattr(pagina_mp.pres, "armar", lambda op: real(
        op, buscar=buscar_falso, leer=leer_falso, ultimas_compras=lambda ids: {101: {"costo": 6000, "fecha": "2026-10-01",
                                                                                   "proveedor": "Prov"}},
        completar=respuesta_ia([{"n": 1, "id": 101, "cantidad": 80, "confianza": "alta"}])))

    def referencias_falsas(p, progreso=None):
        progreso("Línea 1: buscando...")
        ofertas = pres.ofertas_de(DETALLE_CERRADA, ["diluyente"])
        p.setdefault("mercado", {})["1"] = {"consulta": "diluyente pintura", "ofertas": ofertas,
                                            "resumen": pres.resumen_mercado(ofertas, "Litro")}
        return []
    monkeypatch.setattr(pres, "referencias", referencias_falsas)

    async def prueba():
        app = await abrir_app()
        app.ir("/mercado_publico/oportunidades")
        await app.esperar()
        pagina = app.page.controls[0].control_page.content
        pagina.armar_presupuesto([o])
        await app.esperar(0.5)
        dlg = next(d for d in app.page._dialogs.controls if d.open and isinstance(d, DialogoPresupuesto))
        from modules.servidor.components.presupuesto_mp import textos as textos_de
        textos = lambda n: textos_de(dlg._filas[n]["pildoras"])
        assert "Costo $6.000 neto" in textos(1) and "margen" in textos(1)

        await dlg.cargar_referencias()
        await app.esperar()
        assert "Mercado / litro" in textos(1) and "$2.300" in textos(1) and "ganadora $2.100" in textos(1)
        assert dlg.kpi["ganancia"].valor.value.startswith("$")
        dlg._aplicar_mediana(1)
        assert dlg._linea(1)["precio"] == pres.precio_desde_mercado(dlg._linea(1), 2300, True)
        dlg._ver_ofertas(1)
        assert dlg._filas[1]["ofertas"].visible and "Ferretería A" in textos_de(dlg._filas[1]["ofertas"])
        dlg.txt_margen.value = "30"
        dlg._aplicar_margen_todas()
        assert dlg._linea(1)["precio"] == round(6000 * 1.3 * 1.19)
        assert problemas_en_controles(app.page) == []
        guardado = json.loads(OportunidadMP.objects.get(id=o.id).presupuesto)
        assert guardado["mercado"]["1"]["resumen"]["mediana"] == 2300          # quedó guardado
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio

    asyncio.run(prueba())
    assert [r.getMessage() for r in errores_log] == []


# ─────────────────────────────────────────────────────────── buscar otro producto
def _productos_odoo():
    from modules.servidor.models import OdooProducto
    OdooProducto.objects.filter(id__in=[501, 502, 503, 504]).delete()
    for i, nombre, codigo, barra, precio in [
            (501, "DILUYENTE ACRILICO BIDON 5 L", "QUIMICA090", "7801234500011", 15990),
            (502, "DILUYENTE ACRILICO BOT. 1 L", "QUIMICA042", "", 3800),
            (503, "DILUYENTE ACRILICO 1/4 GL", "QUIMICA0425", "", 1990),
            (504, "LIJA AGUA N°120", "LIJ-120", "", 490)]:
        OdooProducto.objects.create(id=i, name=nombre, default_code=codigo, barcode=barra, list_price=precio)


def test_buscar_producto_por_codigo_y_nombre():
    _productos_odoo()
    nada = lambda texto, limite: SimpleNamespace(candidatos=[], relevancia_baja=True)
    leer = lambda ids: [{"id": i, "qty_available": 7, "list_price": None} for i in ids]
    costos = lambda ids: {501: {"costo": 9000, "fecha": "2026-11-01", "proveedor": "Q"}}

    ops, aviso = pres.buscar_producto("quimica090", buscar=nada, leer=leer, ultimas_compras=costos)
    assert [o["codigo"] for o in ops] == ["QUIMICA090"] and aviso == ""          # código exacto (sin mayúsculas)
    assert ops[0]["stock"] == 7 and ops[0]["costo"] == 9000 and ops[0]["precio"] == 15990
    assert [o["id"] for o in pres.buscar_producto("7801234500011", buscar=nada, leer=leer)[0]] == [501]   # barras
    assert [o["codigo"] for o in pres.buscar_producto("QUIMICA04", buscar=nada, leer=leer)[0]] == \
        ["QUIMICA042", "QUIMICA0425"]                                                # comienzo del código

    por_nombre = lambda texto, limite: SimpleNamespace(relevancia_baja=False, candidatos=[
        SimpleNamespace(id=502, nombre="DILUYENTE ACRILICO BOT. 1 L", codigo="QUIMICA042", precio=3800, similitud=.7),
        SimpleNamespace(id=501, nombre="DILUYENTE ACRILICO BIDON 5 L", codigo="QUIMICA090", precio=15990, similitud=.8)])
    ops, _ = pres.buscar_producto("diluyente bidon", buscar=por_nombre, leer=leer)
    assert [o["id"] for o in ops] == [502, 501]                                     # sin código: por nombre
    assert pres.buscar_producto("   ")[0] == []


def test_usar_opcion_agrega_sin_duplicar():
    linea = {"n": 1, "opciones": [{"id": 1, "precio": 10}, {"id": 2, "precio": 20}], "id": 1, "precio": 10}
    pres.usar_opcion(linea, {"id": 2, "precio": 25.4})
    assert [o["id"] for o in linea["opciones"]] == [2, 1] and linea["id"] == 2 and linea["precio"] == 25
    assert (linea["origen"], linea["confianza"]) == ("manual", "alta")


def test_dialogo_buscar_otro_producto(monkeypatch, errores_log):
    from modules.servidor.components.presupuesto_mp import DialogoPresupuesto, textos as textos_de
    from modules.servidor.models import OportunidadMP
    from modules.servidor.pages import mercado_publico_page as pagina_mp
    from tests.apoyo import abrir_app, problemas_en_controles

    OportunidadMP.objects.all().delete()
    o = _oportunidad(datos=json.dumps(DATOS_CA), monto=5000000)
    real = pres.armar
    monkeypatch.setattr(pagina_mp.pres, "armar", lambda op: real(
        op, buscar=buscar_falso, leer=leer_falso, ultimas_compras=lambda ids: {},
        completar=respuesta_ia([{"n": 1, "id": 101, "cantidad": 300, "confianza": "media"}])))
    bidon = {"id": 501, "nombre": "DILUYENTE ACRILICO BIDON 5 L", "codigo": "QUIMICA090", "precio": 15990,
             "similitud": 1.0, "stock": 3, "costo": 9000}
    monkeypatch.setattr(pres, "buscar_producto", lambda texto: ([bidon], ""))

    async def prueba():
        app = await abrir_app()
        app.ir("/mercado_publico/oportunidades")
        await app.esperar()
        pagina = app.page.controls[0].control_page.content
        pagina.armar_presupuesto([o])
        await app.esperar(0.5)
        dlg = next(d for d in app.page._dialogs.controls if d.open and isinstance(d, DialogoPresupuesto))
        f = dlg._filas[1]
        dlg._abrir_busqueda(1)
        assert f["panel_busqueda"].visible
        await dlg._buscar(1, "QUIMICA090")
        await app.esperar()
        assert "QUIMICA090" in textos_de(f["resultados"]) and "stock 3" in textos_de(f["resultados"])
        assert problemas_en_controles(app.page) == []
        dlg._usar(1, bidon)
        await app.esperar()
        linea = dlg._linea(1)
        assert linea["id"] == 501 and linea["precio"] == 15990 and not f["panel_busqueda"].visible
        assert f["producto"].value == "501" and "Elegido a mano." in textos_de(f["conf"])
        assert "Costo $9.000 neto" in textos_de(f["pildoras"])
        dlg._cambiar_numero(1, "cantidad", "60")                   # 300 L = 60 bidones de 5 L
        assert dlg.kpi["total"].valor.value == "$" + f"{60 * 15990 + 20 * 6990:,}".replace(",", ".")
        dlg._guardar()
        await app.esperar()
        guardado = json.loads(OportunidadMP.objects.get(id=o.id).presupuesto)
        assert guardado["lineas"][0]["id"] == 501 and guardado["lineas"][0]["opciones"][0]["id"] == 501
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio

    asyncio.run(prueba())
    assert [r.getMessage() for r in errores_log] == []


# ─────────────────────────────────────────────────────────── configurar ticket desde la app
@pytest.fixture
def env_mp(monkeypatch, tmp_path):
    """Carpeta de datos temporal con un .env que ya tiene otras claves."""
    monkeypatch.setenv("GESTOR_ROOT", str(tmp_path))
    for k in ("MP_TICKET", "MP_COMUNAS", "MP_REGION"):
        monkeypatch.setenv(k, "x")        # registra el valor original para restaurarlo al final
        monkeypatch.delenv(k)
    (tmp_path / ".env").write_text("IA_MODELO=openai/gpt-oss-120b\nML_CLIENT_ID=123\nMP_TICKET=viejo\n",
                                   encoding="utf-8")
    return tmp_path / ".env"


def test_guardar_config_no_toca_otras_claves(env_mp):
    revision.guardar_config("AAAA-BBBB-1234", "Talca,  Molina ,")
    texto = env_mp.read_text(encoding="utf-8")
    assert "IA_MODELO=openai/gpt-oss-120b" in texto and "ML_CLIENT_ID=123" in texto
    assert "MP_TICKET=AAAA-BBBB-1234" in texto and "viejo" not in texto and "MP_COMUNAS=Talca, Molina" in texto
    c = revision.leer_config()
    assert c.ticket == "AAAA-BBBB-1234" and c.comunas == ["Talca", "Molina"]
    revision.guardar_config("AAAA-BBBB-1234", "")                   # vacío = vuelve a Talca y alrededores
    assert "MP_COMUNAS" not in env_mp.read_text(encoding="utf-8")
    assert revision.leer_config().comunas == list(ZONA_TALCA)
    assert revision.valores_config()["MP_TICKET"] == "AAAA-BBBB-1234"


def test_probar_ticket():
    ok = cliente({"codigo=": _lic("1080936-53-LP26", "x", "Talca")})
    assert "funciona" in revision.probar_ticket("T", ok)
    invalido = ClienteMP("T", pausa=0, abrir=lambda req, timeout=None: Resp(
        json.dumps({"Codigo": 203, "Mensaje": "Ticket no válido."}).encode()))     # respuesta real (HTTP 203)
    with pytest.raises(ErrorMP) as e:
        revision.probar_ticket("malo", invalido)
    assert "Ticket no válido" in str(e.value)
    with pytest.raises(ErrorMP):
        revision.probar_ticket("  ")


def test_oportunidades_sin_ticket_abre_configuracion(env_mp, monkeypatch, errores_log):
    from modules.servidor.components.config_mp import DialogoConfigMP, ticket_oculto
    from modules.servidor.pages import mercado_publico_page as pagina_mp
    from tests.apoyo import abrir_app, problemas_en_controles

    env_mp.write_text("IA_MODELO=x\n", encoding="utf-8")                # sin MP_TICKET, como tras actualizar
    revisiones = []
    monkeypatch.setattr(pagina_mp.revision, "revisar",
                        lambda config, horas=48, progreso=None: revisiones.append(config.ticket) or revision.Resumen())

    async def prueba():
        app = await abrir_app()
        app.ir("/mercado_publico/oportunidades")
        await app.esperar()
        pagina = app.page.controls[0].control_page.content
        await pagina.revisar_ahora.ahora(pagina)
        await app.esperar()
        dlg = next(d for d in app.page._dialogs.controls if d.open and isinstance(d, DialogoConfigMP))
        assert problemas_en_controles(app.page) == []
        assert revisiones == []

        dlg.probar = lambda t: (_ for _ in ()).throw(ErrorMP("203: Ticket no válido."))
        dlg.txt_ticket.value = "malo"
        await dlg.probar_ahora()
        assert "Ticket no válido" in dlg.estado.controls[-1].value

        dlg.probar = lambda t: "El ticket funciona"
        dlg.txt_ticket.value = "BUENO-1234"
        await dlg.probar_ahora()
        assert "funciona" in dlg.estado.controls[-1].value
        dlg.guardar()
        await app.esperar(0.5)
        assert "MP_TICKET=BUENO-1234" in env_mp.read_text(encoding="utf-8") and "IA_MODELO=x" in env_mp.read_text(encoding="utf-8")
        assert revisiones == ["BUENO-1234"]                              # al guardar, sigue con la revisión

        app.ir("/sistema/configuracion")                                 # la sección muestra el ticket oculto
        await app.esperar()
        conf = app.page.controls[0].control_page.content
        assert conf.txt_mp.value.startswith("Ticket " + ticket_oculto("BUENO-1234"))
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio

    asyncio.run(prueba())
    assert [r.getMessage() for r in errores_log] == []


# ─────────────────────────────────────────────────────────── filtro editable
def test_filtro_texto_ida_y_vuelta():
    original = Filtro()
    copia = Filtro.desde_textos(**original.a_textos())
    assert (copia.palabras, copia.fuertes, copia.negativas, copia.duras) == \
        (original.palabras, original.fuertes, original.negativas, original.duras)
    f = Filtro.desde_textos("candado, +ferreter*\n\npintur*\nCANDADO", "servicio*", "!medic*")
    assert f.palabras == ["candado", "ferreter*", "pintur*"] and f.fuertes == ["ferreter*"]
    assert f.negativas == ["servicio*"] and f.duras == ["medic*"]


def test_filtro_explica_la_decision():
    f = Filtro()
    assert f.explicar("Adquisición de pinturas") == (True, "Entra: pintur.")
    assert f.explicar("Servicio de alimentación")[0] is False
    entra, motivo = f.explicar("SERVICIO DE MANTENCIÓN ELÉCTRICA, materiales eléctricos")
    assert not entra and "servicio" in motivo
    entra, motivo = f.explicar("Servicio de suministro de pinturas")
    assert entra and "suministro" in motivo
    assert f.explicar("Artículos de ferretería para hospital")[1].startswith("Entra por palabra fuerte")
    assert f.explicar("Clavos endomedulares")[1].startswith("No entra: tiene “endomedular")
    assert f.explicar("Pasajes aéreos") == (False, "No entra: no tiene ninguna palabra del rubro.")


def test_filtro_guardado_se_usa_al_revisar(env_mp):
    assert not revision.filtro_personalizado() and revision.cargar_filtro().palabras == Filtro().palabras
    revision.guardar_filtro(Filtro.desde_textos("toner*", "", ""))
    assert revision.filtro_personalizado()
    activas = {"Listado": [{"CodigoExterno": "T-1", "Nombre": "Adquisición de tóner"},
                           {"CodigoExterno": "P-1", "Nombre": "Adquisición de pinturas"}]}
    mp = cliente({"codigo=T-1": _lic("T-1", "Adquisición de tóner", "Talca"), "estado=activas": activas,
                  "compra-agil?": _lista_ca()})
    almacen = AlmacenMemoria()
    r = revision.revisar(revision.ConfigMP(ticket="T"), cliente=mp, almacen=almacen)
    assert r.nuevas[revision.LICITACION] == 1 and list(almacen.ops) == [(revision.LICITACION, "T-1")]
    (env_mp.parent / revision.ARCHIVO_FILTRO).write_text("{dañado", encoding="utf-8")
    assert revision.cargar_filtro().palabras == Filtro().palabras        # dañado → por defecto
    revision.guardar_filtro(None)
    assert not revision.filtro_personalizado()


def test_dialogo_edita_y_prueba_el_filtro(env_mp, errores_log):
    from modules.servidor.components.config_mp import DialogoConfigMP
    from tests.apoyo import abrir_app, problemas_en_controles

    async def prueba():
        app = await abrir_app()
        app.ir("/sistema/configuracion")
        await app.esperar()
        dlg = DialogoConfigMP(app.page)
        app.page.show_dialog(dlg)
        await app.esperar()
        assert problemas_en_controles(app.page) == []
        assert dlg.txt_palabras.value.startswith("+ferreter*") and dlg.txt_origen_filtro.value == "Listas por defecto"

        dlg.txt_palabras.value += "\ntoner*"
        dlg.txt_prueba.value = "Adquisición de tóner para impresoras"
        dlg._probar_filtro()
        assert dlg.txt_resultado_prueba.value == "✓ Entra: toner."
        dlg.txt_prueba.value = "Servicio de impresión"
        dlg._probar_filtro()
        assert dlg.txt_resultado_prueba.value.startswith("✗ No entra")

        dlg.txt_ticket.value = "T-1234"
        dlg.guardar()
        await app.esperar()
        assert "toner*" in revision.cargar_filtro().palabras

        dlg2 = DialogoConfigMP(app.page)                                   # al reabrir: personalizado
        assert dlg2.txt_origen_filtro.value == "Listas personalizadas" and "toner*" in dlg2.txt_palabras.value
        dlg2._restaurar_filtro()
        app.page.show_dialog(dlg2)
        await app.esperar()
        dlg2.guardar()
        await app.esperar()
        assert not revision.filtro_personalizado()                        # igual al de por defecto: sin copia

        dlg3 = DialogoConfigMP(app.page)
        dlg3.txt_ticket.value = "T-1234"
        dlg3.txt_palabras.value = "  \n , "
        dlg3.guardar()
        assert "no puede quedar vacía" in dlg3.estado.controls[-1].value
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio

    asyncio.run(prueba())
    assert [r.getMessage() for r in errores_log] == []
