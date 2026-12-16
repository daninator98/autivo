"""E6: Barverkauf ohne feste Betragsgrenze – einstellbarer Ausweis-Hinweis/Pflicht und Obergrenze mit Stichtag."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from belege.models import Beleg
from kern.models import Firma

from . import logik
from .models import Kasse, Kassenvorgang


class BarverkaufTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("kasse6", password="x", is_superuser=True)
        self.kasse = Kasse.objects.create(name="K1", seriennummer="TEST-E6")
        self.motor = Artikel.objects.create(artikelnummer="MOT-1", bezeichnung="Austauschmotor", vk_netto=D("16806.72"))

    def _bon(self):
        bon = logik.neuer_bon(self.kasse, self.user)
        logik.artikel_scannen(bon, self.motor)
        return Beleg.objects.get(pk=bon.pk)

    def _firma(self, **werte):
        f = Firma.laden()
        for k, v in werte.items():
            setattr(f, k, v)
        f.save()

    def test_hoher_betrag_ohne_grenze(self):
        bon = logik.bezahlen(self._bon(), Kassenvorgang.BAR, "20000", self.user)
        self.assertEqual(bon.summe_brutto, D("20000.00"))
        self.assertFalse(bon.kassenvorgang.ausweis_erfasst)
        self.assertFalse(logik.bar_regel(D("1000000"))["ueber_grenze"])

    def test_ausweis_nur_hinweis(self):
        self._firma(bar_ausweis_ab=D("2000"))
        self.assertTrue(logik.bar_regel(D("20000"))["ausweis"])
        bon = logik.bezahlen(self._bon(), Kassenvorgang.BAR, None, self.user)  # Hinweis blockiert nie
        self.assertEqual(bon.status, Beleg.ABGESCHLOSSEN)

    def test_ausweis_pflicht(self):
        self._firma(bar_ausweis_ab=D("2000"), bar_ausweis_pflicht=True)
        bon = self._bon()
        with self.assertRaises(logik.KassenFehler):
            logik.bezahlen(bon, Kassenvorgang.BAR, None, self.user)
        bon = logik.bezahlen(Beleg.objects.get(pk=bon.pk), Kassenvorgang.BAR, None, self.user,
                             ausweis_erfasst=True, ausweis_notiz="Personalausweis L01X00T47, Max Muster")
        self.assertTrue(bon.kassenvorgang.ausweis_erfasst)
        self.assertIn("L01X00T47", bon.kassenvorgang.ausweis_notiz)

    def test_obergrenze_ab_datum(self):
        heute = timezone.localdate()
        self._firma(bar_obergrenze=D("10000"), bar_obergrenze_ab=heute + timedelta(days=1))
        self.assertFalse(logik.bar_regel(D("20000"))["ueber_grenze"])  # gilt erst morgen
        self._firma(bar_obergrenze_ab=heute)
        bon = self._bon()
        with self.assertRaises(logik.KassenFehler):
            logik.bezahlen(bon, Kassenvorgang.BAR, None, self.user)
        bon = logik.bezahlen(Beleg.objects.get(pk=bon.pk), Kassenvorgang.KARTE, None, self.user)  # Karte geht
        self.assertEqual(bon.kassenvorgang.zahlart, Kassenvorgang.KARTE)

    def test_kassenseite(self):
        self._firma(bar_ausweis_ab=D("2000"), bar_ausweis_pflicht=True)
        self.client.force_login(self.user)
        self.client.post(reverse("kasse:scannen"), {"suche": "MOT-1"})
        seite = self.client.get(reverse("kasse:kasse"))
        self.assertContains(seite, "Ausweis des Kunden erfasst")
        self.client.post(reverse("kasse:bezahlen"), {"zahlart": "bar"})
        self.assertFalse(Kassenvorgang.objects.filter(zahlart="bar").exists())
        self.client.post(reverse("kasse:bezahlen"), {"zahlart": "bar", "ausweis_erfasst": "1", "ausweis_notiz": "PA 123"})
        self.assertEqual(Kassenvorgang.objects.get(zahlart="bar").ausweis_notiz, "PA 123")
