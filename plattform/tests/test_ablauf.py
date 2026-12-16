"""Registrierung (Handel + Werkstatt), Testphase, Zahlung im Testmodus, Erinnerungen, Export, 2FA, Betreiber."""
import hashlib
import hmac
import io
import json
import re
import time
import zipfile
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.contrib.auth.hashers import make_password
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from plattform import abo, preise, totp, zahlung
from plattform import mandant as mandanten
from plattform.models import AboRechnung, Betreiber, Ereignis, Gutschein, Mandant, Modul, ZweiFaktor
from plattform.testhilfe import firmen_ordner_leeren

from .basis import PW, FirmenTestfall


def registrieren(c, firma, mail_, paket, addons=()):
    c.get("/registrieren/")
    start = str(int(time.time()))
    with mock.patch("plattform.views_registrierung.time.time", return_value=time.time() + 10):
        antwort = c.post("/registrieren/", {
            "firma": firma, "ansprechpartner": "Erika Muster", "email": mail_, "paket": paket, "addons": list(addons),
            "agb": "on", "t": start})
    return antwort


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class RegistrierungTest(TestCase):
    @classmethod
    def setUpClass(cls):
        firmen_ordner_leeren()
        super().setUpClass()

    def setUp(self):
        cache.clear()

    def _durchlauf(self, firma, mail_, paket, addons=()):
        c = Client()
        antwort = registrieren(c, firma, mail_, paket, addons)
        self.assertContains(antwort, "Fast geschafft")
        link = re.search(r"https?://[^\s]+/registrieren/bestaetigen/[^\s]+/", mail.outbox[-1].body).group(0)
        pfad = link.split("testserver")[-1]
        self.assertContains(c.get(pfad), "E-Mail bestätigen und Zugang einrichten")
        seite = c.post(pfad)
        self.assertContains(seite, "Startpasswort")
        passwort = re.search(r'<code style="font-size:18px">([^<]+)</code>', seite.content.decode()).group(1)
        m = Mandant.objects.get(email=mail_)
        self.assertEqual(m.status, Mandant.TEST)
        self.assertEqual(m.test_bis, timezone.localdate() + timedelta(days=30))
        # Erste Anmeldung -> Passwort ändern -> Einrichtungsassistent
        antwort = c.post("/anmelden/", {"username": mail_, "password": passwort})
        self.assertEqual(antwort.status_code, 302)
        neu = "Neues-Sicheres-Passwort-2026!"
        c.post("/passwort/", {"aktuelles": passwort, "neu1": neu, "neu2": neu})
        self.assertRedirects(c.get("/"), "/einrichtung/", fetch_redirect_response=False)
        self.assertContains(c.get("/einrichtung/"), "startklar")
        c.post("/einrichtung/")
        self.assertEqual(c.get("/").status_code, 200)
        return c, Mandant.objects.get(pk=m.pk)

    def test_registrierung_handel(self):
        c, m = self._durchlauf("Teile Schmidt", "info@schmidt.test", "handel", ["touren"])
        self.assertEqual(m.grundpaket.schluessel, "handel")
        self.assertTrue(m.buchungen.filter(modul__schluessel="touren").exists())
        self.assertEqual(c.get("/kasse/").status_code, 200)
        self.assertEqual(c.get("/touren/").status_code, 200)
        self.assertEqual(c.get("/werkstatt/").status_code, 403)

    def test_registrierung_werkstatt(self):
        c, m = self._durchlauf("KFZ Meier", "info@meier.test", "werkstatt")
        self.assertEqual(c.get("/werkstatt/").status_code, 200)
        self.assertEqual(c.get("/kasse/").status_code, 403)
        # Firma 1 sieht von der neuen Firma nichts
        from django.contrib.auth.models import User

        self.assertFalse(User.objects.filter(username="info@meier.test").exists())

    def test_spamschutz_und_doppelte_mail(self):
        c = Client()
        antwort = c.post("/registrieren/", {"firma": "X", "ansprechpartner": "Y", "email": "a@b.test", "paket": "handel",
                                            "agb": "on", "website": "spam", "t": str(int(time.time()))})
        self.assertContains(antwort, "noch einmal in Ruhe")
        self.assertEqual(len(mail.outbox), 0)

    def test_ratenbegrenzung(self):
        c = Client()
        for _ in range(6):
            antwort = c.post("/registrieren/", {"firma": "X"})
        self.assertContains(antwort, "Zu viele Registrierungen")

    def test_bestaetigungslink_falsch(self):
        self.assertEqual(Client().get("/registrieren/bestaetigen/falsch/").status_code, 404)


class AboTest(FirmenTestfall):
    def setUp(self):
        cache.clear()
        self.m = Mandant.objects.get(pk=self.f[0].pk)
        self.m.status, self.m.test_bis, self.m.periode_bis = Mandant.TEST, timezone.localdate() + timedelta(days=10), None
        self.m.save()

    def test_zahlung_testmodus(self):
        c = self.anmelden("chef@handel.test")
        antwort = c.post("/einstellungen/abo/zahlung/")
        self.assertRedirects(antwort, "/einstellungen/abo/zahlung/test/", fetch_redirect_response=False)
        self.assertContains(c.get("/einstellungen/abo/zahlung/test/"), "Testmodus")
        c.post("/einstellungen/abo/zahlung/test/", {"art": "sepa"})
        m = Mandant.objects.get(pk=self.m.pk)
        self.assertEqual(m.status, Mandant.AKTIV)
        r = AboRechnung.objects.get(mandant=m)
        self.assertEqual(r.netto, Decimal("89.00"))
        self.assertEqual(r.brutto, Decimal("105.91"))
        self.assertTrue(r.nummer.startswith("AV-"))
        self.assertEqual(c.get(f"/einstellungen/abo/rechnung/{r.pk}/").status_code, 200)
        # Add-on bei laufendem Abo: anteilige Rechnung
        c.post("/einstellungen/abo/buchen/reifen/")
        self.assertEqual(AboRechnung.objects.filter(mandant=m).count(), 2)
        # Verlängerung durch abos_pruefen
        Mandant.objects.filter(pk=m.pk).update(periode_bis=timezone.localdate() - timedelta(days=1))
        call_command("abos_pruefen", stdout=io.StringIO())
        self.assertEqual(AboRechnung.objects.filter(mandant=m).count(), 3)
        self.assertGreaterEqual(Mandant.objects.get(pk=m.pk).periode_bis, timezone.localdate())

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_erinnerungen_und_ablauf(self):
        heute = timezone.localdate()
        Mandant.objects.filter(pk=self.m.pk).update(test_bis=heute + timedelta(days=7))
        abo.pruefen(heute)
        self.assertIn("7 Tagen", mail.outbox[-1].subject)
        Mandant.objects.filter(pk=self.m.pk).update(test_bis=heute + timedelta(days=1))
        abo.pruefen(heute)
        self.assertIn("morgen", mail.outbox[-1].subject)
        n = len(mail.outbox)
        abo.pruefen(heute)
        self.assertEqual(len(mail.outbox), n)  # nicht doppelt
        Mandant.objects.filter(pk=self.m.pk).update(test_bis=heute - timedelta(days=1))
        abo.pruefen(heute)
        m = Mandant.objects.get(pk=self.m.pk)
        self.assertEqual(m.status, Mandant.ABGELAUFEN)
        self.assertEqual(m.loeschen_ab, m.abgelaufen_seit + timedelta(days=60))

    def test_kuendigen_und_export(self):
        c = self.anmelden("chef@handel.test")
        c.post("/einstellungen/abo/kuendigen/", {"bestaetigt": "ja"})
        m = Mandant.objects.get(pk=self.m.pk)
        self.assertEqual(m.status, Mandant.GEKUENDIGT)
        antwort = c.get("/einstellungen/abo/export/")
        z = zipfile.ZipFile(io.BytesIO(antwort.content))
        self.assertIn("LIESMICH.txt", z.namelist())
        self.assertIn("auth/user.csv", z.namelist())
        self.assertNotIn("password", z.read("auth/user.csv").decode())

    def test_gutschein(self):
        Gutschein.objects.create(code="START20", rabatt_prozent=Decimal("20"))
        c = self.anmelden("chef@handel.test")
        c.post("/einstellungen/abo/gutschein/", {"code": "start20"})
        r = preise.fuer_mandant(Mandant.objects.get(pk=self.m.pk))
        self.assertEqual(r["netto_nach_rabatt"], Decimal("71.20"))

    def test_nur_chef(self):
        from django.contrib.auth.models import User

        with mandanten.aktiv(self.m):
            User.objects.create_user("theke@handel.test", password=PW)
        c = self.anmelden("theke@handel.test")
        self.assertNotEqual(c.get("/einstellungen/abo/").status_code, 200)

    def test_stripe_webhook_signatur(self):
        geheim = "whsec_test"
        rumpf = json.dumps({"type": "checkout.session.completed", "data": {"object": {
            "client_reference_id": str(self.m.nr), "customer": "cus_1", "subscription": "sub_1"}}}).encode()
        t = int(time.time())
        sig = hmac.new(geheim.encode(), f"{t}.".encode() + rumpf, hashlib.sha256).hexdigest()
        with self.settings(STRIPE_WEBHOOK_SECRET=geheim):
            self.assertEqual(Client().post("/zahlung/stripe/webhook/", rumpf, content_type="application/json",
                                           HTTP_STRIPE_SIGNATURE=f"t={t},v1=falsch").status_code, 400)
            self.assertEqual(Client().post("/zahlung/stripe/webhook/", rumpf, content_type="application/json",
                                           HTTP_STRIPE_SIGNATURE=f"t={t},v1={sig}").status_code, 200)
        m = Mandant.objects.get(pk=self.m.pk)
        self.assertEqual((m.status, m.anbieter_abo), (Mandant.AKTIV, "sub_1"))

    def test_stripe_live_schluessel_gesperrt(self):
        with self.settings(STRIPE_SECRET_KEY="sk_live_abc", AUTIVO_ZAHLUNG_LIVE=False):
            with self.assertRaises(zahlung.ZahlungFehler):
                zahlung.anbieter()
        with self.settings(STRIPE_SECRET_KEY="sk_test_abc"):
            self.assertTrue(zahlung.anbieter().testmodus)

    def test_stripe_checkout_testmodus(self):
        aufrufe = []

        def antwort(methode, pfad, daten=None):
            aufrufe.append((methode, pfad, daten))
            return {"id": "prod_1"} if pfad == "products" else {"url": "https://checkout.stripe.test/abc"}

        with self.settings(STRIPE_SECRET_KEY="sk_test_abc"), mock.patch.object(zahlung.Stripe, "_anfrage", side_effect=antwort):
            c = self.anmelden("chef@handel.test")
            r = c.post("/einstellungen/abo/zahlung/")
        self.assertEqual(r["Location"], "https://checkout.stripe.test/abc")
        sitzung = [a for a in aufrufe if a[1] == "checkout/sessions"][0][2]
        self.assertEqual(sitzung["line_items[0][price_data][unit_amount]"], "8900")
        self.assertEqual(sitzung["payment_method_types[]"], ["card", "sepa_debit"])


class PreisTest(TestCase):
    def test_berechnung(self):
        m = {x.schluessel: x for x in Modul.objects.all()}
        r = preise.berechnen(m["handel"], {m["touren"]: 1, m["benutzer"]: 2, m["addon_handel"]: 1}, "monat")
        # Handel 89 + Touren 25 + 2 × Benutzer 9 = 132 (Teilehandel-Add-on gilt nur zu Werkstatt)
        self.assertEqual(r["netto"], Decimal("132.00"))
        self.assertEqual(r["mwst"], Decimal("25.08"))
        self.assertEqual(r["brutto"], Decimal("157.08"))
        k = preise.berechnen(m["komplett"], {m["touren"]: 1, m["ki"]: 1, m["benutzer"]: 1}, "jahr")
        self.assertEqual(k["netto"], Decimal("2080.00"))  # 1990 + 90, Add-ons im Komplettpaket enthalten

    def test_rechner_der_webseite(self):
        antwort = Client().get("/web/preise/rechnen.json", {"paket": "werkstatt", "intervall": "jahr",
                                                            "addons": "reifen:1,online_termine:1,benutzer:3"})
        d = antwort.json()
        self.assertEqual(d["netto"], "1260.00")   # 690 + 150 + 150 + 3 × 90
        self.assertEqual(d["brutto"], "1499.40")
        self.assertEqual(d["ersparnis_jahr"], "252.00")  # (69+15+15+27)×12 = 1512 − 1260
        self.assertIn("paket=werkstatt", d["registrieren"])
        self.assertEqual(Client().get("/web/preise/rechnen.json", {"paket": "reifen"}).status_code, 400)

    def test_komplett_guenstiger_als_alles_einzeln(self):
        m = {x.schluessel: x for x in Modul.objects.all()}
        einzeln = preise.berechnen(m["handel"], {x: 1 for x in m.values() if x.kategorie == "addon"
                                                  and not x.mengenbasiert}, "monat")["netto"]
        self.assertLess(m["komplett"].preis_monat, einzeln)


class WebseiteTest(TestCase):
    def test_seiten(self):
        c = Client()
        for url in ["/web/", "/web/preise/", "/web/funktionen/", "/web/haendler/", "/web/werkstaetten/", "/web/faq/",
                    "/web/kontakt/", "/web/demo/", "/web/impressum/", "/web/datenschutz/", "/web/agb/", "/web/avv/",
                    "/web/sitemap.xml", "/web/robots.txt"]:
            self.assertEqual(c.get(url).status_code, 200, url)
        for url in ["/web/impressum/", "/web/datenschutz/", "/web/agb/", "/web/avv/"]:
            self.assertContains(c.get(url), "muss rechtlich geprüft werden")
        self.assertContains(c.get("/web/preise/"), "Autivo Komplett")
        self.assertContains(c.get("/web/preise/"), 'data-monat="89.00"')
        self.assertContains(c.get("/web/"), "webseite/teilen.png")
        seite = c.get("/web/haendler/")
        self.assertContains(seite, "digitales Fahrtenbuch")
        self.assertContains(seite, "Steuerberater")
        self.assertContains(c.get("/web/werkstaetten/"), "digitales Fahrtenbuch")
        self.assertEqual(c.get("/web/zeiterfassung/").status_code, 404)
        self.assertContains(c.get("/web/preise/"), "Zeiterfassung &amp; Fahrtenbuch")  # Vorschaubild beim Teilen = Logo  # Punkt statt Komma, sonst rechnet das JS NaN
        self.assertNotIn("Set-Cookie", str(c.get("/web/").cookies.output()))

    def test_webseiten_host(self):
        c = Client()
        with self.settings(ALLOWED_HOSTS=["*"], AUTIVO_WEBSEITE_HOSTS=["autivode.test"], AUTIVO_APP_URL="https://app.autivode.test"):
            self.assertContains(c.get("/", HTTP_HOST="autivode.test"), "https://app.autivode.test/anmelden/")
            self.assertContains(c.get("/preise/", HTTP_HOST="autivode.test"), "Autivo Komplett")
            seite = c.get("/anmelden/", HTTP_HOST="autivode.test")
            self.assertContains(seite, "Kundenbereich")
            self.assertContains(seite, "https://app.autivode.test/anmelden/")
            self.assertContains(seite, "https://app.autivode.test/betreiber/anmelden/")
            self.assertRedirects(c.get("/betreiber/", HTTP_HOST="autivode.test"),
                                 "https://app.autivode.test/betreiber/anmelden/", fetch_redirect_response=False)

    def test_download_seite(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pc").mkdir()
            (Path(tmp) / "pc" / "Autivo_9.9.9_x64-setup.exe").write_bytes(b"x" * 1000)
            with self.settings(AUTIVO_APP_URL="https://app.autivode.test", DOWNLOADS_ROOT=Path(tmp)):
                seite = Client().get("/web/download/")
            self.assertContains(seite, "https://app.autivode.test/downloads/pc/Autivo_9.9.9_x64-setup.exe")
            self.assertContains(seite, "iPhone")

    def test_kaufen_link(self):
        r = Client().get("/web/preise/rechnen.json?paket=komplett&intervall=jahr").json()
        self.assertIn("kaufen=1", r["kaufen"])
        self.assertIn("intervall=jahr", r["kaufen"])
        self.assertContains(Client().get("/registrieren/?kaufen=1&paket=handel"), "Autivo kaufen")

    def test_testbetrieb(self):
        c = Client()
        self.assertNotContains(c.get("/web/"), "w-testbetrieb")
        with self.settings(AUTIVO_TESTBETRIEB=True, DEBUG=False):
            seite = c.get("/web/preise/")
            self.assertContains(seite, "Testbetrieb")
            self.assertContains(seite, 'content="noindex"')
            start = str(int(time.time()))
            with mock.patch("plattform.views_registrierung.time.time", return_value=time.time() + 10),                     mock.patch("kern.passwort.smtp_eingerichtet", return_value=False):
                antwort = c.post("/registrieren/", {"firma": "Probe GmbH", "ansprechpartner": "P", "email": "p@probe.test",
                                                    "paket": "handel", "agb": "on", "t": start})
            self.assertContains(antwort, "Testbetrieb ohne Mailserver")
            self.assertContains(antwort, "/registrieren/bestaetigen/")
        with self.settings(AUTIVO_TESTBETRIEB=False, DEBUG=False),                 mock.patch("plattform.views_registrierung.time.time", return_value=time.time() + 10):
            antwort = c.post("/registrieren/", {"firma": "Probe2 GmbH", "ansprechpartner": "P", "email": "p2@probe.test",
                                                "paket": "handel", "agb": "on", "t": str(int(time.time()) - 10)})
            self.assertNotContains(antwort, "/registrieren/bestaetigen/")

    def test_kontaktformular(self):
        c = Client()
        start = str(int(time.time()))
        with mock.patch("webseite.views.time.time", return_value=time.time() + 10):
            antwort = c.post("/web/kontakt/", {"name": "Hans", "email": "h@x.test", "text": "Hallo", "einwilligung": "on",
                                               "t": start})
        self.assertContains(antwort, "Vielen Dank")
        from plattform.models import Anfrage

        self.assertEqual(Anfrage.objects.get().name, "Hans")
        antwort = c.post("/web/demo/", {"name": "Bot", "email": "b@x.test", "einwilligung": "on", "website": "x",
                                        "t": "0"})
        self.assertNotContains(antwort, "Vielen Dank")

    @override_settings(AUTIVO_WEBSEITE_HOSTS=["autivo.test"], ALLOWED_HOSTS=["autivo.test", "testserver"])
    def test_eigene_domain(self):
        antwort = Client(HTTP_HOST="autivo.test").get("/preise/")
        self.assertContains(antwort, "Ihr Preis")
        self.assertIn("Sitemap:", Client(HTTP_HOST="autivo.test").get("/robots.txt").content.decode())


class BetreiberTest(FirmenTestfall):
    def setUp(self):
        cache.clear()
        self.b = Betreiber.objects.create(benutzername="daniel", passwort=make_password(PW))

    def _anmelden(self):
        c = Client()
        self.assertRedirects(c.post("/betreiber/anmelden/", {"benutzername": "daniel", "passwort": PW}),
                             "/betreiber/anmelden/code/")
        # Erste Anmeldung: 2FA einrichten
        self.assertContains(c.get("/betreiber/anmelden/code/"), "Zwei-Faktor einrichten")
        self.b.refresh_from_db()
        c.post("/betreiber/anmelden/code/", {"code": totp.code_jetzt(self.b.totp_geheim)})
        return c

    def test_ohne_anmeldung_gesperrt(self):
        self.assertRedirects(Client().get("/betreiber/"), "/betreiber/anmelden/")

    def test_normaler_login_reicht_nicht(self):
        c = self.anmelden("chef1")
        self.assertRedirects(c.get("/betreiber/"), "/betreiber/anmelden/")

    def test_ohne_zweiten_faktor_gesperrt(self):
        c = Client()
        c.post("/betreiber/anmelden/", {"benutzername": "daniel", "passwort": PW})
        self.assertRedirects(c.get("/betreiber/"), "/betreiber/anmelden/code/")
        self.assertEqual(c.post("/betreiber/anmelden/code/", {"code": "000000"}).status_code, 200)
        self.assertRedirects(c.get("/betreiber/"), "/betreiber/anmelden/code/")

    def test_uebersicht_und_aktionen(self):
        c = self._anmelden()
        seite = c.get("/betreiber/")
        self.assertContains(seite, "Autohaus Handel GmbH")
        self.assertContains(seite, "MRR")
        m = self.f[1]
        c.post(f"/betreiber/firma/{m.nr}/", {"aktion": "test_verlaengern", "tage": "14"})
        self.assertEqual(Mandant.objects.get(pk=m.pk).status, Mandant.TEST)
        c.post(f"/betreiber/firma/{m.nr}/", {"aktion": "sperren", "grund": "Test"})
        self.assertEqual(Mandant.objects.get(pk=m.pk).status, Mandant.GESPERRT)
        c.post(f"/betreiber/firma/{m.nr}/", {"aktion": "freischalten"})
        self.assertEqual(Mandant.objects.get(pk=m.pk).status, Mandant.AKTIV)
        c.post(f"/betreiber/firma/{m.nr}/", {"aktion": "addon", "modul": "reifen", "menge": "1"})
        self.assertTrue(Mandant.objects.get(pk=m.pk).buchungen.filter(modul__schluessel="reifen").exists())
        # Preise ändern
        mod = Modul.objects.get(schluessel="reifen")
        daten = {f"reifen-{k}": v for k, v in {"name": mod.name, "kurz": mod.kurz, "beschreibung": "", "preis_monat": "19",
                                                "preis_jahr": "190", "abhaengig_von": "", "inklusive_benutzer": "0",
                                                "sortierung": "50", "aktiv": "on"}.items()}
        c.post("/betreiber/module/", daten)
        self.assertEqual(Modul.objects.get(schluessel="reifen").preis_monat, Decimal("19"))
        c.post("/betreiber/gutscheine/", {"code": "messe", "rabatt_prozent": "15", "max_einloesungen": "0", "aktiv": "on"})
        self.assertTrue(Gutschein.objects.filter(code="MESSE").exists())

    def test_support_nur_mit_zustimmung_und_protokoll(self):
        c = self._anmelden()
        m = self.f[0]
        c.post(f"/betreiber/firma/{m.nr}/", {"aktion": "support"})
        self.assertFalse(Ereignis.objects.filter(art="support_zugriff").exists())
        abo.support_erlauben(Mandant.objects.get(pk=m.pk), 1, wer="chef@handel.test")
        antwort = c.post(f"/betreiber/firma/{m.nr}/", {"aktion": "support"})
        self.assertRedirects(antwort, "/", fetch_redirect_response=False)
        self.assertTrue(Ereignis.objects.filter(art="support_zugriff", mandant=m).exists())
        seite = c.get("/kunden/")
        self.assertEqual(seite.status_code, 200)
        # Kunde entzieht die Freigabe -> Support fliegt raus
        abo.support_erlauben(Mandant.objects.get(pk=m.pk), 0)
        self.assertEqual(c.get("/kunden/").status_code, 403)

    def test_neue_firma_von_hand(self):
        c = self._anmelden()
        seite = c.post("/betreiber/firma/neu/", {"name": "Telefon-Kunde", "email": "tk@x.test", "paket": "komplett",
                                                 "aktiv": "on"})
        self.assertContains(seite, "Startpasswort")
        m = Mandant.objects.get(email="tk@x.test")
        self.assertEqual(m.status, Mandant.AKTIV)


class ZweiFaktorTest(FirmenTestfall):
    def test_2fa_fuer_firmenadmin(self):
        cache.clear()
        c = self.anmelden("chef@handel.test")
        self.assertContains(c.get("/zweifaktor/einrichten/"), "QR-Code")
        z = ZweiFaktor.objects.get(mandant_nr=self.f[0].nr)
        c.post("/zweifaktor/einrichten/", {"aktion": "an", "code": totp.code_jetzt(z.geheim)})
        self.assertTrue(ZweiFaktor.objects.get(pk=z.pk).aktiv)
        neu = Client()
        antwort = neu.post("/anmelden/", {"username": "chef@handel.test", "password": PW})
        self.assertRedirects(antwort, "/zweifaktor/", fetch_redirect_response=False)
        self.assertEqual(neu.get("/kunden/").status_code, 302)  # noch nicht angemeldet
        neu.post("/zweifaktor/", {"code": "123456" if totp.code_jetzt(z.geheim) != "123456" else "654321"})
        self.assertEqual(neu.get("/kunden/").status_code, 302)
        neu.post("/zweifaktor/", {"code": totp.code_jetzt(z.geheim)})
        self.assertEqual(neu.get("/kunden/").status_code, 200)


class TechnikTest(FirmenTestfall):
    def test_geraete_token_mit_firmenpraefix(self):
        from django.contrib.auth.models import User

        from kern.geraete import geraet_anlegen, geraet_zu_token

        with mandanten.aktiv(self.f[0]):
            u = User.objects.get(username="chef@handel.test")
            _g, token = geraet_anlegen(u, "Handy")
            self.assertTrue(token.startswith(f"m{self.f[0].nr}.atv_"))
            self.assertIsNotNone(geraet_zu_token(token))
        self.assertIsNone(geraet_zu_token(token))  # in Firma 1 unbekannt
        antwort = Client().get("/api/app/ich/", HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(antwort.json()["benutzer"], "chef@handel.test")  # Token wählt die richtige Firma

    def test_oeffentliche_links_mit_firmenpraefix(self):
        from werkstatt.links import absolut

        with mandanten.aktiv(self.f[1]):
            self.assertIn(f"/f/{self.f[1].kennung}/termin/", absolut("/termin/"))
        self.assertNotIn("/f/", absolut("/termin/"))

    def test_zeitplan_laeuft_fuer_alle_firmen(self):
        from kern.models import Laufprotokoll

        call_command("preise_anwenden", stdout=io.StringIO())
        self.assertTrue(Laufprotokoll.objects.filter(dienst="preise_anwenden").exists())
        for m in self.f:
            with mandanten.aktiv(m):
                self.assertTrue(Laufprotokoll.objects.filter(dienst="preise_anwenden").exists())

    def test_statusseite(self):
        d = Client().get("/status/").json()
        self.assertEqual(d["status"], "ok")

    def test_datensicherung_je_firma(self):
        import tempfile

        with tempfile.TemporaryDirectory() as ordner, self.settings(BACKUP_DIR=Path(ordner)):
            for m in self.f:
                with mandanten.aktiv(m):
                    call_command("backup", stdout=io.StringIO(), nur_diese_firma=True)
            self.assertTrue(list(Path(ordner).glob(f"firma-{self.f[0].nr}/m{self.f[0].nr}-*.sqlite3")))
            self.assertTrue(list(Path(ordner).glob(f"firma-{self.f[1].nr}/m{self.f[1].nr}-*.sqlite3")))

    def test_medien_getrennt(self):
        from django.core.files.base import ContentFile
        from django.core.files.storage import default_storage

        with mandanten.aktiv(self.f[0]):
            name = default_storage.save("test/x.txt", ContentFile(b"A"))
            pfad = Path(default_storage.path(name))
        self.assertIn(f"m{self.f[0].nr}", str(pfad))
        self.assertFalse(default_storage.exists(name))
        pfad.unlink()

