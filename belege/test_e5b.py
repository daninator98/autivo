"""E5b: ZUGFeRD (CII + PDF/A-3-Einbettung), PDF-Ansicht, Beleg per E-Mail, Druckvorlage."""
import io
import shutil
import tempfile
import unittest
from decimal import Decimal as D
from unittest import mock
from xml.etree import ElementTree as ET

from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from artikel.models import Artikel
from belege import logik as beleg_logik
from belege import zugferd
from belege.models import Beleg, BelegVersand
from einkauf import eingang
from kern import pdf as kern_pdf
from kern.models import Firma
from kunden.models import Kunde

RAM = "{urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100}"


def leeres_pdf():
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(595, 842)
    aus = io.BytesIO()
    w.write(aus)
    return aus.getvalue()


class Grund(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("buero", password="x", is_superuser=True)
        self.client.force_login(self.user)
        f = Firma.laden()
        f.name, f.strasse, f.plz, f.ort = "Autoteile Demo", "Werkstattweg 5", "12345", "Musterstadt"
        f.telefon, f.email, f.iban, f.bic, f.ust_id = "0123", "info@demo.example", "DE02 1203 0000 0000 2020 51", "BYLADEM1001", "DE999999999"
        f.save()
        self.kunde = Kunde.objects.create(name="Werkstatt GmbH", strasse="Ring 1", plz="11111", ort="Stadt",
                                          email="rechnung@werkstatt.example", rabatt_prozent=D("10"))
        a19 = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("9.99"))
        a7 = Artikel.objects.create(artikelnummer="BU1", bezeichnung="Reparaturbuch", vk_netto=D("20.00"), steuersatz=D("7.00"))
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(re, a19, D("3"))
        beleg_logik.artikel_hinzufuegen(re, a7, D("1"), rabatt_prozent=D("0"))
        self.re = beleg_logik.abschliessen(re, self.user)


class ZugferdTest(Grund):
    def test_cii_rundreise_mit_eigenem_leser(self):
        xml = zugferd.cii_xml(self.re)
        root = ET.fromstring(xml)
        self.assertTrue(root.tag.endswith("CrossIndustryInvoice"))
        self.assertEqual(root.find(f".//{RAM}GuidelineSpecifiedDocumentContextParameter/{RAM}ID").text, "urn:cen.eu:en16931:2017")
        d = eingang.lese_xml(xml)
        self.assertEqual(d["rechnungsnummer"], self.re.nummer)
        self.assertFalse(d["gutschrift"])
        self.assertEqual((d["netto"], d["steuer"], d["brutto"]), (self.re.summe_netto, self.re.summe_steuer, self.re.summe_brutto))
        self.assertEqual(len(d["positionen"]), 2)
        self.assertEqual(sum(p["gesamt_netto"] for p in d["positionen"]), self.re.summe_netto)
        self.assertEqual(d["iban"], "DE02120300000000202051")
        self.assertEqual(eingang.pruefe_rechnung(d), [])
        self.assertIn(b"Rabatt 10 %", xml)
        self.assertEqual(len(root.findall(f".//{RAM}ApplicableHeaderTradeSettlement/{RAM}ApplicableTradeTax")), 2)

    def test_gutschrift_381_mit_bezug(self):
        gu = beleg_logik.abschliessen(beleg_logik.weiterfuehren(self.re, Beleg.GUTSCHRIFT, self.user), self.user)
        xml = zugferd.cii_xml(gu)
        self.assertTrue(eingang.lese_xml(xml)["gutschrift"])
        self.assertIn(self.re.nummer.encode(), xml.split(b"InvoiceReferencedDocument")[1])

    def test_fehlende_angaben(self):
        self.re.kunde.email = ""
        with self.assertRaises(ValueError):
            zugferd.cii_xml(self.re)

    def test_einbetten_pdf_a3(self):
        from pypdf import PdfReader

        xml = zugferd.cii_xml(self.re)
        pdf = zugferd.einbetten(leeres_pdf(), xml, titel="Rechnung X & Y", autor="Autoteile Demo")
        leser = PdfReader(io.BytesIO(pdf))
        self.assertEqual(leser.attachments["factur-x.xml"][0], xml)
        katalog = leser.trailer["/Root"]
        self.assertEqual(katalog["/AF"][0].get_object()["/AFRelationship"], "/Alternative")
        xmp = katalog["/Metadata"].get_object().get_data()
        self.assertIn(b"<pdfaid:part>3</pdfaid:part>", xmp)
        self.assertIn(b"<fx:ConformanceLevel>EN 16931</fx:ConformanceLevel>", xmp)
        self.assertIn(b"Rechnung X &amp; Y", xmp)
        self.assertIn(b"/text#2Fxml", pdf)
        self.assertIn("/ID", leser.trailer)
        # Der Eingangsleser findet die Rechnung im PDF wieder
        self.assertEqual(eingang.lese_xml(eingang.xml_aus_pdf(pdf))["rechnungsnummer"], self.re.nummer)


class PdfUndVersandTest(Grund):
    def test_pdf_aus_wenn_nicht_verfuegbar(self):
        with mock.patch.object(kern_pdf, "verfuegbar", return_value=False):
            antwort = self.client.get(reverse("belege:pdf", args=[self.re.pk]))
        self.assertRedirects(antwort, reverse("belege:detail", args=[self.re.pk]) + "?details=1", fetch_redirect_response=False)

    def test_pdf_ansicht_ist_zugferd(self):
        with mock.patch.object(kern_pdf, "verfuegbar", return_value=True), \
                mock.patch.object(kern_pdf, "html_zu_pdf", return_value=leeres_pdf()) as erzeugen:
            antwort = self.client.get(reverse("belege:pdf", args=[self.re.pk]))
        self.assertEqual(antwort["Content-Type"], "application/pdf")
        self.assertTrue(erzeugen.call_args.kwargs.get("pdf_a3"))
        self.assertIn(self.re.nummer, erzeugen.call_args.args[0])  # die normale Druckseite wurde gerendert
        self.assertIsNotNone(eingang.xml_aus_pdf(antwort.content))

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_senden_mit_pdf(self):
        with mock.patch.object(kern_pdf, "verfuegbar", return_value=True), \
                mock.patch.object(kern_pdf, "html_zu_pdf", return_value=leeres_pdf()):
            seite = self.client.get(reverse("belege:senden", args=[self.re.pk]))
            self.assertContains(seite, "rechnung@werkstatt.example")
            self.assertContains(seite, f"unsere Rechnung {self.re.nummer}")
            self.client.post(reverse("belege:senden", args=[self.re.pk]), {
                "an": "rechnung@werkstatt.example", "betreff": "Rechnung", "text": "Hallo", "pdf": "on", "bcc": "archiv@demo.example"})
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.bcc, ["archiv@demo.example"])
        self.assertEqual(m.attachments[0][0], f"{self.re.nummer}.pdf")
        v = BelegVersand.objects.get()
        self.assertTrue(v.ok)
        self.assertEqual(v.anhaenge, "PDF (ZUGFeRD)")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_senden_ohne_pdf_nur_xrechnung(self):
        with mock.patch.object(kern_pdf, "verfuegbar", return_value=False):
            antwort = self.client.post(reverse("belege:senden", args=[self.re.pk]),
                                       {"an": "a@b.example", "betreff": "R", "text": "x", "pdf": "on"})
            self.assertContains(antwort, "mindestens einen Anhang")  # PDF-Feld ist gesperrt
            self.client.post(reverse("belege:senden", args=[self.re.pk]),
                             {"an": "a@b.example", "betreff": "R", "text": "x", "xrechnung": "on"})
        self.assertEqual(mail.outbox[0].attachments[0][0], f"XRechnung_{self.re.nummer}.xml")

    def test_entwurf_nicht_senden(self):
        entwurf = Beleg.objects.create(typ=Beleg.ANGEBOT, kunde=self.kunde)
        antwort = self.client.get(reverse("belege:senden", args=[entwurf.pk]))
        self.assertRedirects(antwort, reverse("belege:detail", args=[entwurf.pk]) + "?details=1", fetch_redirect_response=False)


class DruckvorlageTest(Grund):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)

    def test_logo_farbe_und_texte(self):
        with self.settings(MEDIA_ROOT=self.media):
            f = Firma.laden()
            f.logo = SimpleUploadedFile("logo.svg", b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
            f.druck_farbe, f.druck_schlusstext, f.druck_fusszeile = "#cc0000", "Es gelten unsere AGB.", "Amtsgericht Musterstadt HRB 1"
            f.save()
            seite = self.client.get(reverse("belege:druck", args=[self.re.pk]))
        self.assertContains(seite, "data:image/svg+xml;base64,")
        self.assertContains(seite, "#cc0000")
        self.assertContains(seite, "Es gelten unsere AGB.")
        self.assertContains(seite, "Amtsgericht Musterstadt HRB 1")

    def test_farbe_wird_geprueft(self):
        from django.core.exceptions import ValidationError

        f = Firma.laden()
        f.druck_farbe = "red;}body{display:none"
        with self.assertRaises(ValidationError):
            f.full_clean()


@unittest.skipUnless(kern_pdf.verfuegbar(), "WeasyPrint/Pango nicht installiert (Windows-Entwicklungsrechner)")
class EchtesPdfTest(Grund):
    """Läuft auf dem Server: echtes PDF mit WeasyPrint."""

    def test_rechnung_als_zugferd_pdf(self):
        antwort = self.client.get(reverse("belege:pdf", args=[self.re.pk]))
        self.assertTrue(antwort.content.startswith(b"%PDF"))
        self.assertEqual(eingang.lese_xml(eingang.xml_aus_pdf(antwort.content))["brutto"], self.re.summe_brutto)

    def test_keine_fremden_quellen(self):
        pdf = kern_pdf.html_zu_pdf('<img src="https://example.com/x.png"><p>Hallo</p>')
        self.assertTrue(pdf.startswith(b"%PDF"))
