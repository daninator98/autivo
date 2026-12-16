"""E3c: Preislisten als Excel/Datanorm, Importprofil je Lieferant, Lieferanten-Rabatt, Preiseinheit."""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from kern.models import Firma

from . import logik
from .models import Lieferant, Lieferantenartikel
from .test_e3b import xlsx

DATANORM = ("V;040;Grosshandel Sued;\n"
            "A;N;4711;00;Bremsbelag;vorne;1;0;Stk;2599;;BR;\n"
            "A;N;4712;00;Zuendkerze;;1;2;Stk;45000;;ZU;\n"
            "B;N;4711;;;;;;;;;4006633123457;\n").encode("cp850")


class PreislisteFormateTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.l = Lieferant.objects.create(name="Sued")

    def test_excel_mit_vorspann_automatisch(self):
        roh = xlsx([["Preisliste Sued 2026"], [], ["Art.-Nr.", "Artikelbezeichnung", "Nettopreis", "Marke"],
                    ["S-1", "Ölfilter", 4.5, "Mann"], ["S-2", "Luftfilter", 12, "Mann"]])
        e = logik.preisliste_importieren(self.l, roh, dateiname="liste.xlsx")
        self.assertEqual((e["format"], e["neu"], e["fehler"]), ("Excel", 2, []))
        self.assertEqual(Lieferantenartikel.objects.get(lieferanten_artnr="S-1").ek_netto, D("4.50"))

    def test_importprofil_und_rabatt(self):
        self.l.importprofil = {"kopfzeile": 1, "spalten": {"lieferanten_artnr": "Nr", "bezeichnung": "Txt", "ek_netto": "LP",
                                                           "preiseinheit": "PE"}}
        self.l.preisliste_rabatt_prozent = D("30")
        self.l.save()
        e = logik.preisliste_importieren(self.l, "Nr,Txt,LP,PE\nK-1,Kerze,100,10\nK-2,Kabel,20,\n".encode(), dateiname="x.csv")
        self.assertEqual(e["neu"], 2)
        preise = dict(Lieferantenartikel.objects.values_list("lieferanten_artnr", "ek_netto"))
        self.assertEqual(preise, {"K-1": D("7.00"), "K-2": D("14.00")})      # 100/10 −30 %, 20 −30 %

    def test_profilspalte_fehlt(self):
        self.l.importprofil = {"spalten": {"lieferanten_artnr": "Nr", "bezeichnung": "Txt", "ek_netto": "Preis"}}
        self.l.save()
        with self.assertRaisesMessage(logik.EinkaufFehler, "„Preis“"):
            logik.preisliste_importieren(self.l, b"Nr;Txt;EK\n1;a;2\n")

    def test_nicht_erkannt(self):
        with self.assertRaisesMessage(logik.EinkaufFehler, "Importprofil"):
            logik.preisliste_importieren(self.l, b"foo;bar\n1;2\n")

    def test_datanorm(self):
        self.l.preisliste_rabatt_prozent = D("10")
        self.l.save()
        e = logik.preisliste_importieren(self.l, DATANORM, dateiname="DATANORM.001")
        self.assertEqual((e["format"], e["neu"]), ("Datanorm", 2))
        la = Lieferantenartikel.objects.get(lieferanten_artnr="4711")
        self.assertEqual((la.ek_netto, la.ean, la.bezeichnung), (D("23.39"), "4006633123457", "Bremsbelag vorne"))
        self.assertEqual(Lieferantenartikel.objects.get(lieferanten_artnr="4712").ek_netto, D("4.05"))

    def test_alte_csv_vorlage_geht_weiter(self):
        roh = b"lieferanten_artnr;bezeichnung;ek_netto;oe_nummern\nX;Teil;1,50;VW 1K0 698 151\n"
        self.assertEqual(logik.preisliste_importieren(self.l, roh)["neu"], 1)
        self.assertIn("1K0", Lieferantenartikel.objects.get().vergleichsnummern)


class ImportprofilSeiteTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.client.force_login(User.objects.create_superuser("chef"))
        self.l = Lieferant.objects.create(name="Sued")
        self.url = reverse("einkauf:importprofil", args=[self.l.pk])

    def test_lesen_speichern_importieren(self):
        datei = SimpleUploadedFile("p.xlsx", xlsx([["Material", "Kurztext", "Ihr Preis"], ["M1", "Teil", 3]]))
        r = self.client.post(self.url, {"aktion": "lesen", "datei": datei})
        self.assertContains(r, "Spalten zuordnen")
        self.assertContains(r, '<option value="Ihr Preis" selected>')            # automatisch vorbelegt
        self.client.post(self.url, {"aktion": "speichern", "kopfzeile": "1", "feld_lieferanten_artnr": "Material",
                                    "feld_bezeichnung": "Kurztext", "feld_ek_netto": "Ihr Preis"})
        self.l.refresh_from_db()
        self.assertEqual(self.l.importprofil["spalten"]["ek_netto"], "Ihr Preis")
        datei = SimpleUploadedFile("p.xlsx", xlsx([["Material", "Kurztext", "Ihr Preis"], ["M1", "Teil", 3]]))
        r = self.client.post(reverse("einkauf:preisliste", args=[self.l.pk]), {"datei": datei}, follow=True)
        self.assertContains(r, "(Excel): 1 neu")

    def test_pflichtfeld_fehlt_und_loeschen(self):
        self.client.post(self.url, {"aktion": "speichern", "feld_lieferanten_artnr": "A"})
        self.l.refresh_from_db()
        self.assertEqual(self.l.importprofil, {})
        self.l.importprofil = {"spalten": {"ek_netto": "x"}}
        self.l.save()
        self.client.post(self.url, {"aktion": "loeschen"})
        self.l.refresh_from_db()
        self.assertEqual(self.l.importprofil, {})
