"""Ausgehende E-Rechnung im Format XRechnung 3.0 (Syntax UBL 2.1, EN 16931).

Vor dem Echtbetrieb mit dem KoSIT-Validator (https://github.com/itplr-kosit/validator) bzw. einem
Online-Prüfdienst kontrollieren. Erzeugt Invoice (Rechnung, 380) und CreditNote (Gutschrift, 381).
"""
from xml.etree import ElementTree as ET

from kern.models import Firma

from .models import Beleg, runden

NS = {
    "inv": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "cn": "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
CUSTOMIZATION = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
PROFILE = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"
EINHEITEN = {"stk": "H87", "st": "H87", "stück": "H87", "l": "LTR", "liter": "LTR", "m": "MTR", "kg": "KGM",
             "satz": "SET", "set": "SET", "paar": "PR", "std": "HUR", "h": "HUR"}


# Zahlungsarten -> UNTDID 4461. Bar/Karte gelten als bezahlt (kein Überweisungshinweis, offener Betrag 0).
# Karte als „ZZZ“ (vereinbart), weil 48 nach XRechnung die Kartennummer verlangt, die wir nicht kennen.
BAR_CODE, KARTE_CODE, UEBERWEISUNG_CODE, LASTSCHRIFT_CODE = "10", "ZZZ", "58", "59"


def zahlungsweg(beleg):
    """Wie die E-Rechnung bezahlt wird: dict(code, text, bezahlt, mandat, glaeubiger_id).
    Lastschrift nur mit aktivem Mandat und Gläubiger-ID, sonst Überweisung."""
    from kunden.models import BAR, KARTE, LASTSCHRIFT

    art = beleg.zahlungsart_wirksam
    if art == BAR:
        return {"code": BAR_CODE, "text": "Barzahlung", "bezahlt": True, "mandat": None, "glaeubiger_id": ""}
    if art == KARTE:
        return {"code": KARTE_CODE, "text": "Kartenzahlung (EC-/Kreditkarte)", "bezahlt": True, "mandat": None,
                "glaeubiger_id": ""}
    if art == LASTSCHRIFT and beleg.typ == Beleg.RECHNUNG:
        from sepa.models import aktives_mandat

        firma, mandat = Firma.laden(), aktives_mandat(beleg.kunde)
        if mandat and firma.sepa_glaeubiger_id:
            return {"code": LASTSCHRIFT_CODE, "text": "SEPA-Lastschrift", "bezahlt": False, "mandat": mandat,
                    "glaeubiger_id": firma.sepa_glaeubiger_id}
    return {"code": UEBERWEISUNG_CODE, "text": "SEPA-Überweisung", "bezahlt": False, "mandat": None, "glaeubiger_id": ""}


def zahlungshinweis(beleg, weg):
    if weg["bezahlt"]:
        return f"Betrag per {weg['text']} bezahlt."
    if weg["code"] == LASTSCHRIFT_CODE:
        return f"Der Betrag wird per SEPA-Lastschrift (Mandat {weg['mandat'].referenz}) eingezogen."
    return f"Zahlbar bis {beleg.faellig_am:%d.%m.%Y} ohne Abzug." if beleg.faellig_am else "Zahlbar sofort ohne Abzug."


def kaeufer_kennung(kunde):
    return kunde.erechnung_kaeufer_id or kunde.kundennummer


def fehlende_angaben(beleg):
    """Pflichtangaben, die für eine gültige XRechnung fehlen (leere Liste = alles da)."""
    firma = Firma.laden()
    fehlt = []
    if beleg.typ not in (Beleg.RECHNUNG, Beleg.GUTSCHRIFT):
        fehlt.append("Nur Rechnungen und Gutschriften können als E-Rechnung ausgegeben werden.")
    if beleg.status != Beleg.ABGESCHLOSSEN:
        fehlt.append("Der Beleg muss abgeschlossen sein.")
    for feld, name in [("name", "Firmenname"), ("strasse", "Straße"), ("plz", "PLZ"), ("ort", "Ort"),
                       ("telefon", "Telefon"), ("email", "E-Mail")]:
        if not getattr(firma, feld):
            fehlt.append(f"Firmendaten: {name} fehlt")
    if not firma.iban and beleg.typ in (Beleg.RECHNUNG, Beleg.GUTSCHRIFT) and zahlungsweg(beleg)["code"] == UEBERWEISUNG_CODE:
        fehlt.append("Firmendaten: IBAN fehlt (nötig für Zahlung per Überweisung)")
    if not (firma.ust_id or firma.steuernummer):
        fehlt.append("Firmendaten: USt-IdNr. oder Steuernummer fehlt")
    k = beleg.kunde
    if k is None:
        fehlt.append("Kein Kunde (E-Rechnungen gehen an Firmenkunden mit Anschrift)")
    else:
        for feld, name in [("strasse", "Straße"), ("plz", "PLZ"), ("ort", "Ort"), ("email", "E-Mail (Empfangsadresse)")]:
            if not getattr(k, feld):
                fehlt.append(f"Kunde {k.kundennummer}: {name} fehlt")
    return fehlt


def _el(eltern, tag, text=None, **attrs):
    präfix, name = tag.split(":")
    e = ET.SubElement(eltern, f"{{{NS[präfix]}}}{name}", {k: str(v) for k, v in attrs.items()})
    if text is not None:
        e.text = str(text)
    return e


def _betrag(eltern, tag, wert):
    return _el(eltern, tag, f"{runden(wert):.2f}", currencyID="EUR")


def _steuerkategorie(satz):
    return "S" if satz > 0 else "Z"


def _partei(eltern, tag, name, strasse, plz, ort, land, email, ust_id=None, steuernummer=None,
            kontakt=None, telefon=None, kennung=None, glaeubiger_id=None):
    p = _el(_el(eltern, tag), "cac:Party")
    _el(p, "cbc:EndpointID", email, schemeID="EM")
    if glaeubiger_id:
        _el(_el(p, "cac:PartyIdentification"), "cbc:ID", glaeubiger_id, schemeID="SEPA")
    if kennung:
        _el(_el(p, "cac:PartyIdentification"), "cbc:ID", kennung)
    adr = _el(p, "cac:PostalAddress")
    _el(adr, "cbc:StreetName", strasse)
    _el(adr, "cbc:CityName", ort)
    _el(adr, "cbc:PostalZone", plz)
    _el(_el(adr, "cac:Country"), "cbc:IdentificationCode", land or "DE")
    if ust_id:
        pts = _el(p, "cac:PartyTaxScheme")
        _el(pts, "cbc:CompanyID", ust_id)
        _el(_el(pts, "cac:TaxScheme"), "cbc:ID", "VAT")
    if steuernummer:
        pts = _el(p, "cac:PartyTaxScheme")
        _el(pts, "cbc:CompanyID", steuernummer)
        _el(_el(pts, "cac:TaxScheme"), "cbc:ID", "FC")
    _el(_el(p, "cac:PartyLegalEntity"), "cbc:RegistrationName", name)
    if kontakt is not None:
        c = _el(p, "cac:Contact")
        _el(c, "cbc:Name", kontakt)
        _el(c, "cbc:Telephone", telefon)
        _el(c, "cbc:ElectronicMail", email)


def xrechnung(beleg):
    """Gibt die XRechnung als UTF-8-Bytes zurück. Vorher fehlende_angaben() prüfen."""
    fehlt = fehlende_angaben(beleg)
    if fehlt:
        raise ValueError("; ".join(fehlt))
    firma, kunde = Firma.laden(), beleg.kunde
    gutschrift = beleg.typ == Beleg.GUTSCHRIFT
    for p, uri in NS.items():
        ET.register_namespace("" if p == ("cn" if gutschrift else "inv") else p, uri)
    root = ET.Element(f"{{{NS['cn' if gutschrift else 'inv']}}}{'CreditNote' if gutschrift else 'Invoice'}")

    _el(root, "cbc:CustomizationID", CUSTOMIZATION)
    _el(root, "cbc:ProfileID", PROFILE)
    _el(root, "cbc:ID", beleg.nummer)
    _el(root, "cbc:IssueDate", beleg.datum.isoformat())
    weg = zahlungsweg(beleg)
    if not gutschrift and beleg.faellig_am and not weg["bezahlt"]:
        _el(root, "cbc:DueDate", beleg.faellig_am.isoformat())
    _el(root, "cbc:CreditNoteTypeCode" if gutschrift else "cbc:InvoiceTypeCode", "381" if gutschrift else "380")
    if beleg.bemerkung:
        _el(root, "cbc:Note", beleg.bemerkung)
    _el(root, "cbc:DocumentCurrencyCode", "EUR")
    if kunde.kostenstelle:
        _el(root, "cbc:AccountingCost", kunde.kostenstelle)
    _el(root, "cbc:BuyerReference", kunde.leitweg_id or kunde.kundennummer)
    if beleg.bestellnummer:
        _el(_el(root, "cac:OrderReference"), "cbc:ID", beleg.bestellnummer)
    if gutschrift and beleg.vorgaenger and beleg.vorgaenger.nummer:
        ref = _el(_el(root, "cac:BillingReference"), "cac:InvoiceDocumentReference")
        _el(ref, "cbc:ID", beleg.vorgaenger.nummer)
        if beleg.vorgaenger.datum:
            _el(ref, "cbc:IssueDate", beleg.vorgaenger.datum.isoformat())

    _partei(root, "cac:AccountingSupplierParty", firma.name, firma.strasse, firma.plz, firma.ort, "DE",
            firma.email, firma.ust_id or None, firma.steuernummer or None, kontakt=firma.name, telefon=firma.telefon,
            glaeubiger_id=weg["glaeubiger_id"] or None)
    _partei(root, "cac:AccountingCustomerParty", kunde.name, kunde.strasse, kunde.plz, kunde.ort, kunde.land,
            kunde.email, kunde.ust_id or None, kennung=kaeufer_kennung(kunde))

    lieferung = _el(root, "cac:Delivery")
    _el(lieferung, "cbc:ActualDeliveryDate", (beleg.leistungsdatum or beleg.datum).isoformat())

    zahlung = _el(root, "cac:PaymentMeans")
    _el(zahlung, "cbc:PaymentMeansCode", weg["code"], name=weg["text"])
    _el(zahlung, "cbc:PaymentID", beleg.nummer)
    if weg["code"] == UEBERWEISUNG_CODE:
        konto = _el(zahlung, "cac:PayeeFinancialAccount")
        _el(konto, "cbc:ID", firma.iban.replace(" ", ""))
        if firma.bank:
            _el(konto, "cbc:Name", firma.name)
        if firma.bic:
            _el(_el(konto, "cac:FinancialInstitutionBranch"), "cbc:ID", firma.bic)
    elif weg["code"] == LASTSCHRIFT_CODE:
        mandat = _el(zahlung, "cac:PaymentMandate")
        _el(mandat, "cbc:ID", weg["mandat"].referenz)
        _el(_el(mandat, "cac:PayerFinancialAccount"), "cbc:ID", weg["mandat"].iban)
    if not gutschrift or weg["bezahlt"]:
        _el(_el(root, "cac:PaymentTerms"), "cbc:Note", zahlungshinweis(beleg, weg))

    summen = beleg.berechne_summen()
    steuer = _el(root, "cac:TaxTotal")
    _betrag(steuer, "cbc:TaxAmount", summen["steuer"])
    for s in summen["saetze"]:
        sub = _el(steuer, "cac:TaxSubtotal")
        _betrag(sub, "cbc:TaxableAmount", s["netto"])
        _betrag(sub, "cbc:TaxAmount", s["steuer"])
        kat = _el(sub, "cac:TaxCategory")
        _el(kat, "cbc:ID", _steuerkategorie(s["satz"]))
        _el(kat, "cbc:Percent", f"{s['satz']:.2f}")
        _el(_el(kat, "cac:TaxScheme"), "cbc:ID", "VAT")

    gesamt = _el(root, "cac:LegalMonetaryTotal")
    _betrag(gesamt, "cbc:LineExtensionAmount", summen["netto"])
    _betrag(gesamt, "cbc:TaxExclusiveAmount", summen["netto"])
    _betrag(gesamt, "cbc:TaxInclusiveAmount", summen["brutto"])
    if weg["bezahlt"]:
        _betrag(gesamt, "cbc:PrepaidAmount", summen["brutto"])
    _betrag(gesamt, "cbc:PayableAmount", 0 if weg["bezahlt"] else summen["brutto"])

    for p in beleg.positionen.all():
        zeile = _el(root, "cac:CreditNoteLine" if gutschrift else "cac:InvoiceLine")
        _el(zeile, "cbc:ID", p.pos)
        _el(zeile, "cbc:CreditedQuantity" if gutschrift else "cbc:InvoicedQuantity", f"{p.menge.normalize():f}",
            unitCode=EINHEITEN.get(p.einheit.lower(), "H87"))
        _betrag(zeile, "cbc:LineExtensionAmount", p.gesamt_netto)
        brutto_zeile = runden(p.menge * p.einzelpreis_netto)
        if p.rabatt_prozent and brutto_zeile != p.gesamt_netto:
            ab = _el(zeile, "cac:AllowanceCharge")
            _el(ab, "cbc:ChargeIndicator", "false")
            _el(ab, "cbc:AllowanceChargeReasonCode", "95")
            _el(ab, "cbc:AllowanceChargeReason", f"Rabatt {p.rabatt_prozent.normalize():f} %")
            _betrag(ab, "cbc:Amount", brutto_zeile - p.gesamt_netto)
        artikel = _el(zeile, "cac:Item")
        _el(artikel, "cbc:Name", p.bezeichnung)
        if p.artikelnummer:
            _el(_el(artikel, "cac:SellersItemIdentification"), "cbc:ID", p.artikelnummer)
        kat = _el(artikel, "cac:ClassifiedTaxCategory")
        _el(kat, "cbc:ID", _steuerkategorie(p.steuersatz))
        _el(kat, "cbc:Percent", f"{p.steuersatz:.2f}")
        _el(_el(kat, "cac:TaxScheme"), "cbc:ID", "VAT")
        _betrag(_el(zeile, "cac:Price"), "cbc:PriceAmount", p.einzelpreis_netto)

    ET.indent(root)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")


def bereitschaft():
    """Checkliste „E-Rechnung bereit?“: Liste von dict(ok, titel, text, link). ok=None = nur Hinweis."""
    from datetime import timedelta

    from django.db.models import Q
    from django.urls import reverse
    from django.utils import timezone

    from kern import pdf as kern_pdf
    from kunden.models import Kunde
    from sepa.models import SepaMandat

    firma = Firma.laden()
    firma_url = reverse("firma")
    punkte = []
    fehlt = [n for f, n in [("name", "Name"), ("strasse", "Straße"), ("plz", "PLZ"), ("ort", "Ort"), ("telefon", "Telefon"),
                            ("email", "E-Mail")] if not getattr(firma, f)]
    punkte.append({"ok": not fehlt, "titel": "Firmendaten vollständig",
                   "text": "Name, Anschrift, Telefon und E-Mail sind hinterlegt." if not fehlt else "Es fehlt: " + ", ".join(fehlt),
                   "link": firma_url})
    punkte.append({"ok": bool(firma.ust_id or firma.steuernummer), "titel": "USt-IdNr. oder Steuernummer",
                   "text": "Pflichtangabe des Verkäufers in jeder E-Rechnung.", "link": firma_url + "#steuer"})
    punkte.append({"ok": bool(firma.iban), "titel": "Bankverbindung (IBAN)",
                   "text": "Steht in E-Rechnungen, die per Überweisung bezahlt werden. Bar- und Kartenzahlungen kommen "
                           "ohne Überweisungshinweis aus.", "link": firma_url + "#bank"})
    if SepaMandat.objects.filter(aktiv=True).exists():
        punkte.append({"ok": bool(firma.sepa_glaeubiger_id), "titel": "SEPA-Gläubiger-ID",
                       "text": "Für Lastschrift-Kunden steht das Mandat in der E-Rechnung. Ohne Gläubiger-ID wird dort "
                               "„Überweisung“ angegeben.", "link": firma_url + "#sepa"})
    seit = timezone.localdate() - timedelta(days=365)
    kunden = (Kunde.objects.filter(belege__typ=Beleg.RECHNUNG, belege__datum__gte=seit).exclude(typ=Kunde.PRIVAT)
              .filter(Q(email="") | Q(strasse="") | Q(plz="") | Q(ort="")).distinct())
    anzahl = kunden.count()
    punkte.append({"ok": anzahl == 0, "titel": "Geschäftskunden mit Anschrift und E-Mail",
                   "text": "Alle Geschäftskunden mit Rechnungen im letzten Jahr haben Anschrift und E-Mail." if not anzahl
                   else f"{anzahl} Geschäftskunde(n) mit Rechnungen im letzten Jahr fehlt Anschrift oder E-Mail-Adresse: "
                        + ", ".join(k.name for k in kunden[:5]) + (" …" if anzahl > 5 else ""),
                   "link": reverse("kunden:liste")})
    punkte.append({"ok": kern_pdf.verfuegbar(), "titel": "PDF mit eingebetteter E-Rechnung (ZUGFeRD)",
                   "text": "PDF-Erzeugung ist eingerichtet." if kern_pdf.verfuegbar() else
                   "Auf diesem Rechner kann kein PDF erzeugt werden – E-Rechnungen gehen dann nur als XRechnung (XML).",
                   "link": ""})
    sonder = Kunde.objects.exclude(erechnung_format="").count() + Kunde.objects.exclude(leitweg_id="").count()
    punkte.append({"ok": None, "titel": "Kundeneinstellungen",
                   "text": "Je Kunde einstellbar: E-Rechnung als ZUGFeRD-PDF, PDF + XML getrennt oder nur XML; Leitweg-ID, "
                           f"Kostenstelle, abweichende Kundennummer. Derzeit {sonder} Kunde(n) mit eigener Einstellung.",
                   "link": reverse("kunden:liste")})
    return punkte
