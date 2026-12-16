"""Mehrjahresvergleich: Umsatz netto je Monat über mehrere Jahre, gesamt oder für einen Kunden/eine Warengruppe.

Gleiche Zählweise wie die Rohertrag-Auswertung (belege/auswertung.py): Rechnungen und Kassenbons, Gutschriften
mindern, Pfand/Zusatzpositionen zählen nicht. Dazu „bis heute“: jedes Jahr bis zum gleichen Kalendertag.
"""
from datetime import date
from decimal import Decimal

from belege.auswertung import beitrag, positionen

NULL = Decimal("0")
MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
          "Dezember"]


def _bis_tag(jahr, stichtag):
    try:
        return date(jahr, stichtag.month, stichtag.day)
    except ValueError:  # 29.02. in einem Nicht-Schaltjahr
        return date(jahr, 2, 28)


def vergleich(bis_jahr, jahre=3, kunde=None, warengruppe="", stichtag=None):
    """-> dict(jahre=[…], zeilen=[{monat, werte:[…], diff}], summe=[…], bis_heute=[…], stichtag)"""
    liste = list(range(bis_jahr - jahre + 1, bis_jahr + 1))
    qs = positionen(date(liste[0], 1, 1), date(bis_jahr, 12, 31))
    if kunde is not None:
        qs = qs.filter(beleg__kunde=kunde)
    if warengruppe:
        qs = qs.filter(artikel__warengruppe=warengruppe)
    werte = {(j, m): NULL for j in liste for m in range(1, 13)}
    bis_heute = dict.fromkeys(liste, NULL)
    for p in qs:
        d = p.beleg.datum
        netto, _ = beitrag(p)
        werte[(d.year, d.month)] += netto
        if stichtag and d <= _bis_tag(d.year, stichtag):
            bis_heute[d.year] += netto
    zeilen = []
    for m in range(1, 13):
        reihe = [werte[(j, m)] for j in liste]
        zeilen.append({"monat": MONATE[m - 1], "werte": reihe, "diff": _diff(reihe)})
    summe = [sum((werte[(j, m)] for m in range(1, 13)), NULL) for j in liste]
    bh = [bis_heute[j] for j in liste]
    return {"jahre": liste, "zeilen": zeilen, "summe": summe, "summe_diff": _diff(summe), "bis_heute": bh,
            "bis_heute_diff": _diff(bh), "stichtag": stichtag}


def _diff(reihe):
    """Veränderung letztes gegenüber vorletztem Jahr in % (None ohne Vorjahresumsatz)."""
    if len(reihe) < 2 or not reihe[-2]:
        return None
    return ((reihe[-1] - reihe[-2]) / abs(reihe[-2]) * 100).quantize(Decimal("0.1"))
