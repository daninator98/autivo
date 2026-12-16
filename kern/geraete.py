"""Geräte-Anmeldung für PC-Programm und Handy-Apps.

Die Oberfläche läuft in allen Apps über dieselbe gesicherte Sitzung wie im Browser (gleicher Server, gleiche Rechte,
Kundenansicht, Pflicht zur Passwortänderung). Zusätzlich bekommt jedes Gerät nach der Anmeldung einen eigenen
Schlüssel (Token):

- gespeichert nur als SHA-256-Hash (`Geraet.token_hash`), läuft nach `settings.GERAET_TAGE` ab,
- dient der App zum Wiederanmelden per Fingerabdruck/Face ID (`/api/app/sitzung/`) und zum Melden der Push-Kennung,
- gilt nur für die Adressen unter `/api/app/` (nie für die normale Oberfläche),
- endet mit „Auf allen Geräten abmelden“ (`abmelden_ueberall`), das auch alle Browser-Sitzungen beendet.
"""
import hashlib
import json
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.http import HttpResponse, JsonResponse
from django.utils import timezone

PREFIX = "atv_"
API = "/api/app/"


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def geraet_anlegen(benutzer, name, plattform="web", app_version=""):
    """Neues Gerät + Token. Das Token wird nur hier im Klartext zurückgegeben."""
    from .models import Geraet

    plattformen = dict(Geraet.PLATTFORMEN)
    from plattform.mandant import aktuelle_nr

    nr = aktuelle_nr()  # Firma ab Nr. 2: Präfix m<Nr>. – daran erkennt die MandantMiddleware die Datenbank
    token = (f"m{nr}." if nr != 1 else "") + PREFIX + secrets.token_urlsafe(32)
    geraet = Geraet.objects.create(
        benutzer=benutzer, name=(name or "Gerät").strip()[:100], token_hash=_hash(token),
        plattform=plattform if plattform in plattformen else "web", app_version=(app_version or "")[:20],
        laeuft_ab=timezone.now() + timedelta(days=settings.GERAET_TAGE), zuletzt_am=timezone.now())
    _protokoll(benutzer, "Gerät angemeldet", benutzer, Gerät=geraet.name, Plattform=geraet.get_plattform_display())
    return geraet, token


def geraet_zu_token(token):
    """Aktives Gerät zum Token oder None (abgelaufen/widerrufen/unbekannt/Benutzer gesperrt)."""
    import re

    from .models import Geraet

    if not token or not re.sub(r"^m\d+\.", "", token).startswith(PREFIX) or len(token) > 110:
        return None
    g = Geraet.objects.select_related("benutzer").filter(token_hash=_hash(token)).first()
    if g is None or not g.aktiv or not g.benutzer.is_active:
        return None
    jetzt = timezone.now()
    if not g.zuletzt_am or jetzt - g.zuletzt_am > timedelta(minutes=5):
        Geraet.objects.filter(pk=g.pk).update(zuletzt_am=jetzt)
    return g


def widerrufen(geraet, von=None):
    if geraet.widerrufen_am is None:
        geraet.widerrufen_am = timezone.now()
        geraet.push_token = ""
        geraet.save(update_fields=["widerrufen_am", "push_token"])
        _protokoll(geraet.benutzer, "Gerät abgemeldet", von, Gerät=geraet.name)


def abmelden_ueberall(benutzer, von=None):
    """Alle Geräte-Tokens widerrufen und alle Browser-Sitzungen des Benutzers beenden. Gibt (Geräte, Sitzungen) zurück."""
    from .models import Geraet

    geraete = Geraet.objects.filter(benutzer=benutzer, widerrufen_am__isnull=True)
    n_geraete = geraete.update(widerrufen_am=timezone.now(), push_token="")
    n_sitzungen = 0
    for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if str(s.get_decoded().get("_auth_user_id")) == str(benutzer.pk):
            s.delete()
            n_sitzungen += 1
    _protokoll(benutzer, "überall abgemeldet", von, Geräte=n_geraete, Sitzungen=n_sitzungen)
    return n_geraete, n_sitzungen


def _protokoll(benutzer, ereignis, von=None, **daten):
    from .passwort import protokolliere

    protokolliere(benutzer, ereignis, von=von if getattr(von, "pk", None) else None, **daten)


def bearer(request):
    kopf = request.headers.get("Authorization", "")
    return kopf[7:].strip() if kopf.startswith("Bearer ") else ""


def json_daten(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return {}


class GeraetTokenMiddleware:
    """Unter /api/app/: „Authorization: Bearer atv_…“ meldet den Benutzer des Geräts an (nur für diese Anfrage).
    Ungültige Tokens werden mit 401 abgelehnt. Gehört hinter die AuthenticationMiddleware und vor die Zugangsprüfungen
    (Portal, Pflicht zur Passwortänderung, Steuerberater) – deren Regeln gelten so auch in den Apps."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.geraet = None
        token = bearer(request) if request.path.startswith(API) else ""
        if token:
            g = geraet_zu_token(token)
            if g is None:
                return JsonResponse({"ok": False, "fehler": "Anmeldung auf diesem Gerät abgelaufen. Bitte neu anmelden.",
                                     "neu_anmelden": True}, status=401)
            request.user, request.geraet = g.benutzer, g
            request._dont_enforce_csrf_checks = True  # kein Cookie im Spiel -> kein CSRF-Risiko
        return self.get_response(request)


def _erlaubter_ursprung(origin):
    return any(re.fullmatch(muster, origin) for muster in settings.APP_URSPRUENGE)


class AppSicherheitMiddleware:
    """CORS nur für /api/app/ und nur für unsere eigenen Apps; zusätzliche Sicherheits-Header überall."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = request.headers.get("Origin", "")
        api = request.path.startswith(API)
        if api and request.method == "OPTIONS":
            antwort = HttpResponse(status=204)
        else:
            antwort = self.get_response(request)
        if api and origin and _erlaubter_ursprung(origin):
            antwort["Access-Control-Allow-Origin"] = origin
            antwort["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-CSRFToken"
            antwort["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            antwort["Access-Control-Max-Age"] = "600"
            antwort["Vary"] = "Origin"
        # Kamera nur für Autivo selbst (Barcode-Scan, Fotos), Mikrofon/Zahlung nie
        antwort.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=(self), payment=(), usb=()")
        if api:
            antwort["Cache-Control"] = "no-store"
        return antwort
