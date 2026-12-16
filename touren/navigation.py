"""Navigation in der Fahrer-App: Abbiege-Route über OpenRouteService (OpenStreetMap) und GPS-Spur der laufenden Fahrt.

Warum nicht Google: Google erlaubt mit Routes-API-Schlüsseln keine Abbiege-Navigation in eigenen Apps (nur mit dem
Navigation SDK). OpenRouteService (HeiGIT, Heidelberg) liefert Route + deutsche Abbiegehinweise auf OSM-Daten.

Datenschutz: Für die Route wird der aktuelle Standort des Fahrzeugs (ohne Namen) an OpenRouteService geschickt. Die
GPS-Spur wird nur zwischen Fahrtbeginn und Fahrtende gespeichert (`Fahrereinstellung.navi_spur`), nur vom
zugeteilten Fahrer, und nach `gps_aufbewahrung_tage` gelöscht – die daraus berechneten km (`Tourfahrt.km_gps`) bleiben.
"""
import math
import urllib.parse
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import logik
from .models import Fahrereinstellung, Geopunkt, GpsPunkt, Tourfahrt
from .routen import RoutenFehler, _holen, _norm

ORS = "https://api.openrouteservice.org"
MAX_PUNKTE = 600            # je Übertragung
MAX_GENAUIGKEIT = 80        # m – ungenauere Punkte werden verworfen
MAX_TEMPO_KMH = 200         # Sprünge darüber gelten als Messfehler


def eingerichtet():
    return bool(settings.ORS_API_KEY)


def _schluessel():
    if not settings.ORS_API_KEY:
        raise RoutenFehler("Navigation nicht eingerichtet: ORS_API_KEY (OpenRouteService) fehlt in daten/geheim.env.")
    return settings.ORS_API_KEY


def koordinate(adresse):
    """Adresse -> (breite, laenge) als float, mit Zwischenspeicher."""
    adresse = _norm(adresse)
    if not adresse:
        raise RoutenFehler("Für diesen Stopp ist keine Adresse hinterlegt.")
    g = Geopunkt.objects.filter(adresse=adresse).first()
    if g:
        return float(g.breite), float(g.laenge)
    url = f"{ORS}/geocode/search?" + urllib.parse.urlencode(
        {"api_key": _schluessel(), "text": adresse, "size": 1, "boundary.country": "DE"})
    treffer = (_holen(url) or {}).get("features") or []
    if not treffer:
        raise RoutenFehler(f"Adresse nicht gefunden: {adresse}")
    laenge, breite = treffer[0]["geometry"]["coordinates"][:2]
    Geopunkt.objects.update_or_create(adresse=adresse, defaults={"breite": round(Decimal(str(breite)), 6),
                                                                 "laenge": round(Decimal(str(laenge)), 6)})
    return float(breite), float(laenge)


def naechstes_ziel(fahrt):
    """Nächster offener Stopp oder – wenn alle erledigt – die Rückfahrt. -> (stopp | None, name, adresse)"""
    for s in fahrt.stopps.select_related("beleg__kunde", "kunde").order_by("reihenfolge", "pk"):
        if not s.erledigt:
            return s, s.name, s.routen_adresse or s.adresse
    return None, "Rückfahrt", logik.ziel_von(fahrt)


def route(von, nach):
    """Abbiege-Route von (breite, laenge) nach (breite, laenge).

    -> {"punkte": [[b, l], …], "schritte": [{"text", "typ", "meter", "sekunden", "ab": index}], "meter", "sekunden"}
    """
    d = _holen(f"{ORS}/v2/directions/driving-car/geojson",
               {"coordinates": [[von[1], von[0]], [nach[1], nach[0]]], "language": "de", "instructions": True,
                "units": "m", "geometry_simplify": False},
               {"Authorization": _schluessel()})
    merkmale = (d or {}).get("features") or []
    if not merkmale:
        raise RoutenFehler("Keine Strecke gefunden.")
    m = merkmale[0]
    punkte = [[round(p[1], 6), round(p[0], 6)] for p in m["geometry"]["coordinates"]]
    schritte = []
    for seg in m["properties"].get("segments", []):
        for st in seg.get("steps", []):
            schritte.append({"text": st.get("instruction", ""), "typ": st.get("type", 0),
                             "meter": round(st.get("distance", 0)), "sekunden": round(st.get("duration", 0)),
                             "ab": (st.get("way_points") or [0])[0]})
    summe = m["properties"].get("summary", {})
    return {"punkte": punkte, "schritte": schritte, "meter": round(summe.get("distance", 0)),
            "sekunden": round(summe.get("duration", 0))}


def route_fuer(fahrt, breite, laenge):
    """Route vom aktuellen Standort zum nächsten Ziel der Fahrt (für navi.js)."""
    try:
        von = (float(breite), float(laenge))
    except (TypeError, ValueError):
        raise RoutenFehler("Kein Standort – bitte Ortung am Handy erlauben.")
    if not (-90 <= von[0] <= 90 and -180 <= von[1] <= 180):
        raise RoutenFehler("Ungültiger Standort.")
    stopp, name, adresse = naechstes_ziel(fahrt)
    ziel = koordinate(adresse)
    ergebnis = route(von, ziel)
    ergebnis.update({"ziel": {"name": name, "adresse": adresse, "punkt": list(ziel), "stopp": stopp.pk if stopp else None,
                              "nr": stopp.reihenfolge if stopp else None}})
    return ergebnis


# --- GPS-Spur -----------------------------------------------------------------------------------------------------

def entfernung_m(a, b):
    """Luftlinie in Metern (Haversine). a, b = (breite, laenge)."""
    r = 6371000.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def spur_km(punkte):
    """Summe der Abstände; Sprünge mit unmöglichem Tempo (Messfehler) werden übersprungen."""
    meter, letzter = 0.0, None
    for p in punkte:
        if letzter is not None:
            d = entfernung_m((float(letzter.breite), float(letzter.laenge)), (float(p.breite), float(p.laenge)))
            sek = max((p.zeit - letzter.zeit).total_seconds(), 1)
            if d / sek * 3.6 > MAX_TEMPO_KMH:
                continue
            meter += d
        letzter = p
    return (Decimal(meter) / 1000).quantize(Decimal("0.1"))


def darf_aufzeichnen(fahrt, benutzer):
    return (Fahrereinstellung.laden().navi_spur and fahrt.km_start is not None and fahrt.km_ende is None
            and fahrt.status != Tourfahrt.FERTIG and fahrt.fahrer_id == benutzer.pk)


def spur_speichern(fahrt, benutzer, punkte):
    """Punkte [{t: ms, b, l, g}] speichern (nur laufende Fahrt, nur der eigene Fahrer). -> Anzahl gespeichert."""
    if not darf_aufzeichnen(fahrt, benutzer):
        return 0
    jetzt = timezone.now()
    ab = fahrt.gestartet_am or jetzt - timedelta(hours=24)
    neu = []
    for p in (punkte or [])[:MAX_PUNKTE]:
        try:
            zeit = datetime.fromtimestamp(float(p["t"]) / 1000, tz=dt_timezone.utc)
            b, l = float(p["b"]), float(p["l"])
            g = int(float(p.get("g") or 0))
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        if not (-90 <= b <= 90 and -180 <= l <= 180) or g > MAX_GENAUIGKEIT:
            continue
        if zeit < ab - timedelta(minutes=2) or zeit > jetzt + timedelta(minutes=2):
            continue
        neu.append(GpsPunkt(fahrt=fahrt, zeit=zeit, breite=round(Decimal(str(b)), 6), laenge=round(Decimal(str(l)), 6),
                            genauigkeit=g or None))
    if not neu:
        return 0
    with transaction.atomic():
        GpsPunkt.objects.bulk_create(neu)
        km = spur_km(GpsPunkt.objects.filter(fahrt=fahrt).order_by("zeit", "pk"))
        Tourfahrt.objects.filter(pk=fahrt.pk).update(km_gps=km)
    return len(neu)


def spur_aufraeumen(jetzt=None):
    """GPS-Einzelpunkte älter als die eingestellte Frist löschen. -> Anzahl gelöscht."""
    tage = Fahrereinstellung.laden().gps_aufbewahrung_tage
    grenze = (jetzt or timezone.now()) - timedelta(days=tage)
    anzahl, _ = GpsPunkt.objects.filter(zeit__lt=grenze).delete()
    return anzahl
