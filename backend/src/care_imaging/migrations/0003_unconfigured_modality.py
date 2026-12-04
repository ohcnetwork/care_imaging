from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("care_imaging", "0002_edge_credentials")]
    operations = [migrations.AlterField(model_name="imagingorder", name="modality", field=models.CharField(blank=True, default="", max_length=16))]
