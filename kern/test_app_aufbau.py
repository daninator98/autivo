"""Neuer App-Aufbau: Katalog vollständig, Rechte = Icons, Kopfzeile ohne Seitenleiste, Startseite bearbeiten,
Rollenvorlagen, Schnellsuche, Firmen-Design (Uploads, Kontrast), Einstellungen, Über Autivo, letzter Admin."""
import json
import re
import tempfile

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from artikel.models import Artikel
from kunden.models import Fahrzeug, Kunde

from . import design as dz
from . import startlayout
from .menue import APPS, KATALOG, apps_fuer, darf_app
from .models import Benutzereinstellung, Design, Rollenvorgabe, kundenansicht_aktiv
from .rollen import AZUBI, CHEF, STEUERBERATER


def benutzer(name, *rollen, **kw):
    u = User.objects.create_user(name, password="x", **kw)
    for r in rollen:
        u.groups.add(Group.objects.get(name=r))
    return u


def start_icons(antwort):
    """Schlüssel der Icons auf der obersten Ebene der Startseite (ohne Ordnerinhalte und Schnellwechsel)."""
    html = antwort.content.decode()
    raster = html.split('id="start-icons"', 1)[1].split("</nav>", 1)[0]
    return re.findall(r'data-app="([a-z_]+)"', raster)


def alle_urlnamen():
    namen = []

    def gehe(muster, ns=""):
        for m in muster:
            if isinstance(m, URLResolver):
                gehe(m.url_patterns, f"{ns}{m.namespace}:" if m.namespace else ns)
            elif isinstance(m, URLPattern) and m.name:
                namen.append((ns + m.name, m))
    gehe(get_resolver().url_patterns)
    return namen


# Seiten mit @rolle, die bewusst KEINE eigene App sind (Unterseiten, Aktionen, Detailansichten …)
KEINE_APP = re.compile(
    r"(detail|bearbeiten|neu|loeschen|druck|pdf|csv|export|zip|xml|json|datei|bild|etikett_|_pos|position|zeile|abschliessen"
    r"|storno|buchen|scan|suche_|api|zelle|tab|kunde_|abholen|zuordnen|zustellen|stopp|bestaetigen|annehmen|ablehnen|senden"
    r"|mahnung|zahlung|weiter|vorschau|status|speichern|einlagern|auslagern|umlagern|starten|ende|pickliste|uebernehmen|kopieren"
    r"|aendern|freigabe|ausfuehren|lauf|aus_|_aus|verschieben|hinzufuegen|entfernen|wechseln|anlegen|lieferant_|preisliste_|import_"
    r"|rueckgabe|retoure_|reklamation_|position|vergleich|historie|plan|tag|woche|kalender|slot|leistung|platz_|plaetze_|bon$|bon_"
    r"|kasse_|geld_|abschluss_|gutschein_|verteilen|benachrichtigung_|nachricht_|vorlage|einstellungen_|text|serie|aufgabe|teile"
    r"|bezug|set|staffel|marke_|bild|ki_|foto|fahrzeug|einwilligung|mandat|lauf_|ankuendigung|ruecklast|bank|reifen_|termin_"
    r"|auftrag|tour_|fahrt|kommission|nachweis|annahme_|wareneingang_|bestellung_|rechnung_|eingang|automatik_|vorschlag_)")


# Bewusst ohne eigenes Icon: Einstellungs-Unterseiten (über die App „Einstellungen“) und Schritte innerhalb einer App
EINSTELLUNGS_UND_UNTERSEITEN = {
    "rechte", "system", "benutzer_einstellungen", "startvorlagen",            # Einstellungen › Benutzer & Rechte / System
    "kasse:waehlen", "kasse:bezahlen", "kasse:abbrechen", "kasse:geld", "kasse:abschluss",   # Schritte der Kasse / Kassenbuch
    "einkauf:in_bestellung", "touren:touren", "sepa:ueberweisungen",
    "kisten:etiketten", "kisten:packen", "kisten:leergut", "touren:fahrer_leergut",
    "shop:allgemein", "shop:recht", "shop:domain", "shop:bestellungen", "shop:anfragen",   # Kisten: Unterseiten der App
    "touren:fahrer_stammdaten", "touren:fahrten_monat", "touren:fahrer_zeiten", "touren:fahrer_feierabend",
    "touren:fahrer_pin", "touren:fahrer_zeit", "touren:fahrer_navi", "touren:fahrer_navi_route", "touren:fahrer_spur",
    # Plattform: Einstellungen › Abo & Module mit Unterseiten, Einrichtungsassistent
    "plattform:abo", "plattform:intervall", "plattform:gutschein", "plattform:zahlung", "plattform:zahlung_simulation",
    "plattform:kuendigen", "plattform:kuendigung_zurueck", "plattform:support", "plattform:rechnung", "plattform:export",
    "plattform:addon_buchen", "plattform:addon_kuendigen", "plattform:einrichtung",
    "mitarbeiter:stempeln", "mitarbeiter:monat", "mitarbeiter:tagesbericht", "mitarbeiter:paket", "mitarbeiter:strecke",  # App Mitarbeiter  # Fahrer & Fahrten                                 # Einkauf › Bestellungen, Touren › Planung
}


class KatalogTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)

    def test_alle_katalog_urls_aufloesbar_und_eindeutig(self):
        self.assertEqual(len(KATALOG), len(APPS), "Schlüssel doppelt")
        for app in APPS:
            reverse(app[4])

    def test_jede_hauptseite_mit_rolle_ist_eine_app(self):
        """Neue Seite mit @rolle(...) ohne Parameter? Dann gehört sie in kern/menue.py (oder ist eine Unterseite)."""
        im_katalog = {a[4] for a in APPS} | EINSTELLUNGS_UND_UNTERSEITEN
        fehlt = []
        for name, muster in alle_urlnamen():
            if name in im_katalog or muster.pattern.converters or KEINE_APP.search(name.split(":")[-1]):
                continue
            if getattr(muster.callback, "autivo_rollen", None) is not None:
                fehlt.append(name)
        self.assertEqual(fehlt, [], f"Seiten ohne App im Katalog: {fehlt}")

    def test_recht_entzogen_icon_weg_und_link_gesperrt(self):
        mech = benutzer("mech", "Werkstatt")
        self.client.force_login(mech)
        sichtbar = {a["schluessel"] for a in apps_fuer(mech)}
        self.assertIn("werkstatt", sichtbar)
        self.assertNotIn("kasse", sichtbar)
        self.assertNotIn("auswertungen", sichtbar)
        # direkter Link auf eine nicht erlaubte App: gesperrt
        r = self.client.get(reverse("auswertung:start"))
        self.assertNotEqual(r.status_code, 200)
        # jede sichtbare App öffnet, jede unsichtbare mit Rollenschutz nicht
        for app in APPS:
            if app[0] in ("dashboard",):
                continue
            r = self.client.get(reverse(app[4]))
            if darf_app(mech, app):
                self.assertIn(r.status_code, (200, 302), app[0])
                if r.status_code == 302:
                    self.assertNotIn("/anmelden/", r["Location"], app[0])
            elif getattr(r, "status_code", 0) == 200:
                self.fail(f"{app[0]} ist ohne Recht erreichbar")

    def test_chef_erreicht_jede_app(self):
        chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(chef)
        for app in APPS:
            r = self.client.get(reverse(app[4]))
            self.assertIn(r.status_code, (200, 302), app[0])

    def test_rollen_theke_werkstatt_chef_azubi(self):
        theke, werk, azubi = benutzer("t", "Theke"), benutzer("w", "Werkstatt"), benutzer("a", AZUBI)
        chef = benutzer("c", CHEF)
        k = lambda u: {a["schluessel"] for a in apps_fuer(u)}  # noqa: E731
        self.assertTrue({"kasse", "belegerfassung", "kunden"} <= k(theke))
        self.assertTrue({"werkstatt", "termine", "reifenlager"} <= k(werk))
        self.assertNotIn("kasse", k(werk))
        self.assertTrue({"wareneingang", "inventur", "artikel"} <= k(azubi))
        self.assertNotIn("kasse", k(azubi))
        self.assertNotIn("rohertrag", k(azubi))
        self.assertEqual(k(chef), set(KATALOG) - ({"dashboard"} - k(chef)))
        # Azubi sieht EK/Marge standardmäßig nicht -> Kundenansicht dauerhaft an
        self.assertTrue(kundenansicht_aktiv(azubi))
        self.assertFalse(kundenansicht_aktiv(User.objects.get(pk=theke.pk)))


class RahmenTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.chef = User.objects.create_superuser("chef", password="x", first_name="Daniel")
        self.client.force_login(self.chef)

    def test_keine_seitenleiste_mehr_ueberall_kopfzeile(self):
        for url in [reverse("start"), reverse("belege:liste"), reverse("belege:platz"), reverse("kunden:liste"), reverse("einstellungen")]:
            html = self.client.get(url).content.decode()
            self.assertNotIn("seitenleiste", html, url)
            self.assertIn('class="appkopf"', html, url)
            self.assertIn('id="wechsel"', html, url)          # Schnellwechsel
            self.assertIn('id="palette"', html, url)          # Strg+K
            self.assertIn("js/rahmen.js", html, url)
            self.assertIn(">Autivo</a>", html, url)           # Marke immer sichtbar

    def test_titel_und_aktuelle_app_fuer_tabs(self):
        r = self.client.get(reverse("kunden:liste"))
        self.assertContains(r, 'data-app="kunden" data-titel="Kunden"')
        self.assertRegex(r.content.decode(), r"<title>[^<]*– Autivo</title>")

    def test_schnellsuche_json(self):
        k = Kunde.objects.create(name="Erika Mustermann", ort="Potsdam")
        Fahrzeug.objects.create(kunde=k, kennzeichen="P-AB 123")
        Artikel.objects.create(artikelnummer="BB-77", bezeichnung="Bremsbelag", ean="4001234567890")
        d = self.client.get(reverse("schnellsuche"), {"q": "Mustermann"}).json()
        self.assertEqual(d["gruppen"][0]["titel"], "Kunden")
        d = self.client.get(reverse("schnellsuche"), {"q": "PAB123"}).json()
        self.assertIn("Fahrzeuge", [g["titel"] for g in d["gruppen"]])
        d = self.client.get(reverse("schnellsuche"), {"q": "4001234567890"}).json()
        self.assertEqual(d["gruppen"][0]["eintraege"][0]["titel"], "BB-77 · Bremsbelag")
        self.assertEqual(self.client.get(reverse("schnellsuche"), {"q": "x"}).json()["gruppen"], [])

    def test_schnellsuche_respektiert_rechte(self):
        Kunde.objects.create(name="Erika Mustermann")
        self.client.force_login(benutzer("w", "Werkstatt"))
        self.assertEqual(self.client.get(reverse("schnellsuche"), {"q": "Mustermann"}).json()["gruppen"], [])

    def test_thema_hell_dunkel(self):
        self.client.post(reverse("thema"), {"thema": "dunkel", "weiter": "/kunden/"})
        self.assertEqual(Benutzereinstellung.fuer(self.chef).thema, "dunkel")
        self.assertContains(self.client.get(reverse("start")), 'data-thema="dunkel"')
        r = self.client.post(reverse("thema"), {"thema": "hell", "weiter": "https://boese.example/"})
        self.assertEqual(r["Location"], "/")

    def test_alle_apps(self):
        r = self.client.get(reverse("alle_apps"))
        for g in ["Verkauf", "Lager &amp; Einkauf", "Werkstatt", "Finanzen", "Übersicht", "Verwaltung"]:
            self.assertContains(r, g)


class StartseiteBearbeitenTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.theke = benutzer("theke", "Theke", first_name="Tina")
        self.client.force_login(self.theke)

    def speichern(self, layout):
        return self.client.post(reverse("start_layout"), json.dumps({"layout": layout}), content_type="application/json")

    def test_neuer_benutzer_bekommt_vorlage_der_rolle(self):
        icons = start_icons(self.client.get(reverse("start")))
        self.assertEqual(icons[:3], ["belegerfassung", "kasse", "suche"])
        self.assertIn("alle_apps", icons)
        self.assertIn("einstellungen", icons)

    def test_bearbeiten_ordner_link_groesse_und_standard(self):
        r = self.speichern({"groesse": "l", "elemente": [
            {"t": "app", "k": "kunden"},
            {"t": "ordner", "name": "Lager", "kinder": [{"t": "app", "k": "artikel"}, {"t": "app", "k": "kasse"}]},
            {"t": "link", "name": "Neuer Auftrag", "ziel": "aktion:neu_AU", "icon": "📝"},
            {"t": "link", "name": "Shop", "ziel": "https://shop.example.de/", "icon": "🛒"},
            {"t": "link", "name": "Böse", "ziel": "javascript:alert(1)"},
            {"t": "app", "k": "gibtsnicht"}, {"t": "app", "k": "kunden"}]})
        self.assertEqual(r.status_code, 200)
        gespeichert = Benutzereinstellung.fuer(self.theke).start_layout
        self.assertEqual(gespeichert["groesse"], "l")
        self.assertEqual(len(gespeichert["elemente"]), 4)          # javascript:, Unbekanntes, Doppeltes weg
        html = self.client.get(reverse("start")).content.decode()
        self.assertIn("groesse-l", html)
        self.assertIn('data-typ="ordner" data-name="Lager"', html)
        self.assertIn(f'data-post="{reverse("belege:neu", args=["AU"])}"', html)
        self.assertIn('href="https://shop.example.de/"', html)
        self.assertEqual(start_icons(self.client.get(reverse("start")))[:1], ["kunden"])
        # Standard
        self.client.post(reverse("start_layout"), json.dumps({"standard": True}), content_type="application/json")
        self.assertEqual(Benutzereinstellung.fuer(self.theke).start_layout, {})
        self.assertEqual(start_icons(self.client.get(reverse("start")))[0], "belegerfassung")

    def test_verbotene_app_im_layout_wird_nicht_gezeigt(self):
        self.speichern({"elemente": [{"t": "app", "k": "benutzer"}, {"t": "app", "k": "kunden"}]})
        icons = start_icons(self.client.get(reverse("start")))
        self.assertNotIn("benutzer", icons)
        self.assertEqual(icons[0], "kunden")

    def test_anpassen_je_rolle_abschaltbar(self):
        v = Rollenvorgabe.fuer("Theke")
        v.anpassen_erlaubt = False
        v.save()
        self.assertEqual(self.speichern({"elemente": []}).status_code, 400)
        self.assertNotContains(self.client.get(reverse("start")), 'id="start-anordnen"')

    def test_rollenvorlage_vom_chef(self):
        chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(chef)
        self.assertEqual(self.client.get(reverse("startvorlagen") + "?rolle=Theke").status_code, 200)
        r = self.client.post(reverse("startvorlage_speichern", args=["Theke"]),
                             json.dumps({"layout": {"elemente": [{"t": "app", "k": "termine"}]}}), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        neu = benutzer("neu", "Theke")
        self.client.force_login(neu)
        self.assertEqual(start_icons(self.client.get(reverse("start")))[0], "termine")
        self.client.force_login(self.theke)
        self.assertEqual(self.client.post(reverse("startvorlage_speichern", args=["Theke"]), "{}",
                                          content_type="application/json").status_code, 302)   # nur Chef

    def test_eingebaute_vorlagen_nur_katalog_apps(self):
        for rolle in startlayout.VORLAGEN:
            for e in startlayout.flach(startlayout.eingebaute_vorlage(rolle)["elemente"]):
                self.assertIn(e["k"], KATALOG, rolle)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="autivo-test-"))
class DesignTest(TestCase):
    PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)

    def tearDown(self):
        d = Design.laden()
        for f in ("logo_hell", "logo_dunkel", "hintergrund_bild"):
            if getattr(d, f):
                getattr(d, f).delete(save=False)

    def formdaten(self, **kw):
        d = {"firmenname": "Teile Müller", "slogan": "Schnell & gut", "begruessung": "Willkommen", "hauptfarbe": "#b91c1c",
             "akzentfarbe": "#facc15", "kopffarbe": "#1f1f1f", "hintergrund": "verlauf", "hintergrund_farbe": "#fafafa",
             "hintergrund_farbe2": "#f3dede", "abdunkeln": 30, "icon_form": "rund", "icon_stil": "farbig", "schrift": "schmal",
             "belege_autivo_hinweis": "on"}
        d.update(kw)
        return d

    def test_speichern_wirkt_ueberall_autivo_bleibt(self):
        r = self.client.post(reverse("design"), self.formdaten(logo_hell=SimpleUploadedFile("l.png", self.PNG, "image/png")))
        self.assertEqual(r.status_code, 302)
        html = self.client.get(reverse("start")).content.decode()
        self.assertIn("--seite:#1f1f1f", html)
        self.assertIn("icons-rund", html)
        self.assertIn("Teile Müller", html)
        self.assertIn("Teile Müller – Autivo</title>", html)
        self.assertIn("Autivo · Version", html)
        self.assertIn('class="appkopf-autivo"', html)
        bild = self.client.get(reverse("design_datei", args=["logo_hell"]))
        self.assertEqual(bild["Content-Type"], "image/png")
        self.assertIn("sandbox", bild["Content-Security-Policy"])
        bild.close()
        self.client.logout()
        anmeldung = self.client.get(reverse("login")).content.decode()
        self.assertIn("Powered by <strong>Autivo</strong>", anmeldung)
        self.assertIn("Teile Müller", anmeldung)
        offen = self.client.get(reverse("design_datei", args=["logo_hell"]))
        self.assertEqual(offen.status_code, 200)   # Anmeldeseite braucht das Logo ohne Login
        offen.close()
        self.assertEqual(self.client.get("/design/vorher/").status_code, 404)

    def test_upload_nur_bilder_groesse_svg_bereinigt(self):
        r = self.client.post(reverse("design"), self.formdaten(logo_hell=SimpleUploadedFile("x.png", b"MZ\x90\x00exe", "image/png")))
        self.assertFalse(Design.laden().logo_hell)
        self.assertContains(r, "Nur Bilder erlaubt")
        gross = SimpleUploadedFile("g.png", self.PNG + b"\x00" * (dz.MAX_BYTES + 1), "image/png")
        self.client.post(reverse("design"), self.formdaten(logo_hell=gross))
        self.assertFalse(Design.laden().logo_hell)
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>alert(2)</script><a href="javascript:x">' \
              b'<rect width="5" height="5" style="fill:url(https://boese.example/x)"/></a><foreignObject><p>x</p></foreignObject></svg>'
        r = self.client.post(reverse("design"), self.formdaten(logo_dunkel=SimpleUploadedFile("l.svg", svg, "image/svg+xml")))
        self.assertEqual(r.status_code, 302)
        with Design.laden().logo_dunkel.open("rb") as f:
            inhalt = f.read().decode()
        for boese in ["script", "onload", "javascript", "boese.example", "foreignObject"]:
            self.assertNotIn(boese, inhalt)
        with self.assertRaises(ValueError):
            dz.svg_bereinigen('<!DOCTYPE svg [<!ENTITY x "y">]><svg></svg>')

    def test_vorlage_rueckgaengig_export_import_zuruecksetzen(self):
        self.client.post(reverse("design"), {"aktion": "vorlage", "vorlage": "gruen"})
        self.assertEqual(Design.laden().hauptfarbe, "#166534")
        self.client.post(reverse("design"), {"aktion": "rueckgaengig"})
        self.assertEqual(Design.laden().hauptfarbe, "#1f5fae")
        export = self.client.post(reverse("design"), {"aktion": "export"})
        daten = json.loads(export.content)
        daten["werte"]["hauptfarbe"] = "#123456"
        daten["werte"]["hauptfarbe_boese"] = "<script>"
        self.client.post(reverse("design"), {"aktion": "import", "datei": SimpleUploadedFile("d.json", json.dumps(daten).encode())})
        self.assertEqual(Design.laden().hauptfarbe, "#123456")
        self.client.post(reverse("design"), {"aktion": "import", "datei": SimpleUploadedFile("d.json", b'{"x":1}')})
        self.assertEqual(Design.laden().hauptfarbe, "#123456")
        self.client.post(reverse("design"), {"aktion": "zuruecksetzen"})
        self.assertEqual(Design.laden().hauptfarbe, "#1f5fae")

    def test_ungueltige_farbe_abgelehnt_und_kontrast(self):
        self.client.post(reverse("design"), self.formdaten(hauptfarbe="red;}body{display:none"))
        self.assertEqual(Design.laden().hauptfarbe, "#1f5fae")
        d = Design.laden()
        d.hauptfarbe = "#ffee00"
        self.assertEqual(dz.pruefung(d)[0][0], "warnung")
        self.assertGreaterEqual(dz.kontrast(dz.lesbare_linkfarbe("#ffee00"), "#ffffff"), 4.5)

    def test_belege_hauptfarbe_und_autivo_hinweis(self):
        from belege.models import Beleg
        beleg = Beleg.objects.create(typ=Beleg.ANGEBOT, kunde=Kunde.objects.create(name="Testkunde"))
        url = reverse("belege:druck", args=[beleg.pk])
        self.assertContains(self.client.get(url), "Erstellt mit Autivo")
        d = Design.laden()
        d.belege_autivo_hinweis, d.auf_belegen, d.hauptfarbe = False, True, "#b91c1c"
        d.save()
        html = self.client.get(url).content.decode()
        self.assertNotIn("Erstellt mit Autivo", html)
        self.assertIn("color: #b91c1c", html)

    def test_nur_chef(self):
        self.client.force_login(benutzer("b", "Büro"))
        self.assertEqual(self.client.get(reverse("design")).status_code, 302)


class EinstellungenTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)

    def test_kategorien_nach_rechten(self):
        self.client.force_login(benutzer("t", "Theke"))
        r = self.client.get(reverse("einstellungen"))
        self.assertContains(r, "Mein Profil")
        self.assertContains(r, "Über Autivo")
        self.assertNotContains(r, "Firmen-Design")
        self.assertNotContains(r, "Rechte-Tabelle")
        chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(chef)
        r = self.client.get(reverse("einstellungen"))
        for t in ["Firma", "Benutzer &amp; Rechte", "Verkauf &amp; Belege", "Lager &amp; Einkauf", "Werkstatt &amp; Termine",
                  "Benachrichtigungen", "System", "Firmen-Design", "Rechte-Tabelle", "Gläubiger-ID"]:
            self.assertContains(r, t)

    def test_profil_speichern(self):
        u = benutzer("t", "Theke")
        self.client.force_login(u)
        self.client.post(reverse("einstellungen"), {"first_name": "Tina", "last_name": "T", "email": "", "thema": "dunkel"})
        u.refresh_from_db()
        self.assertEqual(u.first_name, "Tina")
        self.assertEqual(Benutzereinstellung.fuer(u).thema, "dunkel")

    def test_rechte_tabelle_und_sonderrechte(self):
        chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(chef)
        r = self.client.get(reverse("rechte"))
        self.assertContains(r, "Azubi")
        daten = {f"ek_{r}": "1" for r in ["Theke", "Lager", "Büro", "Werkstatt", "Fahrer", STEUERBERATER]}
        daten.update({f"anpassen_{r}": "1" for r in ["Theke", "Lager", "Büro", "Werkstatt", "Fahrer", AZUBI]})
        daten["ek_Azubi"] = "1"
        self.client.post(reverse("rechte"), daten)
        self.assertTrue(Rollenvorgabe.objects.get(rolle=AZUBI).ek_sehen)
        self.assertFalse(Rollenvorgabe.objects.get(rolle=STEUERBERATER).anpassen_erlaubt)
        self.assertFalse(kundenansicht_aktiv(benutzer("azubi", AZUBI)))

    def test_ueber_autivo_fuer_alle(self):
        self.client.force_login(benutzer("f", "Fahrer"))
        r = self.client.get(reverse("ueber"))
        self.assertContains(r, "Daniel Winkler")
        self.assertContains(r, settings.AUTIVO_VERSION)
        self.assertContains(r, "© 2026 Daniel Winkler – Alle Rechte vorbehalten")
        self.assertContains(r, "Systeminfo kopieren")
        self.assertContains(r, "Django")                      # Lizenzliste automatisch
        self.assertContains(r, "[E-MAIL]")                    # Kontakt noch offen
        self.client.force_login(benutzer("stb", STEUERBERATER))
        self.assertEqual(self.client.get(reverse("ueber")).status_code, 200)
        self.assertEqual(self.client.get(reverse("einstellungen")).status_code, 200)

    def test_system_nur_buero(self):
        self.client.force_login(benutzer("t", "Theke"))
        self.assertEqual(self.client.get(reverse("system")).status_code, 302)
        self.client.force_login(benutzer("b", "Büro"))
        self.assertContains(self.client.get(reverse("system")), "Server & Verbindung")


class LetzterAdminTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)

    def test_letzter_admin_kann_sich_nicht_aussperren(self):
        from .admin import AutivoUserChangeForm

        chef = User.objects.create_superuser("chef", password="x")
        form = AutivoUserChangeForm(instance=chef, data={"username": "chef", "is_active": "", "is_superuser": "",
                                                         "date_joined": "2026-01-01 00:00:00"})
        self.assertFalse(form.is_valid())
        self.assertIn("letzte Administrator", str(form.errors))
        benutzer("zweit", CHEF)
        form = AutivoUserChangeForm(instance=chef, data={"username": "chef", "is_active": "on", "is_superuser": "",
                                                         "date_joined": "2026-01-01 00:00:00"})
        self.assertTrue(form.is_valid(), form.errors)
