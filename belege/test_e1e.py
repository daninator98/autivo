"""E1e: Anzahlung/Schlussrechnung, Versandkosten nach Gewicht, Rücknahmegebühr."""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel
from kern.models import Firma
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from . import logik
from .erechnung import xrechnung
from .models import Beleg


class E1eTest(TestCase):
    def setUp(self):
        self.firma = Firma.laden()
        for feld, wert in {"name": "Demo", "strasse": "Werkstr. 1", "plz": "10115", "ort": "Berlin", "telefon": "030 1",
                           "email": "info@demo.test", "iban": "DE89370400440532013000", "ust_id": "DE123456789"}.items():
            setattr(self.firma, feld, wert)
        self.firma.save()
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.kunde = Kunde.objects.create(name="Werkstatt Müller", strasse="Hauptstr. 1", plz="12345", ort="Musterstadt",
                                          email="werkstatt@demo.test")
        self.motor = Artikel.objects.create(artikelnummer="M1", bezeichnung="Austauschmotor", vk_netto=D("1000"),
                                            gewicht_kg=D("8"))
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10"), gewicht_kg=D("0.5"))
        buchen(self.motor, 5, Lagerbewegung.ZUGANG)
        buchen(self.filter, 50, Lagerbewegung.ZUGANG)

    def beleg(self, typ, *artikel_menge, abschliessen=False):
        b = Beleg.objects.create(typ=typ, kunde=self.kunde)
        for a, m in artikel_menge:
            logik.artikel_hinzufuegen(b, a, D(m))
        return logik.abschliessen(b, self.chef) if abschliessen else b

    # ---- Anzahlung ----
    def test_anzahlung_und_schlussrechnung(self):
        au = self.beleg(Beleg.AUFTRAG, (self.motor, "1"), abschliessen=True)       # 1190 € brutto
        r = self.client.post(reverse("belege:anzahlung", args=[au.pk]), {"betrag": "500,00"})
        az = Beleg.objects.get(ist_anzahlung=True)
        self.assertRedirects(r, reverse("belege:detail", args=[az.pk]))
        az = logik.abschliessen(az, self.chef)
        self.assertEqual(az.summe_brutto, D("500.00"))
        self.assertEqual(self.motor.bestand, D("5"))                                 # Anzahlung bucht kein Lager
        self.assertContains(self.client.get(reverse("belege:druck", args=[az.pk])), "Anzahlungsrechnung")
        self.assertEqual(logik.angezahlt(au), D("500.00"))
        re = logik.weiterfuehren(au, Beleg.RECHNUNG, self.chef)
        abzug = re.positionen.get(artikelnummer=logik.ANZAHLUNG_NR)
        self.assertEqual(abzug.einzelpreis_netto, D("-420.17"))
        self.assertIn(az.nummer, abzug.bezeichnung)
        re = logik.abschliessen(re, self.chef)
        self.assertEqual(re.summe_brutto, D("690.00"))                              # 1190 − 500
        self.assertEqual(self.motor.bestand, D("4"))
        xml = xrechnung(re)                                                           # Minuszeile bleibt gültiges XML
        self.assertIn(b"-420.17", xml if isinstance(xml, bytes) else xml.encode())
        # zweite Schlussrechnung würde die Anzahlung nicht noch einmal abziehen
        self.assertFalse(logik.anzahlungen(au).exists())

    def test_anzahlung_grenzen(self):
        au = self.beleg(Beleg.AUFTRAG, (self.filter, "1"), abschliessen=True)       # 11,90 €
        with self.assertRaises(logik.BelegFehler):
            logik.anzahlungsrechnung(au, D("20"), self.chef)
        with self.assertRaises(logik.BelegFehler):
            logik.anzahlungsrechnung(self.beleg(Beleg.AUFTRAG, (self.filter, "1")), D("5"), self.chef)  # Entwurf

    # ---- Versand ----
    def test_versandkosten_nach_staffel(self):
        self.firma.versand_staffel = "2: 4,90\n10: 6,90\n31,5: 9,90"
        self.firma.save()
        au = self.beleg(Beleg.AUFTRAG, (self.filter, "3"))                           # 1,5 kg
        self.client.post(reverse("belege:versand", args=[au.pk]))
        v = au.positionen.get(artikelnummer=logik.VERSAND_NR)
        self.assertEqual(v.einzelpreis_netto, D("4.90"))
        logik.artikel_hinzufuegen(au, self.motor, D("1"))                             # 9,5 kg
        logik.versand_setzen(au)
        self.assertEqual(au.positionen.filter(artikelnummer=logik.VERSAND_NR).count(), 1)
        self.assertEqual(au.positionen.get(artikelnummer=logik.VERSAND_NR).einzelpreis_netto, D("6.90"))
        logik.artikel_hinzufuegen(au, self.motor, D("3"))                             # 33,5 kg
        with self.assertRaises(logik.BelegFehler):
            logik.versand_setzen(au)

    def test_versandfrei_ab(self):
        self.firma.versand_staffel, self.firma.versand_frei_ab = "31,5: 9,90", D("500")
        self.firma.save()
        au = self.beleg(Beleg.AUFTRAG, (self.motor, "1"))
        logik.versand_setzen(au)
        v = au.positionen.get(artikelnummer=logik.VERSAND_NR)
        self.assertEqual((v.einzelpreis_netto, v.bezeichnung), (D("0"), "Versandkosten (frei)"))

    def test_staffel_parsen(self):
        self.firma.versand_staffel = "10: 6,90\nunsinn\n2:4.90 · 31,5: 9,90"
        self.assertEqual(self.firma.versand_stufen(), [(D("2"), D("4.90")), (D("10"), D("6.90")), (D("31.5"), D("9.90"))])

    # ---- Rücknahmegebühr ----
    def test_ruecknahmegebuehr(self):
        re = self.beleg(Beleg.RECHNUNG, (self.motor, "1"), abschliessen=True)
        gu = logik.weiterfuehren(re, Beleg.GUTSCHRIFT, self.chef)
        self.client.post(reverse("belege:rueckgabegebuehr", args=[gu.pk]), {"prozent": "10"})
        g = gu.positionen.get(artikelnummer=logik.RUECKGABE_NR)
        self.assertEqual(g.einzelpreis_netto, D("-100.00"))
        logik.rueckgabegebuehr(gu, "15")                                              # ersetzt, nicht doppelt
        self.assertEqual(gu.positionen.get(artikelnummer=logik.RUECKGABE_NR).einzelpreis_netto, D("-150.00"))
        with self.assertRaises(logik.BelegFehler):
            logik.rueckgabegebuehr(self.beleg(Beleg.RECHNUNG, (self.filter, "1")), "10")
