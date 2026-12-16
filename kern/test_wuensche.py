"""Wünsche aus dem Praxistest: App-Kacheln, Schnell-/KI-Suche mit Marken zuerst, Steuerberater, SEPA, Flyer."""
import os
import shutil
import tempfile
from datetime import date
from decimal import Decimal as D
from unittest import mock
from xml.etree import ElementTree as ET

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from belege import logik as beleg_logik
from belege.models import Beleg
from flyer.models import Flyer
from kunden.models import Fahrzeug, Kunde
from sepa import logik as sepa_logik
from sepa.models import SepaMandat, pruefe_glaeubiger_id, pruefe_iban

from .models import Firma
from .suche import SuchAnfrage, marken_uebersicht, suche

IBAN_OK = "DE89370400440532013000"      # offizielles Beispiel
CI_OK = "DE98ZZZ09999999999"            # offizielles Beispiel der Bundesbank


def benutzer(name, *rollen):
    u = User.objects.create_user(name, password="x")
    for r in rollen:
        u.groups.add(Group.objects.get(name=r))
    return u


class Grundlage(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.chef = User.objects.create_user("chef", password="x", is_superuser=True)
        self.theke = benutzer("theke", "Theke")
        self.lager = benutzer("lager", "Lager")
        self.stb = benutzer("stb", "Steuerberater")
        f = Firma.laden()
        f.name, f.strasse, f.plz, f.ort, f.iban, f.sepa_glaeubiger_id = "Demo", "Weg 1", "12345", "Ort", IBAN_OK, CI_OK
        f.kernmarken = "ATE, Bosch"
        f.save()
        self.kunde = Kunde.objects.create(name="Werkstatt Müller", ort="Ort")
        self.ate = Artikel.objects.create(artikelnummer="BR-1", bezeichnung="Bremsbelagsatz Vorderachse", hersteller="ATE",
                                          herstellernummer="13.0460-2794.2", vk_netto=D("40"))
        self.trw = Artikel.objects.create(artikelnummer="BR-2", bezeichnung="Bremsbelagsatz Vorderachse", hersteller="TRW",
                                          herstellernummer="GDB1550", vk_netto=D("30"))
        self.filter = Artikel.objects.create(artikelnummer="FI-1", bezeichnung="Ölfilter", hersteller="Mann", vk_netto=D("8"))


class KachelnUndSucheTest(Grundlage):
    def test_kacheln_je_rolle(self):
        self.client.force_login(self.theke)
        seite = self.client.get(reverse("start")).content.decode()
        self.assertIn("Kasse", seite)
        self.assertIn('class="start-icon"', seite)
        self.assertNotIn("DATEV-Export", seite)
        self.client.force_login(self.chef)
        seite = self.client.get(reverse("start")).content.decode()
        for titel in ["DATEV-Export", "SEPA-Lastschrift", "Angebotsflyer", "Benutzer &amp; Rechte"]:
            self.assertIn(titel, seite)

    def test_synonyme_und_herstellernummer(self):
        self.assertEqual(len(suche("klötze vorne", self.theke)["marken"]), 2)
        e = suche("13046027942", self.theke)  # Herstellernummer ohne Punkte/Bindestriche
        self.assertEqual([m["name"] for m in e["marken"]], ["ATE"])

    def test_marken_zuerst_kernmarke_vorne_und_nachladen(self):
        marken = marken_uebersicht("bremsbelag")
        self.assertEqual([(m["name"], m["kern"]) for m in marken], [("ATE", True), ("TRW", False)])
        e = suche("bremsbelag", self.theke)
        self.assertEqual(e["artikel"], [self.ate])  # nur die Kernmarke wird sofort geladen
        e = suche("bremsbelag", self.theke, marke="TRW")
        self.assertEqual(e["artikel"], [self.trw])

    def test_kennzeichen_und_rechte(self):
        Fahrzeug.objects.create(kunde=self.kunde, kennzeichen="WOB-XY 123")
        self.assertEqual(len(suche("wobxy123", self.theke)["fahrzeuge"]), 1)
        self.assertEqual(suche("wobxy123", self.lager)["fahrzeuge"], [])  # Lager sieht keine Kundendaten
        self.client.force_login(self.lager)
        self.assertContains(self.client.get(reverse("suche"), {"q": "ölfilter"}), "FI-1")

    @mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"})
    def test_ki_suche(self):
        with mock.patch("kern.ki.extrahiere", return_value=SuchAnfrage(teile=["Bremsbelag"], einbauposition="Vorderachse",
                                                                          fahrzeug="VW Golf 7")):
            self.client.force_login(self.theke)
            seite = self.client.get(reverse("suche"), {"q": "brauch klötze für vorne golf 7", "ki": "1"})
        self.assertContains(seite, "Die KI hat verstanden")
        self.assertContains(seite, "BR-1")


class SteuerberaterTest(Grundlage):
    def setUp(self):
        super().setUp()
        re_ = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(re_, self.filter)
        self.re = beleg_logik.abschliessen(re_, self.chef)
        self.entwurf = Beleg.objects.create(typ=Beleg.ANGEBOT, kunde=self.kunde)
        self.client.force_login(self.stb)

    def test_darf_lesen(self):
        for url in [reverse("start"), reverse("belege:liste"), reverse("belege:detail", args=[self.re.pk]),
                    reverse("belege:druck", args=[self.re.pk]), reverse("belege:offene_posten"), reverse("kasse:kassenbuch"),
                    reverse("einkauf:rechnungen"), reverse("datev"), reverse("protokoll")]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        liste = self.client.get(reverse("belege:liste"))
        self.assertContains(liste, self.re.nummer)
        self.assertNotContains(liste, "+ Rechnung")
        self.assertEqual(len(liste.context["seite"].object_list), 1)  # kein Entwurf

    def test_darf_nichts_aendern_oder_sonstiges_sehen(self):
        for url in [reverse("kasse:kasse"), reverse("artikel:liste"), reverse("kunden:liste"), reverse("lager:journal"),
                    reverse("firma"), reverse("suche"), "/verwaltung/"]:
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), reverse("start"), fetch_redirect_response=False)
        # Entwürfe sind interne Arbeitsstände: kein Einblick, zurück zur Belegliste
        antwort = self.client.get(reverse("belege:detail", args=[self.entwurf.pk]))
        self.assertEqual((antwort.status_code, antwort["Location"]), (302, reverse("belege:liste")))
        antwort = self.client.post(reverse("belege:zahlung", args=[self.re.pk]), {"datum": "2026-12-01", "betrag": "1", "art": "bar"})
        self.assertRedirects(antwort, reverse("start"), fetch_redirect_response=False)
        self.assertFalse(self.re.zahlungen.exists())
        self.client.post(reverse("belege:neu", args=["RE"]))
        self.assertEqual(Beleg.objects.count(), 2)

    def test_datev_download_erlaubt(self):
        f = Firma.laden()
        f.datev_beraternummer, f.datev_mandantennummer = "29098", "55003"
        f.save()
        heute = timezone.localdate()
        antwort = self.client.post(reverse("datev"), {"von": heute.replace(day=1).isoformat(), "bis": heute.isoformat(), "rechnungen": "1"})
        self.assertIn("EXTF_Buchungsstapel", antwort["Content-Disposition"])


class SepaTest(Grundlage):
    def setUp(self):
        super().setUp()
        self.mandat = SepaMandat.objects.create(kunde=self.kunde, kontoinhaber="Werkstatt Müller & Co", iban="DE89 3704 0044 0532 0130 00",
                                                unterschrieben_am=date(2026, 11, 1))
        re_ = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(re_, self.filter, D("5"))
        self.re = beleg_logik.abschliessen(re_, self.chef)

    def test_pruefungen(self):
        self.assertEqual(pruefe_iban("de89 3704 0044 0532 0130 00"), IBAN_OK)
        self.assertEqual(pruefe_glaeubiger_id(CI_OK), CI_OK)
        with self.assertRaises(ValidationError):
            pruefe_iban("DE89370400440532013001")
        with self.assertRaises(ValidationError):
            pruefe_glaeubiger_id("DE99ZZZ09999999999")
        self.assertTrue(self.mandat.referenz.startswith("M-K"))

    def test_bankarbeitstage(self):
        self.assertFalse(sepa_logik.ist_bankarbeitstag(date(2026, 4, 6)))   # Ostermontag 2026
        self.assertFalse(sepa_logik.ist_bankarbeitstag(date(2026, 12, 26)))
        self.assertFalse(sepa_logik.ist_bankarbeitstag(date(2026, 12, 5)))  # Samstag
        self.assertEqual(sepa_logik.fruehestes_einzugsdatum(date(2026, 12, 23)), date(2026, 12, 28))

    def test_lauf_bankdatei_und_buchung(self):
        self.assertEqual([k["rechnung"] for k in sepa_logik.kandidaten()], [self.re])
        tag = sepa_logik.fruehestes_einzugsdatum()
        lauf = sepa_logik.lauf_erstellen([self.re], tag, self.chef)
        ns = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.008.001.08"}
        root = ET.fromstring(lauf.xml.encode())
        self.assertEqual(root.find(".//p:CtrlSum", ns).text, f"{self.re.summe_brutto:.2f}")
        self.assertEqual(root.find(".//p:MndtId", ns).text, self.mandat.referenz)
        self.assertEqual(root.find(".//p:CdtrSchmeId/p:Id/p:PrvtId/p:Othr/p:Id", ns).text, CI_OK)
        self.assertEqual(root.find(".//p:Dbtr/p:Nm", ns).text, "Werkstatt Mueller + Co")  # SEPA-Zeichensatz
        self.assertEqual(root.find(".//p:LclInstrm/p:Cd", ns).text, "CORE")
        self.assertEqual(sepa_logik.kandidaten(), [])  # nicht doppelt einziehen
        sepa_logik.als_eingezogen_buchen(lauf, self.chef)
        self.re.refresh_from_db()
        self.assertEqual(self.re.offen, D("0"))
        sepa_logik.ruecklastschrift(lauf.posten.get(), self.chef)
        self.assertEqual(self.re.offen, self.re.summe_brutto)
        self.assertEqual([k["rechnung"] for k in sepa_logik.kandidaten()], [self.re])  # wieder einziehbar

    def test_zu_frueh_und_vorabankuendigung(self):
        with self.assertRaises(sepa_logik.SepaFehler):
            sepa_logik.lauf_erstellen([self.re], timezone.localdate(), self.chef)
        self.client.force_login(self.chef)
        druck = self.client.get(reverse("belege:druck", args=[self.re.pk]))
        self.assertContains(druck, "per SEPA-Lastschrift")
        self.assertContains(druck, self.mandat.referenz)
        self.assertEqual(self.client.get(reverse("sepa:liste")).status_code, 200)
        self.assertEqual(self.client.get(reverse("sepa:mandat_druck", args=[self.kunde.pk])).status_code, 200)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class FlyerTest(Grundlage):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        from django.conf import settings
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)

    def test_flyer_erstellen_und_drucken(self):
        self.client.force_login(self.theke)
        self.client.post(reverse("flyer:liste"))
        f = Flyer.objects.get()
        self.client.post(reverse("flyer:bearbeiten", args=[f.pk]), {"aktion": "artikel", "artikel": self.ate.pk})
        p = f.posten.get()
        self.assertEqual(p.statt_brutto, D("47.60"))
        self.assertEqual(p.preis_brutto, D("42.99"))  # −10 %, auf ,99
        self.assertEqual(p.ersparnis_prozent, 10)
        druck = self.client.get(reverse("flyer:druck", args=[f.pk]))
        self.assertContains(druck, "42,99 €")
        self.assertContains(druck, "Art.-Nr. BR-1")

    @mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"})
    def test_ki_texte(self):
        from flyer.views import FlyerTexte

        f = Flyer.objects.create()
        self.client.force_login(self.theke)
        self.client.post(reverse("flyer:bearbeiten", args=[f.pk]), {"aktion": "artikel", "artikel": self.filter.pk})
        with mock.patch("kern.ki.extrahiere", return_value=FlyerTexte(ueberschrift="Fit in den Winter",
                                                                       texte=["Sauberes Öl, gesunder Motor."])):
            self.client.post(reverse("flyer:bearbeiten", args=[f.pk]), {"aktion": "ki"})
        f.refresh_from_db()
        self.assertEqual(f.titel, "Fit in den Winter")
        self.assertEqual(f.posten.get().werbetext, "Sauberes Öl, gesunder Motor.")

    def test_dateien_nur_bilder(self):
        self.client.force_login(self.chef)
        for pfad in ["eingangsrechnungen/2026/12/x.xml", "artikelbilder/../eingangsrechnungen/x.xml", "../daten/geheim.env"]:
            with self.subTest(pfad=pfad):
                self.assertEqual(self.client.get(f"/dateien/{pfad}").status_code, 404)
