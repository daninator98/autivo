"""Lagerauswertungen: Lagerwert zum Stichtag, Umschlag/Reichweite, ABC-Analyse, Ladenhüter, Inventur-Zählliste.

Grundlage sind die unveränderbaren Lagerbewegungen; der EK zum Stichtag kommt aus der Preis-Historie
(erste spätere Änderung -> deren „EK alt“, sonst der heutige EK)."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Max, Sum
from django.utils import timezone

from artikel.models import Artikel, Preisaenderung
from lager.models import Lagerbewegung

NULL = Decimal("0")
ZWEI = Decimal("0.01")


def ek_zum_stichtag(stichtag, artikel_ids):
    """{artikel_id: EK} für Artikel, deren EK sich nach dem Stichtag geändert hat."""
    ergebnis = {}
    for a_id, ek_alt in (Preisaenderung.objects.filter(artikel_id__in=artikel_ids, angewendet_am__gt=stichtag,
                                                       ek_alt__isnull=False)
                         .order_by("artikel_id", "angewendet_am", "pk").values_list("artikel_id", "ek_alt")):
        ergebnis.setdefault(a_id, ek_alt)
    return ergebnis


def lagerwert(stichtag, warengruppe=""):
    """-> (zeilen, je_warengruppe, summe). Negative Bestände werden mit 0 bewertet und markiert."""
    mengen = dict(Lagerbewegung.objects.filter(zeit__date__lte=stichtag).values("artikel")
                  .annotate(m=Sum("menge")).values_list("artikel", "m"))
    ids = [a for a, m in mengen.items() if m]
    artikel = Artikel.objects.filter(pk__in=ids).order_by("warengruppe", "artikelnummer")
    if warengruppe:
        artikel = artikel.filter(warengruppe=warengruppe)
    frueher = ek_zum_stichtag(stichtag, ids)
    zeilen, gruppen = [], defaultdict(lambda: {"anzahl": 0, "wert": NULL})
    for a in artikel:
        menge = mengen[a.pk]
        ek = frueher.get(a.pk, a.ek_netto) or NULL
        wert = (menge * ek).quantize(ZWEI) if menge > 0 else NULL
        zeilen.append({"artikel": a, "menge": menge, "ek": ek, "wert": wert, "negativ": menge < 0})
        g = gruppen[a.warengruppe or "(ohne Warengruppe)"]
        g["anzahl"] += 1
        g["wert"] += wert
    je_gruppe = sorted(({"warengruppe": k, **v} for k, v in gruppen.items()), key=lambda g: -g["wert"])
    return zeilen, je_gruppe, sum((z["wert"] for z in zeilen), NULL)


def analyse(tage=365, ladenhueter_tage=180):
    """Je Artikel mit Bestand oder Absatz: Absatz im Zeitraum, Umschlag, Reichweite, ABC-Klasse, Ladenhüter."""
    heute = timezone.localdate()
    seit = timezone.now() - timedelta(days=tage)
    grenze = timezone.now() - timedelta(days=ladenhueter_tage)
    verkauf = Lagerbewegung.objects.filter(art__in=[Lagerbewegung.VERKAUF, Lagerbewegung.RETOURE], beleg__isnull=False)
    absatz = dict(verkauf.filter(zeit__gte=seit).values("artikel").annotate(m=Sum("menge")).values_list("artikel", "m"))
    letzter_verkauf = dict(Lagerbewegung.objects.filter(art=Lagerbewegung.VERKAUF).values("artikel")
                           .annotate(z=Max("zeit")).values_list("artikel", "z"))
    letzter_zugang = dict(Lagerbewegung.objects.filter(art=Lagerbewegung.ZUGANG).values("artikel")
                          .annotate(z=Max("zeit")).values_list("artikel", "z"))
    bestaende = dict(Lagerbewegung.objects.values("artikel").annotate(m=Sum("menge")).values_list("artikel", "m"))
    ids = {a for a, m in bestaende.items() if m} | {a for a, m in absatz.items() if m}
    zeilen = []
    for a in Artikel.objects.filter(pk__in=ids):
        bestand = bestaende.get(a.pk) or NULL
        verkauft = -(absatz.get(a.pk) or NULL)
        ek = a.ek_netto or NULL
        z = {"artikel": a, "bestand": bestand, "absatz": verkauft, "ek": ek,
             "wert": (bestand * ek).quantize(ZWEI) if bestand > 0 else NULL,
             "einsatz": (max(verkauft, NULL) * ek).quantize(ZWEI),
             "letzter_verkauf": letzter_verkauf.get(a.pk), "letzter_zugang": letzter_zugang.get(a.pk),
             "umschlag": (verkauft / bestand).quantize(Decimal("0.1")) if bestand > 0 and verkauft > 0 else None,
             "reichweite": int(bestand / verkauft * tage) if bestand > 0 and verkauft > 0 else None}
        lv, lz = z["letzter_verkauf"], z["letzter_zugang"]
        z["ladenhueter"] = bestand > 0 and (lv is None or lv < grenze) and (lz is None or lz < grenze)
        z["tage_ohne_verkauf"] = (heute - timezone.localdate(lv)).days if lv else None
        zeilen.append(z)
    # ABC nach Wareneinsatz: A = die Artikel mit den ersten 80 %, B = bis 95 %, C = Rest; ohne Absatz = –
    gesamt = sum((z["einsatz"] for z in zeilen), NULL)
    laufend = NULL
    for z in sorted(zeilen, key=lambda z: -z["einsatz"]):
        if z["einsatz"] <= 0 or not gesamt:
            z["abc"] = "–"
            continue
        anteil_vorher = laufend / gesamt
        laufend += z["einsatz"]
        z["abc"] = "A" if anteil_vorher < Decimal("0.8") else ("B" if anteil_vorher < Decimal("0.95") else "C")
    return zeilen


def zaehlliste(lagerplatz=None, warengruppe=""):
    """Inventur-Zählliste: je Lagerplatz und Artikel der Sollbestand laut Buchungen (auch 0, wenn dort gebucht);
    Artikel ohne Buchung erscheinen auf ihrem Standard-Lagerplatz. Sets haben keinen eigenen Bestand."""
    from lager.models import Lagerplatz

    qs = Lagerbewegung.objects.values("artikel", "lagerplatz").annotate(m=Sum("menge"))
    if lagerplatz:
        qs = qs.filter(lagerplatz=lagerplatz)
    soll = defaultdict(list)
    for r in qs:
        soll[r["artikel"]].append((r["lagerplatz"], r["m"]))
    artikel = Artikel.objects.filter(aktiv=True, bestandteile__isnull=True).select_related("standard_lagerplatz")
    if warengruppe:
        artikel = artikel.filter(warengruppe=warengruppe)
    plaetze = {p.pk: p for p in Lagerplatz.objects.all()}
    zeilen = []
    for a in artikel:
        if a.pk in soll:
            zeilen += [{"platz": plaetze[pl], "artikel": a, "soll": m} for pl, m in soll[a.pk]]
        elif a.standard_lagerplatz_id and (not lagerplatz or a.standard_lagerplatz_id == lagerplatz.pk):
            zeilen.append({"platz": a.standard_lagerplatz, "artikel": a, "soll": NULL})
    zeilen.sort(key=lambda z: (str(z["platz"]), z["artikel"].artikelnummer))
    return zeilen
