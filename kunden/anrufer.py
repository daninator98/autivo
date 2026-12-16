"""Anrufer erkennen: Telefonnummer -> Kunde(n). Vorbereitung für die Telefonanlage (Anrufmonitor ruft /kunden/anrufer/ auf)."""
import re

from django.db.models import Q


def normalisieren(nummer, land="49"):
    """Einheitliche Form nur aus Ziffern mit Ländervorwahl: '0171 / 123 45-6' -> '491711234 56', '+49 …', '0049 …' gleich.
    Nummern ohne führende 0 bleiben, wie sie sind (Ortsnetz ohne Vorwahl)."""
    roh = (nummer or "").strip()
    ziffern = re.sub(r"\D", "", roh)
    if not ziffern:
        return ""
    if roh.startswith("+"):
        return ziffern
    if ziffern.startswith("00"):
        return ziffern[2:]
    if ziffern.startswith("0"):
        return land + ziffern[1:]
    return ziffern


def finde(nummer):
    """Kunden, deren Telefon oder Mobil zur Nummer passt. Genau zuerst; ohne Vorwahl angerufen (>= 6 Ziffern) per Endung."""
    from .models import Kunde

    ziel = normalisieren(nummer)
    if len(ziel) < 4:
        return []
    genau, endung = [], []
    for k in Kunde.objects.filter(aktiv=True).filter(~Q(telefon="") | ~Q(mobil="")).only(
            "id", "kundennummer", "name", "ort", "telefon", "mobil"):
        nummern = {normalisieren(k.telefon), normalisieren(k.mobil)} - {""}
        if ziel in nummern:
            genau.append(k)
        elif len(ziel) >= 6 and not (nummer or "").strip().startswith(("0", "+")) and any(n.endswith(ziel) for n in nummern):
            endung.append(k)
    return genau or endung
