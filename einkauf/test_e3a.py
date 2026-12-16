"""E3a: Hauptlieferant je Artikel/Marke, Marken-Synonyme, geparkte Bestellvorschläge."""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from artikel.marken import marke_normal, schluessel
from artikel.models import Artikel, Markensynonym
from kern.models import Firma

from . import logik
from .models import Ablage, Bestellung, Lieferant, Lieferantenartikel


class HauptlieferantTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.billig = Lieferant.objects.create(name="Billig", prioritaet=5)
        self.haupt = Lieferant.objects.create(name="Haupt", prioritaet=5, hauptlieferant_fuer="ATE, Bosch")
        self.a = Artikel.objects.create(artikelnummer="A1", bezeichnung="Belag", hersteller="Bosch", mindestbestand=D("2"))
        self.la_billig = Lieferantenartikel.objects.create(lieferant=self.billig, artikel=self.a, lieferanten_artnr="B1",
                                                           bezeichnung="x", ek_netto=D("10"))
        self.la_haupt = Lieferantenartikel.objects.create(lieferant=self.haupt, artikel=self.a, lieferanten_artnr="H1",
                                                          bezeichnung="x", ek_netto=D("11"))

    def test_marke_bevorzugt_hauptlieferant(self):
        self.assertEqual(logik.bestes_angebot(self.a), self.la_haupt)
        self.la_haupt.verfuegbar = D("0")
        self.la_haupt.save()
        self.assertEqual(logik.bestes_angebot(self.a), self.la_billig)          # Hauptlieferant kann nicht liefern

    def test_artikel_hauptlieferant_vor_marke(self):
        self.a.hauptlieferant = self.billig
        self.a.save()
        self.assertEqual(logik.bestes_angebot(self.a), self.la_billig)
        self.assertTrue(next(x for x in logik.angebote(self.a) if x.pk == self.la_billig.pk).ist_haupt)

    def test_ohne_haupt_guenstigster(self):
        self.haupt.hauptlieferant_fuer = "ATE"
        self.haupt.save()
        self.assertEqual(logik.bestes_angebot(self.a), self.la_billig)

    def test_vorschlag_zeigt_hauptlieferant(self):
        self.client.force_login(User.objects.create_superuser("chef"))
        r = self.client.get(reverse("einkauf:vorschlag"))
        self.assertContains(r, "Hauptlieferant")


class MarkenTest(TestCase):
    def setUp(self):
        Firma.laden()

    def test_schluessel_und_synonym(self):
        self.assertEqual(schluessel("Robert-Bosch GmbH"), "ROBERTBOSCHGMBH")
        self.assertEqual(marke_normal("BOSCH"), "BOSCH")
        Markensynonym.objects.create(synonym="Robert Bosch GmbH", marke="Bosch")
        Markensynonym.objects.create(synonym="BOSCH", marke="Bosch")
        self.assertEqual(marke_normal("robert-bosch gmbh"), "Bosch")
        a = Artikel.objects.create(artikelnummer="A1", bezeichnung="x", hersteller="BOSCH")
        self.assertEqual(a.hersteller, "Bosch")
        l = Lieferant.objects.create(name="Nord")
        la = Lieferantenartikel.objects.create(lieferant=l, lieferanten_artnr="1", bezeichnung="x", ek_netto=D("1"),
                                               hersteller="Robert Bosch GmbH")
        self.assertEqual(la.hersteller, "Bosch")

    def test_seite_zusammenfuehren(self):
        self.client.force_login(User.objects.create_superuser("chef"))
        Artikel.objects.create(artikelnummer="A1", bezeichnung="x", hersteller="Mann")
        Artikel.objects.create(artikelnummer="A2", bezeichnung="x", hersteller="MANN")
        r = self.client.get(reverse("artikel:marken"))
        self.assertContains(r, "Uneinheitliche Schreibweisen")
        self.client.post(reverse("artikel:marken"), {"aktion": "zusammenfuehren", "schreibweise": ["Mann", "MANN"],
                                                     "marke": "Mann"})
        self.assertEqual(set(Artikel.objects.values_list("hersteller", flat=True)), {"Mann"})
        self.assertNotContains(self.client.get(reverse("artikel:marken")), "Uneinheitliche Schreibweisen")
        self.client.post(reverse("artikel:marken"), {"synonym": "Mann+Hummel", "marke": "Mann"})
        self.assertEqual(Artikel.objects.create(artikelnummer="A3", bezeichnung="x", hersteller="MANN + HUMMEL").hersteller, "Mann")


class AblageTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.user = User.objects.create_superuser("chef")
        self.client.force_login(self.user)
        self.l = Lieferant.objects.create(name="Nord")
        self.a = Artikel.objects.create(artikelnummer="A1", bezeichnung="Filter", mindestbestand=D("5"))
        self.la = Lieferantenartikel.objects.create(lieferant=self.l, artikel=self.a, lieferanten_artnr="N1",
                                                    bezeichnung="Filter", ek_netto=D("3"))

    def test_parken_und_spaeter_bestellen(self):
        url = reverse("einkauf:vorschlag")
        self.client.post(url, {"artikel": [self.a.pk], f"menge_{self.a.pk}": "7", "parken": "1",
                               "ablage_name": "Monatsende"})
        ablage = Ablage.objects.get()
        self.assertEqual((ablage.name, ablage.positionen.get().menge), ("Monatsende", D("7")))
        self.assertFalse(Bestellung.objects.exists())
        r = self.client.get(url)
        self.assertContains(r, "Monatsende")
        self.client.post(reverse("einkauf:ablage", args=[ablage.pk]))
        self.assertFalse(Ablage.objects.exists())
        self.assertEqual(Bestellung.objects.get().positionen.get().menge, D("7"))

    def test_ohne_angebot_bleibt_geparkt(self):
        anderer = Artikel.objects.create(artikelnummer="A2", bezeichnung="ohne Angebot")
        ablage = logik.parken("", [(self.a, D("2"), self.la), (anderer, D("1"), None)], self.user)
        gelegt, ohne = logik.ablage_bestellen(ablage, self.user)
        self.assertEqual((gelegt, ohne), (1, ["A2"]))
        self.assertEqual(list(ablage.positionen.values_list("artikel__artikelnummer", flat=True)), ["A2"])

    def test_loeschen(self):
        ablage = logik.parken("X", [(self.a, D("2"), self.la)], self.user)
        self.client.post(reverse("einkauf:ablage", args=[ablage.pk]), {"aktion": "loeschen"})
        self.assertFalse(Ablage.objects.exists())
