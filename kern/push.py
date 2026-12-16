"""Push-Benachrichtigungen an die Handy-Apps über Firebase Cloud Messaging (FCM, HTTP v1) – Android und iPhone.

Einrichtung (siehe ANLEITUNG-APPS.md): Firebase-Projekt anlegen, Dienstkonto-Schlüssel (JSON) nach
`daten/firebase-dienstkonto.json` legen (oder Pfad in `AUTIVO_FCM_DIENSTKONTO`), auf dem Server `pip install google-auth`.
Ohne Einrichtung passiert nichts – Push ist ein Zusatz, nie Voraussetzung für einen Ablauf.

Versand erst nach erfolgreichem Speichern (`transaction.on_commit`) und in einem eigenen Thread mit kurzer Zeitgrenze:
ein langsamer oder gestörter Push-Dienst bremst nie Wareneingang, Terminbuchung oder Kasse.
"""
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from django.conf import settings
from django.db import transaction

log = logging.getLogger(__name__)

TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_zugriff = {"token": "", "bis": 0.0}
_sperre = threading.Lock()


def eingerichtet():
    return Path(settings.FCM_DIENSTKONTO).is_file()


def _dienstkonto():
    return json.loads(Path(settings.FCM_DIENSTKONTO).read_text(encoding="utf-8"))


def _zugriffstoken():
    """OAuth-Zugriffstoken für FCM (1 Stunde gültig, wird zwischengespeichert)."""
    with _sperre:
        if _zugriff["token"] and _zugriff["bis"] > time.time() + 60:
            return _zugriff["token"]
        from google.auth import crypt, jwt  # optional: pip install google-auth

        konto = _dienstkonto()
        signer = crypt.RSASigner.from_service_account_info(konto)
        jetzt = int(time.time())
        assertion = jwt.encode(signer, {"iss": konto["client_email"], "scope": SCOPE, "aud": TOKEN_URL,
                                        "iat": jetzt, "exp": jetzt + 3600})
        daten = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                        "assertion": assertion.decode() if isinstance(assertion, bytes) else assertion})
        with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=daten.encode()), timeout=8) as r:
            antwort = json.loads(r.read().decode())
        _zugriff.update(token=antwort["access_token"], bis=time.time() + int(antwort.get("expires_in", 3600)))
        return _zugriff["token"]


def _senden(geraet_pk, push_token, titel, text, url):
    """Eine Nachricht an ein Gerät. Gibt True bei Erfolg zurück; abgemeldete Push-Kennungen werden gelöscht."""
    from .models import Geraet

    konto = _dienstkonto()
    nachricht = {"message": {
        "token": push_token,
        "notification": {"title": titel[:100], "body": text[:300]},
        "data": {"url": url or "/"},
        "android": {"priority": "high", "notification": {"channel_id": "autivo"}},
        "apns": {"payload": {"aps": {"sound": "default"}}},
    }}
    anfrage = urllib.request.Request(
        f"https://fcm.googleapis.com/v1/projects/{konto['project_id']}/messages:send",
        data=json.dumps(nachricht).encode(), method="POST",
        headers={"Authorization": f"Bearer {_zugriffstoken()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(anfrage, timeout=8):
            return True
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):  # UNREGISTERED / ungültige Kennung: App deinstalliert oder neu installiert
            Geraet.objects.filter(pk=geraet_pk, push_token=push_token).update(push_token="")
        log.warning("Push an Gerät %s abgelehnt: HTTP %s", geraet_pk, e.code)
        return False


def _alle_senden(ziele, titel, text, url):
    gesendet = 0
    for pk, token in ziele:
        try:
            gesendet += 1 if _senden(pk, token, titel, text, url) else 0
        except Exception as e:  # noqa: BLE001 – Netz/Firebase gestört: nur protokollieren, nie den Ablauf stören
            log.warning("Push an Gerät %s nicht gesendet: %s", pk, e)
    return gesendet


def ziele_fuer_rollen(*rollen):
    """(Gerät-pk, Push-Kennung) aller aktiven Geräte von Benutzern mit einer der Rollen (oder Chef/Admin)."""
    from django.db.models import Q
    from django.utils import timezone

    from .models import Geraet
    from .rollen import CHEF

    filter_rolle = Q(benutzer__groups__name__in=[*rollen, CHEF]) | Q(benutzer__is_superuser=True)
    qs = (Geraet.objects.filter(filter_rolle, widerrufen_am__isnull=True, laeuft_ab__gt=timezone.now(),
                                benutzer__is_active=True).exclude(push_token="").distinct())
    return list(qs.values_list("pk", "push_token"))


def an_rollen(rollen, titel, text, url="/"):
    """Push an alle Geräte der Rollen – nach dem Speichern, im Hintergrund. Ohne Einrichtung: nichts."""
    if not eingerichtet():
        return

    def los():
        ziele = ziele_fuer_rollen(*rollen)
        if ziele:
            threading.Thread(target=_alle_senden, args=(ziele, titel, text, url), daemon=True).start()

    transaction.on_commit(los)


def an_benutzer(benutzer, titel, text, url="/"):
    """Push an alle aktiven Geräte eines Benutzers (z. B. Erinnerung an den Fahrer). Ohne Einrichtung: nichts."""
    if not eingerichtet():
        return
    from django.utils import timezone

    from .models import Geraet

    def los():
        ziele = list(Geraet.objects.filter(benutzer=benutzer, widerrufen_am__isnull=True, laeuft_ab__gt=timezone.now())
                     .exclude(push_token="").values_list("pk", "push_token"))
        if ziele:
            threading.Thread(target=_alle_senden, args=(ziele, titel, text, url), daemon=True).start()

    transaction.on_commit(los)
