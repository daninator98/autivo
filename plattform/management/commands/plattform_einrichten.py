"""Plattform einrichten bzw. nach einem Update nachziehen (mehrfach ausführbar):
Plattform-Datenbank migrieren, Standard-Module ergänzen, Firma Nr. 1 eintragen, Verzeichnis der Benutzernamen
abgleichen und die Datenbanken aller weiteren Firmen auf den neuesten Stand bringen."""
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connections

from plattform import mandant as mandanten


class Command(BaseCommand):
    help = "Plattform-Datenbank + alle Firmen-Datenbanken migrieren (nach jedem Update ausführen)."

    def handle(self, *args, **options):
        if connections["zentrale"].vendor == "postgresql":
            with connections["default"].cursor() as c:
                c.execute('CREATE SCHEMA IF NOT EXISTS "plattform"')
        call_command("migrate", database="zentrale", verbosity=0, interactive=False)
        from plattform.bereitstellung import anmeldenamen_abgleichen
        from plattform.models import Mandant

        eins = Mandant.objects.get(nr=1)
        n = anmeldenamen_abgleichen(eins)
        self.stdout.write(f"Firma 1 ({eins.name}): {n} Benutzernamen im Verzeichnis.")
        for m in Mandant.objects.filter(nr__gt=1, db_bereit=True):
            with mandanten.aktiv(m):
                call_command("migrate", database="default", verbosity=0, interactive=False)
            anmeldenamen_abgleichen(m)
            self.stdout.write(f"Firma {m.nr} ({m.name}): Datenbank aktuell.")
        self.stdout.write(self.style.SUCCESS("Plattform eingerichtet."))
