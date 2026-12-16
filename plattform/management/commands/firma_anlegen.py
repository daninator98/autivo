"""Neue Firma von Hand anlegen (z. B. für einen Kunden, der per Telefon bestellt hat)."""
from django.core.management.base import BaseCommand, CommandError

from plattform.bereitstellung import BereitstellungFehler, anlegen
from plattform.models import Mandant


class Command(BaseCommand):
    help = "Legt eine neue Firma mit eigener Datenbank und Admin-Zugang an. Das Startpasswort erscheint EINMAL."

    def add_arguments(self, parser):
        parser.add_argument("name", help="Firmenname")
        parser.add_argument("--email", required=True, help="E-Mail des Admins (wird auch der Benutzername)")
        parser.add_argument("--ansprechpartner", default="")
        parser.add_argument("--telefon", default="")
        parser.add_argument("--paket", default="handel", help="handel | werkstatt | komplett")
        parser.add_argument("--addons", default="", help="Add-on-Schlüssel mit Komma, z. B. reifen,touren")
        parser.add_argument("--aktiv", action="store_true", help="Gleich als aktiv (ohne Testphase) anlegen")
        parser.add_argument("--testtage", type=int, default=30)

    def handle(self, name, **o):
        try:
            m, benutzer, passwort = anlegen(
                name, ansprechpartner=o["ansprechpartner"], email=o["email"], telefon=o["telefon"],
                grundpaket=o["paket"], addons=[a for a in o["addons"].split(",") if a.strip()],
                status=Mandant.AKTIV if o["aktiv"] else Mandant.TEST, testtage=o["testtage"], wer="Befehl firma_anlegen")
        except BereitstellungFehler as f:
            raise CommandError(str(f))
        self.stdout.write(self.style.SUCCESS(f"Firma {m.nr} „{m.name}“ angelegt (Kennung {m.kennung})."))
        self.stdout.write(f"Benutzername: {benutzer}")
        self.stdout.write(f"Startpasswort (nur jetzt sichtbar, muss bei der ersten Anmeldung geändert werden): {passwort}")
