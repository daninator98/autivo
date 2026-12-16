"""Steuerberater-Zugang: strikt nur lesen.

Ein Benutzer, der nur die Rolle „Steuerberater“ hat, darf
- ausschließlich GET-Anfragen stellen (Ausnahmen: Abmelden, DATEV-Datei erzeugen),
- nur die freigegebenen Bereiche öffnen: Belege, Offene Posten, Kassenbuch/Z-Bons/DSFinV-K, Eingangsrechnungen,
  DATEV-Export, Änderungsprotokoll, Lagerwert zum Stichtag.
Alles andere wird auf die Startseite umgeleitet – unabhängig davon, was eine einzelne Seite prüft.
"""
import re

from django.contrib import messages
from django.shortcuts import redirect

from .rollen import ist_nur_steuerberater

ERLAUBT_LESEN = [
    r"^/$", r"^/static/", r"^/belege/$", r"^/belege/\d+/$", r"^/belege/\d+/druck/$", r"^/belege/\d+/xrechnung\.xml$", r"^/belege/\d+/pdf/$",
    r"^/belege/offene-posten/$", r"^/belege/mahnung/\d+/$", r"^/kasse/buch/$", r"^/kasse/abschluss/\d+/$",
    r"^/kasse/abschluss/\d+/dsfinvk\.zip$", r"^/kasse/export/$", r"^/kasse/bon/\d+/$", r"^/kasse/bons/$",
    r"^/kasse/gutscheine/$", r"^/kasse/gutscheine/\d+/$",
    r"^/einkauf/rechnungen/$", r"^/einkauf/rechnungen/\d+/$", r"^/einkauf/rechnungen/\d+/datei/$",
    r"^/datev/$", r"^/protokoll/$", r"^/auswertung/$", r"^/auswertung/lagerwert/$", r"^/auswertung/jahresvergleich/$", r"^/passwort/$",
    # Fahrer & Fahrten: Stundenzettel und Fahrtenbuch lesen/exportieren
    r"^/touren/fahrten/$", r"^/touren/fahrten/stundenzettel/\d+/$", r"^/touren/fahrten/fahrtenbuch/\d+/$",
    # App Mitarbeiter: Monatsübersicht und Paket (ZIP) – keine Anwesenheit, keine GPS-Strecken
    r"^/mitarbeiter/$", r"^/mitarbeiter/monat/$", r"^/mitarbeiter/paket/$", r"^/mitarbeiter/tagesbericht/$",
    # Web-App und Apps: eigene Geräte, keine Firmendaten
    r"^/sw\.js$", r"^/manifest\.webmanifest$", r"^/offline/$", r"^/api/app/konfig\.json$", r"^/api/app/ich/$", r"^/geraete/$",
    # App-Rahmen: Alle Apps, Einstellungen (nur Profil/Über), Design-Logo
    r"^/apps/$", r"^/einstellungen/$", r"^/ueber/$", r"^/design/[a-z_]+/$",
]
ERLAUBT_SENDEN = [r"^/abmelden/$", r"^/datev/$", r"^/kundenansicht/$", r"^/passwort/$", r"^/geraete/$", r"^/thema/$",
                  r"^/api/app/(geraet|sitzung|push|abmelden)/$"]


def _passt(pfad, muster):
    return any(re.match(m, pfad) for m in muster)


class SteuerberaterMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(request, "shop", None) is not None:  # Firmen-Shop: eigene Regeln (shop/)
            return self.get_response(request)
        if ist_nur_steuerberater(getattr(request, "user", None)):
            pfad = request.path
            if request.method in ("GET", "HEAD"):
                if not _passt(pfad, ERLAUBT_LESEN):
                    messages.info(request, "Dieser Bereich ist für den Steuerberater-Zugang nicht freigegeben.")
                    return redirect("start")
            elif not _passt(pfad, ERLAUBT_SENDEN):
                messages.error(request, "Der Steuerberater-Zugang kann nur lesen, nichts ändern.")
                return redirect("start")
        return self.get_response(request)
