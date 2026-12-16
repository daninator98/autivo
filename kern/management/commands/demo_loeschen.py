from django.core.management.base import BaseCommand, CommandError

from kern import demodaten


class Command(BaseCommand):
    help = ("Löscht alle Demo-Daten (alles, was demo_anlegen angelegt hat). Echte abgeschlossene Belege bleiben unangetastet; "
            "Demo-Artikel/-Kunden, die darin vorkommen, werden nur deaktiviert.")

    def add_arguments(self, parser):
        parser.add_argument("--ja", action="store_true", help="Ohne Rückfrage löschen.")

    def handle(self, *args, **o):
        if not demodaten.zaehlen():
            self.stdout.write("Keine Demo-Daten vorhanden.")
            return
        if not o["ja"]:
            for name, n in demodaten.zaehlen().items():
                self.stdout.write(f"  {n:>6}  {name}")
            if input("Alle Demo-Daten löschen? [ja/nein] ").strip().lower() != "ja":
                raise CommandError("Abgebrochen.")
        erg = demodaten.loeschen(ausgabe=self.stdout.write)
        behalten = erg.pop("behalten", {})
        self.stdout.write(self.style.SUCCESS("Gelöscht: " + ", ".join(f"{k} {v}" for k, v in sorted(erg.items()) if v)))
        if behalten:
            self.stdout.write("In echten Belegen verwendet, nur deaktiviert: " + ", ".join(f"{k} {v}" for k, v in behalten.items()))
