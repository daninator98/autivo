"""E6: SEPA mit Einzel- und Sammelrechnungen, Zusammenfassen je Kunde, Erst-/Folgelastschrift, CORE/B2B,
Vorabankündigung, Rücklastschrift; Sammelrechnung aus Lieferscheinen und Aufträgen über einen Zeitraum."""
from datetime import date
from decimal import Decimal as D
from xml.etree import ElementTree as ET

from django.urls import reverse

from belege import logik as beleg_logik
from belege.models import Beleg, Position
from kern.test_wuensche import Grundlage
from kunden.models import Kunde
from lager.models import Lagerbewegung

from . import logik
from .models import LastschriftPosten, SepaMandat

NS = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.008.001.08"}


class SepaE6Test(Grundlage):
    def setUp(self):
        super().setUp()
        self.kunde.email, self.kunde.kontaktkanal = "mueller@example.org", "email"
        self.kunde.save()
        self.mandat = SepaMandat.objects.create(kunde=self.kunde, kontoinhaber="Werkstatt Müller",
                                                iban="DE89 3704 0044 0532 0130 00", unterschrieben_am=date(2026, 11, 1))
        self.firma2 = Kunde.objects.create(name="Autohaus B2B GmbH", ort="Ort")
        self.mandat2 = SepaMandat.objects.create(kunde=self.firma2, kontoinhaber="Autohaus B2B GmbH",
                                                 iban="DE02120300000000202051", unterschrieben_am=date(2026, 1, 1),
                                                 art=SepaMandat.B2B, schon_genutzt=True)
        self.einzel = self._beleg(Beleg.RECHNUNG, self.kunde, "2")
        ls1, ls2 = self._beleg(Beleg.LIEFERSCHEIN, self.kunde, "1"), self._beleg(Beleg.LIEFERSCHEIN, self.kunde, "3")
        self.sammel = beleg_logik.abschliessen(beleg_logik.sammelrechnung([ls1, ls2], self.chef), self.chef)
        self.b2b = self._beleg(Beleg.RECHNUNG, self.firma2, "4")

    def _beleg(self, typ, kunde, menge):
        b = Beleg.objects.create(typ=typ, kunde=kunde)
        beleg_logik.artikel_hinzufuegen(b, self.filter, D(menge))
        return beleg_logik.abschliessen(b, self.chef)

    def test_zusammengefasst_mit_einzel_und_sammelrechnung(self):
        kandidaten = [k["rechnung"] for k in logik.kandidaten()]
        self.assertCountEqual(kandidaten, [self.einzel, self.sammel, self.b2b])
        lauf = logik.lauf_erstellen(kandidaten, logik.fruehestes_einzugsdatum(), self.chef, zusammenfassen=True)
        root = ET.fromstring(lauf.xml.encode())
        self.assertEqual(root.find("p:CstmrDrctDbtInitn/p:GrpHdr/p:NbOfTxs", NS).text, "2")  # 2 Einzüge, 3 Rechnungen
        bloecke = {(pi.find("p:PmtTpInf/p:LclInstrm/p:Cd", NS).text, pi.find("p:PmtTpInf/p:SeqTp", NS).text): pi
                   for pi in root.findall(".//p:PmtInf", NS)}
        self.assertEqual(set(bloecke), {("CORE", "FRST"), ("B2B", "RCUR")})
        tx = bloecke[("CORE", "FRST")].find("p:DrctDbtTxInf", NS)
        self.assertEqual(tx.find("p:InstdAmt", NS).text, f"{self.einzel.summe_brutto + self.sammel.summe_brutto:.2f}")
        zweck = tx.find("p:RmtInf/p:Ustrd", NS).text
        self.assertIn(self.einzel.nummer, zweck)
        self.assertIn(self.sammel.nummer, zweck)
        self.assertEqual((lauf.anzahl, lauf.posten.count()), (2, 3))
        # Vorabankündigung: Kunde mit E-Mail wartet, Kunde ohne Kontakt übersprungen
        from werkstatt.models import Nachricht

        vorab = {n.kunde: n for n in Nachricht.objects.filter(ausloeser="sepa_vorab")}
        self.assertEqual(vorab[self.kunde].status, Nachricht.WARTEND)
        self.assertIn(self.mandat.referenz, vorab[self.kunde].text)
        self.assertEqual(vorab[self.firma2].status, Nachricht.UEBERSPRUNGEN)
        # eingezogen, dann Rücklastschrift auf den zusammengefassten Einzug: beide Rechnungen wieder offen
        logik.als_eingezogen_buchen(lauf, self.chef)
        self.assertEqual(Beleg.objects.get(pk=self.einzel.pk).offen, D("0"))
        p = lauf.posten.get(rechnung=self.einzel)
        self.assertEqual(logik.ruecklastschrift(p, self.chef), 2)
        self.assertEqual(Beleg.objects.get(pk=self.einzel.pk).offen, self.einzel.summe_brutto)
        self.assertEqual(Beleg.objects.get(pk=self.sammel.pk).offen, self.sammel.summe_brutto)
        self.assertEqual(Beleg.objects.get(pk=self.b2b.pk).offen, D("0"))
        self.assertEqual(self.mandat.sequenz, "FRST")  # nach Rückgabe wieder Erstlastschrift
        self.client.force_login(self.chef)
        self.assertContains(self.client.get(reverse("sepa:lauf", args=[lauf.pk])), "Vorabankündigung")

    def test_einzeln_und_folgelastschrift(self):
        lauf = logik.lauf_erstellen([self.einzel, self.sammel], logik.fruehestes_einzugsdatum(), self.chef)
        self.assertEqual(lauf.anzahl, 2)
        self.assertEqual(set(lauf.posten.values_list("sequenz", flat=True)), {"FRST"})
        logik.als_eingezogen_buchen(lauf, self.chef)
        self.assertEqual(self.mandat.sequenz, "RCUR")  # danach Folgelastschrift
        neu = self._beleg(Beleg.RECHNUNG, self.kunde, "1")
        lauf2 = logik.lauf_erstellen([neu], logik.fruehestes_einzugsdatum(), self.chef)
        self.assertIn("<SeqTp>RCUR</SeqTp>", lauf2.xml)

    def test_seite_und_mandatsformular(self):
        self.client.force_login(self.chef)
        seite = self.client.get(reverse("sepa:liste"))
        self.assertContains(seite, "zusammenfassen")
        self.client.post(reverse("sepa:liste"), {"rechnung": [self.einzel.pk, self.sammel.pk], "zusammenfassen": "1",
                                                 "faellig": logik.fruehestes_einzugsdatum().isoformat()})
        self.assertTrue(LastschriftPosten.objects.filter(rechnung=self.sammel).exists())
        k3 = Kunde.objects.create(name="Neu", ort="X")
        self.client.post(reverse("sepa:mandat", args=[k3.pk]), {"kontoinhaber": "Neu", "iban": "DE89370400440532013000",
                                                                "unterschrieben_am": "2026-12-01", "art": "B2B"})
        self.assertEqual(k3.sepa_mandate.get().art, "B2B")


class SammelrechnungAuftraegeTest(Grundlage):
    def test_lieferscheine_und_auftraege_zeitraum(self):
        ls = Beleg.objects.create(typ=Beleg.LIEFERSCHEIN, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(ls, self.filter, D("1"))
        ls = beleg_logik.abschliessen(ls, self.chef)
        au = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(au, self.ate, D("1"))
        p2 = beleg_logik.artikel_hinzufuegen(au, self.trw, D("2"))
        p2.status = Position.RUECKSTAND
        p2.save()
        au = beleg_logik.abschliessen(au, self.chef)
        self.assertIn(au, beleg_logik.offene_auftraege(self.kunde))
        self.client.force_login(self.chef)
        heute = ls.datum.isoformat()
        seite = self.client.get(reverse("belege:sammelrechnung"), {"von": heute, "bis": heute, "auftraege": "1"})
        self.assertContains(seite, au.nummer)
        self.assertContains(seite, ls.nummer)
        self.assertNotContains(self.client.get(reverse("belege:sammelrechnung"), {"bis": "2000-01-01"}), ls.nummer)
        self.client.post(reverse("belege:sammelrechnung"), {"beleg": [ls.pk, au.pk]})
        re = Beleg.objects.get(typ=Beleg.RECHNUNG)
        self.assertEqual(sorted(re.positionen.values_list("artikelnummer", flat=True)), ["BR-1", "FI-1"])  # ohne Rückstand
        vorher = set(Lagerbewegung.objects.values_list("pk", flat=True))
        beleg_logik.abschliessen(re, self.chef)
        neu = Lagerbewegung.objects.exclude(pk__in=vorher)
        self.assertEqual(list(neu.values_list("artikel__artikelnummer", flat=True)), ["BR-1"])  # LS hat schon gebucht
        self.assertNotIn(au, beleg_logik.offene_auftraege(self.kunde))
        self.assertNotIn(ls, beleg_logik.offene_lieferscheine(self.kunde))
