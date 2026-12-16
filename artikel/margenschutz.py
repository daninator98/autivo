"""Margenschutz: Artikel finden, bei denen VK unter EK oder unter der Mindestmarge liegt – auch gemessen am
aktuell günstigsten Großhändler-EK (Wiederbeschaffung) – und VKs gesammelt korrigieren (mit Vorschau).

Ein Mensch entscheidet: Vorschläge werden erst nach „Übernehmen“ gespeichert; jede Änderung landet über das
Änderungsprotokoll mit Benutzer im Log. Rechenregeln aus artikel/kalkulation.py (Decimal, kaufmännisch).
"""
from decimal import ROUND_CEILING, Decimal

from django.db import transaction

from belege.models import runden

from . import kalkulation as k
from .models import Artikel

VERLUST, UNTER_MIN, WIEDERBESCHAFFUNG = "verlust", "unter_min", "wiederbeschaffung"
GRUENDE = {VERLUST: "VK unter EK", UNTER_MIN: "unter Mindestmarge", WIEDERBESCHAFFUNG: "Großhandel teurer geworden"}


def _bester_ek(artikel_ids):
    """Günstigster lieferbarer EK je Artikel aus den Preislisten aktiver Lieferanten."""
    from django.db.models import Min, Q

    from einkauf.models import Lieferantenartikel

    zeilen = (Lieferantenartikel.objects.filter(artikel_id__in=artikel_ids, lieferant__aktiv=True)
              .filter(Q(verfuegbar__isnull=True) | Q(verfuegbar__gt=0))
              .values("artikel_id").annotate(ek=Min("ek_netto")))
    return {z["artikel_id"]: z["ek"] for z in zeilen}


def pruefen(grenze=None, qs=None):
    """-> Liste von Dicts {artikel, grund, ek, ek_basis, bester_ek, marge, vorschlag} für alle Problemfälle."""
    grenze = k.mindestmarge() if grenze is None else Decimal(grenze)
    qs = (qs if qs is not None else Artikel.objects.filter(aktiv=True)).exclude(vk_netto=0, ek_netto=0)
    artikel = list(qs.order_by("warengruppe", "bezeichnung"))
    bester = _bester_ek([a.pk for a in artikel])
    treffer = []
    for a in artikel:
        b = bester.get(a.pk)
        # Gerechnet wird mit dem höheren EK: eigener EK oder was die Ware heute im Einkauf kostet
        basis = max(a.ek_netto, b) if b is not None else a.ek_netto
        if not basis:
            continue
        m = k.marge(basis, a.vk_netto)
        if a.vk_netto < basis:
            grund = VERLUST
        elif m is not None and m < grenze:
            grund = UNTER_MIN
        else:
            continue
        if b is not None and b > a.ek_netto and (a.vk_netto >= a.ek_netto and (k.marge(a.ek_netto, a.vk_netto) or 0) >= grenze):
            grund = WIEDERBESCHAFFUNG  # nur wegen des teureren Einkaufs ein Problem
        treffer.append({"artikel": a, "grund": grund, "grund_text": GRUENDE[grund], "ek": a.ek_netto, "bester_ek": b,
                        "ek_basis": basis, "marge": m})
    return treffer


def anzahl(grenze=None):
    return len(pruefen(grenze))


def _aufrunden_90(vk_netto, steuersatz):
    """Bruttopreis auf die nächste …,90 aufrunden (nie darunter), zurück in netto."""
    b = k.brutto(vk_netto, steuersatz)
    euro = b.to_integral_value(rounding=ROUND_CEILING)
    ziel = euro - Decimal("0.10")
    if ziel < b:
        ziel += 1
    n = k.netto(ziel, steuersatz)
    while k.brutto(n, steuersatz) < ziel:  # Rundung netto->brutto darf nicht unter ,90 fallen
        n += Decimal("0.01")
    return n


def vorschlag(eintrag, modus, wert=None, schoen=False):
    """Neuer VK netto für einen Treffer. modus: 'mindestmarge' | 'marge' (wert %) | 'aufschlag' (wert %)."""
    a, basis = eintrag["artikel"], eintrag["ek_basis"]
    if modus == "aufschlag":
        neu = k.vk_aus_aufschlag(basis, wert)
    else:
        neu = k.vk_aus_marge(basis, k.mindestmarge() if modus == "mindestmarge" else wert)
    # Marge auf eine Nachkommastelle: bei Grenzfällen um 1 Cent anheben, bis sie wirklich erreicht ist
    ziel = k.mindestmarge() if modus == "mindestmarge" else (wert if modus == "marge" else None)
    while ziel is not None and (k.marge(basis, neu) or 0) < Decimal(ziel):
        neu += Decimal("0.01")
    if schoen:
        from .preispflege import preis_runden, rundungsstufen

        stufen = rundungsstufen()
        neu = preis_runden(neu, a.steuersatz, stufen) if stufen else _aufrunden_90(neu, a.steuersatz)
    return runden(max(neu, a.vk_netto))  # Margenschutz senkt nie einen Preis


@transaction.atomic
def uebernehmen(neue_preise):
    """{artikel_pk: neuer_vk_netto} speichern. Nur Erhöhungen. -> Anzahl geänderter Artikel."""
    geaendert = 0
    for a in Artikel.objects.select_for_update().filter(pk__in=list(neue_preise)):
        neu = runden(Decimal(neue_preise[a.pk]))
        if neu > a.vk_netto:
            a.vk_netto, a._preisquelle = neu, "margenschutz"
            a.save(update_fields=["vk_netto", "geaendert"])
            geaendert += 1
    return geaendert


def nach_import(request):
    """Nach einem Import: Warnung setzen, wenn Artikel unter EK/Mindestmarge liegen. -> True, wenn welche da sind."""
    from django.contrib import messages

    n = anzahl()
    if n:
        messages.warning(request, f"🛡️ Margenschutz: {n} Artikel liegen unter EK oder unter der Mindestmarge – "
                                  "bitte prüfen und Preise anheben.")
    return bool(n)
