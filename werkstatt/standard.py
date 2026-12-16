"""Startwerte für Werkstatt und Termine – nur wenn noch nichts angelegt ist (änderbar unter Termine → Einstellungen)."""
from datetime import time
from decimal import Decimal as D

from .models import Arbeitsplatz, Einstellung, Leistung, Oeffnungszeit

LEISTUNGEN = [
    # name, beschreibung, dauer, preis ab, arbeitsplatz, reifenwechsel, mit einlagerung, freitext
    ("Reifenwechsel", "Räder umstecken (eigene Räder dabei)", 30, "29.00", Arbeitsplatz.MONTAGE, False, False, False),
    ("Reifenwechsel mit Einlagerung", "Eingelagerte Räder montieren, abmontierte einlagern", 30, "54.00",
     Arbeitsplatz.MONTAGE, True, True, False),
    ("Reifen auswuchten", "4 Räder auswuchten", 30, "40.00", Arbeitsplatz.MONTAGE, False, False, False),
    ("Neue Reifen kaufen + montieren", "Wir beraten und montieren", 60, "60.00", Arbeitsplatz.MONTAGE, False, False, False),
    ("Ölwechsel", "Motoröl und Ölfilter", 30, "49.00", Arbeitsplatz.HEBEBUEHNE, False, False, False),
    ("Inspektion", "Nach Herstellervorgabe", 120, "149.00", Arbeitsplatz.HEBEBUEHNE, False, False, False),
    ("Bremsen", "Beläge/Scheiben prüfen und erneuern", 90, "89.00", Arbeitsplatz.HEBEBUEHNE, False, False, False),
    ("Klimaservice", "Klimaanlage prüfen und befüllen", 60, "79.00", Arbeitsplatz.HEBEBUEHNE, False, False, False),
    ("Sonstiges", "Bitte kurz beschreiben", 60, "0", Arbeitsplatz.HEBEBUEHNE, False, False, True),
]


def standard_anlegen():
    from .nachrichten import vorlagen_anlegen

    Einstellung.laden()
    vorlagen_anlegen()
    if not Arbeitsplatz.objects.exists():
        for i, (name, art) in enumerate([("Hebebühne 1", Arbeitsplatz.HEBEBUEHNE), ("Hebebühne 2", Arbeitsplatz.HEBEBUEHNE),
                                         ("Reifenplatz", Arbeitsplatz.MONTAGE)], start=1):
            Arbeitsplatz.objects.create(name=name, art=art, reihenfolge=i)
    if not Oeffnungszeit.objects.exists():
        for tag in range(5):
            Oeffnungszeit.objects.create(wochentag=tag, von=time(8, 0), bis=time(12, 30))
            Oeffnungszeit.objects.create(wochentag=tag, von=time(13, 30), bis=time(17, 30))
        Oeffnungszeit.objects.create(wochentag=5, von=time(9, 0), bis=time(13, 0))
    if not Leistung.objects.exists():
        for i, (name, text, dauer, preis, platz, rw, einl, frei) in enumerate(LEISTUNGEN, start=1):
            Leistung.objects.create(name=name, beschreibung=text, dauer_min=dauer, preis_ab=D(preis), arbeitsplatz_art=platz,
                                    reifenwechsel=rw, mit_einlagerung=einl, freitext=frei, reihenfolge=i * 10)
