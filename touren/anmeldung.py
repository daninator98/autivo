"""Anmeldung auf der normalen Anmeldeseite mit Fahrer-Kürzel + PIN (zusätzlich zu Benutzername + Passwort).

Reihenfolge in AUTHENTICATION_BACKENDS: erst Django (Benutzername/Passwort), dann dieses Backend. Es greift nur, wenn
der Name ein Fahrer-Kürzel ist und das Passwort nur aus Ziffern besteht; Sperre nach Fehlversuchen wie in der Fahrer-App.
"""
from django.contrib.auth.backends import ModelBackend

from . import zeiten


class FahrerPinBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        kuerzel = (username or "").strip()
        if not kuerzel or not zeiten.pin_gueltig(password or ""):
            return None
        from .models import Fahrer

        if not Fahrer.objects.filter(kuerzel=kuerzel.upper()).exists():
            return None
        try:
            fahrer = zeiten.pin_pruefen(kuerzel, password)
        except zeiten.ZeitFehler:
            return None
        return fahrer.benutzer if self.user_can_authenticate(fahrer.benutzer) else None
