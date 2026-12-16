from decimal import Decimal as D

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from touren import logik as tour_logik
from touren import tests as tour_tests

from . import logik
from .models import Kiste, Kistenereignis


class KistenTest(TestCase):
    setUp_tour = tour_tests.TourTest.setUp
    _ls = tour_tests.TourTest._ls

    def setUp(self):
        self.setUp_tour()
        logik.anlegen("K-", 1, 5)

    def test_anlegen_und_finden(self):
        self.assertEqual(Kiste.objects.count(), 5)
        self.assertEqual(logik.anlegen("K-", 4, 6), 1)  # vorhandene übersprungen
        self.assertEqual(logik.finde("k-003").nummer, "K-003")
        self.assertEqual(logik.finde("KISTE:K-002").nummer, "K-002")
        self.assertIsNone(logik.finde("K-999"))

    def test_zuordnen_naechste_freie_und_mehrere(self):
        b1 = logik.zuordnen(beleg=self.ls1)
        b2 = logik.zuordnen(beleg=self.ls1)
        self.assertEqual((b1.kiste.nummer, b1.nr, b2.kiste.nummer, b2.nr), ("K-001", 1, "K-002", 2))
        self.assertEqual(logik.kisten_text(self.ls1), "K-001, K-002")
        with self.assertRaisesMessage(logik.KistenFehler, "in Benutzung"):
            logik.zuordnen(beleg=self.ls2, code="K-001")
        self.assertEqual(logik.zuordnen(beleg=self.ls2, code="K-004").kiste.nummer, "K-004")

    def test_packen_gruen_rot_und_fortschritt(self):
        k = logik.zuordnen(beleg=self.ls1).kiste
        ok, text = logik.packen(k, "F1")
        self.assertTrue(ok, text)
        ok, text = logik.packen(k, "F1")
        self.assertTrue(ok)
        ok, text = logik.packen(k, "F1")  # nur 2 bestellt
        self.assertFalse(ok)
        self.assertIn("ZU VIEL", text)
        from artikel.models import Artikel
        Artikel.objects.create(artikelnummer="NICHTDA", bezeichnung="Fremd", vk_netto=D("1"))
        ok, text = logik.packen(k, "NICHTDA")
        self.assertFalse(ok)
        self.assertIn("FALSCHER ARTIKEL", text)
        s = logik.stand(beleg=self.ls1)
        self.assertEqual((s["fertig"], s["gesamt"]), (1, 2))
        logik.packen(k, "Z9", menge=D("4"))
        self.assertEqual(logik.stand(beleg=self.ls1)["fertig"], 2)

    def test_tour_scan_abgabe_und_leergut(self):
        f = tour_logik.fahrt_fuer(self.tour, timezone.localdate())
        tour_logik.zuordnen(f, [self.ls1])
        self.assertEqual(tour_logik.kisten_fuer_tour(f, self.buero), 1)
        k = Kiste.objects.get(nummer="K-001")
        stand = tour_logik.scan_stand(f)
        self.assertEqual(stand["gesamt"], 2)  # 1 Beleg + 1 Kiste
        ok, text = tour_logik.beleg_scannen(f, "K-001", self.buero)
        self.assertTrue(ok, text)
        ok, text = tour_logik.beleg_scannen(f, "K-003", self.buero)
        self.assertFalse(ok)
        self.assertIn("nicht zu dieser Tour", text)
        k.refresh_from_db()
        self.assertEqual(k.status, Kiste.TOUR)
        stopp = f.stopps.first()
        self.assertEqual(tour_logik.stopp_kisten(stopp), [k])
        tour_logik.kisten_abgeben(stopp, self.fahrer)
        k.refresh_from_db()
        self.assertEqual((k.status, k.kunde), (Kiste.KUNDE, self.kunde))
        self.assertEqual(logik.bei_kunden()[0][0], self.kunde)
        # Leergut über die Fahrer-App
        self.client.force_login(self.fahrer)
        r = self.client.post(reverse("touren:fahrer_leergut"), {"code": "K-001"})
        self.assertContains(r, "leer zurück")
        k.refresh_from_db()
        self.assertEqual(k.status, Kiste.ZURUECK)
        self.assertTrue(Kistenereignis.objects.filter(kiste=k, art=Kistenereignis.ZURUECK, kunde=self.kunde).exists())
        # wieder verwendbar
        self.assertEqual(logik.zuordnen(beleg=self.ls2, code="K-001").kiste, k)

    def test_seiten_und_druck(self):
        self.client.force_login(self.buero)
        type(self.ls1).objects.filter(pk=self.ls1.pk).update(kommissionier_hinweis="Bremsscheiben separat")
        r = self.client.post(reverse("kisten:zuordnen"), {"beleg": self.ls1.pk, "packen": "1"})
        k = Kiste.objects.get(nummer="K-001")
        self.assertRedirects(r, f"{reverse('kisten:packen')}?kiste={k.pk}", fetch_redirect_response=False)
        seite = self.client.get(reverse("kisten:packen"), {"kiste": k.pk})
        self.assertContains(seite, "0 von 2 Positionen")
        self.assertContains(seite, "Bremsscheiben separat")
        seite = self.client.post(reverse("kisten:packen"), {"kiste": k.pk, "code": "F1", "menge": "2"})
        self.assertContains(seite, "kisten-meldung gut")
        self.assertContains(seite, "1 von 2 Positionen")
        druck = self.client.get(reverse("belege:druck", args=[self.ls1.pk]))
        self.assertContains(druck, "K-001")
        self.assertContains(druck, "Bremsscheiben separat")
        for name in ("kisten:uebersicht", "kisten:leergut", "kisten:etiketten"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertContains(self.client.get(reverse("kisten:etiketten")), "<svg")
        self.assertContains(self.client.get(reverse("kisten:kiste", args=[k.pk])), "K-001")
        details = self.client.get(reverse("belege:detail", args=[self.ls1.pk]) + "?details=1")
        self.assertContains(details, "K-001")

    def test_wareneingang_zeigt_kiste(self):
        from einkauf import annahme

        auftrag = type(self.ls1).objects.create(typ="AU", kunde=self.kunde)
        logik.zuordnen(beleg=auftrag, code="K-005")
        self.assertIn("Kiste K-005", annahme._kiste(beleg=auftrag) and f"→ Kiste {annahme._kiste(beleg=auftrag)}")
