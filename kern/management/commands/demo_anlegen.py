from django.core.management.base import BaseCommand, CommandError

from kern import demodaten


class Command(BaseCommand):
    help = ("Legt Demo-Daten an (4 Lieferanten, ~10.000 Artikel, 20 Kunden, 30 Fahrzeuge, Vorgänge). Mehrfach ausführbar – "
            "schon vorhandene Demo-Datensätze werden nicht doppelt angelegt. Löschen: manage.py demo_loeschen --ja")

    def add_arguments(self, parser):
        parser.add_argument("--anzahl", type=int, default=10000, help="Anzahl Artikel (Standard 10000).")
        parser.add_argument("--ohne-vorgaenge", action="store_true", help="Nur Stammdaten, keine Aufträge/Bestellungen/Termine.")
        parser.add_argument("--nur-csv", action="store_true", help="Nichts anlegen, nur die CSV-Dateien in demo-daten/ neu schreiben.")

    def handle(self, *args, **o):
        if o["nur_csv"]:
            for p in demodaten.csv_export():
                self.stdout.write(f"geschrieben: {p}")
            return
        try:
            erg = demodaten.anlegen(anzahl=o["anzahl"], vorgaenge=not o["ohne_vorgaenge"], ausgabe=self.stdout.write)
        except demodaten.DemoFehler as fehler:
            raise CommandError(str(fehler))
        if erg:
            self.stdout.write(self.style.SUCCESS("Neu angelegt: " + ", ".join(f"{k} {v}" for k, v in sorted(erg.items()))))
        else:
            self.stdout.write(self.style.SUCCESS("Demo-Daten sind schon vollständig vorhanden – nichts doppelt angelegt."))
