"""E2d: Ideal-/Saisonbestand und Bestandsplanung, Etiketten (Code 128/QR), GiroCode, Suchfilter und Suchindex."""
from datetime import date
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from belege import logik
from belege.models import Beleg
from einkauf import logik as einkauf_logik
from einkauf.models import Bestellposition, Bestellung, Lieferant, Lieferantenartikel
from kern.models import Firma
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from . import etiketten
from .bestandsplanung import vorschlag
from .models import Artikel, saison_monate
from .views import suche_artikel


class BestandTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.kette = Artikel.objects.create(artikelnummer="K1", bezeichnung="Schneekette", mindestbestand=D("2"),
                                            idealbestand=D("5"), saison_monate="10-2", saison_faktor=D("2"))

    def test_saisonmonate(self):
        self.assertEqual(saison_monate("10-2"), {10, 11, 12, 1, 2})
        self.assertEqual(saison_monate("3, 4;5"), {3, 4, 5})
        self.assertEqual(saison_monate("13,x"), set())

    def test_bestaende_mit_saison(self):
        self.assertEqual(self.kette.bestaende(date(2026, 7, 1)), (D("2"), D("5")))
        self.assertEqual(self.kette.bestaende(date(2026, 12, 1)), (D("4"), D("10")))

    def test_bestellvorschlag_bis_idealbestand(self):
        buchen(self.kette, D("1"), Lagerbewegung.ZUGANG)
        with mock.patch("django.utils.timezone.localdate", return_value=date(2026, 7, 1)):
            v = einkauf_logik.bestellvorschlag()
        self.assertEqual([(x["artikel"].pk, x["menge"]) for x in v], [(self.kette.pk, D("4"))])   # bis 5
        buchen(self.kette, D("2"), Lagerbewegung.ZUGANG)                                          # 3 ≥ 2
        with mock.patch("django.utils.timezone.localdate", return_value=date(2026, 7, 1)):
            self.assertEqual(einkauf_logik.bestellvorschlag(), [])
        with mock.patch("django.utils.timezone.localdate", return_value=date(2026, 11, 1)):
            v = einkauf_logik.bestellvorschlag()                                                 # Saison: 3 < 4
        self.assertEqual(v[0]["menge"], D("7"))                                                   # bis 10

    def test_planung_aus_absatz(self):
        a = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", bestelleinheit=D("4"))
        v = vorschlag(a, D("73"), 365, reichweite=30)              # 0,2 je Tag, Lieferzeit 2 (Standard)
        self.assertEqual((v["lieferzeit"], v["mindest"], v["ideal"]), (2, D("1"), D("8")))   # 6,4 → 7 → VPE 8
        l = Lieferant.objects.create(name="Langsam", lieferzeit_tage=7)
        Lieferantenartikel.objects.create(lieferant=l, artikel=a, lieferanten_artnr="X", bezeichnung="x", ek_netto=D("1"))
        self.assertEqual(vorschlag(a, D("73"), 365, reichweite=30)["mindest"], D("2"))      # 0,2 × 10
        self.assertEqual(vorschlag(a, D("0"), 365)["ideal"], D("0"))

    def test_planungsseite_uebernimmt(self):
        self.client.force_login(User.objects.create_superuser("chef"))
        a = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter")
        buchen(a, D("100"), Lagerbewegung.ZUGANG)
        buchen(a, D("-73"), Lagerbewegung.VERKAUF)
        r = self.client.get(reverse("artikel:bestandsplanung"))
        self.assertContains(r, "Ölfilter")
        self.client.post(reverse("artikel:bestandsplanung"), {"uebernehmen": [a.pk], "tage": "365"})
        a.refresh_from_db()
        self.assertEqual((a.mindestbestand, a.idealbestand), (D("1"), D("7")))


class EtikettenTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.client.force_login(User.objects.create_superuser("chef"))
        self.a = Artikel.objects.create(artikelnummer="BR-1", bezeichnung="Bremsbelag vorn", vk_netto=D("40"))

    def test_code128_tabelle_und_pruefzeichen(self):
        self.assertEqual(len(etiketten.MUSTER), 107)
        self.assertEqual(len(set(etiketten.MUSTER)), 107)
        self.assertTrue(all(sum(map(int, m)) == 11 for m in etiketten.MUSTER[:106]))
        self.assertEqual(sum(map(int, etiketten.MUSTER[106])), 13)
        werte = etiketten.code128_werte("Wikipedia")
        self.assertEqual((werte[0], werte[-2], werte[-1]), (104, 88, 106))
        self.assertEqual(etiketten.code128_werte("Ä")[1], ord("?") - 32)
        svg = etiketten.code128_svg("BR-1")
        self.assertEqual(svg.count("<rect"), 6 * 3 + 4)    # Start, 4 Zeichen, Prüfzeichen à 3 Striche + Stopp mit 4

    def test_etikettenseite(self):
        r = self.client.get(reverse("artikel:etiketten"), {"a": [f"{self.a.pk}:3"], "qr": "1"})
        self.assertEqual(r.content.decode().count('class="etikett"'), 3)
        self.assertContains(r, "47,60")                                     # 40 × 1,19
        self.assertContains(r, 'aria-label="Strichcode BR-1"')
        r = self.client.get(reverse("artikel:etiketten"), {"a": self.a.pk, "preis": "0", "format": "rolle"})
        self.assertNotContains(r, "47,60")
        self.assertContains(r, "62mm 29mm")

    def test_etiketten_fuer_wareneingang(self):
        l = Lieferant.objects.create(name="Nord")
        b = Bestellung.objects.create(lieferant=l, status=Bestellung.TEILGELIEFERT)
        Bestellposition.objects.create(bestellung=b, artikel=self.a, bezeichnung="x", menge=D("5"), geliefert=D("2"))
        r = self.client.get(reverse("artikel:etiketten"), {"bestellung": b.pk})
        self.assertEqual(r.content.decode().count('class="etikett"'), 2)
        self.assertContains(self.client.get(reverse("einkauf:bestellung", args=[b.pk])), f"?bestellung={b.pk}")

    def test_girocode_auf_rechnung(self):
        f = Firma.laden()
        f.name, f.iban, f.bic = "ATW Handel", "DE02 1203 0000 0000 2020 51", "BYLADEM1001"
        f.save()
        with mock.patch("artikel.etiketten.segno.make", wraps=etiketten.segno.make) as m:
            self.assertIsNotNone(etiketten.girocode(f, D("119.00"), "Rechnung RE-1"))
        self.assertEqual(m.call_args.args[0].split("\n"),
                         ["BCD", "002", "1", "SCT", "BYLADEM1001", "ATW Handel", "DE02120300000000202051", "EUR119.00",
                          "", "", "Rechnung RE-1"])
        self.assertIsNone(etiketten.girocode(f, D("0"), "x"))
        kunde = Kunde.objects.create(name="Werkstatt", zahlungsart="rechnung")
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=kunde)
        logik.artikel_hinzufuegen(re, self.a)
        re = logik.abschliessen(re, User.objects.get(username="chef"))
        self.assertContains(self.client.get(reverse("belege:druck", args=[re.pk])), "GiroCode")
        bar = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=kunde, zahlungsart="bar")
        logik.artikel_hinzufuegen(bar, self.a)
        bar = logik.abschliessen(bar, User.objects.get(username="chef"))
        self.assertNotContains(self.client.get(reverse("belege:druck", args=[bar.pk])), "GiroCode")


class SucheTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.filter = Artikel.objects.create(artikelnummer="F-100", bezeichnung="Ölfilter", hersteller="Mann",
                                             herstellernummer="W 712/95", warengruppe="Filter")
        self.belag = Artikel.objects.create(artikelnummer="B-200", bezeichnung="Bremsbelag", hersteller="Bosch",
                                            herstellernummer="0986494104", warengruppe="Bremse", mindestbestand=D("2"))
        buchen(self.filter, D("3"), Lagerbewegung.ZUGANG)

    def test_suchindex_trennzeichen_und_umlaute(self):
        self.assertEqual(list(suche_artikel("0 986 494 104")), [self.belag])
        self.assertEqual(list(suche_artikel("W71295")), [self.filter])
        self.assertEqual(list(suche_artikel("oelfilter")), [self.filter])
        self.assertEqual(list(suche_artikel("ölfilter mann")), [self.filter])

    def test_index_bei_update_fields(self):
        self.belag.bezeichnung = "Scheibenbremsbelag"
        self.belag.save(update_fields=["bezeichnung"])
        self.assertIn("scheibenbremsbelag", Artikel.objects.get(pk=self.belag.pk).suchindex)

    def test_listenfilter(self):
        self.client.force_login(User.objects.create_superuser("chef"))
        url = reverse("artikel:liste")
        r = self.client.get(url, {"hersteller": "Bosch"})
        self.assertContains(r, "B-200")
        self.assertNotContains(r, "F-100")
        r = self.client.get(url, {"bestand": "vorraetig"})
        self.assertContains(r, "F-100")
        self.assertNotContains(r, "B-200")
        r = self.client.get(url, {"bestand": "unter_min"})
        self.assertContains(r, "B-200")
        self.assertNotContains(r, "F-100")
        l = Lieferant.objects.create(name="Nord")
        Lieferantenartikel.objects.create(lieferant=l, artikel=self.filter, lieferanten_artnr="N1", bezeichnung="x",
                                          ek_netto=D("2"))
        r = self.client.get(url, {"lieferant": l.pk, "warengruppe": "Filter"})
        self.assertContains(r, "F-100")
        self.assertNotContains(r, "B-200")
        self.assertContains(r, "Zurücksetzen")


class BelegQrTest(TestCase):
    def test_qr_auf_beleg_und_scan_oeffnet_ihn(self):
        Firma.laden()
        chef = User.objects.create_superuser("chef")
        self.client.force_login(chef)
        a = Artikel.objects.create(artikelnummer="X1", bezeichnung="Teil", vk_netto=D("10"))
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=Kunde.objects.create(name="K"))
        logik.artikel_hinzufuegen(re, a)
        self.assertNotContains(self.client.get(reverse("belege:druck", args=[re.pk])), 'class="beleg-qr"')  # Entwurf
        re = logik.abschliessen(re, chef)
        self.assertContains(self.client.get(reverse("belege:druck", args=[re.pk])), 'class="beleg-qr"')
        r = self.client.get(reverse("suche"), {"q": re.nummer.lower()})
        self.assertRedirects(r, reverse("belege:detail", args=[re.pk]), fetch_redirect_response=False)
        from django.contrib.auth.models import Group

        from kern.rollen import LAGER

        lager = User.objects.create_user("lager")
        lager.groups.add(Group.objects.get_or_create(name=LAGER)[0])
        self.client.force_login(lager)
        self.assertEqual(self.client.get(reverse("suche"), {"q": re.nummer}).status_code, 200)   # ohne Belegrecht keine Weiterleitung
