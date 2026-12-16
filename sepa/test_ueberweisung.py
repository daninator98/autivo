"""Paket 4: Sammelüberweisung pain.001 – Lieferantenrechnungen (minus Gutschriften) und Erstattungen an Kunden."""
from decimal import Decimal as D
from unittest import mock
from xml.etree import ElementTree as ET

from django.urls import reverse
from django.utils import timezone

from belege import logik as beleg_logik
from belege.models import Beleg, Zahlung
from einkauf.models import Eingangsrechnung, Lieferant
from kern.test_wuensche import Grundlage

from . import logik
from . import ueberweisung as ue
from .models import Ueberweisungslauf

NS = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"}


class UeberweisungTest(Grundlage):
    def setUp(self):
        super().setUp()
        self.l = Lieferant.objects.create(name="Großhandel Nord", iban="DE02 1203 0000 0000 2020 51")
        heute = timezone.localdate()
        self.r1 = self._er("A-1", "119.00")
        self.r2 = self._er("A-2", "59.50")
        self.gs = self._er("G-1", "11.90", gutschrift=True)
        self._er("offen", "5", status=Eingangsrechnung.OFFEN)  # nicht freigegeben
        self.ohne_iban = Eingangsrechnung.objects.create(lieferant_name="Fremd GmbH", rechnungsnummer="X", datum=heute,
                                                         brutto=D("10"), quelle="manuell", datei="x.pdf",
                                                         status=Eingangsrechnung.GEPRUEFT)
        # Kunde zahlt Rechnung, bekommt danach eine Gutschrift -> Guthaben
        self.kunde.iban = "DE89370400440532013000"
        self.kunde.save()
        re_ = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(re_, self.filter, D("2"))
        self.re = beleg_logik.abschliessen(re_, self.chef)
        Zahlung.objects.create(rechnung=self.re, datum=heute, betrag=self.re.summe_brutto)
        self.gu = beleg_logik.abschliessen(beleg_logik.weiterfuehren(self.re, Beleg.GUTSCHRIFT, self.chef), self.chef)
        self.tag = heute
        while not logik.ist_bankarbeitstag(self.tag):
            self.tag += timezone.timedelta(days=1)

    def _er(self, nr, brutto, gutschrift=False, status=Eingangsrechnung.GEPRUEFT):
        return Eingangsrechnung.objects.create(lieferant=self.l, rechnungsnummer=nr, datum=timezone.localdate(),
                                               brutto=D(brutto), gutschrift=gutschrift, quelle="manuell", datei="x.pdf",
                                               status=status)

    def test_posten(self):
        lief = {p["empfaenger"]: p for p in ue.lieferanten_posten()}
        nord = lief["Großhandel Nord"]
        self.assertEqual(nord["betrag"], D("166.60"))  # 119 + 59,50 − 11,90
        self.assertEqual(nord["iban"], "DE02120300000000202051")
        self.assertIn("Gs G-1", nord["zweck"])
        self.assertIn("IBAN", lief["Fremd GmbH"]["fehler"])
        (k,) = ue.kunden_posten()
        self.assertEqual((k["kundenrechnung"], k["betrag"], k["iban"]), (self.re, self.re.summe_brutto, "DE89370400440532013000"))

    def test_lauf_datei_und_buchen(self):
        schluessel = [p["schluessel"] for p in ue.lieferanten_posten() + ue.kunden_posten() if not p["fehler"]]
        lauf = ue.lauf_erstellen(schluessel, self.tag, self.chef)
        root = ET.fromstring(lauf.xml.encode())
        self.assertEqual(root.find("p:CstmrCdtTrfInitn/p:GrpHdr/p:NbOfTxs", NS).text, "2")
        self.assertEqual(root.find(".//p:PmtInf/p:PmtMtd", NS).text, "TRF")
        betraege = sorted(e.text for e in root.findall(".//p:CdtTrfTxInf/p:Amt/p:InstdAmt", NS))
        self.assertEqual(betraege, sorted(["166.60", f"{self.re.summe_brutto:.2f}"]))
        self.assertEqual(root.find(".//p:GrpHdr/p:CtrlSum", NS).text, f"{D('166.60') + self.re.summe_brutto:.2f}")
        # schon im Lauf -> nicht mehr vorgeschlagen
        self.assertEqual([p["empfaenger"] for p in ue.lieferanten_posten()], ["Fremd GmbH"])
        self.assertEqual(ue.kunden_posten(), [])
        ue.als_ausgefuehrt_buchen(lauf, self.chef)
        self.r1.refresh_from_db()
        self.assertEqual(self.r1.status, Eingangsrechnung.BEZAHLT)
        self.re.refresh_from_db()
        self.assertEqual(self.re.offen, D("0"))
        with self.assertRaises(logik.SepaFehler):
            ue.als_ausgefuehrt_buchen(lauf, self.chef)

    def test_verwerfen_und_fehler(self):
        with self.assertRaises(logik.SepaFehler):
            ue.lauf_erstellen([], self.tag, self.chef)
        with self.assertRaises(logik.SepaFehler):
            ue.lauf_erstellen(["LFremd GmbH"], self.tag, self.chef)  # ohne IBAN
        lauf = ue.lauf_erstellen([f"L{self.l.pk}"], self.tag, self.chef)
        ue.lauf_verwerfen(lauf)
        self.assertFalse(Ueberweisungslauf.objects.exists())
        self.assertIn("Großhandel Nord", [p["empfaenger"] for p in ue.lieferanten_posten()])

    def test_seiten(self):
        self.client.force_login(self.chef)
        self.assertContains(self.client.get(reverse("sepa:ueberweisungen")), "Großhandel Nord")
        antwort = self.client.post(reverse("sepa:ueberweisungen"), {"posten": [f"L{self.l.pk}"], "ausfuehrung": self.tag.isoformat()})
        lauf = Ueberweisungslauf.objects.get()
        self.assertRedirects(antwort, reverse("sepa:ueberweisungslauf", args=[lauf.pk]))
        datei = self.client.get(reverse("sepa:ueberweisungsdatei", args=[lauf.pk]))
        self.assertIn(b"pain.001.001.09", datei.content)
        self.client.force_login(self.theke)
        self.assertIn(self.client.get(reverse("sepa:ueberweisungen")).status_code, (302, 403))


class UstIdTest(Grundlage):
    def setUp(self):
        super().setUp()
        from kern.models import Firma

        f = Firma.laden()
        f.ust_id = "DE123456789"
        f.save()
        self.kunde.ust_id, self.kunde.ort, self.kunde.strasse, self.kunde.plz = "ATU12345678", "Wien", "Ring 1", "1010"
        self.kunde.save()

    def test_qualifiziert_gueltig_mit_abweichung(self):
        from kern import ustid
        from kern.models import UstIdGesperrt

        antwort = {"id": "x", "anfrageZeitpunkt": "2026-12-10T10:00:00", "status": "evatr-0000",
                   "ergFirmenname": "A", "ergOrt": "B", "ergPlz": "A", "ergStrasse": "D"}
        with mock.patch.object(ustid, "abfrage_senden", return_value=(200, antwort)) as senden:
            p = ustid.pruefen(self.kunde, self.chef)
        gesendet = senden.call_args[0][0]
        self.assertEqual((gesendet["anfragendeUstid"], gesendet["angefragteUstid"], gesendet["ort"]), ("DE123456789", "ATU12345678", "Wien"))
        self.assertTrue(p.gueltig and p.qualifiziert)
        self.assertIn("abweichend: ort", p.meldung)
        with self.assertRaises(UstIdGesperrt):
            p.save()
        with self.assertRaises(UstIdGesperrt):
            p.delete()

    def test_ungueltig_und_nicht_abfragbar(self):
        from kern import ustid

        with mock.patch.object(ustid, "abfrage_senden", return_value=(404, {"status": "evatr-2001", "anfrageZeitpunkt": "x"})):
            p = ustid.pruefen(self.kunde)
        self.assertFalse(p.gueltig)
        self.assertIn("nicht vergeben", p.meldung)
        with mock.patch.object(ustid, "abfrage_senden", return_value=(503, {"status": "evatr-1001"})):
            with self.assertRaises(ustid.UstIdFehler):
                ustid.pruefen(self.kunde)
        self.kunde.ust_id = "DE999999999"
        with self.assertRaises(ustid.UstIdFehler):
            ustid.pruefen(self.kunde)

    def test_seite(self):
        from kern import ustid

        self.client.force_login(self.chef)
        with mock.patch.object(ustid, "abfrage_senden", return_value=(200, {"status": "evatr-0000", "anfrageZeitpunkt": "x"})):
            self.client.post(reverse("ustid", args=["kunde", self.kunde.pk]))
        self.assertContains(self.client.get(reverse("ustid", args=["kunde", self.kunde.pk])), "ist gültig")
        self.assertContains(self.client.get(reverse("kunden:detail", args=[self.kunde.pk])), "geprüft")
        l = Lieferant.objects.create(name="EU-Lieferant", ust_id="FR12345678901")
        self.assertContains(self.client.get(reverse("einkauf:lieferant", args=[l.pk])), "USt-IdNr. beim BZSt prüfen")
