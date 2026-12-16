"""Echter Probeaufruf der KI: liest eine Beispiel-Bestellung aus und zeigt das Ergebnis.

Kostet einen Bruchteil eines Cents. Aufruf: manage.py ki_test  (oder mit eigenem Text: manage.py ki_test "…")
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from kern import ki

BEISPIEL = ("Hallo, hier Werkstatt Becker. Für den Golf 7 (MS-AB 123) brauchen wir 2x Bremsbeläge vorne "
            "und einen Ölfilter, gerne bis morgen früh. Gruß Tom, 0171 2345678")


class Command(BaseCommand):
    help = "Prüft die KI-Verbindung mit einer Beispiel-Anfrage (echter API-Aufruf)."

    def add_arguments(self, parser):
        parser.add_argument("text", nargs="?", default=BEISPIEL)

    def handle(self, *args, text, **opts):
        from belege.ki import ANWEISUNG, BestellungAusText
        from kern.models import KiAufruf

        status = ki.schluessel_status()
        self.stdout.write(f"Modell: {settings.KI_MODELL} - Schluessel: {status}")
        if status != "ok":
            raise CommandError("ANTHROPIC_API_KEY in daten/geheim.env eintragen (beginnt mit sk-ant-), dann erneut starten.")
        self.stdout.write(f"Anfrage: {text}\n")
        try:
            d = ki.extrahiere(BestellungAusText, [{"type": "text", "text": text}], ANWEISUNG, "KI-Test")
        except ki.KiFehler as e:
            raise CommandError(f"KI-Fehler: {e}")
        self.stdout.write("Antwort (strukturiert):")
        self.stdout.write(d.model_dump_json(indent=2))
        a = KiAufruf.objects.order_by("-pk").first()
        self.stdout.write(self.style.SUCCESS(
            f"OK - {a.eingabe_tokens} + {a.ausgabe_tokens} Token, ca. {a.kosten_usd:.4f} USD, {a.dauer_ms} ms (protokolliert unter KI-Nutzung)."))
