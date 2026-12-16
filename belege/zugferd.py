"""ZUGFeRD 2 / Factur-X, Profil EN 16931: Rechnungsdaten als CII-XML (factur-x.xml), eingebettet in ein PDF/A-3.

Gleiche Pflichtangaben wie die XRechnung (`erechnung.fehlende_angaben`). Vor dem Echtbetrieb einmal mit einem
Prüfdienst kontrollieren (z. B. Mustang-Validator oder der Prüfung des Steuerberaters).
"""
import io
import uuid
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from django.utils import timezone

from kern.models import Firma

from .erechnung import (
    EINHEITEN,
    LASTSCHRIFT_CODE,
    UEBERWEISUNG_CODE,
    _steuerkategorie,
    fehlende_angaben,
    kaeufer_kennung,
    zahlungshinweis,
    zahlungsweg,
)
from .models import Beleg, runden

NS = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
}
GUIDELINE = "urn:cen.eu:en16931:2017"
DATEINAME = "factur-x.xml"
PRODUCER = "Autivo"


def _el(eltern, tag, text=None, **attrs):
    praefix, name = tag.split(":")
    e = ET.SubElement(eltern, f"{{{NS[praefix]}}}{name}", {k: str(v) for k, v in attrs.items()})
    if text is not None:
        e.text = str(text)
    return e


def _betrag(eltern, tag, wert, waehrung=False):
    return _el(eltern, tag, f"{runden(wert):.2f}", **({"currencyID": "EUR"} if waehrung else {}))


def _datum(eltern, tag, datum, ns="udt"):
    return _el(_el(eltern, tag), f"{ns}:DateTimeString", datum.strftime("%Y%m%d"), format="102")


def _partei(eltern, tag, name, strasse, plz, ort, land, email, ust_id=None, steuernummer=None, kontakt=None, telefon=None,
            kennung=None):
    p = _el(eltern, tag)
    if kennung:
        _el(p, "ram:ID", kennung)
    _el(p, "ram:Name", name)
    if kontakt:
        c = _el(p, "ram:DefinedTradeContact")
        _el(c, "ram:PersonName", kontakt)
        if telefon:
            _el(_el(c, "ram:TelephoneUniversalCommunication"), "ram:CompleteNumber", telefon)
        if email:
            _el(_el(c, "ram:EmailURIUniversalCommunication"), "ram:URIID", email)
    adr = _el(p, "ram:PostalTradeAddress")
    _el(adr, "ram:PostcodeCode", plz)
    _el(adr, "ram:LineOne", strasse)
    _el(adr, "ram:CityName", ort)
    _el(adr, "ram:CountryID", land or "DE")
    if email:
        _el(_el(p, "ram:URIUniversalCommunication"), "ram:URIID", email, schemeID="EM")
    if ust_id:
        _el(_el(p, "ram:SpecifiedTaxRegistration"), "ram:ID", ust_id, schemeID="VA")
    if steuernummer:
        _el(_el(p, "ram:SpecifiedTaxRegistration"), "ram:ID", steuernummer, schemeID="FC")


def cii_xml(beleg):
    """factur-x.xml als UTF-8-Bytes (Rechnung 380, Gutschrift 381). Vorher fehlende_angaben() prüfen."""
    fehlt = fehlende_angaben(beleg)
    if fehlt:
        raise ValueError("; ".join(fehlt))
    firma, kunde = Firma.laden(), beleg.kunde
    gutschrift = beleg.typ == Beleg.GUTSCHRIFT
    for praefix, uri in NS.items():
        ET.register_namespace(praefix, uri)
    root = ET.Element(f"{{{NS['rsm']}}}CrossIndustryInvoice")

    _el(_el(_el(root, "rsm:ExchangedDocumentContext"), "ram:GuidelineSpecifiedDocumentContextParameter"), "ram:ID", GUIDELINE)
    doc = _el(root, "rsm:ExchangedDocument")
    _el(doc, "ram:ID", beleg.nummer)
    _el(doc, "ram:TypeCode", "381" if gutschrift else "380")
    _datum(doc, "ram:IssueDateTime", beleg.datum)
    if beleg.bemerkung:
        _el(_el(doc, "ram:IncludedNote"), "ram:Content", beleg.bemerkung)

    tx = _el(root, "rsm:SupplyChainTradeTransaction")
    for p in beleg.positionen.all():
        z = _el(tx, "ram:IncludedSupplyChainTradeLineItem")
        _el(_el(z, "ram:AssociatedDocumentLineDocument"), "ram:LineID", p.pos)
        produkt = _el(z, "ram:SpecifiedTradeProduct")
        if p.artikelnummer:
            _el(produkt, "ram:SellerAssignedID", p.artikelnummer)
        _el(produkt, "ram:Name", p.bezeichnung)
        _betrag(_el(_el(z, "ram:SpecifiedLineTradeAgreement"), "ram:NetPriceProductTradePrice"), "ram:ChargeAmount",
                p.einzelpreis_netto)
        _el(_el(z, "ram:SpecifiedLineTradeDelivery"), "ram:BilledQuantity", f"{p.menge.normalize():f}",
            unitCode=EINHEITEN.get(p.einheit.lower(), "H87"))
        abr = _el(z, "ram:SpecifiedLineTradeSettlement")
        steuer = _el(abr, "ram:ApplicableTradeTax")
        _el(steuer, "ram:TypeCode", "VAT")
        _el(steuer, "ram:CategoryCode", _steuerkategorie(p.steuersatz))
        _el(steuer, "ram:RateApplicablePercent", f"{p.steuersatz:.2f}")
        voll = runden(p.menge * p.einzelpreis_netto)
        if p.rabatt_prozent and voll != p.gesamt_netto:
            ab = _el(abr, "ram:SpecifiedTradeAllowanceCharge")
            _el(_el(ab, "ram:ChargeIndicator"), "udt:Indicator", "false")
            _betrag(ab, "ram:ActualAmount", voll - p.gesamt_netto)
            _el(ab, "ram:ReasonCode", "95")
            _el(ab, "ram:Reason", f"Rabatt {p.rabatt_prozent.normalize():f} %")
        _betrag(_el(abr, "ram:SpecifiedTradeSettlementLineMonetarySummation"), "ram:LineTotalAmount", p.gesamt_netto)

    vereinb = _el(tx, "ram:ApplicableHeaderTradeAgreement")
    _el(vereinb, "ram:BuyerReference", kunde.leitweg_id or kunde.kundennummer)
    _partei(vereinb, "ram:SellerTradeParty", firma.name, firma.strasse, firma.plz, firma.ort, "DE", firma.email,
            firma.ust_id or None, firma.steuernummer or None, kontakt=firma.name, telefon=firma.telefon)
    _partei(vereinb, "ram:BuyerTradeParty", kunde.name, kunde.strasse, kunde.plz, kunde.ort, kunde.land, kunde.email,
            kunde.ust_id or None, kennung=kaeufer_kennung(kunde))
    if beleg.bestellnummer:
        _el(_el(vereinb, "ram:BuyerOrderReferencedDocument"), "ram:IssuerAssignedID", beleg.bestellnummer)

    _datum(_el(_el(tx, "ram:ApplicableHeaderTradeDelivery"), "ram:ActualDeliverySupplyChainEvent"), "ram:OccurrenceDateTime",
           beleg.leistungsdatum or beleg.datum)

    weg = zahlungsweg(beleg)
    abr = _el(tx, "ram:ApplicableHeaderTradeSettlement")
    if weg["code"] == LASTSCHRIFT_CODE:
        _el(abr, "ram:CreditorReferenceID", weg["glaeubiger_id"])
    _el(abr, "ram:PaymentReference", beleg.nummer)
    _el(abr, "ram:InvoiceCurrencyCode", "EUR")
    zahlung = _el(abr, "ram:SpecifiedTradeSettlementPaymentMeans")
    _el(zahlung, "ram:TypeCode", weg["code"])
    _el(zahlung, "ram:Information", weg["text"])
    if weg["code"] == LASTSCHRIFT_CODE:
        _el(_el(zahlung, "ram:PayerPartyDebtorFinancialAccount"), "ram:IBANID", weg["mandat"].iban)
    elif weg["code"] == UEBERWEISUNG_CODE:
        _el(_el(zahlung, "ram:PayeePartyCreditorFinancialAccount"), "ram:IBANID", firma.iban.replace(" ", ""))
        if firma.bic:
            _el(_el(zahlung, "ram:PayeeSpecifiedCreditorFinancialInstitution"), "ram:BICID", firma.bic)
    summen = beleg.berechne_summen()
    for s in summen["saetze"]:
        st = _el(abr, "ram:ApplicableTradeTax")
        _betrag(st, "ram:CalculatedAmount", s["steuer"])
        _el(st, "ram:TypeCode", "VAT")
        _betrag(st, "ram:BasisAmount", s["netto"])
        _el(st, "ram:CategoryCode", _steuerkategorie(s["satz"]))
        _el(st, "ram:RateApplicablePercent", f"{s['satz']:.2f}")
    if not gutschrift or weg["bezahlt"]:
        bed = _el(abr, "ram:SpecifiedTradePaymentTerms")
        _el(bed, "ram:Description", zahlungshinweis(beleg, weg))
        if beleg.faellig_am and not weg["bezahlt"] and not gutschrift:
            _datum(bed, "ram:DueDateDateTime", beleg.faellig_am)
        if weg["code"] == LASTSCHRIFT_CODE:
            _el(bed, "ram:DirectDebitMandateID", weg["mandat"].referenz)
    ges = _el(abr, "ram:SpecifiedTradeSettlementHeaderMonetarySummation")
    _betrag(ges, "ram:LineTotalAmount", summen["netto"])
    _betrag(ges, "ram:TaxBasisTotalAmount", summen["netto"])
    _betrag(ges, "ram:TaxTotalAmount", summen["steuer"], waehrung=True)
    _betrag(ges, "ram:GrandTotalAmount", summen["brutto"])
    if weg["bezahlt"]:
        _betrag(ges, "ram:TotalPrepaidAmount", summen["brutto"])
    _betrag(ges, "ram:DuePayableAmount", 0 if weg["bezahlt"] else summen["brutto"])
    if gutschrift and beleg.vorgaenger and beleg.vorgaenger.nummer:
        ref = _el(abr, "ram:InvoiceReferencedDocument")
        _el(ref, "ram:IssuerAssignedID", beleg.vorgaenger.nummer)
        if beleg.vorgaenger.datum:
            _datum(ref, "ram:FormattedIssueDateTime", beleg.vorgaenger.datum, ns="qdt")
    if kunde.kostenstelle:
        _el(_el(abr, "ram:ReceivableSpecifiedTradeAccountingAccount"), "ram:ID", kunde.kostenstelle)

    ET.indent(root)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")


XMP = """<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/">
   <pdfaid:part>3</pdfaid:part>
   <pdfaid:conformance>B</pdfaid:conformance>
  </rdf:Description>
  <rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">
   <dc:title><rdf:Alt><rdf:li xml:lang="x-default">{titel}</rdf:li></rdf:Alt></dc:title>
   <dc:creator><rdf:Seq><rdf:li>{autor}</rdf:li></rdf:Seq></dc:creator>
  </rdf:Description>
  <rdf:Description rdf:about="" xmlns:pdf="http://ns.adobe.com/pdf/1.3/">
   <pdf:Producer>{producer}</pdf:Producer>
  </rdf:Description>
  <rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/">
   <xmp:CreatorTool>{producer}</xmp:CreatorTool>
   <xmp:CreateDate>{datum}</xmp:CreateDate>
   <xmp:ModifyDate>{datum}</xmp:ModifyDate>
  </rdf:Description>
  <rdf:Description rdf:about="" xmlns:fx="urn:factur-x:pdfa:CrossIndustryDocument:invoice:1p0#">
   <fx:DocumentType>INVOICE</fx:DocumentType>
   <fx:DocumentFileName>factur-x.xml</fx:DocumentFileName>
   <fx:Version>1.0</fx:Version>
   <fx:ConformanceLevel>EN 16931</fx:ConformanceLevel>
  </rdf:Description>
  <rdf:Description rdf:about="" xmlns:pdfaExtension="http://www.aiim.org/pdfa/ns/extension/"
    xmlns:pdfaSchema="http://www.aiim.org/pdfa/ns/schema#" xmlns:pdfaProperty="http://www.aiim.org/pdfa/ns/property#">
   <pdfaExtension:schemas><rdf:Bag><rdf:li rdf:parseType="Resource">
    <pdfaSchema:schema>Factur-X PDFA Extension Schema</pdfaSchema:schema>
    <pdfaSchema:namespaceURI>urn:factur-x:pdfa:CrossIndustryDocument:invoice:1p0#</pdfaSchema:namespaceURI>
    <pdfaSchema:prefix>fx</pdfaSchema:prefix>
    <pdfaSchema:property><rdf:Seq>
{eigenschaften}
    </rdf:Seq></pdfaSchema:property>
   </rdf:li></rdf:Bag></pdfaExtension:schemas>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""
FX_EIGENSCHAFTEN = [("DocumentFileName", "The name of the embedded XML document"),
                    ("DocumentType", "The type of the hybrid document in capital letters, e.g. INVOICE or ORDER"),
                    ("Version", "The actual version of the standard applying to the embedded XML document"),
                    ("ConformanceLevel", "The conformance level of the embedded XML document")]


def _xmp(titel, autor, jetzt):
    eigenschaften = "\n".join(
        f'     <rdf:li rdf:parseType="Resource"><pdfaProperty:name>{n}</pdfaProperty:name>'
        f"<pdfaProperty:valueType>Text</pdfaProperty:valueType><pdfaProperty:category>external</pdfaProperty:category>"
        f"<pdfaProperty:description>{b}</pdfaProperty:description></rdf:li>" for n, b in FX_EIGENSCHAFTEN)
    return XMP.format(titel=escape(titel), autor=escape(autor), producer=PRODUCER, datum=jetzt.isoformat(timespec="seconds"),
                      eigenschaften=eigenschaften).encode("utf-8")


def _pdf_datum(jetzt):
    versatz = jetzt.strftime("%z") or "+0000"
    return jetzt.strftime("D:%Y%m%d%H%M%S") + f"{versatz[:3]}'{versatz[3:]}'"


def einbetten(pdf, xml, titel="", autor=""):
    """factur-x.xml als zugehörige Datei (AFRelationship /Alternative) in ein PDF/A-3 einbetten, XMP-Metadaten setzen."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import (
        ArrayObject,
        ByteStringObject,
        DecodedStreamObject,
        DictionaryObject,
        NameObject,
        NumberObject,
        TextStringObject,
    )

    w = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    jetzt = timezone.localtime().replace(microsecond=0)
    datum = _pdf_datum(jetzt)

    datei = DecodedStreamObject()
    datei.set_data(xml)
    datei.update({
        NameObject("/Type"): NameObject("/EmbeddedFile"),
        NameObject("/Subtype"): NameObject("/text/xml"),
        NameObject("/Params"): DictionaryObject({NameObject("/Size"): NumberObject(len(xml)),
                                                 NameObject("/ModDate"): TextStringObject(datum)}),
    })
    datei_ref = w._add_object(datei)
    spez = DictionaryObject({
        NameObject("/Type"): NameObject("/Filespec"),
        NameObject("/F"): TextStringObject(DATEINAME),
        NameObject("/UF"): TextStringObject(DATEINAME),
        NameObject("/Desc"): TextStringObject("Rechnungsdaten (ZUGFeRD/Factur-X)"),
        NameObject("/AFRelationship"): NameObject("/Alternative"),
        NameObject("/EF"): DictionaryObject({NameObject("/F"): datei_ref, NameObject("/UF"): datei_ref}),
    })
    spez_ref = w._add_object(spez)

    katalog = w._root_object
    namen = katalog.get("/Names")
    namen = namen.get_object() if namen is not None else None
    if namen is None:
        namen = DictionaryObject()
        katalog[NameObject("/Names")] = w._add_object(namen)
    namen[NameObject("/EmbeddedFiles")] = DictionaryObject(
        {NameObject("/Names"): ArrayObject([TextStringObject(DATEINAME), spez_ref])})
    af = katalog.get("/AF")
    af = af.get_object() if af is not None else ArrayObject()
    af.append(spez_ref)
    katalog[NameObject("/AF")] = af

    meta = DecodedStreamObject()
    meta.set_data(_xmp(titel, autor, jetzt))
    meta.update({NameObject("/Type"): NameObject("/Metadata"), NameObject("/Subtype"): NameObject("/XML")})
    katalog[NameObject("/Metadata")] = w._add_object(meta)
    w.add_metadata({"/Title": titel, "/Author": autor, "/Producer": PRODUCER, "/Creator": PRODUCER,
                    "/CreationDate": datum, "/ModDate": datum})
    if not getattr(w, "_ID", None):
        kennung = ByteStringObject(uuid.uuid4().bytes)
        w._ID = ArrayObject([kennung, kennung])
    aus = io.BytesIO()
    w.write(aus)
    return aus.getvalue()


def zugferd_pdf(beleg, html):
    """Druckseite (HTML) -> PDF/A-3 mit eingebetteter factur-x.xml."""
    from kern import pdf as kern_pdf

    xml = cii_xml(beleg)
    return einbetten(kern_pdf.html_zu_pdf(html, pdf_a3=True), xml, titel=f"{beleg.get_typ_display()} {beleg.nummer}",
                     autor=Firma.laden().name)
