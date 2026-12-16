"""Preisberechnung für Abo, Registrierung und den Preisrechner der Webseite (gleiche Regeln überall).

Regeln:
- Grundpaket (Handel/Werkstatt) oder Komplettpaket + Add-ons, je Monat oder je Jahr (Jahrespreis aus dem Modul).
- Im Komplettpaket sind alle Funktions-Add-ons enthalten; berechnet werden nur Mengen-Add-ons (Benutzer, Filialen).
- Add-ons mit Voraussetzung (z. B. „Werkstatt“ nur zu „Handel“) werden sonst ignoriert.
- Rabatt (Gutschein/Betreiber) in Prozent auf die Nettosumme, danach 19 % MwSt.
"""
from calendar import monthrange
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

MWST_SATZ = Decimal("19.00")
CENT = Decimal("0.01")


def runden(wert):
    return Decimal(wert).quantize(CENT, rounding=ROUND_HALF_UP)


def enthalten_in_komplett(modul):
    return modul.kategorie == "addon" and not modul.mengenbasiert


def berechnen(grundpaket, addons, intervall="monat", rabatt_prozent=Decimal("0")):
    """grundpaket: Modul; addons: {Modul: Menge}. -> dict mit positionen, netto, rabatt, mwst, brutto."""
    feld = "preis_jahr" if intervall == "jahr" else "preis_monat"
    positionen = []
    if grundpaket is not None:
        positionen.append({"schluessel": grundpaket.schluessel, "name": grundpaket.name, "menge": 1,
                           "einzel": getattr(grundpaket, feld), "summe": getattr(grundpaket, feld)})
    komplett = grundpaket is not None and grundpaket.kategorie == "komplett"
    for modul, menge in sorted(addons.items(), key=lambda x: x[0].sortierung):
        menge = int(menge or 0)
        if menge <= 0 or modul.kategorie != "addon":
            continue
        if komplett and enthalten_in_komplett(modul):
            continue
        if not modul.mengenbasiert:
            menge = 1
            if modul.voraussetzungen and (grundpaket is None or grundpaket.schluessel not in modul.voraussetzungen):
                continue
        einzel = getattr(modul, feld)
        positionen.append({"schluessel": modul.schluessel, "name": modul.name, "menge": menge, "einzel": einzel,
                           "summe": runden(einzel * menge)})
    netto = runden(sum((p["summe"] for p in positionen), Decimal("0")))
    rabatt = runden(netto * Decimal(rabatt_prozent or 0) / 100)
    netto_nach = netto - rabatt
    mwst = runden(netto_nach * MWST_SATZ / 100)
    return {"positionen": positionen, "netto": netto, "rabatt": rabatt, "rabatt_prozent": Decimal(rabatt_prozent or 0),
            "netto_nach_rabatt": netto_nach, "mwst": mwst, "brutto": netto_nach + mwst, "intervall": intervall}


def fuer_mandant(m, heute=None, intervall=None):
    """Aktuelle Abo-Rechnung einer Firma (gebuchte, nicht gekündigte Add-ons)."""
    from django.utils import timezone

    heute = heute or timezone.localdate()
    addons = {}
    for b in m.buchungen.select_related("modul"):
        if b.aktiv_am(heute) and (b.bis is None):
            addons[b.modul] = addons.get(b.modul, 0) + b.menge
    return berechnen(m.grundpaket, addons, intervall or m.intervall, m.rabatt_prozent)


def periode_ende(start, intervall):
    """Letzter Tag eines Abrechnungszeitraums ab `start` (Monat bzw. Jahr)."""
    if intervall == "jahr":
        try:
            return start.replace(year=start.year + 1) - timedelta(days=1)
        except ValueError:  # 29.02.
            return start.replace(year=start.year + 1, day=28) - timedelta(days=1)
    jahr, monat = (start.year + (start.month // 12), start.month % 12 + 1)
    tag = min(start.day, monthrange(jahr, monat)[1])
    return start.replace(year=jahr, month=monat, day=tag) - timedelta(days=1)


def anteilig(betrag, heute, periode_bis, intervall):
    """Anteil für den Rest des laufenden Zeitraums (Tag genau, inkl. heute)."""
    if periode_bis is None or periode_bis < heute:
        return Decimal("0.00")
    tage_gesamt = 365 if intervall == "jahr" else 30
    rest = (periode_bis - heute).days + 1
    return runden(Decimal(betrag) * min(rest, tage_gesamt) / tage_gesamt)


def katalog_json():
    """Module + Preise für den Preisrechner der Webseite (nur aktive Module)."""
    from .models import Modul

    return [{"schluessel": m.schluessel, "name": m.name, "kurz": m.kurz, "kategorie": m.kategorie,
             "monat": str(m.preis_monat), "jahr": str(m.preis_jahr), "menge": m.mengenbasiert,
             "voraussetzung": m.voraussetzungen, "komplett_inklusive": enthalten_in_komplett(m),
             "benutzer": m.inklusive_benutzer, "hervorheben": m.hervorheben}
            for m in Modul.objects.filter(aktiv=True)]
