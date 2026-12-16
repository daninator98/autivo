"""Bestandsplanung: Mindest- und Idealbestand aus dem Absatz der letzten Zeit berechnen (nur Vorschlag).

Mindestbestand = Tagesabsatz × (Lieferzeit + Sicherheit) · Idealbestand = Tagesabsatz × (Lieferzeit + Reichweite).
Beides aufgerundet auf ganze Einheiten und die Bestelleinheit. Saisonartikel: Faktor wird erst beim Bestellen angewendet.
"""
from datetime import timedelta
from decimal import ROUND_CEILING, Decimal

from django.db.models import Sum
from django.utils import timezone

SICHERHEIT_TAGE = 3
STANDARD_LIEFERZEIT = 2


def absatz(artikel_ids, tage):
    """{artikel_id: verkaufte Menge} der letzten `tage` Tage (Verkäufe minus Retouren)."""
    from lager.models import Lagerbewegung

    seit = timezone.now() - timedelta(days=tage)
    zeilen = (Lagerbewegung.objects.filter(artikel_id__in=artikel_ids, zeit__gte=seit,
                                           art__in=[Lagerbewegung.VERKAUF, Lagerbewegung.RETOURE])
              .values("artikel_id").annotate(s=Sum("menge")))
    return {z["artikel_id"]: max(-z["s"], Decimal("0")) for z in zeilen}


def _auf(wert):
    return Decimal(wert).to_integral_value(rounding=ROUND_CEILING)


def vorschlag(artikel, menge, tage, reichweite=None):
    """-> {'tagesabsatz', 'lieferzeit', 'mindest', 'ideal'} für einen Artikel mit Absatz `menge` in `tage` Tagen."""
    from einkauf.logik import bestes_angebot
    from kern.models import Firma

    reichweite = Firma.laden().reichweite_tage if reichweite is None else reichweite
    la = bestes_angebot(artikel)
    lieferzeit = la.lieferant.lieferzeit_tage if la and la.lieferant.lieferzeit_tage is not None else STANDARD_LIEFERZEIT
    tagesabsatz = Decimal(menge) / Decimal(tage) if tage else Decimal("0")
    if tagesabsatz <= 0:
        return {"tagesabsatz": Decimal("0"), "lieferzeit": lieferzeit, "mindest": Decimal("0"), "ideal": Decimal("0")}
    mindest = _auf(tagesabsatz * (lieferzeit + SICHERHEIT_TAGE))
    ideal = max(artikel.bestellmenge(_auf(tagesabsatz * (lieferzeit + reichweite))), mindest)
    return {"tagesabsatz": tagesabsatz, "lieferzeit": lieferzeit, "mindest": mindest, "ideal": ideal}


def planung(qs, tage=365):
    """Zeilen für die Planungsseite: Artikel mit Absatz oder gepflegtem Mindestbestand."""

    artikel = list(qs.filter(aktiv=True, auslauf=False, bestandteile__isnull=True).distinct().order_by("artikelnummer")[:2000])
    verkauft = absatz([a.pk for a in artikel], tage)
    zeilen = []
    for a in artikel:
        menge = verkauft.get(a.pk, Decimal("0"))
        if not menge and not a.mindestbestand and not a.idealbestand:
            continue
        v = vorschlag(a, menge, tage)
        zeilen.append({"artikel": a, "absatz": menge, **v,
                       "geaendert": (v["mindest"], v["ideal"]) != (a.mindestbestand, max(a.idealbestand, a.mindestbestand))})
        if len(zeilen) >= 300:
            break
    return zeilen
