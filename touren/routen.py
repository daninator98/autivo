"""Routenberechnung, austauschbar: Google (Routes API, Route-Matrix) oder OpenRouteService.

Alles läuft über eine Entfernungsmatrix zwischen Adressen. Daraus werden Gesamtstrecke/-fahrzeit und die kürzeste
Reihenfolge berechnet. Ergebnisse landen im Zwischenspeicher `Strecke`, damit gleiche Strecken nicht erneut abgefragt
werden. Schlüssel nur in daten/geheim.env (GOOGLE_MAPS_API_KEY bzw. ORS_API_KEY).

Datenschutz: Es werden nur Adressen übertragen, keine Namen und keine Standorte von Fahrern (Navigation: navigation.py).
"""
import itertools
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal

from django.conf import settings

from .models import Strecke

log = logging.getLogger(__name__)
ZEITLIMIT = 15


class RoutenFehler(Exception):
    pass


def _holen(url, daten=None, kopf=None):
    anfrage = urllib.request.Request(url, data=json.dumps(daten).encode() if daten is not None else None,
                                     headers={"Content-Type": "application/json", **(kopf or {})})
    try:
        with urllib.request.urlopen(anfrage, timeout=ZEITLIMIT) as antwort:
            return json.loads(antwort.read().decode())
    except urllib.error.HTTPError as e:
        try:
            fehler = json.loads(e.read().decode())
            text = (fehler[0] if isinstance(fehler, list) else fehler).get("error", {}).get("message", "")
        except Exception:  # noqa: BLE001
            text = ""
        log.warning("Routenanbieter meldet HTTP %s: %s", e.code, text)
        raise RoutenFehler(f"Kartendienst meldet Fehler {e.code}: {text or e.reason}"[:300])
    except Exception as e:  # noqa: BLE001 – Netz/Anbieter gestört
        log.warning("Routenanbieter nicht erreichbar: %s", e)
        raise RoutenFehler("Der Kartendienst ist gerade nicht erreichbar – bitte später noch einmal versuchen.")


class Google:
    """Google Routes API (computeRouteMatrix). In der Google Cloud muss die „Routes API“ aktiviert sein."""
    name = "google"
    URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
    MAX = 10  # Adressen je Seite einer Teilabfrage

    def __init__(self, schluessel):
        self.schluessel = schluessel

    def matrix(self, von, nach):
        """-> {(a, b): (meter, sekunden)}"""
        ergebnis = {}
        kopf = {"X-Goog-Api-Key": self.schluessel,
                "X-Goog-FieldMask": "originIndex,destinationIndex,distanceMeters,duration,condition,status"}
        for i in range(0, len(von), self.MAX):
            for j in range(0, len(nach), self.MAX):
                a, b = von[i:i + self.MAX], nach[j:j + self.MAX]
                d = _holen(self.URL, {"origins": [{"waypoint": {"address": x}} for x in a],
                                      "destinations": [{"waypoint": {"address": x}} for x in b],
                                      "travelMode": "DRIVE", "languageCode": "de", "regionCode": "de"}, kopf)
                if not isinstance(d, list):
                    raise RoutenFehler(f"Google Maps: {d.get('error', {}).get('message', 'unerwartete Antwort')}")
                for el in d:
                    zi, si = el.get("originIndex", 0), el.get("destinationIndex", 0)
                    if el.get("condition") != "ROUTE_EXISTS":
                        raise RoutenFehler(f"Adresse nicht gefunden oder keine Strecke: {a[zi]} → {b[si]}")
                    ergebnis[(a[zi], b[si])] = (int(el.get("distanceMeters", 0)), int(str(el.get("duration", "0s")).rstrip("s") or 0))
        return ergebnis


class OpenRouteService:
    name = "ors"

    def __init__(self, schluessel):
        self.schluessel = schluessel

    def _koordinate(self, adresse):
        url = "https://api.openrouteservice.org/geocode/search?" + urllib.parse.urlencode(
            {"api_key": self.schluessel, "text": adresse, "size": 1, "boundary.country": "DE"})
        treffer = _holen(url).get("features") or []
        if not treffer:
            raise RoutenFehler(f"Adresse nicht gefunden: {adresse}")
        return treffer[0]["geometry"]["coordinates"]

    def matrix(self, von, nach):
        alle = list(dict.fromkeys(von + nach))
        punkte = [self._koordinate(a) for a in alle]
        d = _holen("https://api.openrouteservice.org/v2/matrix/driving-car",
                   {"locations": punkte, "sources": [alle.index(a) for a in von],
                    "destinations": [alle.index(b) for b in nach], "metrics": ["distance", "duration"]},
                   {"Authorization": self.schluessel})
        ergebnis = {}
        for zi, a in enumerate(von):
            for si, b in enumerate(nach):
                meter, sek = d["distances"][zi][si], d["durations"][zi][si]
                if meter is None:
                    raise RoutenFehler(f"Keine Strecke gefunden: {a} → {b}")
                ergebnis[(a, b)] = (int(meter), int(sek))
        return ergebnis


def anbieter():
    """Eingestellter Anbieter oder None (dann gibt es keine Routenberechnung, alles andere läuft)."""
    wahl = settings.AUTIVO_ROUTEN_ANBIETER
    if wahl in ("", "google") and settings.GOOGLE_MAPS_API_KEY:
        return Google(settings.GOOGLE_MAPS_API_KEY)
    if wahl in ("", "ors") and settings.ORS_API_KEY:
        return OpenRouteService(settings.ORS_API_KEY)
    return None


def eingerichtet():
    return anbieter() is not None


def _norm(adresse):
    return " ".join((adresse or "").replace("\n", ", ").split())[:200]


def strecken(adressen, dienst=None):
    """Matrix aller Paare (aus dem Zwischenspeicher, fehlende beim Anbieter). -> {(a, b): (meter, sek)}"""
    dienst = dienst or anbieter()
    if dienst is None:
        raise RoutenFehler("Keine Routenberechnung eingerichtet (Google-Maps-Schlüssel fehlt in daten/geheim.env).")
    adressen = list(dict.fromkeys(_norm(a) for a in adressen if _norm(a)))
    paare = {(a, b) for a in adressen for b in adressen if a != b}
    bekannt = {(s.von, s.nach): (s.meter, s.sekunden)
               for s in Strecke.objects.filter(anbieter=dienst.name, von__in=adressen, nach__in=adressen)}
    fehlend = paare - set(bekannt)
    if fehlend:
        von = sorted({a for a, _ in fehlend})
        nach = sorted({b for _, b in fehlend})
        neu = dienst.matrix(von, nach)
        for (a, b), (m, s) in neu.items():
            if a != b:
                Strecke.objects.update_or_create(von=a, nach=b, anbieter=dienst.name, defaults={"meter": m, "sekunden": s})
                bekannt[(a, b)] = (m, s)
    return bekannt


def _laenge(folge, mtx):
    return sum(mtx[(a, b)][0] for a, b in zip(folge, folge[1:]) if a != b)


def berechnen(start, stopps, ziel, dienst=None):
    """Gesamtstrecke in der gegebenen Reihenfolge. -> (km Decimal, minuten int)"""
    folge = [_norm(a) for a in [start, *stopps, ziel] if _norm(a)]
    mtx = strecken(folge, dienst)
    meter = sek = 0
    for a, b in zip(folge, folge[1:]):
        if a != b:
            m, s = mtx[(a, b)]
            meter, sek = meter + m, sek + s
    return (Decimal(meter) / 1000).quantize(Decimal("0.1")), int(round(sek / 60))


def optimieren(start, stopps, ziel, dienst=None):
    """Kürzeste Reihenfolge der Stopps (Start/Ziel fest). -> Liste der Indizes von `stopps`."""
    if len(stopps) < 2:
        return list(range(len(stopps)))
    a, z = _norm(start), _norm(ziel)
    norm = [_norm(s) for s in stopps]
    mtx = strecken([a, z, *norm], dienst)

    def laenge(reihe):
        return _laenge([a, *[norm[i] for i in reihe], z], mtx)

    if len(stopps) <= 8:
        return list(min(itertools.permutations(range(len(stopps))), key=laenge))
    # Größere Touren: nächster Nachbar, dann 2-opt
    rest, reihe, aktuell = set(range(len(stopps))), [], a
    while rest:
        i = min(rest, key=lambda k: mtx.get((aktuell, norm[k]), (0, 0))[0] if aktuell != norm[k] else 0)
        reihe.append(i)
        rest.remove(i)
        aktuell = norm[i]
    besser = True
    while besser:
        besser = False
        for i in range(len(reihe) - 1):
            for j in range(i + 1, len(reihe)):
                neu = reihe[:i] + reihe[i:j + 1][::-1] + reihe[j + 1:]
                if laenge(neu) < laenge(reihe):
                    reihe, besser = neu, True
    return reihe


def navi_link(start, stopps, ziel):
    """Google-Maps-Link (öffnet auf dem Handy die Navigation mit allen Stopps)."""
    teile = {"api": 1, "travelmode": "driving", "origin": _norm(start), "destination": _norm(ziel)}
    zwischen = [_norm(s) for s in stopps if _norm(s)]
    if zwischen:
        teile["waypoints"] = "|".join(zwischen[:9])  # Google erlaubt im Link höchstens 9 Zwischenziele
    return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode(teile)
