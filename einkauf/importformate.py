"""Tabellen aus Lieferanten-Dateien lesen: CSV (Trennzeichen automatisch), Excel .xlsx (ohne Fremdbibliothek)
und Datanorm 4 (Artikelsätze A, EAN aus B-Sätzen)."""
import csv
import io
import re
import zipfile
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree

from artikel.importer import _lesen

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class FormatFehler(ValueError):
    pass


def ist_xlsx(roh):
    return roh[:2] == b"PK"


def ist_datanorm(roh):
    try:
        text = _lesen(roh[:4000])
    except ValueError:
        return False
    zeilen = [z for z in text.splitlines() if z.strip()][:20]
    return bool(zeilen) and sum(1 for z in zeilen if re.match(r"^[VABTPR];", z)) >= max(1, len(zeilen) // 2)


def _zahl_text(text):
    """Excel speichert Zahlen als 12.5 / 4006633123456 / 4.0066E12 – lesbar und ohne Float-Rauschen zurückgeben."""
    try:
        d = Decimal(text)
    except InvalidOperation:
        return text
    if d == d.to_integral_value():
        return str(int(d))
    return format(round(d, 6).normalize(), "f")


def _spalte(ref):
    buchstaben = re.match(r"[A-Z]+", ref or "")
    n = 0
    for b in buchstaben.group(0) if buchstaben else "":
        n = n * 26 + ord(b) - 64
    return max(n - 1, 0)


def xlsx_zeilen(roh):
    """Erstes Tabellenblatt einer .xlsx-Datei als Liste von Zeilen (Texte)."""
    try:
        with zipfile.ZipFile(io.BytesIO(roh)) as z:
            namen = z.namelist()
            geteilt = []
            if "xl/sharedStrings.xml" in namen:
                for si in ElementTree.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{NS}si"):
                    geteilt.append("".join(t.text or "" for t in si.iter(f"{NS}t")))
            blaetter = sorted(n for n in namen if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
            if not blaetter:
                raise FormatFehler("Die Excel-Datei enthält kein Tabellenblatt.")
            blatt = "xl/worksheets/sheet1.xml" if "xl/worksheets/sheet1.xml" in blaetter else blaetter[0]
            wurzel = ElementTree.fromstring(z.read(blatt))
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError) as e:
        raise FormatFehler("Die Excel-Datei konnte nicht gelesen werden (bitte als .xlsx oder CSV speichern).") from e
    zeilen = []
    for row in wurzel.iter(f"{NS}row"):
        werte = {}
        for i, c in enumerate(row.findall(f"{NS}c")):
            spalte = _spalte(c.get("r")) if c.get("r") else i
            typ, v = c.get("t"), c.find(f"{NS}v")
            if typ == "s" and v is not None:
                text = geteilt[int(v.text)] if v.text and int(v.text) < len(geteilt) else ""
            elif typ == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(f"{NS}t"))
            elif typ == "str":
                text = v.text or "" if v is not None else ""
            else:
                text = _zahl_text(v.text) if v is not None and v.text else ""
            werte[spalte] = text.strip()
        if werte:
            zeilen.append([werte.get(i, "") for i in range(max(werte) + 1)])
    return zeilen


def csv_zeilen(roh):
    text = _lesen(roh)
    probe = text[:5000]
    try:
        trenner = csv.Sniffer().sniff(probe.splitlines()[0] if probe else ";", delimiters=";,\t|").delimiter
    except csv.Error:
        trenner = ";"
    return [[f.strip() for f in z] for z in csv.reader(io.StringIO(text), delimiter=trenner) if any(f.strip() for f in z)]


def tabelle(dateiname, roh):
    """-> Zeilen (erste Zeile = Spaltenköpfe). CSV oder .xlsx; alte .xls werden abgelehnt."""
    name = (dateiname or "").lower()
    if name.endswith(".xls") and not ist_xlsx(roh):
        raise FormatFehler("Alte Excel-Dateien (.xls) bitte als .xlsx oder CSV speichern.")
    zeilen = xlsx_zeilen(roh) if ist_xlsx(roh) else csv_zeilen(roh)
    if not zeilen:
        raise FormatFehler("Die Datei ist leer.")
    return zeilen


def kopf_schluessel(text):
    return re.sub(r"[^a-z0-9äöüß]", "", (text or "").lower())


def spalten_finden(kopf, aliase):
    """aliase: {feld: [mögliche Spaltennamen]} -> {feld: index}"""
    normiert = [kopf_schluessel(k) for k in kopf]
    ergebnis = {}
    for feld, namen in aliase.items():
        for n in namen:
            if kopf_schluessel(n) in normiert:
                ergebnis[feld] = normiert.index(kopf_schluessel(n))
                break
    return ergebnis


# ---------- Datanorm 4 ----------
PREISEINHEIT = {"0": 1, "1": 10, "2": 100, "3": 1000}


def _ean_gueltig(text):
    if not re.fullmatch(r"\d{8}|\d{13}", text or ""):
        return False
    ziffern = [int(c) for c in text]
    pruef = ziffern.pop()
    gewichte = [3, 1] if len(ziffern) % 2 else [1, 3]
    summe = sum(z * gewichte[i % 2] for i, z in enumerate(ziffern))
    return (10 - summe % 10) % 10 == pruef


def datanorm(roh):
    """Datanorm-4-Artikel als Dicts (lieferanten_artnr, bezeichnung, ek_netto je Einheit, warengruppe, ean, listenpreis)."""
    artikel, ean = {}, {}
    for zeile in _lesen(roh).splitlines():
        f = [x.strip() for x in zeile.split(";")]
        if len(f) < 3:
            continue
        if f[0] == "A" and len(f) >= 10 and f[2]:
            preis_text = f[9].replace(" ", "")
            try:
                preis = Decimal(preis_text.replace(",", ".")) if ("," in preis_text or "." in preis_text) \
                    else Decimal(int(preis_text or "0")) / 100
            except (InvalidOperation, ValueError):
                continue
            pe = PREISEINHEIT.get(f[7], 1) if len(f) > 7 else 1
            artikel[f[2]] = {
                "lieferanten_artnr": f[2], "bezeichnung": " ".join(x for x in (f[4], f[5] if len(f) > 5 else "") if x)[:300],
                "ek_netto": str((preis / pe).quantize(Decimal("0.01"))), "listenpreis": f[6] == "1" if len(f) > 6 else False,
                "warengruppe": f[11] if len(f) > 11 else "", "einheit": f[8] if len(f) > 8 else "",
            }
        elif f[0] == "B":
            treffer = next((x for x in f[3:] if _ean_gueltig(x)), "")
            if treffer:
                ean[f[2]] = treffer
    for nr, a in artikel.items():
        a["ean"] = ean.get(nr, "")
    if not artikel:
        raise FormatFehler("Keine Datanorm-Artikelsätze (A) gefunden.")
    return list(artikel.values())
