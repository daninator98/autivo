"""Merkt sich den angemeldeten Benutzer pro Anfrage, damit das Änderungsprotokoll ihn kennt."""
import threading

_lokal = threading.local()


def aktueller_benutzer():
    benutzer = getattr(_lokal, "benutzer", None)
    if benutzer is not None and getattr(benutzer, "is_authenticated", False):
        return benutzer
    return None


class AktuellerBenutzerMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _lokal.benutzer = getattr(request, "user", None)
        try:
            return self.get_response(request)
        finally:
            _lokal.benutzer = None
