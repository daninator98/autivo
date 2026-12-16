"""Betreiber-Zugang anlegen oder Passwort neu setzen. Das Passwort wird verdeckt abgefragt (nie als Argument)."""
import getpass

from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from plattform.models import Betreiber, BetreiberSitzung


class Command(BaseCommand):
    help = "Legt einen Zugang für den Betreiber-Bereich /betreiber/ an. 2FA wird bei der ersten Anmeldung eingerichtet."

    def add_arguments(self, parser):
        parser.add_argument("benutzername")
        parser.add_argument("--2fa-zuruecksetzen", action="store_true", dest="reset2fa",
                            help="Zwei-Faktor neu einrichten (z. B. neues Handy)")

    def handle(self, benutzername, reset2fa=False, **o):
        pw1 = getpass.getpass("Passwort: ")
        pw2 = getpass.getpass("Passwort wiederholen: ")
        if pw1 != pw2:
            raise CommandError("Die Passwörter stimmen nicht überein.")
        try:
            validate_password(pw1)
        except ValidationError as f:
            raise CommandError(" ".join(f.messages))
        if len(pw1) < 14:
            raise CommandError("Für den Betreiber-Zugang bitte mindestens 14 Zeichen.")
        b, neu = Betreiber.objects.get_or_create(benutzername=benutzername, defaults={"passwort": make_password(pw1)})
        if not neu:
            b.passwort = make_password(pw1)
        if reset2fa:
            b.totp_aktiv, b.totp_geheim = False, ""
        b.save()
        BetreiberSitzung.objects.filter(betreiber=b).delete()
        self.stdout.write(self.style.SUCCESS(f"Betreiber {'angelegt' if neu else 'aktualisiert'}: {benutzername}. "
                                             "Anmeldung unter /betreiber/ – beim ersten Mal Authenticator-App einrichten."))
