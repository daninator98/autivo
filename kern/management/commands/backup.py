import sqlite3
from datetime import datetime

from django.conf import settings
from django.core.management.base import CommandError
from django.db import connection, connections

from kern.dienste import ProtokollBefehl


def _kopieren(quelle_pfad, ziel):
    quelle = sqlite3.connect(quelle_pfad)
    kopie = sqlite3.connect(ziel)
    with kopie:
        quelle.backup(kopie)
    kopie.close()
    quelle.close()


def _aufraeumen(ordner, muster, behalten):
    for datei in sorted(ordner.glob(muster))[:-behalten]:
        datei.unlink()


class Command(ProtokollBefehl):
    dienst = "backup"
    help = ("Erstellt eine Sicherung der Datenbank in daten/backups (für die tägliche Aufgabenplanung). "
            "Läuft je Firma: Firma 1 -> autivo-*.sqlite3, Firma n -> firma-n/m<n>-*.sqlite3, Plattform -> zentrale-*.")

    def add_arguments(self, parser):
        parser.add_argument("--behalten", type=int, default=30, help="Wie viele Sicherungen aufbewahrt werden.")

    def handle(self, *args, **options):
        if connection.vendor != "sqlite":
            raise CommandError("Für PostgreSQL bitte pg_dump verwenden (siehe LIESMICH; je Firma: pg_dump -n m<Nr>).")
        from plattform.mandant import aktuelle_nr

        nr = aktuelle_nr()
        stempel = f"{datetime.now():%Y-%m-%d_%H-%M-%S}"
        ordner = settings.BACKUP_DIR if nr == 1 else settings.BACKUP_DIR / f"firma-{nr}"
        ordner.mkdir(parents=True, exist_ok=True)
        praefix = "autivo" if nr == 1 else f"m{nr}"
        ziel = ordner / f"{praefix}-{stempel}.sqlite3"
        _kopieren(connection.settings_dict["NAME"], ziel)
        _aufraeumen(ordner, f"{praefix}-*.sqlite3", options["behalten"])
        self.stdout.write(self.style.SUCCESS(f"Sicherung erstellt: {ziel}"))
        if nr == 1 and "zentrale" in connections.settings and connections["zentrale"].vendor == "sqlite":
            zentrale = settings.BACKUP_DIR / f"zentrale-{stempel}.sqlite3"
            _kopieren(connections["zentrale"].settings_dict["NAME"], zentrale)
            _aufraeumen(settings.BACKUP_DIR, "zentrale-*.sqlite3", options["behalten"])
            self.stdout.write(self.style.SUCCESS(f"Plattform-Daten gesichert: {zentrale}"))
        self.stdout.write("Wichtig: Sicherungen regelmäßig zusätzlich außer Haus kopieren.")
