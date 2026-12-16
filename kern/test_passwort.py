"""Erstanmeldung mit Startpasswort: Anlegen, Pflicht zur Änderung (serverseitig), Regeln, Zurücksetzen, Ablauf, Sperre."""
import re
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Firma, Protokoll, Zugang
from .passwort import ZEICHEN, erzeuge_startpasswort

GUT = "Grüner Tee am Morgen!"


class Basis(TestCase):
    def setUp(self):
        cache.clear()
        call_command("einrichten", verbosity=0)
        self.admin = User.objects.create_superuser("admin.chef", password="Sehr-Sicheres-Admin-PW-7")
        self.client.force_login(self.admin)

    def anlegen(self, **extra):
        daten = {"username": "max.muster", "first_name": "Max", "last_name": "Muster", "email": "max@example.com",
                 "rollen": ["Theke"], **extra}
        r = self.client.post(reverse("benutzer_neu"), daten)
        self.assertEqual(r.status_code, 200, r.content[:500])
        pw = re.search(r'id="startpasswort">([^<]+)<', r.content.decode()).group(1)
        return User.objects.get(username=daten["username"]), pw, r

    def anmelden(self, client, name, pw):
        return client.post(reverse("login"), {"username": name, "password": pw})


class AnlegenTest(Basis):
    def test_anlegen_zeigt_startpasswort_einmal(self):
        u, pw, r = self.anlegen()
        self.assertIn("no-store", r["Cache-Control"])
        self.assertRegex(pw, r"^[%s]{3}(-[%s]{3}){3}$" % (ZEICHEN, ZEICHEN))
        self.assertTrue(u.check_password(pw))
        self.assertTrue(u.password.startswith("argon2"))                     # sicherer Hash
        self.assertEqual(list(u.groups.values_list("name", flat=True)), ["Theke"])
        z = u.zugang
        self.assertTrue(z.muss_aendern)
        self.assertEqual((z.angelegt_von, z.status), (self.admin, Zugang.OFFEN))
        self.assertAlmostEqual((z.start_gueltig_bis - timezone.now()).days, 6, delta=1)
        # Danach nirgends mehr sichtbar: Liste, Detail, Protokoll
        for url in (reverse("benutzer_liste"), reverse("benutzer_detail", args=[u.pk])):
            seite = self.client.get(url)
            self.assertNotContains(seite, pw)
            self.assertContains(seite, "Startpasswort offen")
        for p in Protokoll.objects.all():
            self.assertNotIn(pw, str(p.aenderungen) + p.objekt_text)

    def test_eigenes_startpasswort_und_regeln(self):
        r = self.client.post(reverse("benutzer_neu"), {"username": "eva", "startpasswort": "Passwort123"})
        self.assertContains(r, "zu einfach")
        self.assertFalse(User.objects.filter(username="eva").exists())
        u, pw, _ = self.anlegen(username="eva", startpasswort="Kaffee-Mühle-Nord-17")
        self.assertEqual(pw, "Kaffee-Mühle-Nord-17")
        r = self.client.post(reverse("benutzer_neu"), {"username": "EVA"})
        self.assertContains(r, "gibt es schon")

    def test_gueltigkeit_einstellbar(self):
        self.client.post(reverse("benutzer_einstellungen"), {"startpasswort_tage": "2", "anmeldesperre_minuten": "30"})
        self.assertEqual((Firma.laden().startpasswort_tage, Firma.laden().anmeldesperre_minuten), (2, 30))
        u, _, _ = self.anlegen()
        self.assertLess(u.zugang.start_gueltig_bis, timezone.now() + timedelta(days=2, minutes=1))
        self.client.post(reverse("benutzer_einstellungen"), {"startpasswort_tage": "0", "anmeldesperre_minuten": "30"})
        self.assertEqual(Firma.laden().startpasswort_tage, 2)               # 0 Tage abgelehnt

    def test_mail_nur_mit_smtp(self):
        _, pw, r = self.anlegen(mail_senden="on")
        self.assertContains(r, "Kein Mailserver (SMTP) eingerichtet")
        self.assertEqual(len(mail.outbox), 0)
        with mock.patch("kern.views_benutzer.smtp_eingerichtet", return_value=True):
            u, pw, r = self.anlegen(username="lisa", email="lisa@example.com", mail_senden="on")
        self.assertContains(r, "per E-Mail an lisa@example.com gesendet")
        self.assertEqual(mail.outbox[0].to, ["lisa@example.com"])
        self.assertIn(pw, mail.outbox[0].body)
        self.assertIn("/anmelden/", mail.outbox[0].body)
        r = self.client.post(reverse("benutzer_neu"), {"username": "ohne", "mail_senden": "on"})
        self.assertContains(r, "bitte eine E-Mail-Adresse angeben")

    def test_nur_chef(self):
        theke = User.objects.create_user("theke1", password="x")
        theke.groups.add(Group.objects.get(name="Theke"))
        self.client.force_login(theke)
        for url in (reverse("benutzer_liste"), reverse("benutzer_neu")):
            self.assertRedirects(self.client.get(url), reverse("start"), fetch_redirect_response=False)


class ErstanmeldungTest(Basis):
    def test_kompletter_ablauf(self):
        u, pw, _ = self.anlegen()
        c = Client()
        r = self.anmelden(c, "max.muster", pw)
        self.assertEqual(r.status_code, 302)
        u.zugang.refresh_from_db()
        self.assertIsNotNone(u.zugang.erste_anmeldung)
        # Jede Seite führt zwingend zum Passwort, API-Aufrufe sind gesperrt
        for url in (reverse("start"), "/belege/", "/kasse/", reverse("benutzer_liste"), "/verwaltung/"):
            self.assertRedirects(c.get(url), reverse("passwort_festlegen"), fetch_redirect_response=False)
        r = c.get(reverse("belege:platz_kundensuche") + "?q=a")
        self.assertEqual((r.status_code, r.json()["passwort_aendern"]), (403, True))
        r = c.post("/belege/platz/1/zeile/", {"code": "X"}, content_type="application/json")
        self.assertEqual(r.status_code, 403)
        self.assertRedirects(c.post("/kunden/neu/", {"name": "Hack"}), reverse("passwort_festlegen"),
                             fetch_redirect_response=False)
        seite = c.get(reverse("passwort_festlegen"))
        self.assertContains(seite, "Eigenes Passwort festlegen")
        self.assertContains(seite, "Startpasswort")
        self.assertContains(seite, "data-pw-auge")

        # Schwache Passwörter werden abgelehnt
        def versuch(neu1, neu2=None, aktuell=pw):
            return c.post(reverse("passwort_festlegen"), {"aktuelles": aktuell, "neu1": neu1, "neu2": neu2 or neu1})
        for schwach, meldung in [("kurz1!", "zu kurz"), ("Passwort123", "zu einfach"), ("12345678910", "nur Ziffern"),
                                 ("Autivo2026", "zu einfach"), ("Max.Muster-2026!", "Benutzernamen"), (pw, "unterscheiden")]:
            with self.subTest(schwach=schwach):
                self.assertContains(versuch(schwach), meldung)
        self.assertContains(versuch(GUT, GUT + "x"), "stimmen nicht überein")
        self.assertContains(versuch(GUT, aktuell="falsch"), "aktuelle Passwort stimmt nicht")
        u.zugang.refresh_from_db()
        self.assertTrue(u.zugang.muss_aendern)

        # Zweite Sitzung desselben Benutzers wird beim Ändern abgemeldet
        c2 = Client()
        self.anmelden(c2, "max.muster", pw)
        r = versuch(GUT)
        self.assertRedirects(r, reverse("start"), fetch_redirect_response=False)
        self.assertContains(c.get(reverse("start"), follow=True), "Passwort erfolgreich geändert")
        u.refresh_from_db()
        u.zugang.refresh_from_db()
        self.assertFalse(u.zugang.muss_aendern)
        self.assertIsNone(u.zugang.start_gueltig_bis)
        self.assertIsNotNone(u.zugang.geaendert_am)
        self.assertTrue(u.check_password(GUT))
        self.assertTrue(u.password.startswith("argon2"))
        self.assertEqual(c.get("/belege/").status_code, 200)                 # normal arbeiten
        self.assertIn("/anmelden/", c2.get("/belege/")["Location"])          # andere Sitzung beendet
        self.assertEqual(self.anmelden(Client(), "max.muster", pw).status_code, 200)  # Startpasswort ungültig
        ereignisse = list(Protokoll.objects.filter(modell="Zugang", objekt_id=str(u.pk)).values_list("aktion", flat=True))
        self.assertEqual(sorted(ereignisse), sorted(["angelegt", "erste Anmeldung", "Passwort geändert"]))

        # Admin setzt zurück → Ablauf von vorn, alte Sitzung endet
        r = self.client.post(reverse("benutzer_zuruecksetzen", args=[u.pk]))
        pw2 = re.search(r'id="startpasswort">([^<]+)<', r.content.decode()).group(1)
        self.assertNotEqual(pw2, pw)
        u.zugang.refresh_from_db()
        self.assertTrue(u.zugang.muss_aendern)
        self.assertEqual(u.zugang.zurueckgesetzt_von, self.admin)
        self.assertIn("/anmelden/", c.get("/belege/")["Location"])
        self.assertEqual(self.anmelden(Client(), "max.muster", GUT).status_code, 200)   # altes Passwort ungültig
        c3 = Client()
        self.anmelden(c3, "max.muster", pw2)
        self.assertRedirects(c3.get("/belege/"), reverse("passwort_festlegen"), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("benutzer_detail", args=[u.pk])), "zurückgesetzt")

    def test_abgelaufenes_startpasswort(self):
        u, pw, _ = self.anlegen()
        c = Client()
        self.anmelden(c, "max.muster", pw)                                  # angemeldet, aber nicht geändert
        Zugang.objects.filter(benutzer=u).update(start_gueltig_bis=timezone.now() - timedelta(minutes=1))
        r = c.get("/belege/", follow=True)
        self.assertContains(r, "Startpasswort ist abgelaufen")
        self.assertNotIn("_auth_user_id", c.session)
        r = self.anmelden(Client(), "max.muster", pw)
        self.assertContains(r, "Startpasswort ist abgelaufen")
        self.assertContains(self.client.get(reverse("benutzer_liste")), "Startpasswort abgelaufen")

    def test_benutzerwechsel_mit_offenem_startpasswort(self):
        """Wer als neuer Benutzer hängt (Startpasswort offen), kommt über /anmelden/ wieder zum Anmeldeformular."""
        self.anlegen()
        _, pw, _ = self.anlegen(username="neu.zwei", first_name="", last_name="", email="")
        c = Client()
        self.anmelden(c, "neu.zwei", pw)
        self.assertRedirects(c.get("/belege/"), reverse("passwort_festlegen"), fetch_redirect_response=False)
        seite = c.get(reverse("passwort_festlegen"))
        self.assertContains(seite, "Angemeldet als <strong>neu.zwei</strong>")
        self.assertContains(seite, "anderen Benutzer anmelden")
        r = c.get(reverse("login"))
        self.assertEqual(r.status_code, 200)                                 # keine Weiterleitung mehr
        self.assertContains(r, 'name="password"')
        self.anmelden(c, "admin.chef", "Sehr-Sicheres-Admin-PW-7")          # anderer Benutzer ersetzt die Sitzung
        self.assertEqual(c.get("/belege/").status_code, 200)
        self.assertEqual(str(c.session["_auth_user_id"]), str(self.admin.pk))
        # normale Benutzer werden von /anmelden/ weiterhin direkt weitergeleitet
        self.assertEqual(c.get(reverse("login")).status_code, 302)

    def test_bestehende_benutzer_nicht_gezwungen(self):
        alt = User.objects.create_user("bestand", password="Alt-Passwort-Bleibt-9", is_superuser=True)
        c = Client()
        self.anmelden(c, "bestand", "Alt-Passwort-Bleibt-9")
        self.assertEqual(c.get("/belege/").status_code, 200)
        self.assertContains(c.get(reverse("passwort_festlegen")), "Passwort ändern")   # freiwillig möglich
        self.assertFalse(Zugang.objects.filter(benutzer=alt).exists())

    def test_alter_hash_wird_beim_anmelden_umgestellt(self):
        alt = User.objects.create_user("pbkdf", is_superuser=True)
        from django.contrib.auth.hashers import make_password

        alt.password = make_password("Alt-Passwort-Bleibt-9", hasher="pbkdf2_sha256")
        alt.save()
        self.anmelden(Client(), "pbkdf", "Alt-Passwort-Bleibt-9")
        alt.refresh_from_db()
        self.assertTrue(alt.password.startswith("argon2"))

    def test_steuerberater_darf_passwort_festlegen(self):
        u, pw, _ = self.anlegen(username="stb.kanzlei", rollen=["Steuerberater"], first_name="", last_name="")
        c = Client()
        self.anmelden(c, "stb.kanzlei", pw)
        r = c.post(reverse("passwort_festlegen"), {"aktuelles": pw, "neu1": GUT, "neu2": GUT})
        self.assertRedirects(r, reverse("start"), fetch_redirect_response=False)
        u.zugang.refresh_from_db()
        self.assertFalse(u.zugang.muss_aendern)

    def test_zuruecksetzen_grenzen(self):
        self.assertContains(self.client.post(reverse("benutzer_zuruecksetzen", args=[self.admin.pk]), follow=True),
                            "unter „Passwort ändern“")
        chef = User.objects.create_user("chef2", password="x")
        chef.groups.add(Group.objects.get(name="Chef"))
        self.client.force_login(chef)
        alt_hash = self.admin.password
        self.client.post(reverse("benutzer_zuruecksetzen", args=[self.admin.pk]))
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.password, alt_hash)                      # Admin nur durch Admin


class SperreTest(Basis):
    def test_fuenf_fehlversuche_sperren_einstellbar(self):
        Firma.objects.update(anmeldesperre_minuten=30)
        u, pw, _ = self.anlegen()
        c = Client()
        for _ in range(5):
            self.assertContains(self.anmelden(c, "max.muster", "falsch"), "Benutzername oder Passwort ist falsch")
        r = self.anmelden(c, "max.muster", pw)
        self.assertContains(r, "in 30 Minuten erneut")
        self.assertNotIn("_auth_user_id", c.session)
        cache.clear()                                                        # Sperre vorbei
        self.assertEqual(self.anmelden(c, "max.muster", pw).status_code, 302)


class ValidatorTest(TestCase):
    def test_regeln(self):
        u = User(username="moritz.muster", first_name="Moritz", last_name="Muster")
        for schlecht in ["Passwort123", "P@ssw0rt2026", "Autivo2026", "12345678910", "aaaaaaaaaaaa", "Moritz-ist-toll-1",
                         "Muster!Muster!", "kurz"]:
            with self.subTest(schlecht=schlecht), self.assertRaises(ValidationError):
                validate_password(schlecht, u)
        for gut in [GUT, "Kp7-mXq-3Rt-a9W", "Mein Fahrrad ist blau 7"]:
            validate_password(gut, u)

    def test_startpasswort_lesbar(self):
        for _ in range(30):
            pw = erzeuge_startpasswort()
            self.assertEqual(len(pw.replace("-", "")), 12)
            self.assertFalse(set(pw) & set("0O1lI"))
