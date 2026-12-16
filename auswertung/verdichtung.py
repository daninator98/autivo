"""Verdichtungen: Umsatz und Rohertrag nach Kunde, Kundengruppe, Vertreter, Warengruppe, Marke, Artikel, Monat, Belegart.

Gleiche Regeln wie die Rohertrags-Auswertung (`belege.auswertung.beitrag`): Rechnungen und Bons zählen, Gutschriften
mindern, Zusatzpositionen (Pfand usw.) zählen nicht, Positionen ohne EK fehlen im Rohertrag."""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from artikel.kalkulation import marge
from belege.auswertung import beitrag, positionen
from belege.models import Beleg

NULL = Decimal("0")
DIMENSIONEN = [("kunde", "Kunde"), ("kundengruppe", "Kundengruppe"), ("vertreter", "Vertreter"),
               ("warengruppe", "Warengruppe"), ("hersteller", "Marke"), ("artikel", "Artikel"), ("monat", "Monat"),
               ("belegart", "Belegart")]
BONUS_PRAEFIX = "BONUS-"


def _schluessel(p, nach):
    b, a, k = p.beleg, p.artikel, p.beleg.kunde
    if nach == "kunde":
        return (k.pk, str(k)) if k else (0, "Barverkauf / ohne Kunde")
    if nach == "kundengruppe":
        return (k.kundengruppe_id, k.kundengruppe.name) if k and k.kundengruppe_id else (0, "(ohne Gruppe)")
    if nach == "vertreter":
        return (k.vertreter_id, k.vertreter.name) if k and k.vertreter_id else (0, "(ohne Vertreter)")
    if nach == "warengruppe":
        w = a.warengruppe if a else ""
        return (w, w or "(ohne Warengruppe)")
    if nach == "hersteller":
        h = a.hersteller if a else ""
        return (h, h or "(ohne Marke)")
    if nach == "artikel":
        return (a.pk, f"{a.artikelnummer} {a.bezeichnung}") if a else (p.bezeichnung, p.bezeichnung or "(freie Position)")
    if nach == "monat":
        d = date(b.datum.year, b.datum.month, 1)
        return (d, d.strftime("%m/%Y"))
    return (b.typ, b.get_typ_display())


def verdichten(von, bis, nach="kunde", filter_=None):
    """-> (zeilen, summe). filter_: z. B. {"beleg__kunde__vertreter": v} für Einschränkungen."""
    qs = positionen(von, bis).select_related("beleg__kunde__kundengruppe", "beleg__kunde__vertreter", "artikel")
    if filter_:
        qs = qs.filter(**filter_)
    gruppen = defaultdict(lambda: {"umsatz": NULL, "umsatz_mit_ek": NULL, "rohertrag": NULL, "menge": NULL,
                                   "belege": set(), "name": ""})
    for p in qs:
        schluessel, name = _schluessel(p, nach)
        g = gruppen[schluessel]
        g["name"] = name
        netto, roh = beitrag(p)
        g["umsatz"] += netto
        g["menge"] += -p.menge if p.beleg.typ == Beleg.GUTSCHRIFT else p.menge
        g["belege"].add(p.beleg_id)
        if roh is not None:
            g["umsatz_mit_ek"] += netto
            g["rohertrag"] += roh
    gesamt = sum((g["umsatz"] for g in gruppen.values()), NULL)
    zeilen = []
    for schluessel, g in gruppen.items():
        zeilen.append({"schluessel": schluessel, "name": g["name"], "umsatz": g["umsatz"], "rohertrag": g["rohertrag"],
                       "marge": marge(g["umsatz_mit_ek"] - g["rohertrag"], g["umsatz_mit_ek"]), "menge": g["menge"],
                       "belege": len(g["belege"]),
                       "anteil": (g["umsatz"] / gesamt * 100).quantize(Decimal("0.1")) if gesamt else None})
    if nach == "monat":
        zeilen.sort(key=lambda z: z["schluessel"])
    else:
        zeilen.sort(key=lambda z: -z["umsatz"])
    summe = {"umsatz": gesamt, "rohertrag": sum((z["rohertrag"] for z in zeilen), NULL),
             "belege": len({b for g in gruppen.values() for b in g["belege"]})}
    mit_ek = sum((g["umsatz_mit_ek"] for g in gruppen.values()), NULL)
    summe["marge"] = marge(mit_ek - summe["rohertrag"], mit_ek)
    return zeilen, summe


def provisionen(von, bis):
    """Provision je Vertreter (nach der heutigen Zuordnung der Kunden)."""
    from kunden.models import Vertreter

    zeilen, _ = verdichten(von, bis, "vertreter")
    werte = {z["schluessel"]: z for z in zeilen}
    ergebnis = []
    for v in Vertreter.objects.all():
        z = werte.get(v.pk, {"umsatz": NULL, "rohertrag": NULL, "belege": 0})
        basis = z["rohertrag"] if v.basis == Vertreter.ROHERTRAG else z["umsatz"]
        ergebnis.append({"vertreter": v, "umsatz": z["umsatz"], "rohertrag": z["rohertrag"], "belege": z["belege"],
                         "basis": basis, "provision": (max(basis, NULL) * v.provision_prozent / 100).quantize(Decimal("0.01"))})
    return ergebnis
