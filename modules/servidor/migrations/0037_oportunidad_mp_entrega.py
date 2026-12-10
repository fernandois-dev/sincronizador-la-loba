import json
from datetime import datetime

import data.custom_fields
from django.db import migrations

NOMBRES = {"licitacion": "Licitación", "compra_agil": "Compra Ágil"}


def _plazo(fuente, datos):
    """Igual que modules.mercado_publico.revision.entrega (copiado: las migraciones no
    deben depender del código de la app, que puede cambiar)."""
    if fuente == "Compra Ágil":
        dias = (datos.get("entrega") or {}).get("plazo_entrega_dias")
        return f"{dias} día{'s' if str(dias) != '1' else ''}" if dias not in (None, "") else ""
    f = datos.get("Fechas") or {}
    valor = f.get("FechaEstimadaAdjudicacion") or f.get("FechaAdjudicacion")
    try:
        adj = datetime.fromisoformat(str(valor)) if valor else None
    except ValueError:
        adj = None
    return f"Ver bases · adj. {adj:%d-%m-%Y}" if adj else ("Ver bases" if datos else "")


def adelante(apps, schema_editor):
    OportunidadMP = apps.get_model("servidor", "OportunidadMP")
    for o in OportunidadMP.objects.all():
        o.fuente = NOMBRES.get(o.fuente, o.fuente)
        try:
            datos = json.loads(o.datos) if o.datos else {}
        except ValueError:
            datos = {}
        o.entrega = _plazo(o.fuente, datos)[:60]
        o.save(update_fields=["fuente", "entrega"])


def atras(apps, schema_editor):
    OportunidadMP = apps.get_model("servidor", "OportunidadMP")
    for viejo, nuevo in NOMBRES.items():
        OportunidadMP.objects.filter(fuente=nuevo).update(fuente=viejo)


class Migration(migrations.Migration):

    dependencies = [
        ("servidor", "0036_oportunidad_mp"),
    ]

    operations = [
        migrations.AddField(
            model_name="oportunidadmp",
            name="entrega",
            field=data.custom_fields.CustomCharField(blank=True, column_width=170, default="", max_length=60,
                                                     verbose_name="Entrega"),
        ),
        migrations.RunPython(adelante, atras),
    ]
