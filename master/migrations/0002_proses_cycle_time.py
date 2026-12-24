from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations, models


def isi_cycle_time(apps, schema_editor):
    """Isi cycle time proses lama dari target harian (8 jam kerja)."""
    Proses = apps.get_model("master", "Proses")
    for p in Proses.objects.filter(cycle_time_detik__isnull=True, target_harian__gt=0):
        p.cycle_time_detik = (Decimal(8 * 3600) / Decimal(p.target_harian)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        p.save(update_fields=["cycle_time_detik"])


class Migration(migrations.Migration):
    dependencies = [("master", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="proses",
            name="cycle_time_detik",
            field=models.DecimalField(blank=True, decimal_places=2, help_text="Waktu standar mengerjakan satu unit. Kosong = dihitung dari target harian.", max_digits=8, null=True, verbose_name="Cycle Time (detik/unit)"),
        ),
        migrations.RunPython(isi_cycle_time, migrations.RunPython.noop),
    ]
