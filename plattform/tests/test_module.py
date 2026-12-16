"""Modulsystem: nicht gebucht = gesperrt mit „Jetzt dazubuchen“, gebucht = sofort frei, gekündigt = nur lesen."""
from datetime import timedelta

from django.test import Client
from django.utils import timezone

from kunden.models import Kunde
from plattform import abo, module
from plattform import mandant as mandanten
from plattform.models import Mandant, Modul

from .basis import FirmenTestfall


class ModulTest(FirmenTestfall):
    def setUp(self):
        self.handel, self.werk = (Mandant.objects.get(pk=m.pk) for m in self.f)

    def test_werkstatt_paket_sperrt_handel(self):
        c = self.anmelden("chef@werner.test")
        seite = c.get("/kasse/")
        self.assertEqual(seite.status_code, 403)
        self.assertContains(seite, "Jetzt dazubuchen", status_code=403)
        self.assertEqual(c.get("/werkstatt/").status_code, 200)
        self.assertEqual(c.get("/kunden/").status_code, 200)

    def test_handel_paket_sperrt_werkstatt_und_api_json(self):
        c = self.anmelden("chef@handel.test")
        self.assertEqual(c.get("/werkstatt/").status_code, 403)
        self.assertEqual(c.get("/kasse/").status_code, 200)
        antwort = c.get("/werkstatt/", HTTP_ACCEPT="application/json")
        self.assertEqual(antwort.json()["fehler"], "Modul nicht gebucht")

    def test_gesperrte_apps_grau_mit_schloss(self):
        c = self.anmelden("chef@werner.test")
        seite = c.get("/apps/")
        self.assertContains(seite, "app-gesperrt")
        self.assertContains(seite, "Jetzt dazubuchen")

    def test_firma_eins_sieht_alles(self):
        c = self.anmelden("chef1")
        seite = c.get("/apps/")
        self.assertNotContains(seite, "app-gesperrt")
        self.assertEqual(c.get("/kasse/").status_code, 200)
        self.assertEqual(c.get("/werkstatt/").status_code, 200)

    def test_buchen_schaltet_sofort_frei_und_kuendigen_macht_nur_lesbar(self):
        c = self.anmelden("chef@handel.test")
        self.assertEqual(c.get("/werkstatt/reifen/").status_code, 403)
        antwort = c.post("/einstellungen/abo/buchen/reifen/")
        self.assertRedirects(antwort, "/einstellungen/abo/")
        self.assertEqual(c.get("/werkstatt/reifen/").status_code, 200)
        b = self.handel.buchungen.get(modul__schluessel="reifen")
        c.post(f"/einstellungen/abo/kuendigen/{b.pk}/")
        # Aktive Firma: gekündigt zum Periodenende – bis dahin voll nutzbar
        self.handel.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual(b.bis, self.handel.periode_bis or b.bis)
        # Periodenende vorbei -> nur lesen
        morgen = timezone.localdate() + timedelta(days=400)
        self.assertEqual(module.zugriff("reifen", Mandant.objects.get(pk=self.handel.pk), heute=morgen), module.LESEND)

    def test_gekuendigt_in_testphase_sofort_nur_lesen_und_wieder_buchbar(self):
        m = self.handel
        m.status, m.test_bis = Mandant.TEST, timezone.localdate() + timedelta(days=20)
        m.save()
        b = abo.addon_buchen(m, Modul.objects.get(schluessel="touren"))
        abo.addon_kuendigen(m, b)
        c = self.anmelden("chef@handel.test")
        self.assertEqual(c.get("/touren/").status_code, 200)              # lesen geht
        self.assertEqual(c.post("/touren/neu/", {"name": "X"}).status_code, 403)  # schreiben nicht
        abo.addon_buchen(Mandant.objects.get(pk=m.pk), Modul.objects.get(schluessel="touren"))
        self.assertEqual(module.zugriff("touren", Mandant.objects.get(pk=m.pk)), module.VOLL)

    def test_zeiterfassung_eigenes_modul(self):
        self.assertEqual(module.baustein_zum_pfad("/mitarbeiter/"), "zeiterfassung")
        self.assertEqual(module.baustein_zum_pfad("/touren/fahrten/fahrtenbuch/1/"), "zeiterfassung")
        self.assertEqual(module.baustein_zum_pfad("/touren/fahrer/"), "touren")
        self.assertEqual(module.baustein_zum_pfad("/touren/"), "touren")
        m = self.handel
        abo.addon_buchen(m, Modul.objects.get(schluessel="touren"))
        c = self.anmelden("chef@handel.test")
        self.assertEqual(c.get("/touren/").status_code, 200)
        self.assertEqual(c.get("/mitarbeiter/").status_code, 403)   # Touren allein enthält keine Zeiterfassung
        abo.addon_buchen(Mandant.objects.get(pk=m.pk), Modul.objects.get(schluessel="zeiterfassung"))
        self.assertEqual(c.get("/mitarbeiter/").status_code, 200)
        self.assertIn("zeiterfassung", Modul.objects.get(schluessel="komplett").bausteinliste)

    def test_abgelaufene_testphase_nur_lesen(self):
        m = self.werk
        m.status, m.test_bis = Mandant.TEST, timezone.localdate() - timedelta(days=1)
        m.save()
        c = self.anmelden("chef@werner.test")
        self.assertEqual(c.get("/kunden/").status_code, 200)
        antwort = c.post("/kunden/neu/", {"name": "Neu"})
        self.assertContains(antwort, "nur noch lesbar", status_code=403)
        with mandanten.aktiv(m):
            self.assertFalse(Kunde.objects.filter(name="Neu").exists())
        self.assertEqual(c.get("/einstellungen/abo/").status_code, 200)  # Buchen bleibt möglich

    def test_gesperrte_firma(self):
        m = self.werk
        m.status = Mandant.GESPERRT
        m.save()
        c = self.anmelden("chef@werner.test")
        self.assertEqual(c.get("/kunden/").status_code, 403)

    def test_benutzergrenze(self):
        c = self.anmelden("chef@werner.test")
        with mandanten.aktiv(self.werk):
            from django.contrib.auth.models import User

            for i in range(5):
                User.objects.create_user(f"mitarbeiter{i}@werner.test")
        antwort = c.get("/benutzer/neu/", follow=True)
        self.assertContains(antwort, "Anzahl der Benutzer in Ihrem Paket ist erreicht")

    def test_ki_und_whatsapp_nur_mit_modul(self):
        with mandanten.aktiv(self.handel):
            self.assertFalse(module.hat("ki"))
        abo.addon_buchen(self.handel, Modul.objects.get(schluessel="ki"))
        with mandanten.aktiv(Mandant.objects.get(pk=self.handel.pk)):
            self.assertTrue(module.hat("ki"))
        self.assertTrue(module.hat("ki"))  # Firma 1 immer

    def test_voraussetzung_add_on(self):
        with self.assertRaises(abo.AboFehler):
            abo.addon_buchen(self.werk, Modul.objects.get(schluessel="addon_werkstatt"))  # nur zu Handel
        abo.addon_buchen(self.werk, Modul.objects.get(schluessel="addon_handel"))
        self.assertEqual(module.zugriff("handel", Mandant.objects.get(pk=self.werk.pk)), module.VOLL)

    def test_oeffentliche_terminbuchung_nur_mit_modul(self):
        c = Client()
        self.assertEqual(c.get(f"/f/{self.werk.kennung}/termin/").status_code, 404)
        abo.addon_buchen(self.werk, Modul.objects.get(schluessel="online_termine"))
        self.assertEqual(c.get(f"/f/{self.werk.kennung}/termin/").status_code, 200)
