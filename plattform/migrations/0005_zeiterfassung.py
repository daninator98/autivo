"""Zusatzmodul „Zeiterfassung & Fahrtenbuch“ (bisher Teil von „Fahrer & Touren“). Ändert keine Preise, die der
Betreiber schon angepasst hat: nur fehlende Einträge anlegen, alte Standardtexte/-reihenfolge nachziehen."""
from django.db import migrations


def vorwaerts(apps, schema_editor):
    from plattform.module import STANDARD_MODULE, TOUREN_KURZ, TOUREN_KURZ_ALT

    Modul = apps.get_model("plattform", "Modul")
    neu = next(d for d in STANDARD_MODULE if d["schluessel"] == "zeiterfassung")
    werte = {k: v for k, v in neu.items() if k != "schluessel"}
    Modul.objects.get_or_create(schluessel="zeiterfassung", defaults=werte)
    for k in Modul.objects.filter(kategorie="komplett"):
        teile = [b for b in k.bausteine.split(",") if b]
        if "zeiterfassung" not in teile:
            k.bausteine = ",".join(teile + ["zeiterfassung"])
            k.save(update_fields=["bausteine"])
    Modul.objects.filter(schluessel="touren", kurz=TOUREN_KURZ_ALT).update(kurz=TOUREN_KURZ)
    Modul.objects.filter(schluessel="whatsapp", sortierung=53).update(sortierung=54)
    Modul.objects.filter(schluessel="ki", sortierung=54).update(sortierung=55)


class Migration(migrations.Migration):
    dependencies = [("plattform", "0004_registrierung_kaufen")]
    operations = [migrations.RunPython(vorwaerts, migrations.RunPython.noop)]
