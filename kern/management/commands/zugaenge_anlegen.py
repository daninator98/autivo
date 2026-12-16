"""Legt die festen Zugänge an. Passwörter werden zufällig erzeugt und NUR einmal angezeigt (nicht gespeichert).

    manage.py zugaenge_anlegen                     # fehlende Zugänge anlegen
    manage.py zugaenge_anlegen --neues-passwort    # zusätzlich allen festen Zugängen ein neues Passwort geben
"""
import secrets

from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from kern.rollen import CHEF

ZUGAENGE = [
    # benutzername, vorname, nachname, rollen, admin, beschreibung
    ("daniel.winkler", "Daniel", "Winkler", [CHEF], True, "Administrator (alle Rechte, Benutzerverwaltung)"),
    ("moritz.muster", "Moritz", "Muster", [CHEF], True, "Administrator (alle Rechte, Benutzerverwaltung)"),
]
ZEICHEN = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # ohne 0/O/1/l/I – gut abzulesen


def sicheres_passwort():
    # 4 Blöcke à 5 Zeichen ≈ 113 Bit Zufall; Bindestriche erleichtern das Abtippen
    return "-".join("".join(secrets.choice(ZEICHEN) for _ in range(5)) for _ in range(4))


class Command(BaseCommand):
    help = "Legt die festen Zugänge (Admin und Test) an und zeigt neue Passwörter einmalig an."

    def add_arguments(self, parser):
        parser.add_argument("--neues-passwort", action="store_true", help="Bestehenden Zugängen neue Passwörter geben")

    @transaction.atomic
    def handle(self, *args, **opt):
        call_command("einrichten", verbosity=0)
        ausgabe = []
        for name, vorname, nachname, rollen, admin, beschreibung in ZUGAENGE:
            user, neu = User.objects.get_or_create(username=name, defaults={"first_name": vorname, "last_name": nachname})
            user.first_name, user.last_name, user.is_active = vorname, nachname, True
            user.is_staff = user.is_superuser = admin
            passwort = None
            if neu or opt["neues_passwort"]:
                passwort = sicheres_passwort()
                validate_password(passwort, user)
                user.set_password(passwort)
            user.save()
            user.groups.set(Group.objects.filter(name__in=rollen))
            ausgabe.append((beschreibung, name, passwort))
        self.stdout.write("")
        for beschreibung, name, passwort in ausgabe:
            self.stdout.write(self.style.SUCCESS(beschreibung))
            self.stdout.write(f"  Benutzername: {name}")
            self.stdout.write(f"  Passwort:     {passwort or '(unverändert – mit --neues-passwort neu vergeben)'}")
            self.stdout.write("")
        if any(p for _, _, p in ausgabe):
            self.stdout.write(self.style.WARNING("Passwörter werden nicht gespeichert – jetzt sicher notieren (Passwortmanager)."))
