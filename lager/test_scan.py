"""Tests: Barcode-Scan – Artikel per Code finden, Inventur/Lagerbuchung per ?code= vorwählen, Scan-Knöpfe und
Wareneingang-Zählung im HTML, Scanner-Skript eingebunden."""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel, finde_per_code
from einkauf.models import Bestellposition, Bestellung, Lieferant
from lager.models import Lagerplatz


class ScanTests(TestCase):
    def setUp(self):
        self.a = Artikel.objects.create(artikelnummer="BR-1", bezeichnung="Bremsbeläge", ean="4006633123456",
                                        herstellernummer="MB-4471", vk_netto=D("49"))
        Artikel.objects.create(artikelnummer="X-1", bezeichnung="Doppelt A", herstellernummer="DUP")
        Artikel.objects.create(artikelnummer="X-2", bezeichnung="Doppelt B", herstellernummer="DUP")
        self.client.force_login(User.objects.create_superuser("chef", password="x"))

    def test_finde_per_code(self):
        self.assertEqual(finde_per_code("4006633123456"), self.a)
        self.assertEqual(finde_per_code(" br-1 "), self.a)
        self.assertEqual(finde_per_code("mb-4471"), self.a)
        self.assertIsNone(finde_per_code("DUP"))        # nicht eindeutig -> lieber nichts vorwählen
        self.assertIsNone(finde_per_code(""))
        self.assertIsNone(finde_per_code("999"))

    def test_inventur_per_code(self):
        r = self.client.get(reverse("lager:inventur"), {"code": "4006633123456"})
        self.assertContains(r, f'<option value="{self.a.pk}" selected')
        self.assertContains(r, "Buchbestand")
        self.assertContains(r, 'data-scan="absenden"')
        r = self.client.get(reverse("lager:inventur"), {"code": "unbekannt"})
        self.assertContains(r, "Kein Artikel zum Code")

    def test_lagerbuchung_per_code(self):
        Lagerplatz.standard()
        r = self.client.get(reverse("lager:buchung"), {"code": "BR-1"})
        self.assertContains(r, f'<option value="{self.a.pk}" selected')

    def test_scanner_eingebunden(self):
        r = self.client.get(reverse("artikel:liste"))
        self.assertContains(r, "js/scanner.js")
        self.assertContains(r, 'data-scan="absenden"')

    def test_wareneingang_scan(self):
        l = Lieferant.objects.create(name="Nord")
        b = Bestellung.objects.create(lieferant=l, status=Bestellung.BESTELLT)
        Bestellposition.objects.create(bestellung=b, artikel=self.a, lieferanten_artnr="N-77", bezeichnung="Bremsbeläge",
                                       menge=D("3"), ek_netto=D("20"))
        r = self.client.get(reverse("einkauf:bestellung", args=[b.pk]))
        self.assertContains(r, 'data-scan="zaehlen"')
        self.assertContains(r, 'data-codes="N-77|BR-1|4006633123456|MB-4471"')
        self.assertContains(r, 'data-offen="3')

    def test_iphone_bibliothek_mitgeliefert(self):
        from pathlib import Path

        from django.conf import settings

        basis = Path(settings.BASE_DIR) / "static" / "js"
        zxing = (basis / "vendor" / "zxing.min.js").read_text(encoding="utf-8")
        self.assertIn("ZXingBrowser", zxing)
        self.assertTrue((basis / "vendor" / "ZXING-LICENSE.txt").exists())
        self.assertNotIn("fetch(", zxing)                  # lädt nichts aus dem Netz nach
        self.assertIn("js/vendor/zxing.min.js", (basis / "scanner.js").read_text(encoding="utf-8"))
