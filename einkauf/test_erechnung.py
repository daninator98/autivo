"""E-Rechnung: XRechnung erzeugen, E-Rechnungen (UBL, CII, ZUGFeRD-PDF) lesen, Eingangsrechnungen prüfen."""
import io
import shutil
import tempfile
from decimal import Decimal as D
from xml.etree import ElementTree as ET

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from artikel.models import Artikel
from belege import logik as beleg_logik
from belege.erechnung import fehlende_angaben, xrechnung
from belege.models import Beleg
from kern.models import Firma
from kunden.models import Kunde

from . import eingang, rechnungen
from . import logik as einkauf_logik
from .models import Eingangsrechnung, Lieferant, Lieferantenartikel

UBL_CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"

CII_BEISPIEL = b"""<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
 xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
 xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
 <rsm:ExchangedDocument><ram:ID>GH-2026-0815</ram:ID><ram:TypeCode>380</ram:TypeCode>
  <ram:IssueDateTime><udt:DateTimeString format="102">20261201</udt:DateTimeString></ram:IssueDateTime></rsm:ExchangedDocument>
 <rsm:SupplyChainTradeTransaction>
  <ram:IncludedSupplyChainTradeLineItem>
   <ram:SpecifiedTradeProduct><ram:SellerAssignedID>N-1</ram:SellerAssignedID><ram:Name>Bremsbelag VA</ram:Name></ram:SpecifiedTradeProduct>
   <ram:SpecifiedLineTradeAgreement><ram:NetPriceProductTradePrice><ram:ChargeAmount>25.00</ram:ChargeAmount></ram:NetPriceProductTradePrice></ram:SpecifiedLineTradeAgreement>
   <ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="H87">2</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
   <ram:SpecifiedLineTradeSettlement><ram:ApplicableTradeTax><ram:RateApplicablePercent>19</ram:RateApplicablePercent></ram:ApplicableTradeTax>
    <ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>50.00</ram:LineTotalAmount></ram:SpecifiedTradeSettlementLineMonetarySummation></ram:SpecifiedLineTradeSettlement>
  </ram:IncludedSupplyChainTradeLineItem>
  <ram:ApplicableHeaderTradeAgreement>
   <ram:SellerTradeParty><ram:Name>Grosshandel Nord GmbH</ram:Name>
    <ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">DE 111 222 333</ram:ID></ram:SpecifiedTaxRegistration></ram:SellerTradeParty>
   <ram:BuyerOrderReferencedDocument><ram:IssuerAssignedID>BE10001</ram:IssuerAssignedID></ram:BuyerOrderReferencedDocument>
  </ram:ApplicableHeaderTradeAgreement>
  <ram:ApplicableHeaderTradeSettlement>
   <ram:SpecifiedTradeSettlementPaymentMeans><ram:PayeePartyCreditorFinancialAccount><ram:IBANID>DE02120300000000202051</ram:IBANID></ram:PayeePartyCreditorFinancialAccount></ram:SpecifiedTradeSettlementPaymentMeans>
   <ram:SpecifiedTradePaymentTerms><ram:DueDateDateTime><udt:DateTimeString format="102">20261215</udt:DateTimeString></ram:DueDateDateTime></ram:SpecifiedTradePaymentTerms>
   <ram:SpecifiedTradeSettlementHeaderMonetarySummation><ram:TaxBasisTotalAmount>50.00</ram:TaxBasisTotalAmount>
    <ram:TaxTotalAmount currencyID="EUR">9.50</ram:TaxTotalAmount><ram:GrandTotalAmount>59.50</ram:GrandTotalAmount></ram:SpecifiedTradeSettlementHeaderMonetarySummation>
  </ram:ApplicableHeaderTradeSettlement>
 </rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>"""


def pdf_mit_anhang(name=None, inhalt=None):
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=595, height=842)
    if name:
        w.add_attachment(name, inhalt)
    puffer = io.BytesIO()
    w.write(puffer)
    return puffer.getvalue()


class XRechnungTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("x", password="x")
        f = Firma.laden()
        f.name, f.strasse, f.plz, f.ort = "Autoteile Demo", "Werkstattweg 5", "12345", "Musterstadt"
        f.telefon, f.email, f.iban, f.ust_id = "0123", "info@demo.example", "DE02 1203 0000 0000 2020 51", "DE999999999"
        f.save()
        self.kunde = Kunde.objects.create(name="Werkstatt GmbH", strasse="Ring 1", plz="11111", ort="Stadt",
                                          email="rechnung@werkstatt.example", rabatt_prozent=D("10"))
        a19 = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("9.99"))
        a7 = Artikel.objects.create(artikelnummer="BU1", bezeichnung="Reparaturbuch", vk_netto=D("20.00"), steuersatz=D("7.00"))
        self.re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(self.re, a19, D("3"))
        beleg_logik.artikel_hinzufuegen(self.re, a7, D("1"), rabatt_prozent=D("0"))
        self.re = beleg_logik.abschliessen(self.re, self.user)

    def test_xrechnung_rundreise(self):
        xml = xrechnung(self.re)
        root = ET.fromstring(xml)
        self.assertEqual(root.find(f"{UBL_CBC}CustomizationID").text,
                         "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0")
        self.assertEqual(root.find(f"{UBL_CBC}BuyerReference").text, self.kunde.kundennummer)
        # Das eigene Lesemodul muss die eigene E-Rechnung exakt wieder einlesen
        d = eingang.lese_xml(xml)
        self.assertEqual(d["rechnungsnummer"], self.re.nummer)
        self.assertEqual(d["netto"], self.re.summe_netto)
        self.assertEqual(d["brutto"], self.re.summe_brutto)
        self.assertEqual(d["steuer"], self.re.summe_steuer)
        self.assertEqual(len(d["positionen"]), 2)
        self.assertEqual(sum(p["gesamt_netto"] for p in d["positionen"]), self.re.summe_netto)
        self.assertEqual(eingang.pruefe_rechnung(d), [])
        self.assertIn(b"Rabatt 10 %", xml)

    def test_gutschrift_als_creditnote(self):
        gu = beleg_logik.abschliessen(beleg_logik.weiterfuehren(self.re, Beleg.GUTSCHRIFT, self.user), self.user)
        xml = xrechnung(gu)
        self.assertIn(b"CreditNote", xml[:400])
        d = eingang.lese_xml(xml)
        self.assertTrue(d["gutschrift"])
        self.assertIn(self.re.nummer.encode(), xml)  # Bezug auf die Originalrechnung

    def test_fehlende_angaben(self):
        self.kunde.email = ""
        self.kunde.save()
        self.re.refresh_from_db()
        fehlt = fehlende_angaben(self.re)
        self.assertTrue(any("E-Mail" in f for f in fehlt))
        with self.assertRaises(ValueError):
            xrechnung(self.re)

    def test_download_view(self):
        from django.core.management import call_command
        call_command("einrichten", verbosity=0)
        chef = User.objects.create_user("chef", password="x", is_superuser=True)
        self.client.force_login(chef)
        antwort = self.client.get(reverse("belege:xrechnung", args=[self.re.pk]))
        self.assertEqual(antwort.status_code, 200)
        self.assertIn("XRechnung_", antwort["Content-Disposition"])


class EingangTest(TestCase):
    def test_cii_lesen(self):
        d = eingang.lese_xml(CII_BEISPIEL)
        self.assertEqual(d["rechnungsnummer"], "GH-2026-0815")
        self.assertEqual(str(d["datum"]), "2026-12-01")
        self.assertEqual(d["bestellnummer"], "BE10001")
        self.assertEqual(d["brutto"], D("59.50"))
        self.assertEqual(d["positionen"][0]["menge"], D("2"))

    def test_zugferd_pdf(self):
        d = eingang.lese_datei("rechnung.pdf", pdf_mit_anhang("factur-x.xml", CII_BEISPIEL))
        self.assertEqual(d["rechnungsnummer"], "GH-2026-0815")
        self.assertIn("in PDF", d["format"])

    def test_reines_pdf_ist_keine_erechnung(self):
        with self.assertRaises(eingang.KeineERechnung):
            eingang.lese_datei("scan.pdf", pdf_mit_anhang())


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class EingangsrechnungTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        from django.conf import settings
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user("b", password="x")
        self.l = Lieferant.objects.create(name="Großhandel Nord", ust_id="DE111222333")
        art = Artikel.objects.create(artikelnummer="BR-1", bezeichnung="Bremsbelag", herstellernummer="MB-1")
        la = Lieferantenartikel.objects.create(lieferant=self.l, artikel=art, lieferanten_artnr="N-1",
                                               bezeichnung="Bremsbelag", ek_netto=D("24.00"))
        pos = einkauf_logik.in_bestellung_legen(la, 2, self.user)
        self.b = pos.bestellung
        einkauf_logik.versenden(self.b, self.user, "manuell")
        einkauf_logik.wareneingang(self.b, {pos.pk: D("2")}, "", False, self.user)
        self.b.refresh_from_db()
        # Bestellnummer im Beispiel auf die echte Nummer setzen
        self.xml = CII_BEISPIEL.replace(b"BE10001", self.b.nummer.encode())

    def test_erfassen_zuordnen_abgleich(self):
        r = rechnungen.erfassen(SimpleUploadedFile("rechnung.xml", self.xml), self.user)
        self.assertEqual(r.quelle, Eingangsrechnung.ZUGFERD)
        self.assertEqual(r.lieferant, self.l)  # über USt-IdNr. trotz Leerzeichen
        self.assertEqual(r.bestellung, self.b)  # über die Bestellnummer
        self.assertTrue(r.datei.name)
        zeilen, hinweise = rechnungen.abgleich(r)
        self.assertEqual(zeilen[0]["status"], "abweichung")  # 25,00 berechnet statt 24,00 bestellt
        self.assertIn("Preis", zeilen[0]["text"])
        # Doppelerfassung wird erkannt
        r2 = rechnungen.erfassen(SimpleUploadedFile("nochmal.xml", self.xml), self.user)
        self.assertTrue(any("Doppelerfassung" in h for h in r2.hinweise))

    def test_reines_pdf_ohne_ki(self):
        with self.assertRaises(eingang.KeineERechnung):
            rechnungen.erfassen(SimpleUploadedFile("scan.pdf", pdf_mit_anhang()), self.user)

    def test_oberflaeche(self):
        from django.core.management import call_command
        call_command("einrichten", verbosity=0)
        chef = User.objects.create_user("chef", password="x", is_superuser=True)
        self.client.force_login(chef)
        self.assertEqual(self.client.get(reverse("einkauf:rechnungen")).status_code, 200)
        antwort = self.client.post(reverse("einkauf:rechnungen"), {"datei": SimpleUploadedFile("r.xml", self.xml)})
        r = Eingangsrechnung.objects.get()
        self.assertRedirects(antwort, reverse("einkauf:rechnung", args=[r.pk]))
        seite = self.client.get(reverse("einkauf:rechnung", args=[r.pk]))
        self.assertContains(seite, "Abweichungen")
        self.assertEqual(self.client.get(reverse("einkauf:rechnung_datei", args=[r.pk])).status_code, 200)
        self.client.post(reverse("einkauf:rechnung", args=[r.pk]), {"aktion": "geprueft"})
        r.refresh_from_db()
        self.assertEqual(r.status, Eingangsrechnung.GEPRUEFT)
