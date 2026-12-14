"""Parámetros del programa (utilities/parametros.py) y la pantalla Sistema → Configuración."""
import asyncio
import os

import pytest

from utilities import carpeta_datos


@pytest.fixture
def carpeta(tmp_path, monkeypatch):
    import main  # noqa: F401  main.py prepara la carpeta real al importarse
    monkeypatch.setattr(carpeta_datos, "carpeta", lambda: tmp_path)
    for clave in ("IA_MODELO", "MP_TICKET", "MP_REGION", "GMAIL_USER", "ML_USAR_PKCE"):
        monkeypatch.delenv(clave, raising=False)
    return tmp_path


CFG = """; Copia de ejemplo
[SERVER]
fastapi_port = 3555

[ODOO]
; la de producción
URL = https://vieja.odoo.com/
db = base

[GOOGLE]
; IDs de planillas
tabla_base = abc
"""


def test_escribir_ini_mantiene_comentarios_y_lo_demas(tmp_path):
    from utilities.parametros import escribir_ini

    ruta = tmp_path / "server_settings.cfg"
    ruta.write_text(CFG, encoding="utf-8")
    escribir_ini(ruta, {("ODOO", "url"): "https://nueva.odoo.com/", ("ODOO", "password"): "secreta",
                        ("GOOGLE", "caja"): "xyz", ("EMPRESA", "nombre"): "La Loba"})
    texto = ruta.read_text(encoding="utf-8")
    assert texto.startswith("; Copia de ejemplo\n[SERVER]\nfastapi_port = 3555\n")
    assert "; la de producción\nurl = https://nueva.odoo.com/\ndb = base\npassword = secreta\n" in texto
    assert "; IDs de planillas\ntabla_base = abc\ncaja = xyz\n" in texto
    assert texto.endswith("\n[EMPRESA]\nnombre = La Loba\n")
    assert "vieja" not in texto


def test_leer_y_guardar_en_los_dos_archivos(carpeta, monkeypatch):
    from modules.servidor import google_sheet, odoo
    from utilities import parametros as P

    (carpeta / "server_settings.cfg").write_text(CFG, encoding="utf-8")
    (carpeta / ".env").write_text("# claves\nIA_MODELO=viejo\nMP_TICKET=T-1\n", encoding="utf-8")
    valores = P.leer_todos()
    assert valores["ODOO.url"] == "https://vieja.odoo.com/"
    assert valores["GOOGLE.caja"] == "" and valores["IA_MODELO"] == "viejo" and valores["MP_TICKET"] == "T-1"

    google_sheet._conexion["creds"] = "vieja"
    P.guardar({"GOOGLE.caja": "id-caja", "IA_MODELO": "nuevo", "MP_TICKET": "", "IA_TEMPERATURA": "0,3",
               "REPORTES.reporte_bajo_stock_activo": "true"})
    env = (carpeta / ".env").read_text(encoding="utf-8")
    assert "# claves" in env and "IA_MODELO=nuevo" in env and "MP_TICKET" not in env
    assert "IA_TEMPERATURA=0.3" in env
    assert os.environ["IA_MODELO"] == "nuevo" and "MP_TICKET" not in os.environ
    cfg = (carpeta / "server_settings.cfg").read_text(encoding="utf-8")
    assert "caja = id-caja" in cfg and "[REPORTES]\nreporte_bajo_stock_activo = true" in cfg
    assert google_sheet._conexion == {}                  # Google se reconecta con lo nuevo
    nuevos = P.leer_todos()
    assert nuevos["GOOGLE.caja"] == "id-caja" and nuevos["IA_MODELO"] == "nuevo"
    os.environ.pop("IA_MODELO", None)
    os.environ.pop("IA_TEMPERATURA", None)


def test_validar():
    from utilities import parametros as P

    puerto = P.PARAMETROS["SERVER.fastapi_port"]
    assert P.validar(puerto, "3500") == "" and P.validar(puerto, "35.00")
    assert P.validar(P.PARAMETROS["ODOO.url"], "")             # obligatorio
    assert P.validar(P.PARAMETROS["IA_TEMPERATURA"], "0,2") == ""
    assert P.validar(P.PARAMETROS["GOOGLE.caja"], "") == ""


def test_catalogo_ordenado():
    """Cada parámetro una sola vez, en un grupo, y todo lo de los ejemplos tiene su campo."""
    import configparser
    from pathlib import Path
    from utilities import parametros as P

    ids = [p.id for g in P.GRUPOS for p in g.parametros]
    assert len(ids) == len(set(ids))
    raiz = Path(__file__).resolve().parents[1]
    ejemplo = configparser.ConfigParser(interpolation=None)
    ejemplo.read(raiz / "apps" / "servidor" / "server_settings.example.cfg", encoding="utf-8")
    sin_campo = [f"{s}.{k}" for s in ejemplo.sections() if not s.startswith("MERCADOLIBRE_")
                 for k in ejemplo[s] if f"{s}.{k}" not in P.PARAMETROS]
    assert sin_campo == []
    claves_env = []
    for linea in (raiz / ".env.example").read_text(encoding="utf-8").splitlines():
        linea = linea.lstrip("# ").strip()
        if "=" in linea and linea.split("=")[0].isupper() and " " not in linea.split("=")[0]:
            claves_env.append(linea.split("=")[0])
    assert [c for c in claves_env if c not in P.PARAMETROS] == []


def _textos(c, acc):
    for atributo in ("value", "label", "text"):
        valor = getattr(c, atributo, None)
        if isinstance(valor, str):
            acc.append(valor)
    for nombre in ("content", "controls", "options"):
        hijo = getattr(c, nombre, None)
        for h in (hijo if isinstance(hijo, list) else [hijo]):
            if h is not None and hasattr(h, "_i"):
                _textos(h, acc)
    return acc


def test_pantalla_configuracion(carpeta, errores_log, monkeypatch):
    """Todos los grupos se muestran; cambiar campos de dos grupos y guardar de una vez."""
    from tests.apoyo import abrir_app, problemas_en_controles
    from utilities import parametros as P

    (carpeta / "credentials.json").write_text('{"type": "service_account"}', encoding="utf-8")
    (carpeta / "server_settings.cfg").write_text(
        CFG.replace("db = base", "db = base\nusername = yo\npassword = clave"), encoding="utf-8")
    monkeypatch.setattr("modules.servidor.pages.server_config_page.get_impresoras_disponibles", lambda: ["zebra"])

    async def prueba():
        from modules.servidor.pages.server_config_page import ServerConfigPage

        app = await abrir_app()
        app.ir("/sistema/configuracion")
        await app.esperar()
        pagina = app.page.controls[0].control_page.content
        assert isinstance(pagina, ServerConfigPage)
        assert problemas_en_controles(app.page) == []
        # cada grupo se arma sin problemas, también con las opciones avanzadas abiertas
        for gid in pagina._ids_grupos():
            pagina.elegir_grupo(gid)
            if any(p.avanzado for g in P.GRUPOS if g.id == gid for p in g.parametros):
                pagina._alternar_avanzados(gid)
            await app.esperar()
            assert problemas_en_controles(app.page) == [], gid
        assert pagina.btn_guardar.disabled

        # Google: la planilla de caja; IA: el modelo; Reportes: el switch
        pagina.campos["GOOGLE.caja"].value = "id-de-caja"
        pagina.campos["IA_MODELO"].value = "modelo-x"
        pagina.campos["REPORTES.reporte_bajo_stock_activo"].value = True
        pagina._refrescar_estado()
        assert pagina.txt_pendientes.value == "3 cambios sin guardar" and not pagina.btn_guardar.disabled
        menu = " | ".join(_textos(pagina.menu, []))
        assert "Sin guardar" in menu

        # un número mal escrito no se guarda: lleva al grupo y marca el campo
        pagina.campos["SERVER.fastapi_port"].value = "35.00"
        pagina.save_config()
        await app.esperar()
        assert pagina.grupo_actual == "sistema" and pagina.campos["SERVER.fastapi_port"].error
        assert "id-de-caja" not in (carpeta / "server_settings.cfg").read_text(encoding="utf-8")

        pagina.campos["SERVER.fastapi_port"].value = "3555"
        pagina.save_config()
        await app.esperar()
        assert pagina.btn_guardar.disabled and pagina.txt_pendientes.value == ""
        await app.terminar()
        assert app.errores_envio == [], app.errores_envio

    asyncio.run(prueba())
    cfg = (carpeta / "server_settings.cfg").read_text(encoding="utf-8")
    assert "caja = id-de-caja" in cfg and "[REPORTES]\nreporte_bajo_stock_activo = true" in cfg
    assert "; la de producción" in cfg                       # los comentarios se mantienen
    assert "IA_MODELO=modelo-x" in (carpeta / ".env").read_text(encoding="utf-8")
    os.environ.pop("IA_MODELO", None)
