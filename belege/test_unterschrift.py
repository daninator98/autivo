"""Unterschrift an der Theke: Anfrage, Tablet, Link ohne Login, Beleg-Druck, Einwilligung, Unveränderbarkeit."""
import base64
import shutil
import tempfile

from django.test import override_settings
from django.urls import reverse

from belege import unterschrift as u
from belege.models import Beleg, Unterschrift, Unterschriftanfrage, UnterschriftGesperrt
from belege.test_e5b import Grund

# kleinstes gültiges PNG (1x1)
PNG = ("data:image/png;base64," + base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")).decode())


class UnterschriftTest(Grund):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.einst = override_settings(MEDIA_ROOT=self.media)
        self.einst.enable()

    def tearDown(self):
        self.einst.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def test_ablauf_beleg_mit_link_ohne_login(self):
        r = self.client.post(reverse("belege:unterschrift_anfordern", args=[self.re.pk]))
        a = Unterschriftanfrage.objects.get()
        self.assertRedirects(r, reverse("belege:unterschrift_warten", args=[a.pk]))
        seite = self.client.get(r.url)
        self.assertContains(seite, "<svg")                       # QR-Code
        self.assertFalse(self.client.get(reverse("belege:unterschrift_status", args=[a.pk])).json()["fertig"])
        # Tablet holt sich die offene Anfrage
        url = self.client.get(reverse("belege:unterschrift_tablet") + "?naechste=1").json()["url"]
        self.assertIn("/unterschrift/", url)
        self.client.logout()                                      # Kunde unterschreibt ohne Anmeldung
        seite = self.client.get(url)
        self.assertContains(seite, self.re.nummer)
        self.assertContains(seite, "Ölfilter")
        self.assertNotContains(seite, "Rohertrag")
        self.assertContains(self.client.post(url, {"name": "Max Muster", "unterschrift": ""}), "Bitte im Feld unterschreiben")
        self.assertContains(self.client.post(url, {"name": "Max Muster", "unterschrift": PNG}), "Vielen Dank")
        s = Unterschrift.objects.get()
        self.assertEqual((s.beleg, s.name), (self.re, "Max Muster"))
        self.assertIn(f"Rechnung {self.re.nummer}", s.text)
        self.assertContains(self.client.post(url, {"name": "Noch mal", "unterschrift": PNG}), "bereits geleistet")
        self.assertEqual(Unterschrift.objects.count(), 1)
        # Mitarbeiter sieht: fertig, Druck mit Unterschrift, Bild nur mit Login
        self.assertEqual(self.client.get(reverse("belege:unterschrift_bild", args=[s.pk])).status_code, 302)
        self.client.force_login(self.user)
        self.assertTrue(self.client.get(reverse("belege:unterschrift_status", args=[a.pk])).json()["fertig"])
        self.assertEqual(self.client.get(reverse("belege:unterschrift_tablet") + "?naechste=1").json()["url"], "")
        druck = self.client.get(reverse("belege:druck", args=[self.re.pk]))
        self.assertContains(druck, "data:image/png;base64,")
        self.assertContains(druck, "Max Muster")
        self.assertEqual(self.client.get(reverse("belege:unterschrift_bild", args=[s.pk]))["Content-Type"], "image/png")

    def test_unveraenderbar(self):
        a = u.anfordern(self.user, beleg=self.re)
        s = u.unterschreiben(a, PNG, "Max")
        s.name = "Anders"
        with self.assertRaises(UnterschriftGesperrt):
            s.save()
        with self.assertRaises(UnterschriftGesperrt):
            s.delete()

    def test_nur_abgeschlossene_belege(self):
        entwurf = Beleg.objects.create(typ=Beleg.LIEFERSCHEIN, kunde=self.kunde)
        with self.assertRaises(u.UnterschriftFehler):
            u.anfordern(self.user, beleg=entwurf)

    def test_link_falsch_oder_abgebrochen(self):
        self.assertEqual(self.client.get("/unterschrift/falsch/").status_code, 404)
        a = u.anfordern(self.user, beleg=self.re)
        self.client.post(reverse("belege:unterschrift_warten", args=[a.pk]))     # Abbrechen
        self.client.logout()
        self.assertContains(self.client.get(u.link(a, absolut=False)), "abgebrochen")

    def test_einwilligung_mit_kanaelen(self):
        r = self.client.post(reverse("belege:einwilligung_anfordern", args=[self.kunde.pk]))
        a = Unterschriftanfrage.objects.get()
        self.assertRedirects(r, reverse("belege:unterschrift_warten", args=[a.pk]))
        self.client.logout()
        url = u.link(a, absolut=False)
        self.assertContains(self.client.get(url), "Datenschutz")
        self.client.post(url, {"name": "Erika", "unterschrift": PNG, "kanal": ["email", "whatsapp", "fax"]})
        self.kunde.refresh_from_db()
        self.assertTrue(self.kunde.darf_kontaktieren("email"))
        self.assertTrue(self.kunde.darf_kontaktieren("whatsapp"))
        self.assertFalse(self.kunde.darf_kontaktieren("sms"))
        self.assertEqual(self.kunde.einwilligung("email").quelle, "unterschrift")
        s = Unterschrift.objects.get()
        self.assertIn("E-Mail, WhatsApp", s.text)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("kunden:detail", args=[self.kunde.pk])), "Einwilligung unterschreiben lassen")


del Grund
