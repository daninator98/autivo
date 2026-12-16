"""E-Rechnung: Zahlungsweg (bar/Karte/Lastschrift/Überweisung), Kostenstelle, Käuferkennung, Bestellnr., Format je Kunde,
Prüfliste „E-Rechnung bereit?“."""
from datetime import date
from unittest import mock
from xml.etree import ElementTree as ET

from django.core import mail
from django.test import override_settings
from django.urls import reverse

from belege import versand, zugferd
from belege.erechnung import fehlende_angaben, xrechnung
from belege.models import Beleg, BelegVersand
from belege.test_e5b import RAM, Grund, leeres_pdf
from kern import pdf as kern_pdf
from kern.models import Firma
from kunden.models import BAR, KARTE, LASTSCHRIFT
from sepa.models import SepaMandat

CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"
CAC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}"


class ZahlungswegTest(Grund):
    def rechnung(self, zahlungsart):
        Beleg.objects.filter(pk=self.re.pk).update(zahlungsart=zahlungsart)  # Testabkürzung am abgeschlossenen Beleg
        return Beleg.objects.get(pk=self.re.pk)

    def test_ueberweisung_wie_bisher(self):
        ubl = ET.fromstring(xrechnung(self.re))
        self.assertEqual(ubl.find(f"{CAC}PaymentMeans/{CBC}PaymentMeansCode").text, "58")
        self.assertIsNotNone(ubl.find(f"{CAC}PaymentMeans/{CAC}PayeeFinancialAccount"))
        self.assertEqual(ubl.find(f"{CAC}LegalMonetaryTotal/{CBC}PayableAmount").text, f"{self.re.summe_brutto:.2f}")

    def test_bar_ohne_ueberweisungshinweis_und_bezahlt(self):
        re = self.rechnung(BAR)
        ubl = ET.fromstring(xrechnung(re))
        self.assertEqual(ubl.find(f"{CAC}PaymentMeans/{CBC}PaymentMeansCode").text, "10")
        self.assertIsNone(ubl.find(f"{CAC}PaymentMeans/{CAC}PayeeFinancialAccount"))
        self.assertIsNone(ubl.find(f"{CBC}DueDate"))
        self.assertEqual(ubl.find(f"{CAC}LegalMonetaryTotal/{CBC}PrepaidAmount").text, f"{re.summe_brutto:.2f}")
        self.assertEqual(ubl.find(f"{CAC}LegalMonetaryTotal/{CBC}PayableAmount").text, "0.00")
        self.assertIn("Barzahlung bezahlt", ubl.find(f"{CAC}PaymentTerms/{CBC}Note").text)
        cii = ET.fromstring(zugferd.cii_xml(re))
        self.assertEqual(cii.find(f".//{RAM}SpecifiedTradeSettlementPaymentMeans/{RAM}TypeCode").text, "10")
        self.assertIsNone(cii.find(f".//{RAM}PayeePartyCreditorFinancialAccount"))
        self.assertEqual(cii.find(f".//{RAM}DuePayableAmount").text, "0.00")
        self.assertEqual(cii.find(f".//{RAM}TotalPrepaidAmount").text, f"{re.summe_brutto:.2f}")

    def test_bar_braucht_keine_iban(self):
        Firma.objects.update(iban="")
        self.assertTrue(any("IBAN" in f for f in fehlende_angaben(self.re)))
        self.assertFalse(any("IBAN" in f for f in fehlende_angaben(self.rechnung(BAR))))

    def test_karte(self):
        cii = ET.fromstring(zugferd.cii_xml(self.rechnung(KARTE)))
        self.assertEqual(cii.find(f".//{RAM}SpecifiedTradeSettlementPaymentMeans/{RAM}TypeCode").text, "ZZZ")
        self.assertIn("Karte", cii.find(f".//{RAM}SpecifiedTradeSettlementPaymentMeans/{RAM}Information").text)

    def test_lastschrift_mit_mandat_und_glaeubiger_id(self):
        m = SepaMandat.objects.create(kunde=self.kunde, kontoinhaber="Werkstatt GmbH", iban="DE89370400440532013000",
                                      unterschrieben_am=date(2026, 1, 2))
        re = self.rechnung(LASTSCHRIFT)
        self.assertEqual(ET.fromstring(xrechnung(re)).find(f"{CAC}PaymentMeans/{CBC}PaymentMeansCode").text, "58")  # ohne Gläubiger-ID
        Firma.objects.update(sepa_glaeubiger_id="DE98ZZZ09999999999")
        ubl = ET.fromstring(xrechnung(re))
        self.assertEqual(ubl.find(f"{CAC}PaymentMeans/{CBC}PaymentMeansCode").text, "59")
        self.assertEqual(ubl.find(f"{CAC}PaymentMeans/{CAC}PaymentMandate/{CBC}ID").text, m.referenz)
        self.assertEqual(ubl.find(f"{CAC}PaymentMeans/{CAC}PaymentMandate/{CAC}PayerFinancialAccount/{CBC}ID").text,
                         "DE89370400440532013000")
        self.assertEqual(ubl.find(f".//{CAC}AccountingSupplierParty//{CAC}PartyIdentification/{CBC}ID").text, "DE98ZZZ09999999999")
        cii = ET.fromstring(zugferd.cii_xml(re))
        self.assertEqual(cii.find(f".//{RAM}CreditorReferenceID").text, "DE98ZZZ09999999999")
        self.assertEqual(cii.find(f".//{RAM}DirectDebitMandateID").text, m.referenz)
        self.assertEqual(cii.find(f".//{RAM}PayerPartyDebtorFinancialAccount/{RAM}IBANID").text, "DE89370400440532013000")


class KundenangabenTest(Grund):
    def test_kostenstelle_kaeuferkennung_bestellnummer(self):
        ubl = ET.fromstring(xrechnung(self.re))
        self.assertIsNone(ubl.find(f"{CBC}AccountingCost"))
        self.assertEqual(ubl.find(f".//{CAC}AccountingCustomerParty//{CAC}PartyIdentification/{CBC}ID").text,
                         self.kunde.kundennummer)
        self.kunde.kostenstelle, self.kunde.erechnung_kaeufer_id = "KST-4711", "LIEF-0815"
        self.kunde.save()
        Beleg.objects.filter(pk=self.re.pk).update(bestellnummer="PO-123")
        re = Beleg.objects.get(pk=self.re.pk)
        ubl = ET.fromstring(xrechnung(re))
        self.assertEqual(ubl.find(f"{CBC}AccountingCost").text, "KST-4711")
        self.assertEqual(ubl.find(f".//{CAC}AccountingCustomerParty//{CAC}PartyIdentification/{CBC}ID").text, "LIEF-0815")
        self.assertEqual(ubl.find(f"{CAC}OrderReference/{CBC}ID").text, "PO-123")
        cii = ET.fromstring(zugferd.cii_xml(re))
        self.assertEqual(cii.find(f".//{RAM}ReceivableSpecifiedTradeAccountingAccount/{RAM}ID").text, "KST-4711")
        self.assertEqual(cii.find(f".//{RAM}BuyerTradeParty/{RAM}ID").text, "LIEF-0815")
        self.assertEqual(cii.find(f".//{RAM}BuyerOrderReferencedDocument/{RAM}IssuerAssignedID").text, "PO-123")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class FormatTest(Grund):
    def senden(self, **felder):
        with mock.patch.object(kern_pdf, "verfuegbar", return_value=True), \
                mock.patch.object(kern_pdf, "html_zu_pdf", return_value=leeres_pdf()):
            self.client.post(reverse("belege:senden", args=[self.re.pk]),
                             {"an": "r@w.example", "betreff": "R", "text": "x", **felder})
        return mail.outbox[-1]

    def test_startwerte_je_format(self):
        with mock.patch.object(kern_pdf, "verfuegbar", return_value=True):
            self.assertEqual((versand.startwerte(self.re)["pdf"], versand.startwerte(self.re)["xrechnung"]), (True, False))
            for fmt, erwartet in [("getrennt", (True, True)), ("xml", (False, True))]:
                self.kunde.erechnung_format = fmt
                self.kunde.save()
                re = Beleg.objects.get(pk=self.re.pk)
                w = versand.startwerte(re)
                self.assertEqual((w["pdf"], w["xrechnung"]), erwartet, fmt)

    def test_getrennt_pdf_ohne_einbettung(self):
        m = self.senden(pdf="on", xrechnung="on")
        self.assertEqual([a[0] for a in m.attachments], [f"{self.re.nummer}.pdf", f"XRechnung_{self.re.nummer}.xml"])
        self.assertEqual(BelegVersand.objects.get().anhaenge, "PDF, XRechnung")

    def test_nur_pdf_ist_zugferd(self):
        self.senden(pdf="on")
        self.assertEqual(BelegVersand.objects.get().anhaenge, "PDF (ZUGFeRD)")


class PruefListeTest(Grund):
    def test_seite_und_hinweise(self):
        seite = self.client.get(reverse("belege:erechnung_check"))
        self.assertContains(seite, "E-Rechnung bereit?")
        self.assertContains(seite, "Firmendaten vollständig")
        self.kunde.typ, self.kunde.email = "firma", ""
        self.kunde.save()
        Firma.objects.update(iban="")
        seite = self.client.get(reverse("belege:erechnung_check"))
        self.assertContains(seite, "Noch nicht alles bereit")
        self.assertContains(seite, "Werkstatt GmbH")
        self.assertContains(self.client.get(reverse("einstellungen") + "?k=verkauf"), "E-Rechnung bereit?")

    def test_gesperrt_fuer_theke(self):
        from django.contrib.auth.models import Group, User

        u = User.objects.create_user("theke", password="x")
        u.groups.add(Group.objects.get_or_create(name="Theke")[0])
        self.client.force_login(u)
        self.assertIn(self.client.get(reverse("belege:erechnung_check")).status_code, (302, 403))


del Grund  # nicht doppelt laufen lassen
