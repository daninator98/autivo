"""Preiskalkulation: EK/VK netto/brutto, Rohertrag, Marge, Aufschlag – alles Decimal, cent-genau.

Gespeichert werden am Artikel nur ek_netto, vk_netto und steuersatz; alles andere wird hier berechnet.
Rundung kaufmännisch über belege.models.runden. Prozentwerte auf eine Nachkommastelle.
"""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from belege.models import runden

HUNDERT = Decimal("100")
EINS_NACHKOMMA = Decimal("0.1")


def d(wert):
    """Wandelt Eingaben (auch '12,50') in Decimal um; None/leer -> None."""
    if wert is None or wert == "":
        return None
    if isinstance(wert, Decimal):
        return wert
    try:
        return Decimal(str(wert).strip().replace(" ", "").replace(",", "."))
    except InvalidOperation:
        return None


def prozent(wert):
    return None if wert is None else wert.quantize(EINS_NACHKOMMA, rounding=ROUND_HALF_UP)


def brutto(netto, steuersatz):
    return runden(d(netto) * (1 + d(steuersatz) / HUNDERT))


def netto(brutto_betrag, steuersatz):
    return runden(d(brutto_betrag) / (1 + d(steuersatz) / HUNDERT))


def marge(ek, vk):
    """Marge % = (VK − EK) / VK × 100; None ohne VK."""
    ek, vk = d(ek), d(vk)
    if ek is None or not vk:
        return None
    return prozent((vk - ek) / vk * HUNDERT)


def aufschlag(ek, vk):
    """Aufschlag % = (VK − EK) / EK × 100; None ohne EK."""
    ek, vk = d(ek), d(vk)
    if vk is None or not ek:
        return None
    return prozent((vk - ek) / ek * HUNDERT)


def vk_aus_aufschlag(ek, aufschlag_prozent):
    return runden(d(ek) * (1 + d(aufschlag_prozent) / HUNDERT))


def vk_aus_marge(ek, marge_prozent):
    m = d(marge_prozent)
    if m >= HUNDERT:
        raise ValueError("Die Marge muss unter 100 % liegen.")
    return runden(d(ek) / (1 - m / HUNDERT))


def kennzahlen(ek_netto, vk_netto, steuersatz):
    ek, vk, satz = d(ek_netto) or Decimal("0"), d(vk_netto) or Decimal("0"), d(steuersatz) or Decimal("0")
    return {
        "ek_netto": runden(ek), "ek_brutto": brutto(ek, satz),
        "vk_netto": runden(vk), "vk_brutto": brutto(vk, satz), "steuersatz": satz,
        "rohertrag": runden(vk - ek), "marge": marge(ek, vk), "aufschlag": aufschlag(ek, vk),
    }


def mindestmarge():
    from kern.models import Firma

    return Firma.laden().mindestmarge_prozent


def warnung(ek_netto, vk_netto, grenze=None):
    """Text der roten Warnung oder None. VK unter EK hat Vorrang vor zu geringer Marge."""
    ek, vk = d(ek_netto) or Decimal("0"), d(vk_netto) or Decimal("0")
    if not ek and not vk:
        return None
    if vk < ek:
        return "VK liegt unter dem EK – Verlust bei jedem Verkauf!"
    m = marge(ek, vk)
    grenze = mindestmarge() if grenze is None else grenze
    if m is not None and ek and m < grenze:
        return f"Marge {m} % liegt unter der Mindestmarge von {prozent(grenze)} %."
    return None
