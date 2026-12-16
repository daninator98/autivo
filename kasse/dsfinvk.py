"""DSFinV-K-Export (Digitale Schnittstelle der Finanzverwaltung für Kassensysteme).

VORABVERSION: Dateien und Spalten orientieren sich an der DSFinV-K 2.x (Einzelaufzeichnungs-,
Stamm- und Kassenabschlussmodul). Vor dem Echtbetrieb mit der offiziellen Beschreibung und
einer Prüfsoftware (bzw. dem Steuerberater) abgleichen. Die vom BMF bereitgestellte index.xml
gehört zusätzlich in das Exportverzeichnis.

Format: UTF-8, Trennzeichen Semikolon, Dezimalpunkt, Texte in Anführungszeichen.
"""
import csv
import io
import zipfile
from collections import defaultdict
from decimal import Decimal

from kern.models import Firma

from .models import Kassenbewegung, Kassenvorgang

UST_SCHLUESSEL = {Decimal("19.00"): 1, Decimal("7.00"): 2, Decimal("10.70"): 3, Decimal("5.50"): 4, Decimal("0.00"): 5}
UST_BESCHR = {1: "Regelsteuersatz", 2: "Ermäßigter Steuersatz", 3: "Durchschnittsatz § 24 Abs. 1 Nr. 3 UStG",
              4: "Durchschnittsatz § 24 Abs. 1 Nr. 1 UStG", 5: "Nicht Steuerbar"}

DATEIEN = {
    "cashpointclosing.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "Z_BUCHUNGSTAG", "TAXONOMIE_VERSION", "Z_START_ID",
                             "Z_ENDE_ID", "NAME", "STRASSE", "PLZ", "ORT", "LAND", "STNR", "USTID", "Z_SE_ZAHLUNGEN",
                             "Z_SE_BARZAHLUNGEN"],
    "location.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "LOC_NAME", "LOC_STRASSE", "LOC_PLZ", "LOC_ORT", "LOC_LAND", "LOC_USTID"],
    "cashregister.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "KASSE_BRAND", "KASSE_MODELL", "KASSE_SERIENNR",
                         "KASSE_SW_BRAND", "KASSE_SW_VERSION", "KASSE_BASISWAEH_CODE", "KEINE_UST_ZUORDNUNG"],
    "tse.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "TSE_ID", "TSE_SERIAL", "TSE_SIG_ALGO", "TSE_ZEITFORMAT",
                "TSE_PD_ENCODING", "TSE_PUBLIC_KEY", "TSE_ZERTIFIKAT_I", "TSE_ZERTIFIKAT_II"],
    "vat.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "UST_SCHLUESSEL", "UST_SATZ", "UST_BESCHR"],
    "businesscases.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "GV_TYP", "GV_NAME", "AGENTUR_ID", "UST_SCHLUESSEL",
                          "Z_UMS_BRUTTO", "Z_UMS_NETTO", "Z_UST"],
    "payment.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "ZAHLART_TYP", "ZAHLART_NAME", "Z_ZAHLART_BETRAG"],
    "cash_per_currency.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "ZAHLART_WAEH", "ZAHLART_BETRAG_WAEH"],
    "transactions.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "BON_ID", "BON_NR", "BON_TYP", "BON_NAME", "TERMINAL_ID",
                         "BON_STORNO", "BON_START", "BON_ENDE", "BEDIENER_ID", "BEDIENER_NAME", "UMS_BRUTTO",
                         "KUNDE_NAME", "KUNDE_ID", "KUNDE_TYP", "KUNDE_STRASSE", "KUNDE_PLZ", "KUNDE_ORT",
                         "KUNDE_LAND", "KUNDE_USTID", "BON_NOTIZ"],
    "transactions_vat.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "BON_ID", "UST_SCHLUESSEL", "BON_BRUTTO", "BON_NETTO", "BON_UST"],
    "datapayment.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "BON_ID", "ZAHLART_TYP", "ZAHLART_NAME", "ZAHLWAEH_CODE",
                        "ZAHLWAEH_BETRAG", "BASISWAEH_BETRAG"],
    "transactions_tse.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "BON_ID", "TSE_ID", "TSE_TANR", "TSE_TA_START",
                             "TSE_TA_ENDE", "TSE_TA_VORGANGSART", "TSE_TA_SIGZ", "TSE_TA_SIG", "TSE_TA_FEHLER"],
    "lines.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "BON_ID", "POS_ZEILE", "GUTSCHEIN_NR", "ARTIKELTEXT",
                  "POS_TERMINAL_ID", "GV_TYP", "GV_NAME", "INHAUS", "P_STORNO", "AGENTUR_ID", "ART_NR", "GTIN",
                  "WARENGR_ID", "WARENGR", "MENGE", "FAKTOR", "EINHEIT", "STK_BR"],
    "lines_vat.csv": ["Z_KASSE_ID", "Z_ERSTELLUNG", "Z_NR", "BON_ID", "POS_ZEILE", "UST_SCHLUESSEL", "POS_BRUTTO",
                      "POS_NETTO", "POS_UST"],
}


def gv_typ(p):
    """Geschäftsvorfall-Typ einer Bonzeile."""
    from belege.models import Position

    if p.ist_pfand and p.zusatz == Position.GS_KAUF:
        return "MehrzweckgutscheinKauf"
    if p.ist_pfand and p.zusatz == Position.GS_EINL:
        return "MehrzweckgutscheinEinloesung"
    if p.ist_pfand and p.zusatz in ("", "pfand"):
        return "Pfand"
    return "Umsatz"


def _d(x, stellen=2):
    return f"{Decimal(x):.{stellen}f}"


def _zeit(z):
    return z.strftime("%Y-%m-%dT%H:%M:%S") if z else ""


def export_zip(abschluesse):
    zeilen = defaultdict(list)
    firma = Firma.laden()
    for a in abschluesse:
        _abschluss(a, firma, zeilen)
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        for datei, spalten in DATEIEN.items():
            text = io.StringIO()
            w = csv.writer(text, delimiter=";", quoting=csv.QUOTE_NONNUMERIC, lineterminator="\r\n")
            w.writerow(spalten)
            for zeile in zeilen[datei]:
                w.writerow(zeile)
            z.writestr(datei, text.getvalue().encode("utf-8"))
        z.writestr("LIESMICH.txt", (
            "DSFinV-K-Export aus Autivo (Vorabversion).\r\n"
            "Bitte die offizielle index.xml des BMF in dieses Verzeichnis legen und den Export vor dem Echtbetrieb\r\n"
            "mit einer Prüfsoftware bzw. dem Steuerberater validieren.\r\n"
            + ("ACHTUNG: Daten stammen aus der TSE-SIMULATION und sind nicht gültig.\r\n"
               if any(a.kasse.ist_simulation for a in abschluesse) else "")
        ).encode("utf-8"))
    return puffer.getvalue()


def _abschluss(a, firma, zeilen):
    k = a.kasse
    kopf = [k.seriennummer, _zeit(a.ende), a.nummer]
    vorgaenge = list(Kassenvorgang.objects.filter(abschluss=a).select_related("beleg", "tse", "kassierer")
                     .order_by("beleg__abgeschlossen_am"))
    bewegungen = list(Kassenbewegung.objects.filter(abschluss=a).select_related("tse", "benutzer").order_by("zeit"))
    bon_ids = [v.beleg.pk for v in vorgaenge] + [f"T{b.pk}" for b in bewegungen]

    zeilen["cashpointclosing.csv"].append(kopf + [
        a.ende.date().isoformat(), "2", str(bon_ids[0]) if bon_ids else "", str(bon_ids[-1]) if bon_ids else "",
        firma.name, firma.strasse, firma.plz, firma.ort, "DEU", firma.steuernummer, firma.ust_id,
        _d(a.umsatz_brutto + a.einlagen - a.entnahmen), _d(a.umsatz_bar + a.einlagen - a.entnahmen),
    ])
    zeilen["location.csv"].append(kopf + [firma.name, firma.strasse, firma.plz, firma.ort, "DEU", firma.ust_id])
    zeilen["cashregister.csv"].append(kopf + ["Autivo", "PC-Kasse", k.seriennummer, "Autivo", "2", "EUR", 0])
    tse_daten = next((v.tse for v in vorgaenge if v.tse and v.tse.signatur), None)
    zeilen["tse.csv"].append(kopf + [
        1, k.tse_seriennummer, getattr(tse_daten, "signatur_algorithmus", ""), getattr(tse_daten, "zeitformat", ""),
        "UTF-8", getattr(tse_daten, "public_key", ""), "", "",
    ])
    for satz, nr in UST_SCHLUESSEL.items():
        zeilen["vat.csv"].append(kopf + [nr, _d(satz), UST_BESCHR[nr]])

    # Geschäftsvorfälle je Steuersatz (Umsatz und Pfand getrennt)
    gv = defaultdict(lambda: [Decimal(0), Decimal(0), Decimal(0)])
    for v in vorgaenge:
        if v.training:
            _bon(v, kopf, zeilen, training=True)
            continue
        _bon(v, kopf, zeilen)
        for p in v.beleg.positionen.all():
            netto = p.gesamt_netto
            steuer = (netto * p.steuersatz / 100).quantize(Decimal("0.01"))
            key = (gv_typ(p), UST_SCHLUESSEL.get(p.steuersatz, 1))
            gv[key][0] += netto + steuer
            gv[key][1] += netto
            gv[key][2] += steuer
    for (typ, nr), (brutto, netto, ust) in sorted(gv.items()):
        zeilen["businesscases.csv"].append(kopf + [typ, "", 0, nr, _d(brutto), _d(netto), _d(ust)])
    for b in bewegungen:
        typ = "Einzahlung" if b.art == Kassenbewegung.EINLAGE else "Auszahlung"
        zeilen["businesscases.csv"].append(kopf + [typ, b.grund, 0, 5, _d(b.wirkung), _d(b.wirkung), "0.00"])
        _transfer(b, kopf, zeilen)

    zeilen["payment.csv"].append(kopf + ["Bar", "Bar", _d(a.umsatz_bar + a.einlagen - a.entnahmen)])
    if a.umsatz_karte:
        zeilen["payment.csv"].append(kopf + ["Unbar", "Karte", _d(a.umsatz_karte)])
    zeilen["cash_per_currency.csv"].append(kopf + ["EUR", _d(a.umsatz_bar + a.einlagen - a.entnahmen)])


def _bon(v, kopf, zeilen, training=False):
    b = v.beleg
    bon_typ = "AVTraining" if training else "Beleg"
    summen = b.berechne_summen()
    bediener = (v.kassierer.get_full_name() or v.kassierer.username) if v.kassierer else ""
    zeilen["transactions.csv"].append(kopf + [
        b.pk, b.nummer, bon_typ, "", "", 1 if v.storno_von_id else 0, _zeit(v.tse.start if v.tse else b.erstellt_am),
        _zeit(v.tse.ende if v.tse else b.abgeschlossen_am), v.kassierer_id or "", bediener, _d(summen["brutto"]),
        "", "", "", "", "", "", "", "", b.bemerkung,
    ])
    for s in summen["saetze"]:
        zeilen["transactions_vat.csv"].append(kopf + [
            b.pk, UST_SCHLUESSEL.get(s["satz"], 1), _d(s["netto"] + s["steuer"]), _d(s["netto"]), _d(s["steuer"]),
        ])
    if v.zahlart:
        art_typ = "Bar" if v.zahlart == Kassenvorgang.BAR else "Unbar"
        zeilen["datapayment.csv"].append(kopf + [b.pk, art_typ, v.get_zahlart_display(), "EUR", _d(summen["brutto"]), _d(summen["brutto"])])
    _tse_zeile(b.pk, v.tse, kopf, zeilen)
    for p in b.positionen.all():
        netto = p.gesamt_netto
        steuer = (netto * p.steuersatz / 100).quantize(Decimal("0.01"))
        zeilen["lines.csv"].append(kopf + [
            b.pk, p.pos, p.artikelnummer if gv_typ(p).startswith("Mehrzweck") else "", p.bezeichnung, "", gv_typ(p), "", 0,
            1 if v.storno_von_id else 0, 0, p.artikelnummer, p.artikel.ean if p.artikel else "",
            "", p.artikel.warengruppe if p.artikel else "", _d(p.menge, 3), "1", p.einheit,
            _d((p.einzelpreis_netto * (1 + p.steuersatz / 100)).quantize(Decimal("0.01")), 5),
        ])
        zeilen["lines_vat.csv"].append(kopf + [
            b.pk, p.pos, UST_SCHLUESSEL.get(p.steuersatz, 1), _d(netto + steuer, 5), _d(netto, 5), _d(steuer, 5),
        ])


def _transfer(bew, kopf, zeilen):
    bon_id = f"T{bew.pk}"
    zeilen["transactions.csv"].append(kopf + [
        bon_id, bon_id, "AVTransfer", bew.get_art_display(), "", 0, _zeit(bew.tse.start if bew.tse else bew.zeit),
        _zeit(bew.tse.ende if bew.tse else bew.zeit), bew.benutzer_id or "", bew.benutzer.username if bew.benutzer else "",
        _d(bew.wirkung), "", "", "", "", "", "", "", "", bew.grund,
    ])
    zeilen["datapayment.csv"].append(kopf + [bon_id, "Bar", "Bar", "EUR", _d(bew.wirkung), _d(bew.wirkung)])
    _tse_zeile(bon_id, bew.tse, kopf, zeilen)


def _tse_zeile(bon_id, t, kopf, zeilen):
    if t is None:
        return
    zeilen["transactions_tse.csv"].append(kopf + [
        bon_id, 1, t.transaktionsnummer or "", _zeit(t.start), _zeit(t.ende), t.vorgangsart,
        t.signaturzaehler or "", t.signatur, t.fehler if t.status == "ausfall" else "",
    ])
