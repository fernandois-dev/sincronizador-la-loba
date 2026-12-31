import data.custom_fields
from django.db import migrations


def campo():
    return data.custom_fields.CustomCharField(blank=True, default="", hidden=True, max_length=255,
                                              verbose_name="REF repetida")


class Migration(migrations.Migration):

    dependencies = [
        ("servidor", "0038_oportunidad_mp_presupuesto"),
    ]

    operations = [
        migrations.AddField(model_name="tablabase", name="ref_repetida", field=campo()),
        migrations.AddField(model_name="comparativa", name="ref_repetida", field=campo()),
    ]
