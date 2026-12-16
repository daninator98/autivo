"""Fahrzeug im Beleg und Inline-Anlage von Kunde, Fahrzeug und Artikel (Seitenfenster)."""
import json
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel
from kunden.models import Fahrzeug, Kunde
from lager.models import Lagerbewegung, buchen

from . import logik
from .models import Beleg


def inline_daten(antwort):
    """Die Daten, die das Seitenfenster per postMessage an die Belegseite schickt."""
    html = antwort.content.decode()
    start = html.index(">", html.index('id="inline-daten"')) + 1
    return json.loads(html[start:html.index("</script>", start)])


class FahrzeugImBelegTest(TestCase):
    def setUp(self):
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.kunde = Kunde.objects.create(name="Max Muster", ort="Berlin")
        self.golf = Fahrzeug.objects.create(kunde=self.kunde, kennzeichen="B-MM 1", hersteller="VW", modell="Golf VII",
                                            fin="WVWZZZAUZHW000001", km_stand=123456)
        self.fremd = Fahrzeug.objects.create(kunde=Kunde.objects.create(name="Andere"), kennzeichen="B-XX 9")
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10"))
        buchen(self.filter, 10, Lagerbewegung.ZUGANG)

    def kopf(self, beleg, **werte):
        daten = {"details": "1", "kopf-kunde": self.kunde.pk, "kopf-fahrzeug": "", "kopf-zahlungsart": "",
                 "kopf-leistungsdatum": "", "kopf-bemerkung": ""}
        daten.update(werte)
        return self.client.post(reverse("belege:detail", args=[beleg.pk]), daten)

    def test_neuer_auftrag_aus_fahrzeug_setzt_kunde(self):
        self.client.post(reverse("belege:neu", args=["AU"]), {"fahrzeug": self.golf.pk})
        b = Beleg.objects.get()
        self.assertEqual((b.kunde, b.fahrzeug), (self.kunde, self.golf))
        r = self.client.get(reverse("kunden:detail", args=[self.kunde.pk]))
        self.assertContains(r, "＋ Auftrag")

    def test_chips_auswahl_und_fremdes_fahrzeug_faellt_weg(self):
        b = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        r = self.client.get(reverse("belege:detail", args=[b.pk]) + "?details=1")
        self.assertContains(r, "B-MM 1 VW Golf VII")
        self.assertNotContains(r, "B-XX 9")
        self.kopf(b, **{"kopf-fahrzeug": self.golf.pk})
        b.refresh_from_db()
        self.assertEqual(b.fahrzeug, self.golf)
        self.kopf(b, **{"kopf-fahrzeug": self.fremd.pk})          # gehört einem anderen Kunden
        b.refresh_from_db()
        self.assertIsNone(b.fahrzeug)

    def test_abschluss_schreibt_fahrzeug_fest_und_druck(self):
        b = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=self.kunde, fahrzeug=self.golf)
        logik.artikel_hinzufuegen(b, self.filter, D("1"))
        b = logik.abschliessen(b, self.chef)
        self.assertEqual(b.fahrzeug_text, "B-MM 1 · VW Golf VII · FIN WVWZZZAUZHW000001 · 123.456 km")
        self.golf.km_stand = 130000
        self.golf.save()
        r = self.client.get(reverse("belege:druck", args=[b.pk]))
        self.assertContains(r, "123.456 km")                      # Stand beim Abschluss, nicht der neue
        re = logik.weiterfuehren(b, Beleg.RECHNUNG, self.chef)
        self.assertEqual(re.fahrzeug, self.golf)

    def test_fahrzeuge_json(self):
        r = self.client.get(reverse("kunden:fahrzeuge_json", args=[self.kunde.pk]))
        self.assertEqual([f["kennzeichen"] for f in r.json()["fahrzeuge"]], ["B-MM 1"])


class InlineAnlageTest(TestCase):
    def setUp(self):
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.kunde = Kunde.objects.create(name="Max Muster")

    def test_formular_im_seitenfenster_ohne_menue_und_einbettbar(self):
        r = self.client.get(reverse("kunden:neu") + "?inline=1")
        self.assertEqual(r["X-Frame-Options"], "SAMEORIGIN")
        self.assertNotContains(r, 'class="appkopf"')
        self.assertContains(r, "data-inline-schliessen")
        r = self.client.get(reverse("kunden:neu"))
        self.assertContains(r, 'class="appkopf"')
        r = self.client.get(reverse("belege:liste"))
        self.assertEqual(r["X-Frame-Options"], "DENY")            # alles andere bleibt gesperrt

    def test_kunde_inline_anlegen(self):
        r = self.client.post(reverse("kunden:neu") + "?inline=1", {
            "typ": "privat", "name": "Erika Neu", "ort": "Potsdam", "land": "DE", "rabatt_prozent": "0",
            "kontaktkanal": "keiner", "aktiv": "on"})
        d = inline_daten(r)
        k = Kunde.objects.get(name="Erika Neu")
        self.assertEqual((d["autivo"], d["art"], d["pk"]), ("angelegt", "kunde", k.pk))
        self.assertTrue(d["text"].endswith("Erika Neu, Potsdam"))

    def test_fahrzeug_inline_anlegen(self):
        r = self.client.post(reverse("kunden:fahrzeug_neu", args=[self.kunde.pk]) + "?inline=1",
                             {"kennzeichen": "P-EN 5", "hersteller": "Skoda", "modell": "Octavia"})
        d = inline_daten(r)
        self.assertEqual((d["art"], d["kunde"]), ("fahrzeug", self.kunde.pk))
        self.assertEqual(Fahrzeug.objects.get(pk=d["pk"]).kunde, self.kunde)

    def test_artikel_inline_mit_vorbelegung(self):
        b = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        r = self.client.post(reverse("belege:platz_zeile", args=[b.pk]), {"code": "0986494104", "menge": "1"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["nicht_gefunden"], "0986494104")     # Belegerfassung bietet „Neuer Artikel“ an
        self.assertFalse(b.positionen.exists())
        r = self.client.get(reverse("artikel:neu") + "?inline=1&artikelnummer=0986494104&bezeichnung=Bremsbel%C3%A4ge")
        self.assertContains(r, 'value="0986494104"')
        self.assertContains(r, 'value="Bremsbeläge"')

    def test_artikel_inline_anlegen_nur_mit_rolle(self):
        r = self.client.post(reverse("artikel:neu") + "?inline=1", {
            "artikelnummer": "BOS-1", "bezeichnung": "Bremsbelagsatz", "einheit": "Stk", "steuersatz": "19.00",
            "ek_netto": "20", "vk_netto": "40", "pfand_netto": "0", "mindestbestand": "0", "aktiv": "on"})
        d = inline_daten(r)
        self.assertEqual((d["art"], d["artikelnummer"]), ("artikel", "BOS-1"))
        theke = User.objects.create_user("theke", password="x")
        theke.groups.add(Group.objects.get_or_create(name="Theke")[0])
        self.client.force_login(theke)
        b = Beleg.objects.create(typ=Beleg.RECHNUNG)
        r = self.client.get(reverse("belege:platz_kunde", args=[0]) + f"?reg=rechnungen&beleg={b.pk}")
        self.assertNotContains(r, "data-url-artikel-neu")         # Artikel anlegen nur Lager/Büro
        self.assertNotContains(r, "Neuer Artikel anlegen")
        self.client.force_login(self.chef)
        r = self.client.get(reverse("belege:platz_kunde", args=[0]) + f"?reg=rechnungen&beleg={b.pk}")
        self.assertContains(r, "data-url-artikel-neu")

    def test_weiter_nur_intern(self):
        r = self.client.post(reverse("kunden:neu") + "?weiter=https://boese.example/", {
            "typ": "privat", "name": "X", "land": "DE", "rabatt_prozent": "0", "kontaktkanal": "keiner"})
        self.assertNotIn("boese.example", r["Location"])
