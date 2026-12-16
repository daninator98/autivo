"""Eine einzelne Firma aus einer Sicherung zurückholen – die anderen Firmen bleiben unberührt."""
import shutil
import sqlite3
from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from plattform import mandant as mandanten
from plattform.models import Ereignis, Mandant


class Command(BaseCommand):
    help = "Stellt die Datenbank EINER Firma aus einer Sicherungsdatei wieder her (SQLite). PostgreSQL: siehe LIESMICH."

    def add_arguments(self, parser):
        parser.add_argument("nr", type=int, help="Firma Nr.")
        parser.add_argument("datei", help="Sicherungsdatei (z. B. daten/backups/firma-5/m5-….sqlite3)")
        parser.add_argument("--ja", action="store_true", help="Ohne Rückfrage ausführen")

    def handle(self, nr, datei, ja=False, **options):
        m = Mandant.objects.filter(nr=nr).first()
        if m is None:
            raise CommandError(f"Firma {nr} gibt es nicht.")
        conn = mandanten.verbindung(nr)
        if conn.vendor != "sqlite":
            raise CommandError(f"PostgreSQL: pg_restore --clean -n {mandanten.schema(nr)} -d autivo <sicherung.dump>")
        try:
            sqlite3.connect(f"file:{datei}?mode=ro", uri=True).execute("select count(*) from django_migrations")
        except sqlite3.Error as f:
            raise CommandError(f"Keine gültige Autivo-Sicherung: {f}")
        if not ja:
            antwort = input(f"Firma {m} wirklich auf den Stand von {datei} zurücksetzen? (ja/nein) ")
            if antwort.strip().lower() != "ja":
                self.stdout.write("Abgebrochen.")
                return
        ziel = conn.settings_dict["NAME"]
        conn.close()
        sicherheit = settings.BACKUP_DIR / f"vor-wiederherstellung-m{nr}-{datetime.now():%Y-%m-%d_%H-%M-%S}.sqlite3"
        sicherheit.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ziel, sicherheit)
        shutil.copy2(datei, ziel)
        Ereignis.objects.create(mandant=m, wer="Befehl", art="wiederhergestellt", text=f"aus {datei}")
        self.stdout.write(self.style.SUCCESS(f"Firma {m} wiederhergestellt. Vorheriger Stand: {sicherheit}"))
