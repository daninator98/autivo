"""Schutz der öffentlichen Seiten: Mengenbegrenzung je IP, Honeypot-Feld und optional Cloudflare Turnstile."""
import json
import logging
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache

log = logging.getLogger(__name__)
TURNSTILE_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def ip(request):
    # Wie bei der Anmeldung nur REMOTE_ADDR (hinter dem Tunnel setzt waitress die echte Adresse ein)
    return request.META.get("REMOTE_ADDR", "?")[:64]


def zu_viele(request, art, maximal, sekunden):
    """Zählt einen Versuch; True, wenn die Grenze überschritten ist."""
    schluessel = f"oeffentlich:{art}:{ip(request)}"
    cache.add(schluessel, 0, sekunden)
    try:
        anzahl = cache.incr(schluessel)
    except ValueError:
        cache.set(schluessel, 1, sekunden)
        anzahl = 1
    return anzahl > maximal


def honeypot_gefuellt(request):
    """Unsichtbares Feld „webseite“ – Menschen lassen es leer, einfache Bots füllen es aus."""
    return bool(request.POST.get("webseite", "").strip())


def turnstile_ok(request):
    """Ohne Turnstile-Schlüssel immer ok. Ist Cloudflare nicht erreichbar, wird nicht blockiert (Mengenbegrenzung greift)."""
    if not settings.TURNSTILE_SECRET_KEY:
        return True
    antwort = request.POST.get("cf-turnstile-response", "")
    if not antwort:
        return False
    daten = urllib.parse.urlencode({"secret": settings.TURNSTILE_SECRET_KEY, "response": antwort,
                                    "remoteip": ip(request)}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(TURNSTILE_URL, data=daten), timeout=6) as r:
            return bool(json.loads(r.read().decode()).get("success"))
    except Exception:  # noqa: BLE001 – Netzwerkfehler dürfen die Buchung nicht verhindern
        log.warning("Turnstile nicht erreichbar – Prüfung übersprungen")
        return True
