"""Einfache Ratenbegrenzung über den Cache (Registrierung, Kontaktformular, Betreiber-Anmeldung, 2FA-Codes)."""
from django.core.cache import cache


def ip(request):
    return (request.META.get("REMOTE_ADDR") or "?")[:64]


def zu_viele(request, art, maximal, sekunden, schluessel=None):
    """Zählt einen Versuch. True = Grenze überschritten (Anfrage ablehnen)."""
    k = f"limit:{art}:{schluessel or ip(request)}"
    n = cache.get(k, 0) + 1
    cache.set(k, n, sekunden)
    return n > maximal
