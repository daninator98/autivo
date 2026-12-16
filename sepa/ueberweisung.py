"""Sammelüberweisung pain.001.001.09 (DK-Format): geprüfte Lieferantenrechnungen und Erstattungen an Kunden.

Lieferanten: je Lieferant eine Überweisung über alle zur Zahlung freigegebenen Rechnungen minus seiner Gutschriften.
Kunden: Rechnungen mit Guthaben (offen < 0, z. B. Gutschrift nach Zahlung) werden erstattet.
Gebucht wird erst mit „Ausgeführt“: Lieferantenrechnungen -> bezahlt, Kundenrechnungen -> negative Zahlung (Erstattung).
"""
import re
import uuid
from decimal import Decimal
from xml.etree import ElementTree as ET

from django.db import transaction
from django.utils import timezone

from belege.models import Beleg, Zahlung
from einkauf.models import Eingangsrechnung
from kern.models import Firma

from .logik import SepaFehler, ist_bankarbeitstag, pruefe_firma, sepa_text
from .models import SepaMandat, Ueberweisung, Ueberweisungslauf, pruefe_iban

NS = "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"
NULL = Decimal("0")


def _iban(text):
    text = re.sub(r"\s", "", (text or "").upper())
    if not text:
        return ""
    try:
        pruefe_iban(text)
    except Exception:
        return ""
    return text


def _schon_im_lauf():
    return Ueberweisung.objects.values_list("eingangsrechnungen", flat=True)


def lieferanten_posten():
    """-> Liste dict(schluessel, empfaenger, iban, bic, betrag, zweck, lieferant, rechnungen, fehler)."""
    offen = (Eingangsrechnung.objects.filter(status=Eingangsrechnung.GEPRUEFT, brutto__isnull=False)
             .exclude(pk__in=[p for p in _schon_im_lauf() if p]).select_related("lieferant").order_by("faellig_am", "datum"))
    gruppen = {}
    for r in offen:
        name = r.lieferant.name if r.lieferant_id else (r.lieferant_name or "?")
        iban = _iban(r.lieferant.iban if r.lieferant_id and r.lieferant.iban else "") or _iban(r.iban)
        g = gruppen.setdefault(f"L{r.lieferant_id or name}", {
            "schluessel": f"L{r.lieferant_id or name}", "art": "lieferant", "empfaenger": name, "iban": iban,
            "bic": (r.lieferant.bic if r.lieferant_id else "") or "", "betrag": NULL, "lieferant": r.lieferant,
            "rechnungen": [], "kunde": None, "kundenrechnung": None})
        g["iban"] = g["iban"] or iban
        g["betrag"] += -r.brutto if r.gutschrift else r.brutto
        g["rechnungen"].append(r)
    for g in gruppen.values():
        nummern = [("Gs " if r.gutschrift else "") + (r.rechnungsnummer or "?") for r in g["rechnungen"]]
        g["zweck"] = sepa_text(("Re " if len(nummern) == 1 else "Rechnungen ") + ", ".join(nummern), 140)
        g["fehler"] = ("Keine gültige IBAN (beim Lieferanten eintragen)." if not g["iban"]
                       else "Gutschriften übersteigen die Rechnungen – nichts zu zahlen." if g["betrag"] <= 0 else "")
    return list(gruppen.values())


def kunden_posten():
    """Guthaben der Kunden (offen < 0) -> Erstattung. IBAN: beim Kunden oder aus dem SEPA-Mandat."""
    liste = []
    schon = set(Ueberweisung.objects.filter(lauf__status=Ueberweisungslauf.ERSTELLT, kundenrechnung__isnull=False)
                .values_list("kundenrechnung_id", flat=True))
    for r in (Beleg.objects.filter(typ=Beleg.RECHNUNG, status=Beleg.ABGESCHLOSSEN, nachfolger__typ=Beleg.GUTSCHRIFT)
              .exclude(pk__in=schon).select_related("kunde").distinct()):
        betrag = -r.offen
        if betrag <= 0:
            continue
        k = r.kunde
        empfaenger, iban, bic = (k.name if k else "?"), _iban(k.iban if k else ""), ""
        mandat = SepaMandat.objects.filter(kunde=k).order_by("-pk").first() if k and not iban else None
        if mandat and _iban(mandat.iban):
            empfaenger, iban, bic = mandat.kontoinhaber, _iban(mandat.iban), mandat.bic
        liste.append({
            "schluessel": f"K{r.pk}", "art": "kunde", "empfaenger": empfaenger, "iban": iban, "bic": bic, "betrag": betrag,
            "zweck": sepa_text(f"Erstattung zu Rechnung {r.nummer} Kd {k.kundennummer if k else ''}", 140),
            "lieferant": None, "rechnungen": [], "kunde": k, "kundenrechnung": r,
            "fehler": "" if iban else "Keine IBAN beim Kunden (Kundendaten → IBAN für Erstattungen)."})
    return liste


def bankdatei(lauf_id, ausfuehrung, posten, firma):
    summe = sum((p["betrag"] for p in posten), NULL)
    ET.register_namespace("", NS)
    doc = ET.Element(f"{{{NS}}}Document")
    init = ET.SubElement(doc, f"{{{NS}}}CstmrCdtTrfInitn")

    def el(eltern, name, text=None, **attr):
        e = ET.SubElement(eltern, f"{{{NS}}}{name}", attr)
        if text is not None:
            e.text = str(text)
        return e

    kopf = el(init, "GrpHdr")
    el(kopf, "MsgId", lauf_id)
    el(kopf, "CreDtTm", timezone.localtime().strftime("%Y-%m-%dT%H:%M:%S"))
    el(kopf, "NbOfTxs", len(posten))
    el(kopf, "CtrlSum", f"{summe:.2f}")
    el(el(kopf, "InitgPty"), "Nm", sepa_text(firma.name, 70))
    pi = el(init, "PmtInf")
    el(pi, "PmtInfId", f"{lauf_id}-1"[:35])
    el(pi, "PmtMtd", "TRF")
    el(pi, "NbOfTxs", len(posten))
    el(pi, "CtrlSum", f"{summe:.2f}")
    el(el(el(pi, "PmtTpInf"), "SvcLvl"), "Cd", "SEPA")
    el(el(pi, "ReqdExctnDt"), "Dt", ausfuehrung.isoformat())
    el(el(pi, "Dbtr"), "Nm", sepa_text(firma.name, 70))
    el(el(el(pi, "DbtrAcct"), "Id"), "IBAN", re.sub(r"\s", "", firma.iban.upper()))
    _institut_ns(pi, "DbtrAgt", firma.bic.strip().upper(), el)
    el(pi, "ChrgBr", "SLEV")
    for p in posten:
        tx = el(pi, "CdtTrfTxInf")
        el(el(tx, "PmtId"), "EndToEndId", p["e2e"])
        el(el(tx, "Amt"), "InstdAmt", f"{p['betrag']:.2f}", Ccy="EUR")
        if p.get("bic"):
            _institut_ns(tx, "CdtrAgt", p["bic"].strip().upper(), el)
        el(el(tx, "Cdtr"), "Nm", sepa_text(p["empfaenger"], 70))
        el(el(el(tx, "CdtrAcct"), "Id"), "IBAN", p["iban"])
        el(el(tx, "RmtInf"), "Ustrd", p["zweck"])
    ET.indent(doc)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(doc, encoding="unicode")


def _institut_ns(eltern, name, bic, el):
    """Wie logik._institut, aber im pain.001-Namensraum; ohne BIC entfällt der Block (IBAN-only)."""
    if bic:
        el(el(el(eltern, name), "FinInstnId"), "BICFI", bic)


@transaction.atomic
def lauf_erstellen(schluessel, ausfuehrung, benutzer):
    """Ausgewählte Posten (Schlüssel aus lieferanten_posten/kunden_posten) -> Ueberweisungslauf mit Bankdatei."""
    firma = Firma.laden()
    fehler = pruefe_firma(firma)
    if fehler:
        raise SepaFehler(" ".join(fehler))
    if not ist_bankarbeitstag(ausfuehrung):
        raise SepaFehler("Das Ausführungsdatum ist kein Bankarbeitstag.")
    if ausfuehrung < timezone.localdate():
        raise SepaFehler("Das Ausführungsdatum liegt in der Vergangenheit.")
    alle = {p["schluessel"]: p for p in lieferanten_posten() + kunden_posten()}
    posten = [alle[s] for s in schluessel if s in alle]
    if not posten:
        raise SepaFehler("Bitte mindestens eine Zahlung auswählen.")
    for p in posten:
        if p["fehler"]:
            raise SepaFehler(f"{p['empfaenger']}: {p['fehler']}")
    lauf_id = "AUTIVO-UE-" + uuid.uuid4().hex[:20].upper()
    for i, p in enumerate(posten, start=1):
        p["e2e"] = f"{lauf_id[-16:]}-{i}"[:35]
    lauf = Ueberweisungslauf.objects.create(
        nachricht_id=lauf_id, ausfuehrung=ausfuehrung, anzahl=len(posten), summe=sum((p["betrag"] for p in posten), NULL),
        xml=bankdatei(lauf_id, ausfuehrung, posten, firma), benutzer=benutzer)
    for p in posten:
        u = Ueberweisung.objects.create(
            lauf=lauf, empfaenger=sepa_text(p["empfaenger"], 70), iban=p["iban"], bic=p.get("bic", ""), betrag=p["betrag"],
            zweck=p["zweck"], end_to_end_id=p["e2e"], lieferant=p["lieferant"], kunde=p["kunde"],
            kundenrechnung=p["kundenrechnung"])
        u.eingangsrechnungen.set(p["rechnungen"])
    return lauf


@transaction.atomic
def als_ausgefuehrt_buchen(lauf, benutzer):
    """Bank hat ausgeführt: Lieferantenrechnungen -> bezahlt, Kundenrechnungen -> Erstattung als negative Zahlung."""
    lauf = Ueberweisungslauf.objects.select_for_update().get(pk=lauf.pk)
    if lauf.status != Ueberweisungslauf.ERSTELLT:
        raise SepaFehler("Dieser Lauf ist schon gebucht.")
    for u in lauf.posten.all():
        u.eingangsrechnungen.update(status=Eingangsrechnung.BEZAHLT)
        if u.kundenrechnung_id:
            Zahlung.objects.create(rechnung=u.kundenrechnung, datum=lauf.ausfuehrung, betrag=-u.betrag,
                                   art=Zahlung.UEBERWEISUNG, notiz=f"Erstattung {lauf.nachricht_id}", erfasst_von=benutzer)
    lauf.status, lauf.gebucht_am = Ueberweisungslauf.GEBUCHT, timezone.now()
    lauf.save(update_fields=["status", "gebucht_am"])
    return lauf


@transaction.atomic
def lauf_verwerfen(lauf):
    """Datei nicht bei der Bank eingereicht: Lauf löschen, die Posten sind wieder auswählbar."""
    if lauf.status != Ueberweisungslauf.ERSTELLT:
        raise SepaFehler("Ein gebuchter Lauf kann nicht verworfen werden.")
    lauf.posten.all().delete()
    lauf.delete()
