"""Belege vor der Abfahrt scannen: Vollständigkeit, fremde Belege, Pflicht vor dem Start, Büro und Fahrer-App."""
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import logik
from . import tests as tour_tests  # Modul statt Klasse importieren: deren Tests nicht doppelt laufen
from .models import Belegscan, Fahrereinstellung, Fahrzeug


class ScanTest(TestCase):
    _ls = tour_tests.TourTest._ls

    def setUp(self):
        tour_tests.TourTest.setUp(self)
        self.fahrt = logik.fahrt_fuer(self.tour, timezone.localdate())
        logik.zuordnen(self.fahrt, [self.ls1, self.ls2])
        self.auto = Fahrzeug.objects.create(name="Caddy", kennzeichen="TS-SC 1", km_stand=500)

    def test_scannen_und_stand(self):
        self.assertEqual(logik.fahrt_belege(self.fahrt), [self.ls1, self.ls2])
        ok, m = logik.beleg_scannen(self.fahrt, self.ls1.nummer.lower() + " ", self.buero)
        self.assertTrue(ok, m)
        self.assertIn("Werkstatt Nord", m)
        ok, m = logik.beleg_scannen(self.fahrt, self.ls1.nummer, self.buero)
        self.assertIn("schon gescannt", m)
        self.assertEqual(Belegscan.objects.count(), 1)
        ok, m = logik.beleg_scannen(self.fahrt, self.ls_fremd.nummer, self.buero)
        self.assertFalse(ok)
        self.assertIn("gehört nicht zu dieser Tour", m)
        self.assertFalse(logik.beleg_scannen(self.fahrt, "XY-0", self.buero)[0])
        stand = logik.scan_stand(self.fahrt)
        self.assertEqual((stand["gescannt"], stand["fehlen"], stand["vollstaendig"]), (1, [self.ls2], False))
        logik.beleg_scannen(self.fahrt, self.ls2.nummer, self.buero)
        self.assertTrue(logik.scan_stand(self.fahrt)["vollstaendig"])

    def test_pflicht_vor_abfahrt(self):
        e = Fahrereinstellung.laden()
        e.scan_pflicht = True
        e.save()
        logik.beleg_scannen(self.fahrt, self.ls1.nummer, self.buero)
        with self.assertRaises(logik.TourFehler) as fehler:
            logik.fahrt_starten(self.fahrt, self.fahrer, self.auto, 500)
        self.assertIn(self.ls2.nummer, str(fehler.exception))
        logik.beleg_scannen(self.fahrt, self.ls2.nummer, self.buero)
        logik.fahrt_starten(self.fahrt, self.fahrer, self.auto, 500)
        self.assertEqual(self.fahrt.km_start, 500)

    def test_ohne_pflicht_startet_trotzdem(self):
        logik.fahrt_starten(self.fahrt, self.fahrer, self.auto, 500)
        self.assertEqual(self.fahrt.km_start, 500)

    def test_buero_seite(self):
        self.client.force_login(self.buero)
        self.assertContains(self.client.get(reverse("touren:fahrt", args=[self.fahrt.pk])), "Belege scannen (0/2)")
        url = reverse("touren:scannen", args=[self.fahrt.pk])
        self.assertContains(self.client.post(url, {"code": self.ls_fremd.nummer}), "gehört nicht zu dieser Tour")
        seite = self.client.post(url, {"code": self.ls1.nummer})
        self.assertContains(seite, "1 von 2 gescannt")

    def test_fahrer_app(self):
        self.client.force_login(self.fahrer)
        seite = self.client.get(reverse("touren:fahrer_fahrt", args=[self.fahrt.pk]))
        self.assertContains(seite, "Belege scannen")
        url = reverse("touren:fahrer_scannen", args=[self.fahrt.pk])
        self.client.post(url, {"code": self.ls1.nummer})
        self.assertContains(self.client.post(url, {"code": self.ls2.nummer}), "Alles vollständig")
        self.assertContains(self.client.get(reverse("touren:fahrer_fahrt", args=[self.fahrt.pk])), "Alles gescannt (2 Belege")
        # fremde Fahrt (anderer Fahrer) gibt es für ihn nicht
        from .models import Tour

        andere = logik.fahrt_fuer(Tour.objects.create(name="Süd"), timezone.localdate())
        self.assertEqual(self.client.get(reverse("touren:fahrer_scannen", args=[andere.pk])).status_code, 404)

    def test_einstellung_im_formular(self):
        self.client.force_login(self.buero)
        self.assertContains(self.client.get(reverse("touren:fahrten_einstellungen")), "Alle Lieferbelege vor der Abfahrt scannen")

