"""Analyse der Einkaufskonditionen je Lieferant: Einkaufsvolumen, Lieferzeit/Pünktlichkeit, Rückstände,
Retourenquote und Preisposition gegenüber den anderen Lieferanten (bei gleichen Artikeln)."""
from collections import defaultdict
from decimal import Decimal

from einkauf.logik import rueckstaende
from einkauf.models import Bestellung, Lieferant, Lieferantenartikel, Retoure, WareneingangPosition

NULL = Decimal("0")


def konditionen(von, bis):
    einkauf = defaultdict(lambda: NULL)
    for p in (WareneingangPosition.objects.filter(wareneingang__zeit__date__gte=von, wareneingang__zeit__date__lte=bis)
              .select_related("wareneingang__bestellung")):
        einkauf[p.wareneingang.bestellung.lieferant_id] += p.wert
    lieferzeiten = defaultdict(list)
    for b in (Bestellung.objects.filter(bestellt_am__date__gte=von, bestellt_am__date__lte=bis)
              .prefetch_related("wareneingaenge").select_related("lieferant")):
        eingaenge = sorted(we.zeit for we in b.wareneingaenge.all())
        if eingaenge:
            tage = (eingaenge[0] - b.bestellt_am).days
            lieferzeiten[b.lieferant_id].append((tage, tage <= b.lieferant.lieferzeit_tage))
    bestellungen = defaultdict(int)
    for l_id in Bestellung.objects.filter(bestellt_am__date__gte=von, bestellt_am__date__lte=bis).values_list("lieferant_id", flat=True):
        bestellungen[l_id] += 1
    retouren, gutschriften = defaultdict(lambda: NULL), defaultdict(lambda: NULL)
    for r in (Retoure.objects.filter(versendet_am__date__gte=von, versendet_am__date__lte=bis)
              .prefetch_related("positionen")):
        retouren[r.lieferant_id] += r.summe_netto
        gutschriften[r.lieferant_id] += r.gutschrift_betrag or NULL
    offen = defaultdict(int)
    for p in rueckstaende():
        offen[p.bestellung.lieferant_id] += 1
    # Preisposition: nur Artikel, die mindestens zwei Lieferanten anbieten
    angebote = defaultdict(list)
    for la in Lieferantenartikel.objects.filter(artikel__isnull=False, ek_netto__gt=0).values("artikel_id", "lieferant_id", "ek_netto"):
        angebote[la["artikel_id"]].append(la)
    preis = defaultdict(lambda: {"vergleich": 0, "guenstigst": 0, "abweichung": NULL})
    for liste in angebote.values():
        if len({x["lieferant_id"] for x in liste}) < 2:
            continue
        minimum = min(x["ek_netto"] for x in liste)
        for x in liste:
            p = preis[x["lieferant_id"]]
            p["vergleich"] += 1
            p["guenstigst"] += x["ek_netto"] == minimum
            p["abweichung"] += (x["ek_netto"] - minimum) / minimum * 100
    ergebnis = []
    for l in Lieferant.objects.all().order_by("name"):
        lz, pr = lieferzeiten.get(l.pk, []), preis.get(l.pk)
        aktiv = einkauf[l.pk] or bestellungen[l.pk] or offen[l.pk] or retouren[l.pk] or pr
        if not aktiv and not l.aktiv:
            continue
        ergebnis.append({
            "lieferant": l, "einkauf": einkauf[l.pk], "bestellungen": bestellungen[l.pk], "offen": offen[l.pk],
            "lieferzeit": (Decimal(sum(t for t, _ in lz)) / len(lz)).quantize(Decimal("0.1")) if lz else None,
            "puenktlich": round(100 * sum(1 for _, ok in lz if ok) / len(lz)) if lz else None,
            "retouren": retouren[l.pk], "gutschriften": gutschriften[l.pk],
            "retourenquote": (retouren[l.pk] / einkauf[l.pk] * 100).quantize(Decimal("0.1")) if einkauf[l.pk] else None,
            "vergleich": pr["vergleich"] if pr else 0,
            "guenstigst_anteil": round(100 * pr["guenstigst"] / pr["vergleich"]) if pr else None,
            "abweichung": (pr["abweichung"] / pr["vergleich"]).quantize(Decimal("0.1")) if pr else None,
        })
    ergebnis.sort(key=lambda z: (-z["einkauf"], z["lieferant"].name))
    return ergebnis
