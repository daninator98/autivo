from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand

from kern.models import Firma
from kern.rollen import ALLE_ROLLEN
from lager.models import Lagerplatz


class Command(BaseCommand):
    help = "Legt Rollen, Firmendatensatz und Hauptlager an (mehrfach ausführbar)."

    def handle(self, *args, **options):
        for name in ALLE_ROLLEN:
            Group.objects.get_or_create(name=name)
        Firma.laden()
        Lagerplatz.standard()
        from werkstatt.standard import standard_anlegen

        standard_anlegen()
        self.stdout.write(self.style.SUCCESS("Grundeinrichtung erledigt: Rollen, Firma, Hauptlager, Werkstatt (Leistungen, Öffnungszeiten, Arbeitsplätze)."))
