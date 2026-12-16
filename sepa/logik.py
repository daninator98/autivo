"""SEPA-Basislastschrift (CORE): Auswahl, Bankdatei pain.008.001.08, Buchung der Einzüge.

Die Datei wird im Online-Banking hochgeladen („SEPA-Sammellastschrift einreichen“). Vor dem ersten
Einsatz mit der Hausbank klären: Freischaltung für Lastschriften, unterstütztes Format (pain.008.001.08).
"""
import re
import uuid
from datetime import date, timedelta
from decimal import Decimal
from xml.etree import ElementTree as ET

from django.db import transaction
from django.utils import timezone

from belege.models import Beleg, Zahlung
from kern.models import Firma

from .models import Lastschriftlauf, LastschriftPosten, aktives_mandat, pruefe_glaeubiger_id, pruefe_iban

NS = "urn:iso:std:iso:20022:tech:xsd:pain.008.001.08"
NULL = Decimal("0")


class SepaFehler(Exception):
    pass


# --- Bankarbeitstage (TARGET2-Kalender) ------------------------------------------------

def _ostersonntag(jahr):
    a, b, c = jahr % 19, jahr // 100, jahr % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    monat = (h + l - 7 * m + 114) // 31
    tag = ((h + l - 7 * m + 114) % 31) + 1
    return date(jahr, monat, tag)


def ist_bankarbeitstag(tag):
    if tag.weekday() >= 5:
        return False
    ostern = _ostersonntag(tag.year)
    feiertage = {date(tag.year, 1, 1), ostern - timedelta(days=2), ostern + timedelta(days=1), date(tag.year, 5, 1),
                 date(tag.year, 12, 25), date(tag.year, 12, 26)}
    return tag not in feiertage


def fruehestes_einzugsdatum(heute=None):
    """CORE: Einreichung spätestens einen Bankarbeitstag vor Fälligkeit -> frühestens der übernächste Bankarbeitstag."""
    tag, gezaehlt = heute or timezone.localdate(), 0
    while gezaehlt < 2:
        tag += timedelta(days=1)
        if ist_bankarbeitstag(tag):
            gezaehlt += 1
    return tag


# --- Auswahl ---------------------------------------------------------------------------

def bereits_im_einzug(rechnung):
    return LastschriftPosten.objects.filter(rechnung=rechnung).exclude(ergebnis=LastschriftPosten.RUECKLASTSCHRIFT).exists()


def kandidaten():
    """Offene Rechnungen von Kunden mit aktivem Mandat, die noch nicht im Einzug sind."""
    ergebnis = []
    qs = (Beleg.objects.filter(typ=Beleg.RECHNUNG, status=Beleg.ABGESCHLOSSEN, kunde__sepa_mandate__aktiv=True)
          .filter(zahlungsart__in=["", "lastschrift"])  # bar/Karte/Überweisung ausdrücklich gewählt -> nicht einziehen
          .select_related("kunde").distinct().order_by("faellig_am"))
    for r in qs:
        offen = r.offen
        if offen > 0 and not bereits_im_einzug(r):
            ergebnis.append({"rechnung": r, "offen": offen, "mandat": aktives_mandat(r.kunde)})
    return ergebnis


# --- Bankdatei -------------------------------------------------------------------------

UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss", "&": "+"})


def sepa_text(text, laenge):
    """Nur der SEPA-Basiszeichensatz ist überall sicher: Umlaute umschreiben, Rest entfernen."""
    text = (text or "").translate(UMLAUTE)
    return re.sub(r"[^A-Za-z0-9/\-?:().,'+ ]", "", text).strip()[:laenge]


def _el(eltern, name, text=None, **attr):
    e = ET.SubElement(eltern, f"{{{NS}}}{name}", attr)
    if text is not None:
        e.text = str(text)
    return e


def _institut(eltern, name, bic):
    fin = _el(_el(eltern, name), "FinInstnId")
    if bic:
        _el(fin, "BICFI", bic)
    else:
        _el(_el(fin, "Othr"), "Id", "NOTPROVIDED")


def verwendungszweck(rechnungen):
    """Ein Einzug kann mehrere Rechnungen enthalten – alle Nummern in den Verwendungszweck (max. 140 Zeichen)."""
    r0 = rechnungen[0]
    if len(rechnungen) == 1:
        return sepa_text(f"Rechnung {r0.nummer} vom {r0.datum:%d.%m.%Y} Kd {r0.kunde.kundennummer}", 140)
    text = f"Kd {r0.kunde.kundennummer} Rechnungen " + ", ".join(r.nummer for r in rechnungen)
    if len(sepa_text(text, 999)) > 140:
        text = f"Kd {r0.kunde.kundennummer} {len(rechnungen)} Rechnungen " + ", ".join(r.nummer for r in rechnungen)
        text = sepa_text(text, 132).rsplit(",", 1)[0] + " u.a."
    return sepa_text(text, 140)


def transaktionen(posten):
    """Posten (je Rechnung) -> Einzüge (je End-to-End-ID), Reihenfolge bleibt erhalten."""
    einzuege = {}
    for p in posten:
        t = einzuege.setdefault(p["e2e"], {"e2e": p["e2e"], "mandat": p["mandat"], "sequenz": p["sequenz"],
                                           "betrag": NULL, "rechnungen": []})
        t["betrag"] += p["betrag"]
        t["rechnungen"].append(p["rechnung"])
    return list(einzuege.values())


def bankdatei(lauf_id, faellig, posten, firma):
    """pain.008.001.08 – ein Zahlungsblock (PmtInf) je Lastschriftart (CORE/B2B) und Sequenz (FRST/RCUR)."""
    einzuege = transaktionen(posten)
    summe = sum((t["betrag"] for t in einzuege), NULL)
    ET.register_namespace("", NS)
    doc = ET.Element(f"{{{NS}}}Document")
    init = _el(doc, "CstmrDrctDbtInitn")
    kopf = _el(init, "GrpHdr")
    _el(kopf, "MsgId", lauf_id)
    _el(kopf, "CreDtTm", timezone.localtime().strftime("%Y-%m-%dT%H:%M:%S"))
    _el(kopf, "NbOfTxs", len(einzuege))
    _el(kopf, "CtrlSum", f"{summe:.2f}")
    _el(_el(kopf, "InitgPty"), "Nm", sepa_text(firma.name, 70))

    gruppen = {}
    for t in einzuege:
        gruppen.setdefault((t["mandat"].art, t["sequenz"]), []).append(t)
    for nr, ((art, sequenz), liste) in enumerate(sorted(gruppen.items()), start=1):
        gsumme = sum((t["betrag"] for t in liste), NULL)
        pi = _el(init, "PmtInf")
        _el(pi, "PmtInfId", f"{lauf_id}-{nr}"[:35])
        _el(pi, "PmtMtd", "DD")
        _el(pi, "NbOfTxs", len(liste))
        _el(pi, "CtrlSum", f"{gsumme:.2f}")
        typ = _el(pi, "PmtTpInf")
        _el(_el(typ, "SvcLvl"), "Cd", "SEPA")
        _el(_el(typ, "LclInstrm"), "Cd", art)
        _el(typ, "SeqTp", sequenz)
        _el(pi, "ReqdColltnDt", faellig.isoformat())
        _el(_el(pi, "Cdtr"), "Nm", sepa_text(firma.name, 70))
        _el(_el(_el(pi, "CdtrAcct"), "Id"), "IBAN", re.sub(r"\s", "", firma.iban.upper()))
        _institut(pi, "CdtrAgt", firma.bic.strip().upper())
        _el(pi, "ChrgBr", "SLEV")
        sch = _el(_el(_el(_el(pi, "CdtrSchmeId"), "Id"), "PrvtId"), "Othr")
        _el(sch, "Id", re.sub(r"\s", "", firma.sepa_glaeubiger_id.upper()))
        _el(_el(sch, "SchmeNm"), "Prtry", "SEPA")
        for t in liste:
            m = t["mandat"]
            tx = _el(pi, "DrctDbtTxInf")
            _el(_el(tx, "PmtId"), "EndToEndId", t["e2e"])
            _el(tx, "InstdAmt", f"{t['betrag']:.2f}", Ccy="EUR")
            mi = _el(_el(tx, "DrctDbtTx"), "MndtRltdInf")
            _el(mi, "MndtId", m.referenz)
            _el(mi, "DtOfSgntr", m.unterschrieben_am.isoformat())
            _institut(tx, "DbtrAgt", m.bic)
            _el(_el(tx, "Dbtr"), "Nm", sepa_text(m.kontoinhaber, 70))
            _el(_el(_el(tx, "DbtrAcct"), "Id"), "IBAN", m.iban)
            _el(_el(tx, "RmtInf"), "Ustrd", verwendungszweck(t["rechnungen"]))
    ET.indent(doc)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(doc, encoding="unicode")


def pruefe_firma(firma):
    fehler = []
    if not firma.name:
        fehler.append("Firmenname fehlt.")
    try:
        pruefe_iban(firma.iban)
    except Exception:
        fehler.append("Firmen-IBAN fehlt oder ist ungültig (Firmendaten).")
    try:
        pruefe_glaeubiger_id(firma.sepa_glaeubiger_id)
    except Exception:
        fehler.append("SEPA-Gläubiger-ID fehlt oder ist ungültig (Firmendaten).")
    return fehler


@transaction.atomic
def lauf_erstellen(rechnungen, faellig, benutzer, zusammenfassen=False, vorab_senden=True):
    """Einzelrechnungen, Sammelrechnungen oder beides. zusammenfassen=True: alle Rechnungen eines Mandats werden
    ein Einzug (eine Abbuchung auf dem Kontoauszug des Kunden, alle Rechnungsnummern im Verwendungszweck)."""
    firma = Firma.laden()
    fehler = pruefe_firma(firma)
    if fehler:
        raise SepaFehler(" ".join(fehler))
    if faellig < fruehestes_einzugsdatum():
        raise SepaFehler(f"Einzugsdatum zu früh – frühestens {fruehestes_einzugsdatum():%d.%m.%Y}.")
    if not ist_bankarbeitstag(faellig):
        raise SepaFehler("Das Einzugsdatum muss ein Bankarbeitstag sein.")
    lauf_id = f"AUTIVO-{timezone.localtime():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:6].upper()}"
    posten, e2e_je_mandat = [], {}
    for r in sorted(rechnungen, key=lambda b: (b.kunde_id or 0, b.datum or faellig, b.nummer)):
        m = aktives_mandat(r.kunde)
        if m is None or r.offen <= 0 or bereits_im_einzug(r) or r.zahlungsart not in ("", "lastschrift"):
            continue
        if zusammenfassen:
            e2e = e2e_je_mandat.setdefault(m.pk, sepa_text(f"KD{r.kunde.kundennummer}-{uuid.uuid4().hex[:10]}", 35))
        else:
            e2e = sepa_text(f"{r.nummer}-{uuid.uuid4().hex[:8]}", 35)
        posten.append({"rechnung": r, "mandat": m, "betrag": r.offen, "e2e": e2e, "sequenz": m.sequenz})
    if not posten:
        raise SepaFehler("Keine einziehbaren Rechnungen ausgewählt.")
    lauf = Lastschriftlauf.objects.create(
        nachricht_id=lauf_id, faellig=faellig, anzahl=len(transaktionen(posten)),
        summe=sum((p["betrag"] for p in posten), NULL), zusammengefasst=zusammenfassen,
        xml=bankdatei(lauf_id, faellig, posten, firma), benutzer=benutzer,
    )
    for p in posten:
        LastschriftPosten.objects.create(lauf=lauf, rechnung=p["rechnung"], mandat=p["mandat"], betrag=p["betrag"],
                                         end_to_end_id=p["e2e"], sequenz=p["sequenz"])
    if vorab_senden:
        vorabankuendigung(lauf)
    return lauf


def vorab_frist_ok(faellig, heute=None):
    """Liegt das Einzugsdatum mindestens die vereinbarte Frist (Firmendaten) in der Zukunft?"""
    tage = Firma.laden().sepa_vorab_tage
    return faellig >= (heute or timezone.localdate()) + timedelta(days=tage)


def vorabankuendigung(lauf):
    """Pre-Notification je Einzug über den Kontaktkanal des Kunden (Warteschlange der Benachrichtigungen).
    Die Rechnung selbst enthält die Ankündigung ebenfalls (Einzugstag, Mandatsreferenz, Gläubiger-ID)."""
    from kern.templatetags.autivo import euro
    from werkstatt import nachrichten

    firma = Firma.laden()
    ergebnis = []
    posten = list(lauf.posten.select_related("rechnung__kunde", "mandat"))
    for t in transaktionen([{"e2e": p.end_to_end_id, "mandat": p.mandat, "sequenz": p.sequenz, "betrag": p.betrag,
                             "rechnung": p.rechnung} for p in posten]):
        kunde = t["rechnungen"][0].kunde
        nummern = ", ".join(r.nummer for r in t["rechnungen"])
        details = (f"Wir ziehen am {lauf.faellig:%d.%m.%Y} den Betrag von {euro(t['betrag'])} per SEPA-Lastschrift von "
                   f"Ihrem Konto {t['mandat'].iban_kurz} ein ({'Rechnung' if len(t['rechnungen']) == 1 else 'Rechnungen'} "
                   f"{nummern}). Mandatsreferenz: {t['mandat'].referenz} · Gläubiger-ID: {firma.sepa_glaeubiger_id}.")
        ergebnis.append(nachrichten.einreihen(kunde, "sepa_vorab", details=details,
                                              schluessel=f"sepa-{lauf.nachricht_id}-{t['e2e']}"[:120]))
    return ergebnis


@transaction.atomic
def als_eingezogen_buchen(lauf, benutzer):
    """Nach Gutschrift auf dem Bankkonto: Zahlungen zu allen offenen Posten buchen."""
    anzahl = 0
    for p in lauf.posten.filter(ergebnis=LastschriftPosten.OFFEN).select_related("rechnung"):
        Zahlung.objects.create(rechnung=p.rechnung, datum=lauf.faellig, betrag=p.betrag, art=Zahlung.LASTSCHRIFT,
                               notiz=f"SEPA {lauf.nachricht_id}", erfasst_von=benutzer)
        p.ergebnis = LastschriftPosten.EINGEZOGEN
        p.save(update_fields=["ergebnis"])
        anzahl += 1
    lauf.status = Lastschriftlauf.EINGEZOGEN
    lauf.save(update_fields=["status"])
    return anzahl


@transaction.atomic
def ruecklastschrift(posten, benutzer, gebuehr=NULL):
    """Die Bank hat die Lastschrift zurückgegeben: Zahlung stornieren, Rechnung wieder offen.
    Bei einem zusammengefassten Einzug kommen alle Rechnungen dieses Einzugs zurück. -> Anzahl Rechnungen"""
    gruppe = LastschriftPosten.objects.filter(lauf=posten.lauf, end_to_end_id=posten.end_to_end_id).exclude(
        ergebnis=LastschriftPosten.RUECKLASTSCHRIFT).select_related("rechnung")
    anzahl = 0
    for p in gruppe:
        if p.ergebnis == LastschriftPosten.EINGEZOGEN:
            Zahlung.objects.create(rechnung=p.rechnung, datum=timezone.localdate(), betrag=-p.betrag,
                                   art=Zahlung.LASTSCHRIFT, notiz=f"Rücklastschrift {p.end_to_end_id}", erfasst_von=benutzer)
        p.ergebnis = LastschriftPosten.RUECKLASTSCHRIFT
        p.save(update_fields=["ergebnis"])
        anzahl += 1
    posten.refresh_from_db()
    return anzahl
