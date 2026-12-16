from django.core.management.base import BaseCommand

from einkauf.models import Lieferant

# Aus dem Gesamtkonzept (Lieferanten-Register). Nicht vollständig; Anbindung jeweils beim Händler erfragen.
VORLAGE = [
    ("WM SE (Wessels + Müller)", Lieferant.GROSSHAENDLER),
    ("Stahlgruber", Lieferant.GROSSHAENDLER),
    ("Trost", Lieferant.GROSSHAENDLER),
    ("Neimcke", Lieferant.GROSSHAENDLER),
    ("PV Automotive", Lieferant.GROSSHAENDLER),
    ("Hess Autoteile", Lieferant.GROSSHAENDLER),
    ("Matthies", Lieferant.GROSSHAENDLER),
    ("Carat-Partner", Lieferant.KOOPERATION),
    ("Coparts-Partner", Lieferant.KOOPERATION),
    ("ATR-Partner", Lieferant.KOOPERATION),
]


class Command(BaseCommand):
    help = "Übernimmt die Großhändler-Liste aus dem Gesamtkonzept ins Lieferanten-Register (inaktiv, Status 'Nicht angefragt')."

    def handle(self, *args, **options):
        neu = 0
        for name, typ in VORLAGE:
            _, angelegt = Lieferant.objects.get_or_create(
                name=name, defaults={"typ": typ, "aktiv": False, "anbindung": Lieferant.MANUELL,
                                     "notiz": "Aus Konzept-Vorlage. Ansprechpartner und Anbindungsart beim Außendienst erfragen."},
            )
            neu += angelegt
        self.stdout.write(self.style.SUCCESS(f"{neu} Lieferanten angelegt (inaktiv). Zum Nutzen aktivieren und Daten ergänzen."))
