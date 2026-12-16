"""Gesetzliche Feiertage je Bundesland (ohne regional begrenzte wie Augsburger Friedensfest)."""
from datetime import date, timedelta
from functools import lru_cache

from sepa.logik import _ostersonntag


def _buss_und_bettag(jahr):
    # Mittwoch vor dem 23. November
    tag = date(jahr, 11, 22)
    while tag.weekday() != 2:
        tag -= timedelta(days=1)
    return tag


@lru_cache(maxsize=64)
def feiertage(jahr, land="NW"):
    o = _ostersonntag(jahr)
    tage = {
        date(jahr, 1, 1): "Neujahr",
        o - timedelta(days=2): "Karfreitag",
        o + timedelta(days=1): "Ostermontag",
        date(jahr, 5, 1): "Tag der Arbeit",
        o + timedelta(days=39): "Christi Himmelfahrt",
        o + timedelta(days=50): "Pfingstmontag",
        date(jahr, 10, 3): "Tag der Deutschen Einheit",
        date(jahr, 12, 25): "1. Weihnachtstag",
        date(jahr, 12, 26): "2. Weihnachtstag",
    }
    if land in ("BW", "BY", "ST"):
        tage[date(jahr, 1, 6)] = "Heilige Drei Könige"
    if land in ("BE",) or (land == "MV" and jahr >= 2023):
        tage[date(jahr, 3, 8)] = "Internationaler Frauentag"
    if land in ("BW", "BY", "HE", "NW", "RP", "SL"):
        tage[o + timedelta(days=60)] = "Fronleichnam"
    if land == "SL":
        tage[date(jahr, 8, 15)] = "Mariä Himmelfahrt"
    if land == "TH" and jahr >= 2019:
        tage[date(jahr, 9, 20)] = "Weltkindertag"
    if land in ("BB", "MV", "SN", "ST", "TH") or (land in ("HB", "HH", "NI", "SH") and jahr >= 2018):
        tage[date(jahr, 10, 31)] = "Reformationstag"
    if land in ("BW", "BY", "NW", "RP", "SL"):
        tage[date(jahr, 11, 1)] = "Allerheiligen"
    if land == "SN":
        tage[_buss_und_bettag(jahr)] = "Buß- und Bettag"
    return tage


def feiertag(tag, land="NW"):
    """Name des Feiertags oder None."""
    return feiertage(tag.year, land).get(tag)
