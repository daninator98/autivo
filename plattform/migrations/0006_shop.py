"""Add-on „Autivo Shop“ anlegen (nur wenn noch nicht vorhanden) und dem Komplettpaket zuordnen; Shop-Domains."""
from django.db import migrations, models
import django.db.models.deletion


def vorwaerts(apps, schema_editor):
    from plattform.module import STANDARD_MODULE

    Modul = apps.get_model("plattform", "Modul")
    neu = next(d for d in STANDARD_MODULE if d["schluessel"] == "shop")
    Modul.objects.get_or_create(schluessel="shop", defaults={k: v for k, v in neu.items() if k != "schluessel"})
    for k in Modul.objects.filter(kategorie="komplett"):
        teile = [b for b in k.bausteine.split(",") if b]
        if "shop" not in teile:
            k.bausteine = ",".join(teile + ["shop"])
            k.save(update_fields=["bausteine"])


class Migration(migrations.Migration):
    dependencies = [("plattform", "0005_zeiterfassung")]
    operations = [
        migrations.RunPython(vorwaerts, migrations.RunPython.noop),
    ]
