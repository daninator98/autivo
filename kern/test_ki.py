"""KI-Funktionen mit nachgebauten Claude-Antworten testen (kein Netzwerk, kein echter Schlüssel)."""
import os
import shutil
import tempfile
from decimal import Decimal as D
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from artikel.models import Artikel
from belege.models import Beleg
from kunden.models import Fahrzeug, Kunde

from . import ki
from .models import KiAufruf

ENV = {"ANTHROPIC_API_KEY": "sk-ant-test-dummy"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


def fake_antwort(parsed, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, parsed_output=parsed, model="claude-opus-5-5",
                           usage=SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0))


class FakeClient:
    """Ersetzt anthropic.Anthropic; merkt sich die Anfrage."""
    antwort = None
    letzte = None

    def __init__(self, **kw):
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))
        self.messages = SimpleNamespace(parse=self._parse)

    def _parse(self, **kw):
        FakeClient.letzte = kw
        return FakeClient.antwort(kw) if callable(FakeClient.antwort) else FakeClient.antwort


@mock.patch.dict(os.environ, ENV)
@mock.patch("anthropic.Anthropic", FakeClient)
class KiBausteinTest(TestCase):
    def test_erfolg_wird_protokolliert(self):
        from kunden.ki import FahrzeugscheinDaten

        FakeClient.antwort = fake_antwort(FahrzeugscheinDaten(kennzeichen="B-AB 123"))
        d = ki.extrahiere(FahrzeugscheinDaten, [], "x", "Test")
        self.assertEqual(d.kennzeichen, "B-AB 123")
        a = KiAufruf.objects.get()
        self.assertTrue(a.erfolg)
        self.assertEqual(a.kosten_usd, D("0.0080"))  # 1000 × 4 $ + 200 × 20 $ pro Mio.
        anfrage = FakeClient.letzte
        self.assertEqual(anfrage["model"], "claude-opus-5-5")
        self.assertEqual(anfrage["fallbacks"], "default")

    def test_ablehnung_wird_fehler(self):
        from kunden.ki import FahrzeugscheinDaten

        FakeClient.antwort = fake_antwort(None, stop="refusal")
        with self.assertRaises(ki.KiFehler):
            ki.extrahiere(FahrzeugscheinDaten, [], "x", "Test")
        self.assertFalse(KiAufruf.objects.get().erfolg)

    def test_ohne_schluessel(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            self.assertFalse(ki.verfuegbar())
            with self.assertRaises(ki.KiFehler):
                ki.extrahiere(None, [], "x", "Test")


@mock.patch.dict(os.environ, ENV)
@mock.patch("anthropic.Anthropic", FakeClient)
@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class KiFunktionenTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        from django.conf import settings
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)

    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.chef = User.objects.create_user("chef", password="x", is_superuser=True)
        self.client.force_login(self.chef)
        self.kunde = Kunde.objects.create(name="Autoservice Probe", telefon="0123 456")
        self.filter = Artikel.objects.create(artikelnummer="FI-2001", bezeichnung="Ölfilter", hersteller="Filterhaus")
        self.belag = Artikel.objects.create(artikelnummer="BR-1001", bezeichnung="Bremsbelagsatz Vorderachse")

    def test_fahrzeugschein(self):
        from kunden.ki import FahrzeugscheinDaten

        FakeClient.antwort = fake_antwort(FahrzeugscheinDaten(
            kennzeichen="wob-xy 123", fin="WVWZZZ1KZ6W000001", hsn="0603", tsn="AXB", hersteller="VOLKSWAGEN",
            modell="Golf", erstzulassung="2019-03-15", leistung_kw=85, unsicher=["TSN"]))
        seite = self.client.post(reverse("kunden:fahrzeugschein", args=[self.kunde.pk]),
                                 {"foto": SimpleUploadedFile("schein.png", PNG)})
        self.assertContains(seite, "WOB-XY 123")
        self.assertContains(seite, "Bitte prüfen: TSN")
        bild = FakeClient.letzte["messages"][0]["content"][0]
        self.assertEqual(bild["type"], "image")
        # Bestätigen & speichern
        self.client.post(reverse("kunden:fahrzeug_neu", args=[self.kunde.pk]),
                         {"kennzeichen": "WOB-XY 123", "fin": "WVWZZZ1KZ6W000001", "hsn": "0603", "tsn": "AXB"})
        self.assertEqual(Fahrzeug.objects.get().kunde, self.kunde)

    def test_bestellung_aus_nachricht(self):
        from belege.ki import BestellungAusText, Bestellzeile

        FakeClient.antwort = fake_antwort(BestellungAusText(
            kunde="Autoservice Probe", fahrzeug="Golf 7",
            positionen=[Bestellzeile(suchbegriff="Ölfilter", menge=2),
                        Bestellzeile(suchbegriff="Bremsbeläge vorne", menge=1),
                        Bestellzeile(suchbegriff="Zündkerzen", menge=4)]))
        seite = self.client.post(reverse("belege:ki_bestellung"), {"text": "2x Ölfilter, Beläge vorne, 4 Kerzen"})
        self.assertContains(seite, "FI-2001")
        self.assertContains(seite, "★")  # Kundenvorschlag
        e = seite.context["e"]
        self.assertEqual(e["zeilen"][0]["treffer"][0], self.filter)
        self.assertEqual(e["kunden"][0], self.kunde)
        self.assertEqual(e["zeilen"][2]["treffer"], [])  # Zündkerzen nicht im Bestand
        antwort = self.client.post(reverse("belege:ki_bestellung"), {
            "schritt": "anlegen", "anzahl": "3", "kunde": self.kunde.pk, "fahrzeug": "Golf 7",
            "artikel_0": self.filter.pk, "menge_0": "2", "artikel_1": self.belag.pk, "menge_1": "1",
            "artikel_2": "", "menge_2": "4", "frei_2": "Zündkerzen"})
        auftrag = Beleg.objects.get(typ=Beleg.AUFTRAG)
        self.assertRedirects(antwort, reverse("belege:detail", args=[auftrag.pk]), fetch_redirect_response=False)
        self.assertEqual(auftrag.kunde, self.kunde)
        self.assertEqual(auftrag.status, Beleg.ENTWURF)
        self.assertEqual(auftrag.positionen.count(), 3)
        self.assertTrue(auftrag.positionen.filter(bezeichnung__startswith="[prüfen] Zündkerzen").exists())

    def test_eingangsrechnung_per_ki(self):
        from einkauf.models import Eingangsrechnung, Lieferant
        from einkauf.rechnungen import RechnungsDaten, RechnungsZeile
        from einkauf.test_erechnung import pdf_mit_anhang

        Lieferant.objects.create(name="Teile-Express")
        FakeClient.antwort = fake_antwort(RechnungsDaten(
            ist_rechnung=True, lieferant_name="Teile-Express GmbH", rechnungsnummer="TX-77", datum="2026-12-01",
            netto=100.0, steuer=19.0, brutto=119.0,
            positionen=[RechnungsZeile(artnr="TX-1", bezeichnung="Filter", menge=4, einzelpreis_netto=25, gesamt_netto=100)]))
        self.client.post(reverse("einkauf:rechnungen"), {"datei": SimpleUploadedFile("scan.pdf", pdf_mit_anhang())})
        r = Eingangsrechnung.objects.get()
        self.assertEqual(r.quelle, Eingangsrechnung.KI)
        self.assertEqual(r.brutto, D("119.00"))
        self.assertEqual(r.lieferant.name, "Teile-Express")
        self.assertIn("KI", r.hinweise[0])
        self.assertEqual(FakeClient.letzte["messages"][0]["content"][0]["type"], "document")

    def test_ki_verbrauch_seite(self):
        self.assertEqual(self.client.get(reverse("ki_verbrauch")).status_code, 200)


class SchluesselTests(TestCase):
    def test_platzhalter_gilt_nicht_als_eingerichtet(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "hier_den_Anthropic_Schluessel_einfuegen"}):
            self.assertEqual(ki.schluessel_status(), "platzhalter")
            self.assertFalse(ki.verfuegbar())
            with self.assertRaisesMessage(ki.KiFehler, "noch kein gültiger Schlüssel"):
                ki.extrahiere(None, [], "x", "Test")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-api03-abc"}):
            self.assertTrue(ki.verfuegbar())

    def test_ki_test_befehl_ohne_schluessel(self):
        from django.core.management import CommandError, call_command

        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            with self.assertRaises(CommandError):
                call_command("ki_test", stdout=__import__("io").StringIO())


class SchemaTests(TestCase):
    """Die API lehnt Schemas mit vielen optionalen Feldern ab („Schema is too complex“) – erst im Betrieb sichtbar."""

    def test_ki_schemas_ohne_optionale_felder(self):
        from anthropic.lib._parse._transform import transform_schema

        from belege.ki import BestellungAusText
        from einkauf.rechnungen import RechnungsDaten
        from flyer.views import FlyerTexte
        from kern.fotosuche import Recherche, TeilFoto
        from kern.suche import SuchAnfrage
        from kunden.ki import FahrzeugscheinDaten

        def optionale(s):
            anzahl = len(set(s.get("properties", {})) - set(s.get("required", [])))
            return anzahl + sum(optionale(d) for d in s.get("$defs", {}).values())

        for schema in (BestellungAusText, RechnungsDaten, FlyerTexte, SuchAnfrage, FahrzeugscheinDaten, TeilFoto, Recherche):
            with self.subTest(schema=schema.__name__):
                self.assertLessEqual(optionale(transform_schema(schema)), 12)
        self.assertEqual(optionale(transform_schema(RechnungsDaten)), 0)
        self.assertEqual(optionale(transform_schema(TeilFoto)), 0)
        self.assertEqual(optionale(transform_schema(Recherche)), 0)
