"""Demo-Daten: Seed-Skript (mehrfach ausführbar), Testfälle, Kennzeichen, Löschen (GoBD-sicher), Seite /demo/."""
import csv
import io
import shutil
import tempfile
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from artikel.kalkulation import marge
from artikel.models import Artikel
from belege import logik as beleg_logik
from belege.models import Beleg
from einkauf.models import Annahme, AutoBestellung, Bestellung, Lieferant
from kunden.models import Fahrzeug, Kunde
from lager.models import Lagerbewegung
from sepa.models import SepaMandat
from werkstatt.models import Reifensatz, Termin

from . import demodaten
from . import demokatalog as kat
from .models import DemoDatensatz
from .rollen import BUERO
from .test_wuensche import benutzer

ANZAHL = 2000


class DemoBasis(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ordner = Path(tempfile.mkdtemp())
        cls.patch = mock.patch.object(demodaten, "CSV_ORDNER", cls.ordner)
        cls.patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()
        shutil.rmtree(cls.ordner, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.chef = User.objects.create_user("demo-chef", password="x", is_superuser=True)


class KatalogTest(TestCase):
    def test_ean_intern_mit_pruefziffer(self):
        katalog = kat.artikel_katalog(2000)
        eans = [a["ean"] for a in katalog if a["ean"]]
        self.assertEqual(len(eans), len(set(eans)))
        for e in eans:
            self.assertEqual(len(e), 13)
            self.assertIn(e[:2], [str(x) for x in range(20, 30)])
            self.assertEqual(kat.ean13(e[:12]), e)

    def test_margen_und_testfaelle(self):
        katalog = kat.artikel_katalog(2000)
        nummern = [a["artikelnummer"] for a in katalog]
        self.assertEqual(len(nummern), len(set(nummern)))
        normal = [a for a in katalog if not a["testfall"]]
        for a in normal:
            marge = (a["vk"] - a["ek"]) / a["vk"] * 100
            self.assertGreaterEqual(marge, 24.5, a["artikelnummer"])
            self.assertLessEqual(marge, 45.5, a["artikelnummer"])
        fall = lambda text: [a for a in katalog if a["testfall"].startswith(text)]  # noqa: E731
        self.assertEqual(len(fall("Bestand 0")), 5)
        self.assertEqual(len(fall("knapp über Mindestbestand")), 3)
        self.assertEqual(len(fall("Marge unter 10")), 2)
        self.assertEqual(len(fall("VK unter EK")), 1)
        self.assertEqual(len(fall("ohne Lieferant")), 2)
        self.assertEqual(len(fall("ohne EAN")), 3)


class AnlegenTest(DemoBasis):
    def test_anlegen_testfaelle_und_mehrfach(self):
        erg = demodaten.anlegen(anzahl=ANZAHL)
        self.assertEqual(erg["lieferanten"], 4)
        self.assertEqual(erg["artikel"], ANZAHL)
        self.assertEqual(erg["kunden"], 20)
        self.assertEqual(erg["fahrzeuge"], 30)
        self.assertEqual(Kunde.objects.filter(typ=Kunde.FIRMA, pk__in=demodaten.demo_ids(Kunde)).count(), 6)
        self.assertFalse(Kunde.objects.filter(pk__in=demodaten.demo_ids(Kunde)).exclude(email="")
                         .exclude(email__endswith="@example.com").exists())
        self.assertEqual(SepaMandat.objects.filter(kunde__in=demodaten.demo_ids(Kunde)).count(), 5)
        self.assertEqual(Kunde.objects.filter(pk__in=demodaten.demo_ids(Kunde), sammelrechnung="monat").count(), 3)
        self.assertTrue(all(len(f.fin) == 17 for f in Fahrzeug.objects.all()))

        # Testfälle im Artikelstamm
        a0 = Artikel.objects.get(artikelnummer="DFI-00001")
        self.assertEqual(a0.bestand, 0)
        self.assertTrue(AutoBestellung.objects.filter(artikel=a0).exists(), "Bestand 0 muss nachbestellt werden")
        self.assertIsNone(Artikel.objects.get(artikelnummer="DZU-00001").hauptlieferant)
        self.assertEqual(Artikel.objects.get(artikelnummer="DFI-00004").ean, "")
        vk_unter_ek = Artikel.objects.get(artikelnummer="DZE-00003")
        self.assertLess(vk_unter_ek.vk_netto, vk_unter_ek.ek_netto)
        knapp = Artikel.objects.get(artikelnummer="DFI-00002")
        self.assertGreater(knapp.bestand, knapp.mindestbestand)
        self.assertLessEqual(knapp.bestand, knapp.mindestbestand + 2)
        m = Artikel.objects.get(artikelnummer="DBR-00003")
        self.assertLess(marge(m.ek_netto, m.vk_netto), D("10"))

        # Vorgänge
        self.assertEqual(Beleg.objects.filter(typ=Beleg.AUFTRAG, pk__in=demodaten.demo_ids(Beleg)).count(), 3)
        self.assertGreaterEqual(Bestellung.objects.filter(pk__in=demodaten.demo_ids(Bestellung)).count(), 2)
        self.assertEqual(Annahme.objects.filter(lieferschein_nr=demodaten.LS_NUMMER).count(), 1)
        self.assertEqual(Termin.objects.filter(pk__in=demodaten.demo_ids(Termin)).count(), 3)
        self.assertEqual(Reifensatz.objects.filter(lagerort__isnull=False).count(), 4)

        # CSV
        for name in ("artikel.csv", "kunden.csv", "fahrzeuge.csv", "lieferanten.csv"):
            self.assertTrue((self.ordner / name).exists(), name)
        with open(self.ordner / "artikel.csv", encoding="utf-8-sig") as f:
            self.assertEqual(len(list(csv.reader(f, delimiter=";"))), ANZAHL + 1)

        # zweiter Lauf legt nichts doppelt an
        vorher = (Artikel.objects.count(), Kunde.objects.count(), Beleg.objects.count(), Bestellung.objects.count(),
                  Lagerbewegung.objects.count(), DemoDatensatz.objects.count())
        self.assertEqual(demodaten.anlegen(anzahl=ANZAHL), {})
        nachher = (Artikel.objects.count(), Kunde.objects.count(), Beleg.objects.count(), Bestellung.objects.count(),
                   Lagerbewegung.objects.count(), DemoDatensatz.objects.count())
        self.assertEqual(vorher, nachher)


class LoeschenTest(DemoBasis):
    def test_loeschen_entfernt_alles(self):
        vorher = (Artikel.objects.count(), Kunde.objects.count(), Lieferant.objects.count(), Beleg.objects.count())
        demodaten.anlegen(anzahl=ANZAHL, csv_schreiben=False)
        erg = demodaten.loeschen()
        self.assertEqual(erg["artikel"], ANZAHL)
        self.assertEqual(erg["behalten"], {})
        self.assertEqual((Artikel.objects.count(), Kunde.objects.count(), Lieferant.objects.count(), Beleg.objects.count()),
                         vorher)
        self.assertFalse(DemoDatensatz.objects.exists())
        self.assertFalse(Termin.objects.exists())
        self.assertFalse(Reifensatz.objects.exists())
        # danach wieder anlegbar
        self.assertEqual(demodaten.anlegen(anzahl=ANZAHL, csv_schreiben=False, vorgaenge=False)["artikel"], ANZAHL)

    def test_echter_beleg_bleibt_und_stammdaten_nur_deaktiviert(self):
        demodaten.anlegen(anzahl=ANZAHL, csv_schreiben=False, vorgaenge=False)
        kunde = Kunde.objects.get(pk=min(demodaten.demo_ids(Kunde)))
        artikel = Artikel.objects.get(artikelnummer="DOE-00002")
        echt = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=kunde)
        beleg_logik.artikel_hinzufuegen(echt, artikel, D("1"))
        echt = beleg_logik.abschliessen(echt, self.chef)
        erg = demodaten.loeschen()
        self.assertEqual(erg["behalten"], {"kunden": 1, "artikel": 1})
        self.assertTrue(Beleg.objects.filter(pk=echt.pk).exists())
        artikel.refresh_from_db()
        kunde.refresh_from_db()
        self.assertFalse(artikel.aktiv)
        self.assertFalse(kunde.aktiv)
        self.assertEqual(Artikel.objects.count(), 1)

    def test_befehle(self):
        call_command("demo_anlegen", anzahl=300, ohne_vorgaenge=True, stdout=io.StringIO())
        self.assertEqual(Artikel.objects.count(), 300)
        call_command("demo_loeschen", ja=True, stdout=io.StringIO())
        self.assertEqual(Artikel.objects.count(), 0)


class SeiteTest(DemoBasis):
    def test_nur_chef_und_loeschknopf(self):
        self.client.force_login(benutzer("demo-buero", BUERO))
        self.assertEqual(self.client.get(reverse("demo")).status_code, 302)
        demodaten.anlegen(anzahl=300, csv_schreiben=False, vorgaenge=False)
        self.client.force_login(self.chef)
        r = self.client.get(reverse("demo"))
        self.assertContains(r, "Alle Demo-Daten löschen")
        r = self.client.post(reverse("demo"), {"aktion": "loeschen"}, follow=True)
        self.assertContains(r, "Demo-Daten gelöscht")
        self.assertFalse(Artikel.objects.exists())
