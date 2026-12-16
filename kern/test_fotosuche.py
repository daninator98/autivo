"""Tests: Vergleichsnummern (OE/Fremdnummern) und „Teil per Foto finden“. Die KI wird simuliert (kein echter Aufruf)."""
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from artikel.importer import importiere
from artikel.models import Artikel, Vergleichsnummer, nummer_norm, nummern_aus_text, vergleichsnummer_hinzufuegen
from artikel.views import suche_artikel
from einkauf import logik
from einkauf.models import Lieferant, Lieferantenartikel
from kern import fotosuche as fs
from kern.models import Protokoll
from kern.rollen import STEUERBERATER, THEKE, WERKSTATT
from kern.suche import suche

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200


def foto_daten(**werte):
    basis = {"ist_kfz_teil": True, "teileart": "Bremsscheibe", "erklaerung": "Die Scheibe, auf die die Beläge drücken.",
             "einbauort": "Vorderachse", "hersteller": "ATE", "nummern": [], "fahrzeug": "", "merkmale": ["Ø 288 mm"],
             "rueckfragen": ["Vorder- oder Hinterachse?", "Fahrzeugschein dabei?"]}
    basis.update(werte)
    return fs.TeilFoto(**basis)


def nr(nummer, art="oe", marke="", sicher=True):
    return fs.GeleseneNummer(nummer=nummer, art=art, marke=marke, sicher=sicher)


class VergleichsnummerTests(TestCase):
    def setUp(self):
        self.scheibe = Artikel.objects.create(artikelnummer="BS-1", bezeichnung="Bremsscheibe vorne", hersteller="ATE",
                                              herstellernummer="24.0125-0123.1", vk_netto=D("40"))

    def test_normieren_und_zerlegen(self):
        self.assertEqual(nummer_norm("1K0 615-301.aa"), "1K0615301AA")
        self.assertEqual(nummern_aus_text("VW 1K0615301AA, 1K0 615 301 M | Brembo 09.9772.11"),
                         [("VW", "1K0615301AA"), ("", "1K0 615 301 M"), ("Brembo", "09.9772.11")])
        self.assertEqual(nummern_aus_text(""), [])

    def test_hinzufuegen_ohne_dubletten_und_protokoll(self):
        v, neu = vergleichsnummer_hinzufuegen(self.scheibe, "1K0 615 301 AA", "VW")
        self.assertTrue(neu)
        self.assertEqual(v.nummer_norm, "1K0615301AA")
        _, neu = vergleichsnummer_hinzufuegen(self.scheibe, "1k0-615-301aa", "VW")
        self.assertFalse(neu)
        self.assertEqual(vergleichsnummer_hinzufuegen(self.scheibe, "ab", "")[0], None)
        self.assertTrue(Protokoll.objects.filter(modell__icontains="vergleichsnummer").exists())

    def test_suchen_finden_ueber_oe(self):
        vergleichsnummer_hinzufuegen(self.scheibe, "1K0 615 301 AA", "VW")
        u = User.objects.create_superuser("chef", password="x")
        self.assertIn(self.scheibe, list(suche_artikel("1K0615301AA")))                # Teileanfrage, Kasse, Belege, Portal
        erg = suche("1k0-615-301", u)                                                  # Schnellsuche
        self.assertIn(self.scheibe, erg["artikel"])
        self.assertEqual(erg["marken"][0]["anzahl"], 1)                                # keine Dubletten
        from werkstatt.auftraege import artikel_suchen
        self.assertEqual([a for a, _ in artikel_suchen("1K0615301AA")], [self.scheibe])
        self.assertEqual(list(suche_artikel("Golf")), [])                              # Wörter ohne Ziffer: kein OE-Filter

    def test_preisliste_mit_oe_spalte(self):
        l = Lieferant.objects.create(name="Nord")
        csv = ("lieferanten_artnr;bezeichnung;hersteller;herstellernummer;ek_netto;oe_nummern\n"
               "N-1;Bremsscheibe;ATE;24.0125-0123.1;20,00;VW 1K0615301AA, 1K0615301M\n"
               "N-2;Bremsscheibe;Brembo;09.9772.11;22,00;VW 1K0 615 301 AA\n").encode()
        logik.preisliste_importieren(l, csv)
        la = Lieferantenartikel.objects.get(lieferanten_artnr="N-2")
        self.assertEqual(la.vergleich_norm, "|1K0615301AA|")
        self.assertEqual(set(self.scheibe.vergleichsnummern.values_list("nummer_norm", flat=True)),
                         {"1K0615301AA", "1K0615301M"})                                 # nur beim zugeordneten Artikel
        self.assertEqual(self.scheibe.vergleichsnummern.first().quelle, Vergleichsnummer.PREISLISTE)
        gruppen = logik.suche("1K0615301AA")
        self.assertEqual(sorted(a.lieferanten_artnr for g in gruppen for a in g["angebote"]), ["N-1", "N-2"])

    def test_artikelimport_mit_vergleichsnummern(self):
        neu, _, fehler = importiere("artikelnummer;bezeichnung;vergleichsnummern\nX-9;Ölfilter;VW 03L115562\n".encode())
        self.assertEqual((neu, fehler), (1, []))
        v = Artikel.objects.get(artikelnummer="X-9").vergleichsnummern.get()
        self.assertEqual((v.marke, v.nummer, v.quelle), ("VW", "03L115562", Vergleichsnummer.IMPORT))


class FotosucheLogikTests(TestCase):
    def setUp(self):
        self.scheibe = Artikel.objects.create(artikelnummer="BS-1", bezeichnung="Bremsscheibe vorne", hersteller="ATE",
                                              herstellernummer="24.0125-0123.1", ean="4006633123457", vk_netto=D("40"))
        self.anderes = Artikel.objects.create(artikelnummer="BS-2", bezeichnung="Bremsscheibe hinten", hersteller="TRW",
                                              herstellernummer="DF4295", vk_netto=D("30"))
        vergleichsnummer_hinzufuegen(self.scheibe, "1K0615301AA", "VW")
        self.l = Lieferant.objects.create(name="Nord")
        Lieferantenartikel.objects.create(lieferant=self.l, lieferanten_artnr="B-77", bezeichnung="Bremsscheibe Brembo",
                                          hersteller="Brembo", herstellernummer="09.9772.11", ek_netto=D("21"),
                                          vergleichsnummern="VW 1K0615301AA")

    def test_findet_ueber_oe_hersteller_und_ean(self):
        e = fs.suchen(foto_daten(nummern=[nr("1K0 615 301 AA", "oe", "VW")]))
        self.assertEqual([t["artikel"] for t in e["eigene"]], [self.scheibe])
        self.assertIn("OE-Nr. VW 1K0 615 301 AA", e["eigene"][0]["gruende"][0])
        self.assertEqual([a.lieferanten_artnr for g in e["gruppen"] for a in g["angebote"]], ["B-77"])
        self.assertFalse(e["aehnlich"])
        self.assertEqual(e["eigene"][0]["merkbar"], [])                                 # schon bekannt
        e = fs.suchen(foto_daten(nummern=[nr("4006633123457", "ean")]))
        self.assertEqual([t["artikel"] for t in e["eigene"]], [self.scheibe])
        e = fs.suchen(foto_daten(nummern=[nr("DF 4295", "hersteller", "TRW")]))
        self.assertEqual([t["artikel"] for t in e["eigene"]], [self.anderes])

    def test_oe_mit_indexbuchstaben(self):
        e = fs.suchen(foto_daten(nummern=[nr("1K0615301", "oe", "VW")]))
        self.assertEqual([t["artikel"] for t in e["eigene"]], [self.scheibe])

    def test_ohne_nummerntreffer_aehnlich_und_merkbar(self):
        e = fs.suchen(foto_daten(nummern=[nr("5Q0 615 301 H", "oe", "VW")]))
        self.assertTrue(e["aehnlich"])
        self.assertEqual({t["artikel"] for t in e["eigene"]}, {self.scheibe, self.anderes})
        self.assertEqual([n["nummer"] for n in e["eigene"][0]["merkbar"]], ["5Q0 615 301 H"])

    def test_nichts_erkannt(self):
        e = fs.suchen(foto_daten(teileart="", nummern=[]))
        self.assertEqual((e["eigene"], e["gruppen"], e["aehnlich"]), ([], [], False))

    def test_katalog_vergleichsnummern_werden_mitgesucht(self):
        with mock.patch("einkauf.katalog.vergleichsnummern",
                        return_value=[{"marke": "ATE", "nummer": "24.0125-0123.1", "art": "hersteller"}]):
            e = fs.suchen(foto_daten(nummern=[nr("9Z9 999 999", "oe", "VW")]))
        self.assertEqual([t["artikel"] for t in e["eigene"]], [self.scheibe])
        self.assertEqual(e["nummern"][1]["quelle"], "katalog")

    def test_erkennen_prueft_eingaben(self):
        from kern import ki

        with self.assertRaises(ki.KiFehler):
            fs.erkennen("", b"", "", None)
        with self.assertRaises(ki.KiFehler):
            fs.erkennen("x.pdf", b"%PDF-1.4 ...", "", None)
        with self.assertRaises(ki.KiFehler):
            fs.erkennen("x.jpg", JPEG + b"0" * fs.MAX_BYTES, "", None)
        with mock.patch("kern.ki.extrahiere", return_value=foto_daten()) as ex:
            fs.erkennen("x.jpg", JPEG, "Golf 7 vorne", None)
        inhalt = ex.call_args.args[1]
        self.assertEqual([b["type"] for b in inhalt], ["image", "text"])
        self.assertIn("Golf 7 vorne", inhalt[1]["text"])
        self.assertEqual(ex.call_args.args[3], "Fotosuche")


@mock.patch("kern.ki.verfuegbar", return_value=True)
class FotosucheSeiteTests(TestCase):
    def setUp(self):
        self.scheibe = Artikel.objects.create(artikelnummer="BS-1", bezeichnung="Bremsscheibe vorne", hersteller="ATE",
                                              herstellernummer="24.0125-0123.1", vk_netto=D("40"))
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.url = reverse("fotosuche")

    def test_foto_erkennen_und_treffer(self, _):
        daten = foto_daten(nummern=[nr("24.0125-0123.1", "hersteller", "ATE"), nr("5Q0615301H", "oe", "VW", False)])
        with mock.patch("kern.ki.extrahiere", return_value=daten):
            r = self.client.post(self.url, {"foto": SimpleUploadedFile("f.jpg", JPEG, "image/jpeg"), "beschreibung": "Golf"})
        self.assertContains(r, "Bremsscheibe")
        self.assertContains(r, "Die Scheibe, auf die die Beläge drücken.")
        self.assertContains(r, "Vorder- oder Hinterachse?")
        self.assertContains(r, "BS-1")
        self.assertContains(r, "⚠ unsicher")
        self.assertContains(r, "hier merken")                                           # OE fehlt noch am Artikel
        self.assertNotContains(r, "EK netto")                                           # keine Angebote -> keine EK-Spalte

    def test_merken_speichert_vergleichsnummer(self, _):
        r = self.client.post(reverse("artikel:vergleichsnummer", args=[self.scheibe.pk]),
                             {"nummer": "5Q0615301H", "marke": "VW", "art": "oe", "quelle": "foto",
                              "weiter": "https://boese.example/"})
        self.assertRedirects(r, reverse("artikel:detail", args=[self.scheibe.pk]), fetch_redirect_response=False)
        v = self.scheibe.vergleichsnummern.get()
        self.assertEqual((v.nummer, v.quelle, v.art), ("5Q0615301H", Vergleichsnummer.FOTO, Vergleichsnummer.OE))
        r = self.client.get(reverse("artikel:detail", args=[self.scheibe.pk]))
        self.assertContains(r, "5Q0615301H")
        self.client.post(reverse("artikel:vergleichsnummer", args=[self.scheibe.pk]), {"loeschen": v.pk})
        self.assertFalse(self.scheibe.vergleichsnummern.exists())

    def test_ki_fehler_und_nicht_eingerichtet(self, verfuegbar):
        from kern.ki import KiFehler

        with mock.patch("kern.ki.extrahiere", side_effect=KiFehler("Die KI ist gerade ausgelastet.")):
            r = self.client.post(self.url, {"beschreibung": "Bremsscheibe"})
        self.assertContains(r, "gerade ausgelastet")
        verfuegbar.return_value = False
        r = self.client.post(self.url, {"beschreibung": "Bremsscheibe"})
        self.assertRedirects(r, "/suche/?q=Bremsscheibe", fetch_redirect_response=False)

    def test_rechte(self, _):
        werkstatt = User.objects.create_user("w", password="x")
        werkstatt.groups.add(Group.objects.get_or_create(name=WERKSTATT)[0])
        self.client.force_login(werkstatt)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.client.post(reverse("artikel:vergleichsnummer", args=[self.scheibe.pk]), {"nummer": "5Q0615301H"})
        self.assertFalse(self.scheibe.vergleichsnummern.exists())                       # Werkstatt darf nicht pflegen
        sb = User.objects.create_user("sb", password="x")
        sb.groups.add(Group.objects.get_or_create(name=STEUERBERATER)[0])
        self.client.force_login(sb)
        self.assertNotEqual(self.client.get(self.url).status_code, 200)
        theke = User.objects.create_user("t", password="x")
        theke.groups.add(Group.objects.get_or_create(name=THEKE)[0])
        self.client.force_login(theke)
        self.assertContains(self.client.get(reverse("suche")), "📸 Per Foto")


# --- Internet-Recherche -------------------------------------------------------------------

def recherche_daten(**werte):
    basis = {"gefunden": True, "teil": "Bremsscheibe belüftet 288 mm, Vorderachse",
             "beschreibung": "Wird vorne verbaut.", "passend_fuer": ["VW Golf VII 1.6 TDI"],
             "nummern": [fs.GefundeneNummer(marke="ATE", nummer="24.0125-0123.1", art="hersteller",
                                            quelle_url="https://teile.example/ate"),
                         fs.GefundeneNummer(marke="VW", nummer="5Q0 615 301 F", art="oe", quelle_url="javascript:alert(1)")],
             "hinweise": "Je nach Bremsanlage 288 oder 312 mm.",
             "quellen": [fs.Quelle(titel="Teilekatalog", url="https://teile.example/ate"),
                         fs.Quelle(titel="Böse", url="javascript:alert(1)")]}
    basis.update(werte)
    return fs.Recherche(**basis)


class WebsucheBausteinTests(TestCase):
    """kern.ki.extrahiere mit Websuche: Werkzeug wird mitgeschickt, pause_turn fortgesetzt, Suchen kosten mit."""

    def setUp(self):
        from types import SimpleNamespace

        self.ns = SimpleNamespace
        self.anfragen = []

    def antwort(self, stop, parsed=None, suchen=0):
        block = self.ns(to_dict=lambda: {"type": "server_tool_use", "id": "srv_1", "name": "web_search",
                                         "input": {"query": "x"}, "parsed_output": None})
        return self.ns(stop_reason=stop, parsed_output=parsed, model="claude-opus-5-5", content=[block],
                       usage=self.ns(input_tokens=10000, output_tokens=500, cache_read_input_tokens=0,
                                     server_tool_use=self.ns(web_search_requests=suchen)))

    def fake_client(self, antworten):
        test = self

        class Client:
            def __init__(self, **kw):
                self.beta = test.ns(messages=test.ns(parse=self.parse))

            def parse(self, **kw):
                test.anfragen.append({**kw, "messages": [dict(m) for m in kw["messages"]]})
                return antworten.pop(0)
        return Client

    @mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "sk-ant-test-dummy"})
    def test_pause_turn_wird_fortgesetzt_und_kosten_mit_suchen(self):
        from kern.models import KiAufruf

        fertig = recherche_daten()
        with mock.patch("anthropic.Anthropic", self.fake_client([self.antwort("pause_turn", suchen=3),
                                                            self.antwort("end_turn", fertig, suchen=2)])):
            d = fs.recherchieren(foto_daten(nummern=[nr("1K0615301AA", "oe", "VW")]), "Golf 7", None)
        self.assertEqual(d.teil, fertig.teil)
        self.assertEqual(len(self.anfragen), 2)
        self.assertEqual(self.anfragen[0]["tools"][0]["type"], "web_search_20260209")
        self.assertEqual(self.anfragen[0]["tools"][0]["max_uses"], 5)
        text = self.anfragen[0]["messages"][0]["content"][0]["text"]
        self.assertIn("OE-Nr.: VW 1K0615301AA", text)
        self.assertIn("Beschreibung: Golf 7", text)
        self.assertEqual([c["type"] for c in self.anfragen[0]["messages"][0]["content"]], ["text", "text"])  # kein Foto
        zweite = self.anfragen[1]["messages"]
        self.assertEqual(zweite[1]["role"], "assistant")
        self.assertNotIn("parsed_output", zweite[1]["content"][0])
        a = KiAufruf.objects.get()
        self.assertEqual(a.zweck, "Internet-Recherche")
        # 20.000 × 4 $ + 1.000 × 20 $ pro Mio. = 0,10 $ + 5 Suchen × 0,01 $
        self.assertEqual(a.kosten_usd, D("0.15"))

    @mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "sk-ant-test-dummy"})
    def test_endlos_pausiert_wird_fehler(self):
        from kern import ki

        with mock.patch("anthropic.Anthropic", self.fake_client([self.antwort("pause_turn") for _ in range(4)])):
            with self.assertRaisesMessage(ki.KiFehler, "zu lange"):
                fs.recherchieren(foto_daten(), "", None)
        self.assertEqual(len(self.anfragen), 4)

    def test_ohne_angaben_keine_recherche(self):
        from kern import ki

        with self.assertRaises(ki.KiFehler):
            fs.recherchieren(foto_daten(teileart="", hersteller="", einbauort="", merkmale=[], nummern=[]), "", None)


class RechercheSucheTests(TestCase):
    def setUp(self):
        self.scheibe = Artikel.objects.create(artikelnummer="BS-1", bezeichnung="Bremsscheibe vorne", hersteller="ATE",
                                              herstellernummer="24.0125-0123.1", vk_netto=D("40"))

    def test_internet_nummern_finden_und_sind_merkbar(self):
        e = fs.suchen(foto_daten(nummern=[nr("1K0615301AA", "oe", "VW")]), "", recherche_daten())
        self.assertEqual([t["artikel"] for t in e["eigene"]], [self.scheibe])
        self.assertIn("Internet Herstellernr. ATE 24.0125-0123.1", e["eigene"][0]["gruende"])
        quellen = {n["nummer"]: n for n in e["nummern"]}
        self.assertEqual(quellen["5Q0 615 301 F"]["quelle"], "internet")
        self.assertEqual(quellen["5Q0 615 301 F"]["url"], "")                       # nur http(s)-Links
        merkbar = [n["nummer"] for n in e["eigene"][0]["merkbar"]]
        self.assertEqual(merkbar, ["1K0615301AA", "5Q0 615 301 F"])
        self.assertFalse(e["aehnlich"])


@mock.patch("kern.ki.verfuegbar", return_value=True)
class RechercheSeiteTests(TestCase):
    def setUp(self):
        self.scheibe = Artikel.objects.create(artikelnummer="BS-1", bezeichnung="Bremsscheibe vorne", hersteller="ATE",
                                              herstellernummer="24.0125-0123.1", vk_netto=D("40"))
        self.client.force_login(User.objects.create_superuser("chef", password="x"))
        self.url = reverse("fotosuche")

    def test_erkennen_plus_recherche(self, _):
        with mock.patch("kern.ki.extrahiere", side_effect=[foto_daten(), recherche_daten()]) as ex:
            r = self.client.post(self.url, {"foto": SimpleUploadedFile("f.jpg", JPEG, "image/jpeg"),
                                            "beschreibung": "Golf 7", "aktion": "recherche"})
        self.assertEqual([c.args[3] for c in ex.call_args_list], ["Fotosuche", "Internet-Recherche"])
        self.assertContains(r, "🌐 Internet-Recherche")
        self.assertContains(r, "VW Golf VII 1.6 TDI")
        self.assertContains(r, "Je nach Bremsanlage")
        self.assertContains(r, 'href="https://teile.example/ate"')
        self.assertNotContains(r, "javascript:alert")
        self.assertContains(r, "BS-1")
        self.assertContains(r, 'value="internet|oe|VW|5Q0 615 301 F"')
        self.assertNotContains(r, "Im Internet recherchieren</button>")             # schon recherchiert

    def test_nur_erkennen_bietet_recherche_an_und_nachrecherche(self, _):
        with mock.patch("kern.ki.extrahiere", return_value=foto_daten()) as ex:
            r = self.client.post(self.url, {"foto": SimpleUploadedFile("f.jpg", JPEG, "image/jpeg"), "beschreibung": "Golf"})
        self.assertEqual(ex.call_count, 1)
        self.assertContains(r, "Im Internet recherchieren")
        erkannt = r.context["erkannt_json"]
        with mock.patch("kern.ki.extrahiere", return_value=recherche_daten()) as ex:
            r = self.client.post(self.url, {"aktion": "nachrecherche", "erkannt": erkannt, "beschreibung_alt": "Golf"})
        self.assertEqual(ex.call_args.args[3], "Internet-Recherche")
        self.assertIn("Beschreibung: Golf", ex.call_args.args[1][0]["text"])
        self.assertContains(r, "Bremsscheibe belüftet 288 mm")
        self.assertContains(r, "Die Scheibe, auf die die Beläge drücken.")         # Erkanntes bleibt sichtbar
        r = self.client.post(self.url, {"aktion": "nachrecherche", "erkannt": "kaputt"})
        self.assertRedirects(r, self.url, fetch_redirect_response=False)

    def test_recherche_fehler_zeigt_trotzdem_treffer(self, _):
        from kern.ki import KiFehler

        with mock.patch("kern.ki.extrahiere", side_effect=[foto_daten(nummern=[nr("24.0125-0123.1", "hersteller")]),
                                                           KiFehler("Die KI ist gerade ausgelastet.")]):
            r = self.client.post(self.url, {"foto": SimpleUploadedFile("f.jpg", JPEG, "image/jpeg"), "aktion": "recherche"})
        self.assertContains(r, "Internet-Recherche nicht möglich")
        self.assertContains(r, "BS-1")

    def test_mehrere_auf_einmal_merken(self, _):
        r = self.client.post(reverse("artikel:vergleichsnummer", args=[self.scheibe.pk]), {"auswahl": [
            "internet|oe|VW|5Q0 615 301 F", "foto|hersteller|ATE|24.0125-0158.1", "kaputt", "internet|oe||1"]},
            follow=True)
        v = {x.nummer: x for x in self.scheibe.vergleichsnummern.all()}
        self.assertEqual(set(v), {"5Q0 615 301 F", "24.0125-0158.1"})
        self.assertEqual(v["5Q0 615 301 F"].quelle, Vergleichsnummer.INTERNET)
        self.assertEqual(v["24.0125-0158.1"].quelle, Vergleichsnummer.FOTO)
        self.assertEqual(v["24.0125-0158.1"].art, Vergleichsnummer.HERSTELLER)
        self.assertContains(r, "gespeichert: VW 5Q0 615 301 F, ATE 24.0125-0158.1")

    def test_merken_aus_internet(self, _):
        self.client.post(reverse("artikel:vergleichsnummer", args=[self.scheibe.pk]),
                         {"nummer": "5Q0615301F", "marke": "VW", "art": "oe", "quelle": "internet"})
        self.assertEqual(self.scheibe.vergleichsnummern.get().quelle, Vergleichsnummer.INTERNET)
