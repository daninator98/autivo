"""Anmeldung: Schutz aller Seiten, Sperre bei Fehlversuchen, Abmelden, feste Zugänge, mobiles Menü."""
import io
import re

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import URLResolver, get_resolver, reverse


def alle_adressen(res=None, prefix=""):
    for p in (res or get_resolver()).url_patterns:
        if isinstance(p, URLResolver):
            yield from alle_adressen(p, prefix + str(p.pattern))
        else:
            url = "/" + re.sub(r"<[^>]+>", "1", prefix + str(p.pattern))
            if "(?P" not in url and "^" not in url:
                yield url


# Bewusst öffentliche Seiten (Online-Terminbuchung für Kunden). Jede neue öffentliche Adresse muss hier
# ausdrücklich eingetragen werden – alles andere muss ohne Anmeldung gesperrt sein.
OEFFENTLICH = {"/termin/", "/termin/v/1/", "/freigabe/1/", "/nachrichten/abmelden/1/",
               # Unterschrift des Kunden (signierter Link, 30 Minuten, nur solange die Anfrage offen ist)
               "/unterschrift/1/",
               # Web-App/Apps: nur Manifest, Service Worker, Offline-Seite und Versionsangabe – keine Daten
               "/manifest.webmanifest", "/sw.js", "/offline/", "/api/app/konfig.json",
               # Installer + Update-Datei des PC-Programms (nur daten/downloads/pc|android, siehe kern/test_app.py)
               "/downloads/1/1",
               # Firmenlogo/Hintergrund für die Anmeldeseite (nur drei feste Bildfelder, CSP ohne Skripte)
               "/design/1/",
               # Fahrer-App: Anmeldung mit Kürzel + PIN (Sperre nach Fehlversuchen, siehe touren/test_fahrer.py)
               "/touren/fahrer/anmelden/",
               # Plattform: Selbst-Registrierung (Spam-Schutz + Ratenbegrenzung, plattform/tests), Statusseite ohne Daten,
               # Stripe-Webhook (nur mit gültiger Signatur, sonst 400), Anmeldung zum Betreiber-Bereich (eigene 2FA)
               "/registrieren/", "/registrieren/bestaetigen/1/", "/status/", "/zahlung/stripe/webhook/",
               "/betreiber/anmelden/"}
# Öffentliche Webseite (Werbeseiten, Preise, Kontaktformular) – enthält keine Firmendaten
OEFFENTLICH_PRAEFIXE = ("/web/",)


class AnmeldungTest(TestCase):
    def setUp(self):
        cache.clear()
        call_command("einrichten", verbosity=0)
        self.user = User.objects.create_user("mitarbeiter", password="Richtig-Passwort-42", is_superuser=True)

    def test_alle_seiten_geschuetzt(self):
        offen = []
        geprueft = 0
        for url in alle_adressen():
            if url in ("/anmelden/",) or url in OEFFENTLICH or url.startswith(OEFFENTLICH_PRAEFIXE):
                continue
            for antwort in (self.client.get(url), self.client.post(url)):
                ziel = antwort.get("Location", "")
                if antwort.status_code == 405 or (antwort.status_code == 302 and "/anmelden/" in ziel):
                    continue  # auch /betreiber/anmelden/: eigener Login des Betreiber-Bereichs
                if antwort.status_code == 401 and url.startswith("/api/app/"):  # App-Schnittstelle: JSON statt Umleitung
                    continue
                if antwort.status_code == 302 and ziel.startswith("/verwaltung/login/"):
                    # leitet seinerseits auf die Hauptanmeldung um
                    self.assertIn("/anmelden/", self.client.get(ziel)["Location"])
                    continue
                offen.append((url, antwort.status_code))
            geprueft += 1
        self.assertGreater(geprueft, 80)
        self.assertEqual(offen, [], f"Ohne Anmeldung erreichbar: {offen}")

    def test_oeffentliche_seiten_ohne_interne_daten(self):
        self.assertEqual(self.client.get("/termin/").status_code, 200)
        self.assertEqual(self.client.get("/termin/v/1/").status_code, 404)  # nur mit gültig signiertem Link
        self.assertEqual(self.client.get("/freigabe/1/").status_code, 404)

    def test_anmelden_und_abmelden(self):
        antwort = self.client.post(reverse("login"), {"username": "mitarbeiter", "password": "Richtig-Passwort-42"})
        self.assertRedirects(antwort, reverse("start"))
        antwort = self.client.post(reverse("logout"), follow=True)
        self.assertContains(antwort, "Sie wurden abgemeldet")
        self.assertRedirects(self.client.get(reverse("start")), "/anmelden/?next=/")

    def test_sperre_nach_fehlversuchen(self):
        for _ in range(5):
            seite = self.client.post(reverse("login"), {"username": "mitarbeiter", "password": "falsch"})
            self.assertContains(seite, "Benutzername oder Passwort ist falsch")
        # Jetzt hilft auch das richtige Passwort nicht mehr
        seite = self.client.post(reverse("login"), {"username": "mitarbeiter", "password": "Richtig-Passwort-42"})
        self.assertContains(seite, "Zu viele Fehlversuche")
        self.assertNotIn("_auth_user_id", self.client.session)
        # Groß-/Kleinschreibung umgeht die Sperre nicht
        seite = self.client.post(reverse("login"), {"username": "MITARBEITER", "password": "Richtig-Passwort-42"})
        self.assertContains(seite, "Zu viele Fehlversuche")

    def test_verwaltungs_anmeldung_leitet_um(self):
        antwort = self.client.get("/verwaltung/login/?next=/verwaltung/")
        self.assertRedirects(antwort, "/anmelden/?next=/verwaltung/", fetch_redirect_response=False)

    def test_mobiles_menue(self):
        self.client.force_login(self.user)
        seite = self.client.get(reverse("start"))
        self.assertContains(seite, 'id="wechsel-knopf"')            # Schnellwechsel statt Menü
        self.assertNotContains(seite, "seitenleiste")
        self.assertContains(seite, 'name="viewport"')
        self.client.logout()
        self.assertContains(self.client.get(reverse("login")), 'name="viewport"')

    def test_feste_zugaenge(self):
        ausgabe = io.StringIO()
        call_command("zugaenge_anlegen", stdout=ausgabe)
        text = ausgabe.getvalue()
        pw = dict(re.findall(r"Benutzername: (\S+)\n\s+Passwort:\s+(\S+)", text))
        admin, test = User.objects.get(username="daniel.winkler"), User.objects.get(username="moritz.muster")
        self.assertTrue(admin.is_superuser and admin.check_password(pw["daniel.winkler"]))
        self.assertEqual((test.first_name, test.last_name), ("Moritz", "Muster"))
        self.assertTrue(test.is_superuser and test.is_staff)  # ATW Handel: volle Rechte
        self.assertEqual(set(test.groups.values_list("name", flat=True)), {"Chef"})
        self.assertRegex(pw["moritz.muster"], r"^[A-Za-z2-9]{5}(-[A-Za-z2-9]{5}){3}$")
        # Erneuter Aufruf ändert keine Passwörter
        call_command("zugaenge_anlegen", stdout=io.StringIO())
        self.assertTrue(User.objects.get(username="moritz.muster").check_password(pw["moritz.muster"]))
        # ATW Handel: volle Rechte inkl. Verwaltung
        self.client.force_login(test)
        self.assertEqual(self.client.get(reverse("kasse:kasse")).status_code, 200)
        self.assertEqual(self.client.get(reverse("belege:liste")).status_code, 200)
        self.assertEqual(self.client.get(reverse("firma")).status_code, 200)
