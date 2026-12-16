"""Startseite (nur App-Icons, kundensicher) und Dashboard (Zahlen & Listen, Kundenansicht, Anpassen)."""
import json
import re
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel
from belege import logik as beleg_logik
from belege.models import Beleg
from einkauf.models import Annahme
from kunden.models import Kunde

from .models import Benutzereinstellung, Firma


def benutzer(name, *rollen):
    u = User.objects.create_user(name, password="x")
    for r in rollen:
        u.groups.add(Group.objects.get(name=r))
    return u


class Basis(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.chef = User.objects.create_user("chef", password="x", is_superuser=True, first_name="Jonas")
        self.kunde = Kunde.objects.create(name="Zacharias Geheimkunde", ort="Ort")
        artikel = Artikel.objects.create(artikelnummer="OF-1", bezeichnung="Ölfilter", hersteller="Mann", vk_netto=D("1234.56"))
        re_ = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(re_, artikel)
        self.rechnung = beleg_logik.abschliessen(re_, self.chef)
        self.entwurf = Beleg.objects.create(typ=Beleg.ANGEBOT, kunde=self.kunde)

    def icons(self, antwort):
        """Icons der obersten Ebene der Startseite (ohne Ordnerinhalt und Schnellwechsel)."""
        raster = antwort.content.decode().split('id="start-icons"', 1)[1].split("</nav>", 1)[0]
        return re.findall(r'data-app="([a-z_]+)"', raster)


class StartseiteTest(Basis):
    def test_keine_sensiblen_daten_im_quelltext(self):
        self.client.force_login(self.chef)
        html = self.client.get(reverse("start")).content.decode()
        self.assertIn('class="start-icon"', html)
        self.assertIn("Jonas", html)                                       # schlichte Begrüßung
        for geheim in ["Zacharias", "Geheimkunde", "1.469", "1.234", "€", "Entwurf", "vorgangsleiste",
                       reverse("belege:detail", args=[self.entwurf.pk]), "Umsatz heute", "kennzahl"]:
            self.assertNotIn(geheim, html, geheim)

    def test_vorgangsleiste_nur_auf_anderen_seiten(self):
        self.client.force_login(self.chef)
        self.assertNotContains(self.client.get(reverse("start")), 'class="vorgangsleiste"')
        self.assertContains(self.client.get(reverse("belege:liste")), 'class="vorgangsleiste"')

    def test_icons_nach_rolle(self):
        self.client.force_login(self.chef)
        chef = self.icons(self.client.get(reverse("start")))
        self.assertEqual(chef[0], "dashboard")
        self.assertContains(self.client.get(reverse("start")), 'data-name="Auswertungen"')   # Ordner der Chef-Vorlage
        self.client.force_login(benutzer("mech", "Werkstatt"))
        mech = self.icons(self.client.get(reverse("start")))
        self.assertIn("werkstatt", mech)
        self.assertNotIn("auswertungen", mech)
        self.assertNotIn("kasse", mech)
        self.client.force_login(benutzer("fahrer", "Fahrer"))
        # Reiner Fahrer hat keine Startseite – nur die Fahrer-App (touren/middleware.py)
        self.assertRedirects(self.client.get(reverse("start")), reverse("touren:fahrer"), fetch_redirect_response=False)

    def test_strg_ziffern_und_logo(self):
        self.client.force_login(self.chef)
        html = self.client.get(reverse("start")).content.decode()
        raster = html.split('id="start-icons"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(raster.count('aria-keyshortcuts="Control+'), 9)
        self.assertIn('class="appkopf-home" href="/"', html)
        self.assertIn("js/start.js", html)

    def test_badge_nur_zahl_und_abschaltbar(self):
        Annahme.objects.create(lieferschein_nr="LS-1")
        self.client.force_login(self.chef)
        html = self.client.get(reverse("start")).content.decode()
        self.client.post(reverse("start_layout"), json.dumps({"layout": {"elemente": [{"t": "app", "k": "wareneingang"}]}}),
                         content_type="application/json")
        html = self.client.get(reverse("start")).content.decode()
        self.assertRegex(html, r'data-app="wareneingang"[\s\S]*?<span class="start-badge" aria-label="1 offen">1</span>')
        f = Firma.laden()
        f.start_badges = False
        f.save()
        self.assertNotContains(self.client.get(reverse("start")), "start-badge")

    def test_reihenfolge_speichern_und_standard(self):
        self.client.force_login(self.chef)
        url = reverse("start_reihenfolge")
        r = self.client.post(url, json.dumps({"reihenfolge": ["kunden", "gibtsnicht", "kasse"]}), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        icons = self.icons(self.client.get(reverse("start")))
        self.assertEqual(icons, ["kunden", "kasse", "alle_apps", "einstellungen"])   # alter Stand: nur die gemerkten + immer da
        self.assertNotIn("gibtsnicht", icons)
        self.client.post(url, json.dumps({"standard": True}), content_type="application/json")
        self.assertEqual(self.icons(self.client.get(reverse("start")))[0], "dashboard")
        self.assertEqual(Benutzereinstellung.fuer(self.chef).start_reihenfolge, [])

    def test_reihenfolge_ungueltig(self):
        self.client.force_login(self.chef)
        url = reverse("start_reihenfolge")
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, "kein json", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post(url, json.dumps({"reihenfolge": [1, 2]}), content_type="application/json").status_code, 400)

    def test_steuerberater(self):
        self.client.force_login(benutzer("stb", "Steuerberater"))
        r = self.client.get(reverse("start"))
        self.assertNotContains(r, "start-anordnen")
        self.assertNotIn("dashboard", self.icons(r))
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("start"), fetch_redirect_response=False)


class DashboardTest(Basis):
    def test_zeigt_bisherige_daten(self):
        self.client.force_login(self.chef)
        r = self.client.get(reverse("dashboard"))
        for text in ["Umsatz &amp; Rohertrag", "Offene Posten", "Offene Entwürfe", "Heute in der Werkstatt",
                     "Zacharias Geheimkunde", "1.234,56 €", "Rohertrag", "Bestand 0", "Zuletzt abgeschlossen",
                     reverse("belege:offene_posten"), reverse("belege:detail", args=[self.entwurf.pk])]:
            self.assertContains(r, text)
        self.assertContains(r, 'data-href="%s"' % reverse("belege:offene_posten"))   # Kachel führt zur Liste

    def test_kundenansicht_verdeckt_betraege_und_namen(self):
        Benutzereinstellung.objects.update_or_create(benutzer=self.chef, defaults={"kundenansicht": True})
        self.client.force_login(self.chef)
        html = self.client.get(reverse("dashboard")).content.decode()
        self.assertIn("•••", html)
        for geheim in ["Zacharias", "1.234,56", "1.469", "· Rohertrag"]:
            self.assertNotIn(geheim, html, geheim)

    def test_rolle_einstellbar(self):
        theke = benutzer("theke", "Theke")
        self.client.force_login(theke)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        f = Firma.laden()
        f.dashboard_rollen = "Büro"
        f.save()
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("start"), fetch_redirect_response=False)
        self.assertNotIn("dashboard", self.icons(self.client.get(reverse("start"))))
        self.client.force_login(self.chef)                                   # Chef immer
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_einstellungen_formular(self):
        self.client.force_login(self.chef)
        self.client.post(reverse("benutzer_einstellungen"), {
            "startpasswort_tage": 7, "anmeldesperre_minuten": 15, "dashboard_rollen": ["Theke", "Büro"]})
        f = Firma.laden()
        self.assertEqual(f.dashboard_rollen, "Theke,Büro")
        self.assertFalse(f.start_badges)

    def test_kacheln_ausblenden_und_verschieben(self):
        self.client.force_login(self.chef)
        url = reverse("dashboard_anpassen")
        self.client.post(url, json.dumps({"reihenfolge": ["letzte", "op"], "aus": ["umsatz", "quatsch"]}),
                         content_type="application/json")
        e = Benutzereinstellung.fuer(self.chef)
        self.assertEqual(e.dashboard_aus, ["umsatz"])
        html = self.client.get(reverse("dashboard")).content.decode()
        kacheln = re.findall(r'data-kachel="([a-z]+)"', html)
        self.assertEqual(kacheln[:2], ["letzte", "op"])
        self.assertNotIn("Diese Woche", html)                              # ausgeblendet: keine Daten gerendert
        self.client.post(url, json.dumps({"standard": True}), content_type="application/json")
        self.assertContains(self.client.get(reverse("dashboard")), "Diese Woche")
