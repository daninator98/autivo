"""E6: Tastatursteuerung in Belegen – Positionen verschieben (mit Pfand) und hinter der aktiven Zeile einfügen."""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel

from . import logik
from .models import Beleg


class TastaturTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("t6", password="x", is_superuser=True)
        self.a = Artikel.objects.create(artikelnummer="A", bezeichnung="Batterie", vk_netto=D("80"), pfand_netto=D("7.50"))
        self.b = Artikel.objects.create(artikelnummer="B", bezeichnung="Wischer", vk_netto=D("10"))
        self.c = Artikel.objects.create(artikelnummer="C", bezeichnung="Birne", vk_netto=D("2"))

    def _reihe(self, beleg):
        return [("P" if p.ist_pfand else p.artikelnummer) for p in beleg.positionen.order_by("pos")]

    def test_verschieben_mit_pfand_in_allen_belegarten(self):
        self.client.force_login(self.user)
        for typ in (Beleg.RECHNUNG, Beleg.AUFTRAG, Beleg.LIEFERSCHEIN):
            with self.subTest(typ=typ):
                b = Beleg.objects.create(typ=typ)
                pa = logik.artikel_hinzufuegen(b, self.a)
                pb = logik.artikel_hinzufuegen(b, self.b)
                self.assertEqual(self._reihe(b), ["A", "P", "B"])
                self.assertEqual(logik.position_verschieben(pb, -1), 1)
                self.assertEqual(self._reihe(b), ["B", "A", "P"])  # Pfand folgt der Batterie
                logik.position_verschieben(b.positionen.get(ist_pfand=True), -1)  # Pfandzeile bewegt die Gruppe
                self.assertEqual(self._reihe(b), ["A", "P", "B"])
                r = self.client.post(reverse("belege:platz_verschieben", args=[b.pk]),
                                     {"pos": pa.pk, "richtung": "runter"}, content_type="application/json")
                self.assertTrue(r.json()["ok"], r.content)
                self.assertEqual(self._reihe(b), ["B", "A", "P"])
                self.assertEqual([p.pos for p in b.positionen.order_by("pos")], [1, 2, 3])

    def test_einfuegen_hinter_aktiver_zeile(self):
        b = Beleg.objects.create(typ=Beleg.RECHNUNG)
        logik.artikel_hinzufuegen(b, self.a)
        logik.artikel_hinzufuegen(b, self.b)
        self.client.force_login(self.user)
        url = reverse("belege:platz_zeile", args=[b.pk])
        self.client.post(url, {"code": "C", "menge": "1", "nach": 2}, content_type="application/json")
        self.assertEqual(self._reihe(b), ["A", "P", "C", "B"])  # hinter Batterie + Pfand, vor Wischer
        self.client.post(url, {"code": "B", "menge": "1"}, content_type="application/json")
        self.assertEqual(self._reihe(b)[-1], "B")  # ohne „nach“: ans Ende
        logik.abschliessen(b, self.user)
        r = self.client.post(reverse("belege:platz_verschieben", args=[b.pk]),
                             {"pos": b.positionen.first().pk, "richtung": "hoch"}, content_type="application/json")
        self.assertEqual(r.status_code, 400)
