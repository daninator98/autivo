"""Eingehende Rechnungen: E-Rechnungen (XRechnung UBL, ZUGFeRD/Factur-X CII) lesen und prüfen.

Ergebnis ist immer ein einheitliches dict, egal ob die Daten aus XML oder (ohne XML) von der KI kommen.
"""
import io
from datetime import date
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

UBL = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
CII = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
}


class KeineERechnung(Exception):
    """Datei enthält keine maschinenlesbare E-Rechnung (dann ggf. KI-Auslesen anbieten)."""


def _d(text):
    try:
        return Decimal((text or "").strip()) if text and text.strip() else None
    except InvalidOperation:
        return None


def _datum(text):
    text = (text or "").strip()
    try:
        if len(text) == 8 and text.isdigit():  # CII Format 102: JJJJMMTT
            return date(int(text[:4]), int(text[4:6]), int(text[6:]))
        return date.fromisoformat(text[:10]) if text else None
    except ValueError:
        return None


def _t(el, pfad, ns):
    if el is None:
        return ""
    gefunden = el.find(pfad, ns)
    return (gefunden.text or "").strip() if gefunden is not None and gefunden.text else ""


def _leer():
    return {"format": "", "lieferant_name": "", "lieferant_ust_id": "", "rechnungsnummer": "", "datum": None,
            "faellig_am": None, "bestellnummer": "", "netto": None, "steuer": None, "brutto": None, "iban": "",
            "gutschrift": False, "positionen": []}


def lese_ubl(root):
    tag = root.tag.split("}")[-1]
    gutschrift = tag == "CreditNote"
    r = _leer()
    r["format"] = "XRechnung (UBL)"
    r["gutschrift"] = gutschrift
    r["rechnungsnummer"] = _t(root, "cbc:ID", UBL)
    r["datum"] = _datum(_t(root, "cbc:IssueDate", UBL))
    r["faellig_am"] = _datum(_t(root, "cbc:DueDate", UBL) or _t(root, "cac:PaymentMeans/cbc:PaymentDueDate", UBL))
    r["bestellnummer"] = _t(root, "cac:OrderReference/cbc:ID", UBL)
    partei = root.find("cac:AccountingSupplierParty/cac:Party", UBL)
    r["lieferant_name"] = _t(partei, "cac:PartyLegalEntity/cbc:RegistrationName", UBL) or _t(partei, "cac:PartyName/cbc:Name", UBL)
    for pts in (partei.findall("cac:PartyTaxScheme", UBL) if partei is not None else []):
        if _t(pts, "cac:TaxScheme/cbc:ID", UBL) == "VAT":
            r["lieferant_ust_id"] = _t(pts, "cbc:CompanyID", UBL)
    r["iban"] = _t(root, "cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID", UBL)
    r["netto"] = _d(_t(root, "cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount", UBL))
    r["brutto"] = _d(_t(root, "cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount", UBL))
    r["steuer"] = _d(_t(root, "cac:TaxTotal/cbc:TaxAmount", UBL))
    zeilen = root.findall("cac:CreditNoteLine" if gutschrift else "cac:InvoiceLine", UBL)
    for z in zeilen:
        menge = _d(_t(z, "cbc:CreditedQuantity" if gutschrift else "cbc:InvoicedQuantity", UBL))
        r["positionen"].append({
            "artnr": _t(z, "cac:Item/cac:SellersItemIdentification/cbc:ID", UBL),
            "bezeichnung": _t(z, "cac:Item/cbc:Name", UBL),
            "menge": menge,
            "einzelpreis_netto": _d(_t(z, "cac:Price/cbc:PriceAmount", UBL)),
            "gesamt_netto": _d(_t(z, "cbc:LineExtensionAmount", UBL)),
            "steuersatz": _d(_t(z, "cac:Item/cac:ClassifiedTaxCategory/cbc:Percent", UBL)),
        })
    return r


def lese_cii(root):
    r = _leer()
    r["format"] = "ZUGFeRD / Factur-X (CII)"
    doc = root.find("rsm:ExchangedDocument", CII)
    r["rechnungsnummer"] = _t(doc, "ram:ID", CII)
    r["gutschrift"] = _t(doc, "ram:TypeCode", CII) == "381"
    r["datum"] = _datum(_t(doc, "ram:IssueDateTime/udt:DateTimeString", CII))
    tx = root.find("rsm:SupplyChainTradeTransaction", CII)
    vereinb = tx.find("ram:ApplicableHeaderTradeAgreement", CII) if tx is not None else None
    verkaeufer = vereinb.find("ram:SellerTradeParty", CII) if vereinb is not None else None
    r["lieferant_name"] = _t(verkaeufer, "ram:Name", CII)
    for reg in (verkaeufer.findall("ram:SpecifiedTaxRegistration", CII) if verkaeufer is not None else []):
        idel = reg.find("ram:ID", CII)
        if idel is not None and idel.get("schemeID") == "VA":
            r["lieferant_ust_id"] = (idel.text or "").strip()
    r["bestellnummer"] = _t(vereinb, "ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID", CII)
    abr = tx.find("ram:ApplicableHeaderTradeSettlement", CII) if tx is not None else None
    r["iban"] = _t(abr, "ram:SpecifiedTradeSettlementPaymentMeans/ram:PayeePartyCreditorFinancialAccount/ram:IBANID", CII)
    r["faellig_am"] = _datum(_t(abr, "ram:SpecifiedTradePaymentTerms/ram:DueDateDateTime/udt:DateTimeString", CII))
    summe = abr.find("ram:SpecifiedTradeSettlementHeaderMonetarySummation", CII) if abr is not None else None
    r["netto"] = _d(_t(summe, "ram:TaxBasisTotalAmount", CII))
    r["steuer"] = _d(_t(summe, "ram:TaxTotalAmount", CII))
    r["brutto"] = _d(_t(summe, "ram:GrandTotalAmount", CII))
    for z in (tx.findall("ram:IncludedSupplyChainTradeLineItem", CII) if tx is not None else []):
        r["positionen"].append({
            "artnr": _t(z, "ram:SpecifiedTradeProduct/ram:SellerAssignedID", CII),
            "bezeichnung": _t(z, "ram:SpecifiedTradeProduct/ram:Name", CII),
            "menge": _d(_t(z, "ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", CII)),
            "einzelpreis_netto": _d(_t(z, "ram:SpecifiedLineTradeAgreement/ram:NetPriceProductTradePrice/ram:ChargeAmount", CII)),
            "gesamt_netto": _d(_t(z, "ram:SpecifiedLineTradeSettlement/ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount", CII)),
            "steuersatz": _d(_t(z, "ram:SpecifiedLineTradeSettlement/ram:ApplicableTradeTax/ram:RateApplicablePercent", CII)),
        })
    return r


def lese_xml(daten):
    try:
        root = ET.fromstring(daten)
    except ET.ParseError as e:
        raise KeineERechnung(f"XML nicht lesbar: {e}") from e
    name = root.tag.split("}")[-1]
    if name in ("Invoice", "CreditNote"):
        return lese_ubl(root)
    if name == "CrossIndustryInvoice":
        return lese_cii(root)
    raise KeineERechnung(f"Unbekanntes XML-Format ({name}).")


def xml_aus_pdf(daten):
    """Sucht eine eingebettete E-Rechnung (ZUGFeRD/Factur-X/XRechnung) in einem PDF."""
    from pypdf import PdfReader

    try:
        anhaenge = PdfReader(io.BytesIO(daten)).attachments
    except Exception as e:  # beschädigte PDFs: pypdf wirft verschiedene Fehler
        raise KeineERechnung(f"PDF nicht lesbar: {e}") from e
    bevorzugt = ["factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml", "zugferd.xml"]
    namen = sorted(anhaenge, key=lambda n: (n.lower() not in bevorzugt, n))
    for name in namen:
        if name.lower().endswith(".xml"):
            return anhaenge[name][0]
    raise KeineERechnung("Das PDF enthält keine eingebettete E-Rechnung (reines PDF).")


def lese_datei(dateiname, daten):
    """Liest XML oder PDF mit eingebettetem XML. Wirft KeineERechnung, wenn nichts Maschinenlesbares drin ist."""
    name = dateiname.lower()
    if name.endswith(".pdf") or daten[:5] == b"%PDF-":
        ergebnis = lese_xml(xml_aus_pdf(daten))
        ergebnis["format"] += " in PDF"
        return ergebnis
    if name.endswith(".xml") or daten.lstrip()[:1] == b"<":
        return lese_xml(daten)
    raise KeineERechnung("Dateityp nicht unterstützt (XML oder PDF).")


def pruefe_rechnung(daten):
    """Rechnerische Prüfung: Summe der Zeilen, Netto + Steuer = Brutto. Gibt Hinweise zurück."""
    hinweise = []
    zeilen = [p["gesamt_netto"] for p in daten["positionen"] if p.get("gesamt_netto") is not None]
    if zeilen and daten.get("netto") is not None and abs(sum(zeilen) - daten["netto"]) > Decimal("0.05"):
        hinweise.append(f"Summe der Positionen ({sum(zeilen)}) weicht vom Nettobetrag ({daten['netto']}) ab "
                        "(evtl. Zu-/Abschläge auf Belegebene).")
    if None not in (daten.get("netto"), daten.get("steuer"), daten.get("brutto")):
        if abs(daten["netto"] + daten["steuer"] - daten["brutto"]) > Decimal("0.02"):
            hinweise.append("Netto + Steuer ergibt nicht den Bruttobetrag.")
    if not daten.get("rechnungsnummer"):
        hinweise.append("Keine Rechnungsnummer gefunden.")
    return hinweise
