"""Standard-Module anlegen und den eigenen Betrieb als Firma Nr. 1 (alle Module, bisherige Datenbank)."""
from decimal import Decimal

from django.db import migrations


def anlegen(apps, schema_editor):
    from plattform.module import STANDARD_MODULE

    db = schema_editor.connection.alias
    Modul = apps.get_model("plattform", "Modul")
    Mandant = apps.get_model("plattform", "Mandant")
    for d in STANDARD_MODULE:
        werte = {k: (Decimal(v) if k.startswith("preis") else v) for k, v in d.items() if k != "schluessel"}
        Modul.objects.using(db).get_or_create(schluessel=d["schluessel"], defaults=werte)
    komplett = Modul.objects.using(db).get(schluessel="komplett")
    Mandant.objects.using(db).get_or_create(nr=1, defaults=dict(
        name="ATW-Handel", kennung="atw", status="aktiv", eigenbetrieb=True, grundpaket=komplett, db_bereit=True,
        einrichtung_fertig=True))


class Migration(migrations.Migration):
    dependencies = [("plattform", "0001_initial")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
