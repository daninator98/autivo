"""Tests: Margenschutz – Warnliste (VK unter EK, unter Mindestmarge, Großhandel teurer), Vorschlag (Mindestmarge,
Marge, Aufschlag, ,90-Rundung), Sammelkorrektur nur nach oben, Seite mit Rechten/Kundenansicht, Hinweis nach Import."""
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from einkauf.models import Lieferant, Lieferantenartikel
from kern.models import Benutzereinstellung, Firma, Protokoll
from kern.rollen import THEKE

from . import kalkulation as k
from . import margenschutz as ms
from .models import Artikel


class MargenschutzTests(TestCase):
    def setUp(self):
        Firma.objects.update_or_create(pk=1, defaults={"name": "Test", "mindestmarge_prozent": D("20")})
        self.verlust = Artikel.objects.create(artikelnummer="V-1", bezeichnung="Verlust", ek_netto=D("10"), vk_netto=D("9"))
        self.knapp = Artikel.objects.create(artikelnummer="K-1", bezeichnung="Knapp", ek_netto=D("10"), vk_netto=D("11"))
        self.gut = Artikel.objects.create(artikelnummer="G-1", bezeichnung="Gut", ek_netto=D("10"), vk_netto=D("20"))
        self.ohne_ek = Artikel.objects.create(artikelnummer="O-1", bezeichnung="Ohne EK", vk_netto=D("5"))

    def gruende(self):
        return {t["artikel"].artikelnummer: t["grund"] for t in ms.pruefen()}

    def test_warnliste(self):
        self.assertEqual(self.gruende(), {"V-1": ms.VERLUST, "K-1": ms.UNTER_MIN})

    def test_grosshandel_teurer(self):
        l = Lieferant.objects.create(name="Nord")
        Lieferantenartikel.objects.create(lieferant=l, artikel=self.gut, lieferanten_artnr="N1", bezeichnung="x",
                                          ek_netto=D("18"))
        self.assertEqual(self.gruende()["G-1"], ms.WIEDERBESCHAFFUNG)
        # nicht lieferbar oder Lieferant inaktiv -> zählt nicht
        Lieferantenartikel.objects.update(verfuegbar=0)
        self.assertNotIn("G-1", self.gruende())
        Lieferantenartikel.objects.update(verfuegbar=None)
        l.aktiv = False
        l.save()
        self.assertNotIn("G-1", self.gruende())

    def test_vorschlaege(self):
        t = {x["artikel"].pk: x for x in ms.pruefen()}[self.verlust.pk]
        neu = ms.vorschlag(t, "mindestmarge")
        self.assertEqual(neu, D("12.50"))
        self.assertGreaterEqual(k.marge(D("10"), neu), D("20"))
        self.assertEqual(ms.vorschlag(t, "marge", D("30")), D("14.29"))
        self.assertEqual(ms.vorschlag(t, "aufschlag", D("50")), D("15.00"))
        schoen = ms.vorschlag(t, "mindestmarge", schoen=True)
        self.assertEqual(k.brutto(schoen, self.verlust.steuersatz), D("14.90"))   # 12,50 netto = 14,88 brutto -> 14,90
        self.assertGreaterEqual(schoen, neu)

    def test_aufrunden_90(self):
        for vk in ("12.50", "12.52", "16.72", "0.10"):
            n = ms._aufrunden_90(D(vk), D("19"))
            b = k.brutto(n, D("19"))
            self.assertEqual(b % 1, D("0.90"), vk)
            self.assertGreaterEqual(b, k.brutto(D(vk), D("19")))

    def test_uebernehmen_nur_erhoehen(self):
        n = ms.uebernehmen({self.verlust.pk: D("12.50"), self.gut.pk: D("5")})
        self.assertEqual(n, 1)
        self.verlust.refresh_from_db()
        self.gut.refresh_from_db()
        self.assertEqual((self.verlust.vk_netto, self.gut.vk_netto), (D("12.50"), D("20")))
        self.assertTrue(Protokoll.objects.filter(objekt_id=str(self.verlust.pk), aktion__icontains="nder").exists()
                        or Protokoll.objects.filter(objekt_id=str(self.verlust.pk)).count() >= 2)


class MargenschutzSeiteTests(TestCase):
    def setUp(self):
        Firma.objects.update_or_create(pk=1, defaults={"name": "Test", "mindestmarge_prozent": D("20")})
        self.a = Artikel.objects.create(artikelnummer="V-1", bezeichnung="Verlust", ek_netto=D("10"), vk_netto=D("9"))
        self.b = Artikel.objects.create(artikelnummer="K-1", bezeichnung="Knapp", ek_netto=D("10"), vk_netto=D("11"))
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.url = reverse("artikel:margenschutz")

    def test_liste_und_vorschau(self):
        r = self.client.get(self.url)
        self.assertContains(r, "V-1")
        self.assertContains(r, "VK unter EK")
        r = self.client.post(self.url, {"modus": "mindestmarge", "artikel": [self.a.pk], "aktion": "vorschau"})
        self.assertContains(r, "Preise übernehmen")
        self.assertContains(r, k.brutto(D("12.50"), self.a.steuersatz).to_eng_string().replace(".", ","))
        self.a.refresh_from_db()
        self.assertEqual(self.a.vk_netto, D("9"))   # Vorschau speichert nichts

    def test_uebernehmen_rechnet_serverseitig(self):
        r = self.client.post(self.url, {"modus": "marge", "wert": "30", "artikel": [self.a.pk], "aktion": "uebernehmen",
                                        "vk": "999"})
        self.assertEqual(r.status_code, 302)
        self.a.refresh_from_db()
        self.b.refresh_from_db()
        self.assertEqual((self.a.vk_netto, self.b.vk_netto), (D("14.29"), D("11")))

    def test_ungueltige_eingaben(self):
        r = self.client.post(self.url, {"modus": "marge", "wert": "100", "artikel": [self.a.pk], "aktion": "uebernehmen"})
        self.assertContains(r, "gültigen Prozentwert")
        r = self.client.post(self.url, {"modus": "mindestmarge", "aktion": "uebernehmen"})
        self.assertContains(r, "mindestens einen Artikel")
        self.a.refresh_from_db()
        self.assertEqual(self.a.vk_netto, D("9"))

    def test_rechte_und_kundenansicht(self):
        theke = User.objects.create_user("theke", password="x")
        theke.groups.add(Group.objects.get_or_create(name=THEKE)[0])
        self.client.force_login(theke)
        self.assertNotContains(self.client.get(self.url, follow=True), "EK Großhandel")
        self.client.force_login(self.chef)
        Benutzereinstellung.objects.update_or_create(benutzer=self.chef, defaults={"kundenansicht": True})
        r = self.client.get(self.url, follow=True)
        self.assertNotContains(r, "EK Großhandel")
        self.assertContains(r, "Kundenansicht ausgeblendet")

    def test_hinweis_nach_import(self):
        csv = "artikelnummer;bezeichnung;ek_netto;vk_netto\nN-1;Neu;20;10\n".encode()
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.client.post(reverse("artikel:import"), {"datei": SimpleUploadedFile("a.csv", csv)}, follow=True)
        self.assertEqual(r.redirect_chain[-1][0], self.url)
        self.assertContains(r, "Margenschutz: 3 Artikel")
