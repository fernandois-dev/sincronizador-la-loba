import data.custom_fields
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("servidor", "0037_oportunidad_mp_entrega"),
    ]

    operations = [
        migrations.AddField(
            model_name="oportunidadmp",
            name="presupuesto",
            field=data.custom_fields.CustomCharField(blank=True, default="", hidden=True, max_length=200000,
                                                     verbose_name="Presupuesto"),
        ),
    ]
