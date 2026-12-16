"""DATEV-Export: Buchungsstapel im DATEV-Format (EXTF, Version 700, Formatkategorie 21, Formatversion 13).

Aufbau nach der Formatbeschreibung im DATEV Developer Portal (Header, Buchungsstapel, Zeichensatz):
- Zeile 1 Header (31 Felder), Zeile 2 Spaltenüberschriften (125 Spalten), ab Zeile 3 Buchungen
- Zeichensatz Windows-1252, Trennzeichen Semikolon, Dezimalkomma, Texte in Anführungszeichen
- Umsatz immer positiv, Soll/Haben bezieht sich auf das Feld "Konto"; Belegdatum TTMM (Jahr aus WJ-Beginn)
- Belegfeld 1 max. 36 Zeichen, nur Buchstaben/Ziffern/_ und $ & % * + - /

Erlös- und Wareneingangskonten sind Automatikkonten (Umsatz-/Vorsteuer rechnet DATEV selbst), daher
kein BU-Schlüssel. Kontenzuordnung bitte einmal mit dem Steuerberater abstimmen (Firmendaten).
"""
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.utils import timezone

from artikel.kalkulation import brutto
from belege.models import Beleg, Zahlung, runden

from .models import Firma

NULL = Decimal("0")

KONTEN = {
    "03": {"kasse": 1000, "bank": 1200, "geldtransit": 1360, "erloes_19": 8400, "erloes_7": 8300, "erloes_0": 8200,
           "wareneingang_19": 3400, "wareneingang_7": 3300, "wareneingang_0": 3200, "aufwand_sonst": 4900,
           "ertrag_sonst": 2700, "sammeldebitor": 10000, "gutschein": 1700, "rundung": 4900},
    "04": {"kasse": 1600, "bank": 1800, "geldtransit": 1460, "erloes_19": 4400, "erloes_7": 4300, "erloes_0": 4200,
           "wareneingang_19": 5400, "wareneingang_7": 5300, "wareneingang_0": 5200, "aufwand_sonst": 6300,
           "ertrag_sonst": 4830, "sammeldebitor": 10000, "gutschein": 3500, "rundung": 6300},
}
RUNDUNG_MAX = Decimal("0.05")  # größere Abweichungen sind keine Rundung, sondern ein Fehler -> nicht verstecken
SACHKONTENLAENGE = 4  # Personenkonten 5-stellig: Debitoren 10000–69999, Kreditoren 70000–99999

SPALTEN = [
    "Umsatz", "Soll-/Haben-Kennzeichen", "WKZ Umsatz", "Kurs", "Basisumsatz", "WKZ Basisumsatz", "Konto",
    "Gegenkonto (ohne BU-Schlüssel)", "BU-Schlüssel", "Belegdatum", "Belegfeld 1", "Belegfeld 2", "Skonto",
    "Buchungstext", "Postensperre", "Diverse Adressnummer", "Geschäftspartnerbank", "Sachverhalt", "Zinssperre",
    "Beleglink",
] + [f"Beleginfo - {t} {i}" for i in range(1, 9) for t in ("Art", "Inhalt")] + [
    "KOST1 - Kostenstelle", "KOST2 - Kostenstelle", "KOST-Menge", "EU-Mitgliedstaat u. UStID (Bestimmung)",
    "EU-Steuersatz (Bestimmung)", "Abw. Versteuerungsart", "Sachverhalt L+L", "Funktionsergänzung L+L",
    "BU 49 Hauptfunktiontyp", "BU 49 Hauptfunktionsnummer", "BU 49 Funktionsergänzung",
] + [f"Zusatzinformation - {t} {i}" for i in range(1, 21) for t in ("Art", "Inhalt")] + [
    "Stück", "Gewicht", "Zahlweise", "Forderungsart", "Veranlagungsjahr", "Zugeordnete Fälligkeit", "Skontotyp",
    "Auftragsnummer", "Buchungstyp", "USt-Schlüssel (Anzahlungen)", "EU-Mitgliedstaat (Anzahlungen)",
    "Sachverhalt L+L (Anzahlungen)", "EU-Steuersatz (Anzahlungen)", "Erlöskonto (Anzahlungen)", "Herkunft-Kz",
    "Leerfeld", "KOST-Datum", "SEPA-Mandatsreferenz", "Skontosperre", "Gesellschaftername", "Beteiligtennummer",
    "Identifikationsnummer", "Zeichnernummer", "Postensperre bis", "Bezeichnung SoBil-Sachverhalt",
    "Kennzeichen SoBil-Buchung", "Festschreibung", "Leistungsdatum", "Datum Zuord. Steuerperiode", "Fälligkeit",
    "Generalumkehr", "Steuersatz", "Land", "Abrechnungsreferenz", "BVV-Position",
    "EU-Mitgliedstaat u. UStID (Ursprung)", "EU-Steuersatz (Ursprung)", "Abw. Skontokonto",
]
assert len(SPALTEN) == 125


class DatevFehler(Exception):
    pass


def konten(firma=None):
    firma = firma or Firma.laden()
    k = dict(KONTEN[firma.datev_kontenrahmen])
    for zeile in (firma.datev_konten or "").splitlines():
        if "=" in zeile:
            name, nr = (t.strip() for t in zeile.split("=", 1))
            if name in k and nr.isdigit():
                k[name] = int(nr)
    return k


def debitor(kunde, k):
    if kunde is None:
        return k["sammeldebitor"]
    ziffern = int(re.sub(r"\D", "", kunde.kundennummer) or 0)
    return ziffern if 10000 <= ziffern <= 69999 else 10000 + kunde.pk % 60000


def kreditor(lieferant):
    return 70000 + lieferant.pk % 30000


def wj_beginn(tag, monat):
    jahr = tag.year if tag.month >= monat else tag.year - 1
    return date(jahr, monat, 1)


def belegfeld(text):
    text = (text or "").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    text = text.replace("Ä", "Ae").replace("Ö", "Oe").replace("Ü", "Ue")
    return re.sub(r"[^A-Za-z0-9_$&%*+\-/]", "", text)[:36]


def _satz_konto(art, satz, k):
    schluessel = "19" if satz >= Decimal("19") else "7" if satz > 0 else "0"
    return k[f"{art}_{schluessel}"]


class Buchung:
    """Ein Buchungssatz. betrag darf negativ sein – dann wird Soll/Haben getauscht."""

    def __init__(self, betrag, sh, konto, gegenkonto, datum, beleg, text, quelle):
        betrag = runden(betrag)
        if betrag < 0:
            betrag, sh = -betrag, ("H" if sh == "S" else "S")
        self.betrag, self.sh, self.konto, self.gegenkonto = betrag, sh, konto, gegenkonto
        self.datum, self.beleg, self.text, self.quelle = datum, belegfeld(beleg), (text or "")[:60], quelle

    def zeile(self):
        felder = [""] * 125
        felder[0] = f"{self.betrag:.2f}".replace(".", ",")
        felder[1] = f'"{self.sh}"'
        felder[2] = '"EUR"'
        felder[6] = str(self.konto)
        felder[7] = str(self.gegenkonto)
        felder[9] = self.datum.strftime("%d%m")
        felder[10] = f'"{self.beleg}"'
        felder[13] = '"' + self.text.replace('"', '""') + '"'
        return ";".join(felder)


def buchungen(von, bis, teile=("rechnungen", "zahlungen", "kasse", "eingang")):
    """Alle Buchungen im Zeitraum. Gibt (liste, hinweise) zurück."""
    from einkauf.models import Eingangsrechnung
    from kasse import gutscheine
    from kasse.models import Kassenbewegung, Kassenvorgang, Tagesabschluss

    k = konten()
    liste, hinweise = [], []

    if "rechnungen" in teile:
        for b in (Beleg.objects.filter(typ__in=[Beleg.RECHNUNG, Beleg.GUTSCHRIFT], status=Beleg.ABGESCHLOSSEN,
                                       datum__range=(von, bis)).select_related("kunde").order_by("datum", "nummer")):
            sh = "S" if b.typ == Beleg.RECHNUNG else "H"
            name = b.kunde.name if b.kunde else "Barverkauf"
            gebucht = NULL
            for s in b.berechne_summen()["saetze"]:
                gebucht += s["netto"] + s["steuer"]
                liste.append(Buchung(s["netto"] + s["steuer"], sh, debitor(b.kunde, k), _satz_konto("erloes", s["satz"], k),
                                     b.datum, b.nummer, f"{b.nummer} {name}", "Ausgangsrechnung"))
            rest = runden(b.summe_brutto) - runden(gebucht)
            if rest and abs(rest) <= RUNDUNG_MAX:  # Cent-Rest aus der Summenbildung -> Rundungsdifferenz-Konto
                liste.append(Buchung(rest, sh, debitor(b.kunde, k), k["rundung"], b.datum, b.nummer,
                                     f"{b.nummer} Rundungsdifferenz", "Rundungsdifferenz"))

    if "zahlungen" in teile:
        geldkonto = {Zahlung.BAR: k["kasse"], Zahlung.UEBERWEISUNG: k["bank"], Zahlung.KARTE: k["geldtransit"],
                     Zahlung.LASTSCHRIFT: k["bank"]}
        for z in Zahlung.objects.filter(datum__range=(von, bis)).select_related("rechnung__kunde").order_by("datum"):
            if z.art not in geldkonto:
                hinweise.append(f"Zahlung {z.betrag} € zu {z.rechnung.nummer} ({z.get_art_display()}) nicht exportiert – bitte manuell buchen.")
                continue
            liste.append(Buchung(z.betrag, "S", geldkonto[z.art], debitor(z.rechnung.kunde, k), z.datum,
                                 z.rechnung.nummer, f"Zahlung {z.rechnung.nummer}", "Zahlungseingang"))

    if "kasse" in teile:
        for a in Tagesabschluss.objects.filter(ende__date__range=(von, bis)).select_related("kasse").order_by("ende"):
            tag, beleg = timezone.localtime(a.ende).date(), f"Z{a.kasse.pk}-{a.nummer}"
            summen, gutschein = defaultdict(lambda: NULL), defaultdict(lambda: NULL)
            for v in Kassenvorgang.objects.filter(abschluss=a, training=False).select_related("beleg"):
                saetze, kauf, einl = gutscheine.aufteilen(v.beleg)
                for s in saetze:
                    summen[(v.zahlart, s["satz"])] += s["netto"] + s["steuer"]
                gutschein[(v.zahlart, "kauf")] += kauf
                gutschein[(v.zahlart, "einl")] += einl
            for (zahlart, satz), betrag in sorted(summen.items(), key=lambda x: (x[0][0], -x[0][1])):
                if betrag:
                    geld = k["kasse"] if zahlart == Kassenvorgang.BAR else k["geldtransit"]
                    liste.append(Buchung(betrag, "S", geld, _satz_konto("erloes", satz, k), tag, beleg,
                                         f"Kasse {a.kasse.name} Z-{a.nummer} {satz.normalize():f}% {'bar' if zahlart == 'bar' else 'Karte'}", "Kasse"))
            for (zahlart, art), betrag in sorted(gutschein.items()):
                if not betrag:
                    continue
                geld = k["kasse"] if zahlart == Kassenvorgang.BAR else k["geldtransit"]
                if art == "kauf":  # Geld an Gutschein-Verbindlichkeit (Mehrzweck-Gutschein: keine USt)
                    liste.append(Buchung(abs(betrag), "S" if betrag > 0 else "H", geld, k["gutschein"], tag, beleg,
                                         f"Kasse {a.kasse.name} Z-{a.nummer} Gutscheinverkauf", "Kasse"))
                else:  # eingelöst: Verbindlichkeit an Geld (die Ware steht mit USt in den Erlösen)
                    liste.append(Buchung(abs(betrag), "S" if betrag < 0 else "H", k["gutschein"], geld, tag, beleg,
                                         f"Kasse {a.kasse.name} Z-{a.nummer} Gutschein eingelöst", "Kasse"))
            for bew in Kassenbewegung.objects.filter(abschluss=a):
                liste.append(Buchung(bew.betrag, "S" if bew.art == Kassenbewegung.EINLAGE else "H", k["kasse"],
                                     k["geldtransit"], timezone.localtime(bew.zeit).date(), beleg,
                                     f"{bew.get_art_display()}: {bew.grund}", "Kasse"))
            if a.differenz:
                gegen = k["ertrag_sonst"] if a.differenz > 0 else k["aufwand_sonst"]
                liste.append(Buchung(a.differenz, "S", k["kasse"], gegen, tag, beleg,
                                     f"Kassendifferenz Z-{a.nummer}", "Kasse"))

    if "eingang" in teile:
        for r in (Eingangsrechnung.objects.filter(status__in=[Eingangsrechnung.GEPRUEFT, Eingangsrechnung.BEZAHLT],
                                                   datum__range=(von, bis)).select_related("lieferant").order_by("datum")):
            if r.lieferant is None or r.brutto is None:
                hinweise.append(f"Eingangsrechnung {r.rechnungsnummer} ohne Lieferant oder Betrag – nicht exportiert.")
                continue
            sh = "S" if r.gutschrift else "H"
            for satz, brutto in eingang_je_satz(r).items():
                gegen = k["rundung"] if satz == "rundung" else _satz_konto("wareneingang", satz, k)
                liste.append(Buchung(brutto, sh, kreditor(r.lieferant), gegen, r.datum,
                                     r.rechnungsnummer, f"{r.rechnungsnummer} {r.lieferant.name}", "Eingangsrechnung"))
    return [b for b in liste if b.betrag > 0], hinweise  # DATEV: Umsatz darf nicht 0,00 sein


def eingang_je_satz(r):
    """Bruttobetrag einer Eingangsrechnung je Steuersatz; Rundungsrest auf den größten Posten."""
    netto_je_satz = defaultdict(lambda: NULL)
    for p in r.positionen:
        if p.get("gesamt_netto") not in (None, ""):
            netto_je_satz[Decimal(str(p.get("steuersatz") or "19"))] += Decimal(str(p["gesamt_netto"]))
    if not netto_je_satz or (r.netto is not None and abs(sum(netto_je_satz.values()) - r.netto) > Decimal("0.05")):
        satz = Decimal("19")
        if r.netto and r.steuer is not None:
            satz = Decimal("7") if abs(r.steuer / r.netto * 100 - 7) < 1 else Decimal("0") if not r.steuer else Decimal("19")
        return {satz: r.brutto}
    ergebnis = {s: brutto(n, s) for s, n in netto_je_satz.items()}
    rest = r.brutto - sum(ergebnis.values())
    if rest and abs(rest) <= RUNDUNG_MAX:
        ergebnis["rundung"] = rest  # Cent-Rest aus der Lieferantenrechnung -> Rundungsdifferenz-Konto
    return ergebnis


def pruefe_zeitraum(von, bis, firma):
    fehler = []
    if not (firma.datev_beraternummer.isdigit() and 1001 <= int(firma.datev_beraternummer) <= 9999999):
        fehler.append("DATEV-Beraternummer fehlt oder ist ungültig (Firmendaten).")
    if not (firma.datev_mandantennummer.isdigit() and 1 <= int(firma.datev_mandantennummer) <= 99999):
        fehler.append("DATEV-Mandantennummer fehlt oder ist ungültig (Firmendaten).")
    if bis < von:
        fehler.append("„Bis“ liegt vor „von“.")
    elif wj_beginn(von, firma.datev_wj_beginn_monat) != wj_beginn(bis, firma.datev_wj_beginn_monat):
        fehler.append("Der Zeitraum muss innerhalb eines Wirtschaftsjahres liegen.")
    return fehler


def stapel(von, bis, benutzer_kuerzel="", teile=None):
    """Erzeugt die Datei (Bytes, Windows-1252). Gibt (daten, dateiname, buchungsliste, hinweise) zurück."""
    firma = Firma.laden()
    fehler = pruefe_zeitraum(von, bis, firma)
    if fehler:
        raise DatevFehler(" ".join(fehler))
    liste, hinweise = buchungen(von, bis, teile or ("rechnungen", "zahlungen", "kasse", "eingang"))
    if len(liste) > 99999:
        raise DatevFehler("Mehr als 99.999 Buchungen – bitte einen kürzeren Zeitraum wählen.")
    jetzt = timezone.localtime()
    kuerzel = re.sub(r"[^A-Z]", "", benutzer_kuerzel.upper())[:2]
    bezeichnung = re.sub(r"[^\w./ -]", "", f"Autivo {von:%m/%Y}")[:30]
    kopf = [
        '"EXTF"', "700", "21", '"Buchungsstapel"', "13", jetzt.strftime("%Y%m%d%H%M%S") + f"{jetzt.microsecond // 1000:03d}",
        "", '"RE"', '"Autivo"', '""', firma.datev_beraternummer, firma.datev_mandantennummer,
        wj_beginn(von, firma.datev_wj_beginn_monat).strftime("%Y%m%d"), str(SACHKONTENLAENGE),
        von.strftime("%Y%m%d"), bis.strftime("%Y%m%d"), f'"{bezeichnung}"', f'"{kuerzel}"', "1", "0", "0", '"EUR"',
        "", '""', "", "", f'"{firma.datev_kontenrahmen}"', "", "", '""', '""',
    ]
    assert len(kopf) == 31
    zeilen = [";".join(kopf), ";".join(SPALTEN)] + [b.zeile() for b in liste]
    daten = ("\r\n".join(zeilen) + "\r\n").encode("cp1252", errors="replace")
    dateiname = f"EXTF_Buchungsstapel_{von:%Y%m%d}_{bis:%Y%m%d}.csv"
    return daten, dateiname, liste, hinweise


def belege_zip(von, bis, benutzer_kuerzel="", teile=None):
    """Buchungsstapel + Belege in einer ZIP-Datei: Ausgangsrechnungen/Gutschriften als PDF (+ XRechnung-XML, wenn
    möglich) und Eingangsrechnungen im Original. Dateiname = Belegfeld 1, damit der Steuerberater zuordnen kann.
    -> (daten, dateiname, buchungsliste, hinweise)"""
    import io
    import zipfile

    from belege import erechnung, versand
    from einkauf.models import Eingangsrechnung

    from . import pdf as kern_pdf

    daten, csv_name, liste, hinweise = stapel(von, bis, benutzer_kuerzel, teile)
    teile = teile or ("rechnungen", "zahlungen", "kasse", "eingang")
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(csv_name, daten)
        if "rechnungen" in teile:
            for b in Beleg.objects.filter(typ__in=[Beleg.RECHNUNG, Beleg.GUTSCHRIFT], status=Beleg.ABGESCHLOSSEN,
                                          datum__range=(von, bis)).select_related("kunde"):
                name = belegfeld(b.nummer)
                if kern_pdf.verfuegbar():
                    try:
                        pdf, _ = versand.pdf_erzeugen(b, einbetten=False)
                        z.writestr(f"Belege/Ausgang/{name}.pdf", pdf)
                    except Exception as e:  # ein kaputter Beleg darf den Export nicht verhindern
                        hinweise.append(f"PDF zu {b.nummer} fehlt ({e}).")
                if versand.ist_e_rechnung_moeglich(b):
                    z.writestr(f"Belege/Ausgang/{name}.xml", erechnung.xrechnung(b))
            if not kern_pdf.verfuegbar():
                hinweise.append("PDF-Erzeugung ist auf diesem Rechner nicht verfügbar – nur XML-Rechnungen im Paket.")
        if "eingang" in teile:
            for r in Eingangsrechnung.objects.filter(status__in=[Eingangsrechnung.GEPRUEFT, Eingangsrechnung.BEZAHLT],
                                                     datum__range=(von, bis)):
                if not r.datei:
                    continue
                endung = (r.datei.name.rsplit(".", 1)[-1] if "." in r.datei.name else "pdf").lower()
                try:
                    with r.datei.open("rb") as f:
                        z.writestr(f"Belege/Eingang/{belegfeld(r.rechnungsnummer) or r.pk}_{r.pk}.{endung}", f.read())
                except OSError:
                    hinweise.append(f"Originaldatei zu Eingangsrechnung {r.rechnungsnummer} nicht gefunden.")
    return puffer.getvalue(), csv_name.replace(".csv", "_mit_Belegen.zip"), liste, hinweise
