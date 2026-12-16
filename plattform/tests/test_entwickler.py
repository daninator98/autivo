"""Entwickler-Bereich (/betreiber/system/…): Systemübersicht, Fehlerprotokoll, Wartungshinweise, Shop für Firmen einrichten."""
import sys
from datetime import timedelta

from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.test import Client, RequestFactory, override_settings
from django.utils import timezone

from plattform import abo, fehler, totp
from plattform import mandant as mandanten
from plattform.models import Betreiber, Ereignis, Fehlermeldung, ShopDomain, Systemhinweis
from shop.models import Shopeinstellung

from .basis import PW, FirmenTestfall

RECHT = {"impressum": "I", "agb": "A", "widerruf": "W", "datenschutz": "D", "versand_text": "V"}


@override_settings(AUTIVO_SHOP_BASIS="autivo.test", AUTIVO_SHOP_ZIEL="shops.autivo.test")
class EntwicklerTest(FirmenTestfall):
    firmen = [("Autoteile Wagner", "chef@wagner-e.test", "handel")]

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.b = Betreiber.objects.create(benutzername="entwickler", passwort=make_password(PW))

    def setUp(self):
        cache.clear()

    def betreiber(self):
        c = Client()
        c.post("/betreiber/anmelden/", {"benutzername": "entwickler", "passwort": PW})
        c.get("/betreiber/anmelden/code/")  # erzeugt beim ersten Mal das 2FA-Geheimnis
        self.b.refresh_from_db()
        c.post("/betreiber/anmelden/code/", {"code": totp.code_jetzt(self.b.totp_geheim)})
        return c

    def test_nur_fuer_betreiber(self):
        for pfad in ("/betreiber/system/", "/betreiber/system/fehler/", "/betreiber/system/hinweise/",
                     f"/betreiber/shops/{self.f[0].nr}/"):
            self.assertRedirects(Client().get(pfad), "/betreiber/anmelden/", msg_prefix=pfad)
        c = self.anmelden("chef1")  # normaler Chef-Login reicht nicht
        self.assertRedirects(c.get("/betreiber/system/"), "/betreiber/anmelden/")

    def test_systemseite(self):
        c = self.betreiber()
        s = c.get("/betreiber/system/")
        self.assertContains(s, "Entwickler-Bereich")
        self.assertContains(s, "Hintergrunddienste aller Firmen")
        self.assertContains(s, "Autoteile Wagner")  # Dienste je Firma

    def test_fehler_werden_erfasst_und_zusammengefasst(self):
        r = RequestFactory().get("/kunden/?name=Geheim")
        for _ in range(2):
            try:
                raise ZeroDivisionError("kaputt")
            except ZeroDivisionError:
                fehler.erfassen(sys.exc_info(), r)
        f = Fehlermeldung.objects.get()
        self.assertEqual(f.anzahl, 2)
        self.assertEqual(f.pfad, "/kunden/")  # ohne Abfrage-Teil
        self.assertNotIn("Geheim", f.pfad + f.text)
        c = self.betreiber()
        self.assertContains(c.get("/betreiber/system/fehler/"), "ZeroDivisionError")
        c.post("/betreiber/system/fehler/", {"erledigt": f.pk})
        self.assertTrue(Fehlermeldung.objects.get().erledigt)

    def test_fehler_aus_echter_anfrage(self):
        from django.urls import path

        def kaputt(request):
            raise ValueError("absichtlich")

        import wawi.urls as haupt

        muster = [path("_testfehler/", kaputt)] + haupt.urlpatterns
        with override_settings(ROOT_URLCONF=type("U", (), {"urlpatterns": muster})):
            c = Client(raise_request_exception=False)
            self.assertEqual(c.get("/_testfehler/").status_code, 500)
        self.assertTrue(Fehlermeldung.objects.filter(art="builtins.ValueError", pfad="/_testfehler/").exists())

    def test_wartungshinweis_bei_allen_firmen(self):
        c = self.betreiber()
        jetzt = timezone.localtime()
        c.post("/betreiber/system/hinweise/", {"text": "Heute 22 Uhr Update", "art": "warnung",
                                               "von": (jetzt - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"),
                                               "bis": (jetzt + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")})
        self.assertTrue(Systemhinweis.objects.filter(text="Heute 22 Uhr Update").exists())
        self.assertContains(self.anmelden("chef1").get("/kunden/"), "Heute 22 Uhr Update")  # Firma 1
        self.assertContains(self.anmelden("chef@wagner-e.test", Client()).get("/kunden/"), "Heute 22 Uhr Update")
        # abgelaufen -> weg
        Systemhinweis.objects.update(bis=timezone.now() - timedelta(minutes=1))
        cache.clear()
        self.assertNotContains(self.anmelden("chef1").get("/kunden/"), "Heute 22 Uhr Update")

    def test_shop_einrichten_nur_mit_freigabe(self):
        m = self.f[0]
        c = self.betreiber()
        seite = c.get(f"/betreiber/shops/{m.nr}/")
        self.assertContains(seite, "Nur ansehen")
        c.post(f"/betreiber/shops/{m.nr}/", {"teil": "recht", "aktion": "speichern", **RECHT})
        with mandanten.aktiv(m):
            self.assertTrue(Shopeinstellung.laden().pflicht_fehlt())  # ohne Freigabe nichts geändert
        abo.support_erlauben(m, 7, wer="Chef")
        m.refresh_from_db()
        c.post(f"/betreiber/shops/{m.nr}/", {"teil": "recht", "aktion": "speichern", **RECHT})
        c.post(f"/betreiber/shops/{m.nr}/", {"teil": "design", "aktion": "speichern", "hauptfarbe": "#aa0000",
                                             "akzentfarbe": "#00aa00"})
        c.post(f"/betreiber/shops/{m.nr}/", {"teil": "domain", "aktion": "anlegen", "domain": "www.wagner-e.test"})
        with mandanten.aktiv(m):
            from kern.models import Design

            self.assertEqual(Shopeinstellung.laden().pflicht_fehlt(), [])
            self.assertEqual(Design.laden().hauptfarbe, "#aa0000")
        self.assertFalse(Shopeinstellung.objects.filter(impressum="I").exists())  # Firma 1 unberührt
        sd = ShopDomain.objects.get(domain="www.wagner-e.test")
        self.assertEqual(sd.mandant, m)
        # online erst mit verbundener Domain und gebuchtem Modul
        c.post(f"/betreiber/shops/{m.nr}/", {"aktion": "online"})
        with mandanten.aktiv(m):
            self.assertFalse(Shopeinstellung.laden().online)
        # Protokoll für die Firma sichtbar (Support-Protokoll)
        self.assertTrue(Ereignis.objects.filter(mandant=m, art="support_shop", text__contains="recht").exists())
        # Vorschau-Link führt auf die Vorschau-Adresse der Firma
        v = c.get(f"/betreiber/shops/{m.nr}/vorschau/")
        self.assertTrue(v["Location"].startswith(f"https://{m.kennung}.vorschau.autivo.test/_vorschau/"))

    def test_support_streifen(self):
        m = self.f[0]
        abo.support_erlauben(m, 1, wer="Chef")
        c = self.betreiber()
        antwort = c.post(f"/betreiber/firma/{m.nr}/", {"aktion": "support"})
        self.assertEqual(antwort.status_code, 302)
        self.assertContains(c.get("/kunden/"), "als Autivo-Support")


@override_settings(AUTIVO_FERNWARTUNG_HOST="fernwartung.autivo.test", AUTIVO_FERNWARTUNG_KEY="abcDEF123+xyz=")
class FernwartungTest(FirmenTestfall):
    firmen = [("Autoteile Seeger", "chef@seeger-f.test", "handel")]

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.b = Betreiber.objects.create(benutzername="entwickler", passwort=make_password(PW))

    betreiber = EntwicklerTest.betreiber

    def test_anleitung_fuer_firma(self):
        seite = self.anmelden("chef@seeger-f.test").get("/einstellungen/abo/")
        self.assertContains(seite, "Bildschirm-Fernwartung")
        self.assertContains(seite, "rustdesk-host=fernwartung.autivo.test,key=abcDEF123+xyz=,.exe")

    @override_settings(AUTIVO_FERNWARTUNG_HOST="", AUTIVO_FERNWARTUNG_KEY="")
    def test_ohne_einstellung_unsichtbar(self):
        self.assertNotContains(self.anmelden("chef@seeger-f.test").get("/einstellungen/abo/"), "Bildschirm-Fernwartung")

    def test_sitzung_eintragen_landet_im_protokoll_der_firma(self):
        from unittest import mock

        m = self.f[0]
        c = self.betreiber()
        with mock.patch("plattform.fernwartung.erreichbar", return_value={"Vermittlung (21116)": True}):
            self.assertContains(c.get("/betreiber/system/fernwartung/"), "erreichbar")
            c.post("/betreiber/system/fernwartung/", {"firma": m.nr, "kunden_id": "12", "grund": "x"})  # ID zu kurz
            self.assertFalse(Ereignis.objects.filter(art="support_fernwartung").exists())
            c.post("/betreiber/system/fernwartung/", {"firma": m.nr, "kunden_id": "123 456 789", "grund": "Bondrucker"})
        e = Ereignis.objects.get(art="support_fernwartung")
        self.assertEqual(e.mandant, m)
        self.assertIn("123456789", e.text)
        self.assertContains(self.anmelden("chef@seeger-f.test").get("/einstellungen/abo/"), "Bondrucker")

    def test_nur_betreiber(self):
        self.assertRedirects(Client().get("/betreiber/system/fernwartung/"), "/betreiber/anmelden/")
