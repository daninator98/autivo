"""E5a: Hintergrunddienste (Laufprotokoll), Preisprüfer, Anrufer-Suche."""
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from kern import dienste
from kern.models import Laufprotokoll
from kunden.anrufer import finde, normalisieren
from kunden.models import Kunde


class DiensteTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.chef = User.objects.create_user("chef_t", password="x", is_superuser=True)
        self.client.force_login(self.chef)

    def test_befehl_schreibt_laufprotokoll(self):
        call_command("preise_anwenden", stdout=StringIO())
        lauf = Laufprotokoll.objects.get(dienst="preise_anwenden")
        self.assertTrue(lauf.ok)
        self.assertIn("Preisänderung", lauf.meldung)
        self.assertEqual(lauf.ausgeloest_von, "")

    def test_fehler_wird_protokolliert_und_weitergereicht(self):
        with mock.patch("artikel.management.commands.preise_anwenden.geplante_anwenden", side_effect=RuntimeError("kaputt")):
            with self.assertRaises(RuntimeError):
                call_command("preise_anwenden", stdout=StringIO())
        lauf = Laufprotokoll.objects.get(dienst="preise_anwenden")
        self.assertFalse(lauf.ok)
        self.assertIn("kaputt", lauf.meldung)

    def test_status(self):
        d = dienste.finde("sammelrechnungen")
        jetzt = timezone.now()
        self.assertEqual(dienste.status(d, None), "nie")
        alt = Laufprotokoll(dienst="sammelrechnungen", start=jetzt - timedelta(days=2), ende=jetzt, ok=True)
        self.assertEqual(dienste.status(d, alt, jetzt), "ueberfaellig")
        frisch = Laufprotokoll(dienst="sammelrechnungen", start=jetzt - timedelta(hours=3), ende=jetzt, ok=True)
        self.assertEqual(dienste.status(d, frisch, jetzt), "ok")
        frisch.ok = False
        self.assertEqual(dienste.status(d, frisch, jetzt), "fehler")

    def test_alte_laeufe_werden_geloescht(self):
        alt = timezone.now() - timedelta(days=40)
        Laufprotokoll.objects.create(dienst="erinnerungen", start=alt, ende=alt)
        dienste.melden("erinnerungen", True, "neu")
        self.assertEqual(Laufprotokoll.objects.filter(dienst="erinnerungen").count(), 1)

    def test_jetzt_ausfuehren_ueber_seite(self):
        antwort = self.client.post(reverse("dienste"), {"dienst": "erinnerungen"}, follow=True)
        self.assertContains(antwort, "Neu vorgemerkt")
        self.assertEqual(Laufprotokoll.objects.get(dienst="erinnerungen").ausgeloest_von, "chef_t")
        # Backup lässt sich nicht von Hand starten
        self.client.post(reverse("dienste"), {"dienst": "backup"})
        self.assertFalse(Laufprotokoll.objects.filter(dienst="backup").exists())

    def test_dienst_melden_und_startseiten_hinweis(self):
        call_command("dienst_melden", "backup", "--fehler", "Abbruch in Zeile 7", stdout=StringIO())
        seite = self.client.get(reverse("start"))
        self.assertContains(seite, "Datensicherung")
        self.assertContains(self.client.get(reverse("dienste") + "?dienst=backup"), "Abbruch in Zeile 7")

    def test_theke_sieht_dienste_nicht(self):
        theke = User.objects.create_user("theke_t", password="x")
        theke.groups.add(Group.objects.get(name="Theke"))
        self.client.force_login(theke)
        self.assertRedirects(self.client.get(reverse("dienste")), reverse("start"), fetch_redirect_response=False)


class PreisprueferTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        theke = User.objects.create_user("theke_p", password="x")
        theke.groups.add(Group.objects.get(name="Theke"))
        self.client.force_login(theke)
        self.artikel = Artikel.objects.create(artikelnummer="PP-1", bezeichnung="Ölfilter", ean="4006633123457",
                                              ek_netto=Decimal("4.00"), vk_netto=Decimal("10.00"))

    def test_scan_zeigt_bruttopreis_ohne_ek(self):
        seite = self.client.get(reverse("preispruefer"), {"code": "4006633123457"})
        self.assertContains(seite, "Ölfilter")
        self.assertContains(seite, "11,90")
        self.assertNotContains(seite, "4,00")
        self.assertContains(seite, "bestellbar")

    def test_unbekannt(self):
        self.assertContains(self.client.get(reverse("preispruefer"), {"code": "XYZ"}), "Nicht gefunden")


class AnruferTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.client.force_login(User.objects.create_user("chef_a", password="x", is_superuser=True))
        self.k = Kunde.objects.create(name="Werkstatt Meier", telefon="06221 / 12 34-5", mobil="+49 171 9876543")
        Kunde.objects.create(name="Ohne Nummer")

    def test_normalisieren(self):
        self.assertEqual(normalisieren("06221 / 12 34-5"), "496221123 45".replace(" ", ""))
        self.assertEqual(normalisieren("+49 171 9876543"), "491719876543")
        self.assertEqual(normalisieren("0049 171 9876543"), "491719876543")
        self.assertEqual(normalisieren(""), "")

    def test_finde_in_allen_schreibweisen(self):
        for nummer in ("01719876543", "+491719876543", "0049171/9876543", "06221 12345"):
            self.assertEqual(finde(nummer), [self.k], nummer)
        self.assertEqual(finde("123456"), [])  # passt zu keiner Endung
        self.assertEqual(finde("12345"), [])   # zu kurz für Endungssuche
        self.assertEqual(finde("6221 12345".replace(" ", "")), [self.k])  # ohne führende 0: Endung

    def test_seite_und_json(self):
        self.assertContains(self.client.get(reverse("kunden:anrufer"), {"nummer": "0171 9876543"}), "Werkstatt Meier")
        daten = self.client.get(reverse("kunden:anrufer"), {"nummer": "0171 9876543", "format": "json"}).json()
        self.assertEqual(daten["kunden"][0]["kundennummer"], self.k.kundennummer)
        direkt = self.client.get(reverse("kunden:anrufer"), {"nummer": "01719876543", "direkt": "1"})
        self.assertRedirects(direkt, reverse("kunden:detail", args=[self.k.pk]), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("kunden:anrufer"), {"nummer": "0999 1"}), "Kein Kunde")
