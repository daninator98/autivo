"""Auswertung Rohertrag: Umsatz netto, Rohertrag und Marge je Tag bzw. Monat (intern).

Gezählt werden abgeschlossene Rechnungen und Kassenbons (Storno-Bons mit negativer Menge mindern automatisch),
Gutschriften mindern. Pfandpositionen sind durchlaufend und zählen nicht. Positionen ohne EK (von vor der
Kalkulation, Variante A) zählen nicht zum Rohertrag und werden gesondert ausgewiesen.
"""
from collections import OrderedDict
from datetime import date
from decimal import Decimal

from artikel.kalkulation import marge

from .models import Beleg, Position

TYPEN = (Beleg.RECHNUNG, Beleg.KASSENBON, Beleg.GUTSCHRIFT)


def _leer():
    return {"umsatz": Decimal("0"), "umsatz_mit_ek": Decimal("0"), "rohertrag": Decimal("0"), "ohne_ek": 0,
            "umsatz_ohne_ek": Decimal("0"), "belege": set()}


def beitrag(p):
    """(Umsatz netto, Rohertrag oder None ohne EK) einer abgeschlossenen Position – Gutschriften negativ."""
    vz = -1 if p.beleg.typ == Beleg.GUTSCHRIFT else 1
    netto = vz * p.gesamt_netto
    if p.ek_netto is None:
        return netto, None
    if p.beleg.typ == Beleg.GUTSCHRIFT and not p.beleg.ware_zurueck:
        return netto, netto  # reine Preisgutschrift: kein Wareneinsatz zurück
    return netto, vz * p.rohertrag


def positionen(von, bis):
    """Abgeschlossene Umsatzpositionen (Rechnung, Bon, Gutschrift) ohne Zusatzpositionen."""
    return (Position.objects.filter(beleg__status=Beleg.ABGESCHLOSSEN, beleg__typ__in=TYPEN, beleg__datum__gte=von,
                                    beleg__datum__lte=bis, ist_pfand=False).select_related("beleg"))


def auswerten(von, bis, je="tag"):
    """Liste von Zeilen {'schluessel', 'umsatz', 'rohertrag', 'marge', 'ohne_ek', 'umsatz_ohne_ek', 'belege'}."""
    positionen = (Position.objects.filter(beleg__status=Beleg.ABGESCHLOSSEN, beleg__typ__in=TYPEN,
                                          beleg__datum__gte=von, beleg__datum__lte=bis, ist_pfand=False)
                  .select_related("beleg"))
    zeilen = OrderedDict()
    for p in positionen.order_by("beleg__datum"):
        d = p.beleg.datum
        schluessel = d if je == "tag" else date(d.year, d.month, 1)
        z = zeilen.setdefault(schluessel, _leer())
        netto, roh = beitrag(p)
        z["umsatz"] += netto
        z["belege"].add(p.beleg_id)
        if roh is None:
            z["ohne_ek"] += 1
            z["umsatz_ohne_ek"] += netto
            continue
        z["umsatz_mit_ek"] += netto
        z["rohertrag"] += roh
    ergebnis = []
    for schluessel, z in zeilen.items():
        ergebnis.append({"schluessel": schluessel, "umsatz": z["umsatz"], "rohertrag": z["rohertrag"],
                         "marge": marge(z["umsatz_mit_ek"] - z["rohertrag"], z["umsatz_mit_ek"]),
                         "ohne_ek": z["ohne_ek"], "umsatz_ohne_ek": z["umsatz_ohne_ek"], "belege": len(z["belege"])})
    return ergebnis


def summe(zeilen):
    s = {"umsatz": sum((z["umsatz"] for z in zeilen), Decimal("0")),
         "rohertrag": sum((z["rohertrag"] for z in zeilen), Decimal("0")),
         "ohne_ek": sum(z["ohne_ek"] for z in zeilen),
         "umsatz_ohne_ek": sum((z["umsatz_ohne_ek"] for z in zeilen), Decimal("0")),
         "belege": sum(z["belege"] for z in zeilen)}
    mit_ek = s["umsatz"] - s["umsatz_ohne_ek"]
    s["marge"] = marge(mit_ek - s["rohertrag"], mit_ek)
    return s
