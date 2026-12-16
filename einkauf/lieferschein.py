"""Lieferschein einlesen (CSV/Excel vom Lieferanten oder PDF/Foto per KI) und offenen Bestellungen zuordnen.

Ergebnis ist ein Vorschlag: Passt alles, bucht ein Klick den Wareneingang; sonst werden Mengen vorher korrigiert."""
from decimal import Decimal, InvalidOperation
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from kern import ki

from . import importformate as fmt
from .models import Bestellposition, Bestellung

NULL = Decimal("0")
ALIASE = {
    "artnr": ["lieferanten_artnr", "artnr", "art-nr", "art.-nr.", "artikelnummer", "artikel-nr", "artikelnr", "artikel",
              "materialnummer", "material"],
    "ean": ["ean", "gtin", "ean-code", "barcode"],
    "hnr": ["herstellernummer", "hersteller-nr", "herstellerartikelnummer", "hersteller_artnr"],
    "bezeichnung": ["bezeichnung", "artikelbezeichnung", "text", "beschreibung"],
    "menge": ["menge", "liefermenge", "anzahl", "gelieferte menge", "qty", "stück", "stk"],
    "bestellnummer": ["bestellnummer", "ihre bestellung", "ihre bestellnummer", "bestellung", "referenz", "bestell-nr"],
    "lieferschein_nr": ["lieferschein", "lieferscheinnummer", "lieferschein_nr", "lieferschein-nr", "ls-nr"],
}


class LieferscheinFehler(ValueError):
    pass


class LsZeile(BaseModel):
    model_config = ConfigDict(json_schema_extra=ki.alle_pflicht)
    artnr: str = Field("", description="Artikelnummer des Lieferanten")
    ean: str = ""
    herstellernummer: str = ""
    bezeichnung: str = ""
    menge: Optional[float] = None


class LsDaten(BaseModel):
    model_config = ConfigDict(json_schema_extra=ki.alle_pflicht)
    ist_lieferschein: bool = Field(description="false, wenn das Dokument kein Lieferschein ist")
    lieferant_name: str = ""
    lieferschein_nr: str = ""
    lieferschein_datum: str = Field("", description="Datum des Lieferscheins im Format JJJJ-MM-TT, leer wenn unbekannt")
    bestellnummer: str = Field("", description="Unsere Bestellnummer / Ihre Referenz, falls angegeben")
    positionen: list[LsZeile] = Field(default_factory=list)


def _menge(text):
    try:
        return Decimal(str(text).replace(",", ".")) if str(text).strip() else None
    except InvalidOperation:
        return None


def lesen(dateiname, roh, benutzer=None):
    """-> {'lieferschein_nr', 'zeilen': [{artnr, ean, hnr, bezeichnung, menge, bestellnummer}], 'format'}"""
    try:
        mime = ki.mime_von(dateiname, roh)          # PDF/Foto -> KI, sonst Tabelle
    except ki.KiFehler:
        mime = None
    if mime:
        block = ki.datei_block(roh, mime)
        d = ki.extrahiere(LsDaten, [block], "Das ist ein Lieferschein eines Kfz-Teile-Großhändlers. Erfasse "
                          "Lieferscheinnummer, Bestellbezug und alle gelieferten Positionen mit Menge.", "Lieferschein", benutzer)
        if not d.ist_lieferschein:
            raise LieferscheinFehler("Das Dokument sieht nicht wie ein Lieferschein aus.")
        zeilen = [{"artnr": z.artnr, "ean": z.ean, "hnr": z.herstellernummer, "bezeichnung": z.bezeichnung,
                   "menge": ki.dezimal(z.menge), "bestellnummer": d.bestellnummer} for z in d.positionen]
        return {"lieferschein_nr": d.lieferschein_nr, "zeilen": [z for z in zeilen if z["menge"]], "format": "PDF/Foto (KI)",
                "lieferant_name": d.lieferant_name, "datum": d.lieferschein_datum}
    try:
        tabelle = fmt.tabelle(dateiname, roh)
    except fmt.FormatFehler as e:
        raise LieferscheinFehler(str(e)) from e
    spalten = fmt.spalten_finden(tabelle[0], ALIASE)
    if "menge" not in spalten or not ({"artnr", "ean", "hnr"} & set(spalten)):
        raise LieferscheinFehler("Spalten nicht erkannt – nötig sind eine Mengen-Spalte und Artikelnummer, EAN oder "
                                 "Herstellernummer.")
    zeilen, ls_nr = [], ""
    for z in tabelle[1:]:
        wert = {f: (z[i] if i < len(z) else "") for f, i in spalten.items()}
        menge = _menge(wert.get("menge"))
        if not menge or menge <= 0:
            continue
        ls_nr = ls_nr or wert.get("lieferschein_nr", "")
        zeilen.append({"artnr": wert.get("artnr", ""), "ean": wert.get("ean", ""), "hnr": wert.get("hnr", ""),
                       "bezeichnung": wert.get("bezeichnung", ""), "menge": menge,
                       "bestellnummer": wert.get("bestellnummer", "")})
    return {"lieferschein_nr": ls_nr, "zeilen": zeilen, "format": "Excel" if fmt.ist_xlsx(roh) else "CSV"}


def _codes(pos):
    from .logik import norm

    a = pos.artikel
    werte = [pos.lieferanten_artnr] + ([a.artikelnummer, a.ean, a.herstellernummer] if a else [])
    return {norm(w) for w in werte if w}


def zuordnen(lieferant, zeilen):
    """Ordnet Lieferscheinzeilen offenen Bestellpositionen zu (Bestellnummer zuerst, dann älteste Bestellung).
    -> (zuordnung [{pos, menge, text}], unbekannt [{text, menge, grund}])"""
    from .logik import norm

    offen = list(Bestellposition.objects.filter(
        bestellung__lieferant=lieferant, bestellung__status__in=[Bestellung.BESTELLT, Bestellung.TEILGELIEFERT])
        .select_related("bestellung", "artikel").order_by("bestellung__bestellt_am", "pk"))
    rest = {p.pk: p.offen for p in offen}
    codes = {p.pk: _codes(p) for p in offen}
    zuordnung, unbekannt = {}, []
    for z in zeilen:
        menge = Decimal(z["menge"])
        such = {norm(z.get(k)) for k in ("artnr", "ean", "hnr") if z.get(k)}
        kandidaten = [p for p in offen if such & codes[p.pk]]
        if z.get("bestellnummer"):
            kandidaten.sort(key=lambda p: norm(p.bestellung.nummer) != norm(z["bestellnummer"]))
        text = " ".join(x for x in (z.get("artnr") or z.get("ean") or z.get("hnr"), z.get("bezeichnung")) if x)
        for p in kandidaten:
            if menge <= 0:
                break
            m = min(menge, rest[p.pk])
            if m <= 0:
                continue
            rest[p.pk] -= m
            menge -= m
            eintrag = zuordnung.setdefault(p.pk, {"pos": p, "menge": NULL, "text": text})
            eintrag["menge"] += m
        if menge > 0:
            unbekannt.append({"text": text, "menge": menge,
                              "grund": "mehr geliefert als offen" if kandidaten else "nicht bestellt / nicht erkannt"})
    return list(zuordnung.values()), unbekannt
