"""Einen Lauf von außen melden (z. B. die Datensicherung per Shell-Skript):

    manage.py dienst_melden backup --ok "Sicherung autivo_2026-12-04_0315.dump"
    manage.py dienst_melden backup --fehler "Abbruch in Zeile 7"
"""
from django.core.management.base import BaseCommand, CommandError

from kern import dienste


class Command(BaseCommand):
    help = "Trägt einen Lauf eines Hintergrunddienstes ins Laufprotokoll ein."

    def add_arguments(self, parser):
        parser.add_argument("dienst")
        gruppe = parser.add_mutually_exclusive_group(required=True)
        gruppe.add_argument("--ok", metavar="MELDUNG")
        gruppe.add_argument("--fehler", metavar="MELDUNG")

    def handle(self, *args, **opt):
        if not dienste.finde(opt["dienst"]):
            raise CommandError(f"Unbekannter Dienst: {opt['dienst']}")
        ok = opt["ok"] is not None
        dienste.melden(opt["dienst"], ok, opt["ok"] if ok else opt["fehler"])
        self.stdout.write("gemeldet")
