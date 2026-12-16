"""CSV-Import für den Artikelstamm (z. B. aus Excel oder einer Preisliste)."""
import csv
import io
import re
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import Artikel, Vergleichsnummer, nummern_aus_text, vergleichsnummer_hinzufuegen, zusatzcode_hinzufuegen

SPALTEN = [
    "artikelnummer", "bezeichnung", "hersteller", "herstellernummer", "ean", "warengruppe",
    "einheit", "ek_netto", "vk_netto", "steuersatz", "pfand_netto", "mindestbestand", "vergleichsnummern",
    "weitere_eans", "oe_nummern",
]
NUR_ZUSATZ = {"vergleichsnummern", "weitere_eans", "oe_nummern"}  # kein Feld am Artikel, sondern eigene Tabellen
TRENNER = re.compile(r"[,;|/\s]+")
ZAHLEN = {"ek_netto", "vk_netto", "steuersatz", "pfand_netto", "mindestbestand"}
PFLICHT = {"artikelnummer", "bezeichnung"}


def _dezimal(text):
    text = (text or "").strip().replace("€", "").replace(" ", "")
    if not text:
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    return Decimal(text)


def _lesen(roh):
    for kodierung in ("utf-8-sig", "cp1252"):
        try:
            return roh.decode(kodierung)
        except UnicodeDecodeError:
            continue
    raise ValueError("Zeichensatz der Datei nicht erkannt.")


@transaction.atomic
def importiere(roh_bytes):
    """Legt Artikel an oder aktualisiert sie anhand der Artikelnummer. Gibt (neu, geändert, fehler) zurück."""
    text = _lesen(roh_bytes)
    leser = csv.DictReader(io.StringIO(text), delimiter=";")
    if not leser.fieldnames:
        raise ValueError("Die Datei ist leer.")
    kopf = {f.strip().lower(): f for f in leser.fieldnames if f}
    fehlend = PFLICHT - set(kopf)
    if fehlend:
        raise ValueError(f"Pflichtspalten fehlen: {', '.join(sorted(fehlend))}")

    neu = geaendert = 0
    fehler = []
    for zeile_nr, zeile in enumerate(leser, start=2):
        werte = {}
        try:
            for spalte in SPALTEN:
                if spalte not in kopf:
                    continue
                roh = (zeile.get(kopf[spalte]) or "").strip()
                if spalte in ZAHLEN:
                    wert = _dezimal(roh)
                    if wert is not None:
                        werte[spalte] = wert
                elif roh:
                    werte[spalte] = roh
        except InvalidOperation:
            fehler.append(f"Zeile {zeile_nr}: ungültige Zahl")
            continue
        vergleich = werte.pop("vergleichsnummern", "")
        oe = werte.pop("oe_nummern", "")  # nur OE-Nummern, mehrere mit , ; oder |
        eans = [e for e in TRENNER.split(werte.pop("ean", "") + " " + werte.pop("weitere_eans", "")) if e]
        if eans:
            werte["ean"] = eans[0]  # erste EAN = Haupt-EAN, weitere als Zusatzcodes
        nummer = werte.pop("artikelnummer", "")
        if not nummer or not werte.get("bezeichnung"):
            fehler.append(f"Zeile {zeile_nr}: Artikelnummer oder Bezeichnung fehlt")
            continue
        if "steuersatz" in werte and werte["steuersatz"] not in (Decimal("19"), Decimal("7"), Decimal("0")):
            fehler.append(f"Zeile {zeile_nr}: Steuersatz muss 19, 7 oder 0 sein")
            continue
        artikel = Artikel.objects.filter(artikelnummer=nummer).first()
        if artikel is None:
            artikel = Artikel.objects.create(artikelnummer=nummer, **werte)
            neu += 1
        else:
            geaendert_hier = False
            for k, v in werte.items():
                if getattr(artikel, k) != v:
                    setattr(artikel, k, v)
                    geaendert_hier = True
            if geaendert_hier:
                artikel.save()
                geaendert += 1
        for marke, vn in nummern_aus_text(vergleich):
            vergleichsnummer_hinzufuegen(artikel, vn, marke, quelle=Vergleichsnummer.IMPORT)
        for marke, vn in nummern_aus_text(oe):
            vergleichsnummer_hinzufuegen(artikel, vn, marke, art=Vergleichsnummer.OE, quelle=Vergleichsnummer.IMPORT)
        for e in eans[1:]:
            zusatzcode_hinzufuegen(artikel, e)
    return neu, geaendert, fehler
