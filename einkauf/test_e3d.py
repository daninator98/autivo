"""E3d: Rückstandsliste, Streckengeschäft, Reklamationen, Lieferanten-Retouren."""
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from belege.models import Beleg, Position
from kern.models import Firma
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from . import logik
from . import reklamation as rk
from .models import (
    Bestellposition,
    Bestellung,
    Lieferant,
    Lieferantenartikel,
    Reklamation,
    ReklamationEreignis,
    Retoure,
    bestellt_offen,
)

MEDIA = tempfile.mkdtemp()


class Basis(TestCase):
    def setUp(self):
        Firma.laden()
        self.user = User.objects.create_superuser("chef")
        self.client.force_login(self.user)
        self.l = Lieferant.objects.create(name="Nord", lieferzeit_tage=2)
        self.a = Artikel.objects.create(artikelnummer="A1", bezeichnung="Bremsscheibe", ek_netto=D("30"), vk_netto=D("50"))
        self.la = Lieferantenartikel.objects.create(lieferant=self.l, artikel=self.a, lieferanten_artnr="N-1",
                                                    bezeichnung="Bremsscheibe", ek_netto=D("28"))


class RueckstandTest(Basis):
    def test_liste_und_druck(self):
        b = Bestellung.objects.create(lieferant=self.l, nummer="BE-7", status=Bestellung.TEILGELIEFERT,
                                      bestellt_am=timezone.now() - timedelta(days=5))
        Bestellposition.objects.create(bestellung=b, artikel=self.a, bezeichnung="Bremsscheibe", menge=D("4"), geliefert=D("1"))
        Bestellposition.objects.create(bestellung=b, artikel=self.a, bezeichnung="fertig", menge=D("1"), geliefert=D("1"))
        liste = logik.rueckstaende()
        self.assertEqual([(p.offen, p.alter_tage, p.ueberfaellig) for p in liste], [(D("3"), 5, True)])
        r = self.client.get(reverse("einkauf:rueckstaende"), {"nur": "ueberfaellig"})
        self.assertContains(r, "BE-7")
        self.assertContains(r, "1 überfällig")
        self.assertContains(self.client.get(reverse("einkauf:rueckstaende"), {"druck": "1", "lieferant": self.l.pk}),
                            "Rückstandsliste – Nord")


class StreckeTest(Basis):
    def test_strecke_eigener_entwurf_ohne_lagerwirkung(self):
        kunde = Kunde.objects.create(name="Werkstatt Meier", strasse="Hauptstr. 1", plz="12345", ort="Musterstadt")
        au = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=kunde)
        Position.objects.create(beleg=au, artikel=self.a, bezeichnung="Bremsscheibe", menge=D("2"), einzelpreis_netto=D("50"))
        logik.in_bestellung_legen(self.la, 1, self.user)                         # normaler Lagerentwurf
        self.client.post(reverse("einkauf:fuer_auftrag", args=[au.pk]), {"strecke": "1"})
        strecke = Bestellung.objects.get(strecke=True)
        self.assertIn("Musterstadt", strecke.lieferanschrift)
        self.assertIn("direkt liefern", strecke.bemerkung)
        self.assertEqual(Bestellung.objects.filter(strecke=False).count(), 1)
        self.assertEqual(bestellt_offen(self.a), D("1"))                        # Strecke zählt nicht als Lagerzugang
        self.assertContains(self.client.get(reverse("einkauf:druck", args=[strecke.pk])), "Streckengeschäft")
        strecke.status, strecke.nummer, strecke.bestellt_am = Bestellung.BESTELLT, "BE-9", timezone.now()
        strecke.save()
        r = self.client.get(reverse("einkauf:bestellung", args=[strecke.pk]))
        self.assertContains(r, "Zustellung beim Kunden bestätigt")
        self.client.post(reverse("einkauf:wareneingang", args=[strecke.pk]), {"komplett": "1"})
        self.assertIn("Strecke BE-9", Lagerbewegung.objects.get().text)

    def test_strecke_ohne_kunde(self):
        au = Beleg.objects.create(typ=Beleg.AUFTRAG)
        Position.objects.create(beleg=au, artikel=self.a, bezeichnung="x", menge=D("1"), einzelpreis_netto=D("1"))
        r = self.client.post(reverse("einkauf:fuer_auftrag", args=[au.pk]), {"strecke": "1"}, follow=True)
        self.assertContains(r, "braucht der Beleg einen Kunden")
        self.assertFalse(Bestellung.objects.exists())


@override_settings(MEDIA_ROOT=MEDIA)
class ReklamationTest(Basis):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def test_ablauf_mit_retoure_und_gutschrift(self):
        b = Bestellung.objects.create(lieferant=self.l, nummer="BE-1", status=Bestellung.GELIEFERT, bestellt_am=timezone.now())
        Bestellposition.objects.create(bestellung=b, artikel=self.a, bezeichnung="x", menge=D("1"), geliefert=D("1"))
        buchen(self.a, D("3"), Lagerbewegung.ZUGANG, "Start")
        foto = SimpleUploadedFile("riss.jpg", b"\xff\xd8\xff\xe0 bild", content_type="image/jpeg")
        r = self.client.post(reverse("einkauf:reklamation_neu"), {"art": "defekt", "artikel_code": "A1", "menge": "1",
                                                                  "beschreibung": "Riss nach 200 km", "foto": foto})
        rek = Reklamation.objects.get()
        self.assertRedirects(r, reverse("einkauf:reklamation", args=[rek.pk]))
        self.assertEqual((rek.nummer[:2], rek.lieferant, rek.bezeichnung), ("RK", self.l, "A1 Bremsscheibe"))  # letzter Lieferant
        foto_url = reverse("einkauf:reklamation_foto", args=[rek.fotos.get().pk])
        self.assertEqual(b"".join(self.client.get(foto_url).streaming_content), b"\xff\xd8\xff\xe0 bild")
        self.client.post(reverse("einkauf:reklamation", args=[rek.pk]), {"aktion": "retoure"})
        retoure = Retoure.objects.get()
        self.assertEqual((retoure.positionen.get().ek_netto, retoure.positionen.get().lieferanten_artnr), (D("28"), "N-1"))
        self.assertIn(rek.nummer, retoure.grund)
        self.client.post(reverse("einkauf:retoure", args=[retoure.pk]), {"aktion": "versenden", "lager_buchen": "1"})
        retoure.refresh_from_db()
        self.assertEqual((retoure.status, retoure.nummer[:2]), (Retoure.VERSENDET, "RT"))
        self.assertEqual(Artikel.objects.get(pk=self.a.pk).bestand, D("2"))
        self.assertContains(self.client.get(reverse("einkauf:retoure_druck", args=[retoure.pk])), "Retourenschein")
        self.client.post(reverse("einkauf:retoure", args=[retoure.pk]), {"aktion": "gutgeschrieben", "betrag": "28,00"})
        retoure.refresh_from_db()
        rek.refresh_from_db()
        self.assertEqual((retoure.gutschrift_betrag, rek.status), (D("28.00"), Reklamation.GUTGESCHRIEBEN))
        self.assertIsNotNone(rek.erledigt_am)
        texte = list(rek.ereignisse.values_list("text", flat=True))
        self.assertEqual(len(texte), 4)                                         # angelegt, Retoure, versendet, Status
        self.assertContains(self.client.get(reverse("einkauf:reklamation", args=[rek.pk])), "Riss nach 200 km")

    def test_zeitleiste_unveraenderbar_und_status(self):
        rek = rk.anlegen(self.user, bezeichnung="Lampe", menge=D("1"))
        e = rek.ereignisse.get()
        e.text = "geändert"
        with self.assertRaises(ValueError):
            e.save()
        self.client.post(reverse("einkauf:reklamation", args=[rek.pk]), {"aktion": "status", "status": "ersetzt",
                                                                         "text": "Neue Lampe mitgegeben"})
        rek.refresh_from_db()
        self.assertEqual(rek.status, Reklamation.ERSETZT)
        self.assertIn("Neue Lampe", ReklamationEreignis.objects.last().text)
        self.assertNotContains(self.client.get(reverse("einkauf:reklamationen")), "Lampe")      # Standard: nur offene
        self.assertContains(self.client.get(reverse("einkauf:reklamationen"), {"status": "alle"}), "Lampe")

    def test_falsche_datei_und_ohne_teil(self):
        r = self.client.post(reverse("einkauf:reklamation_neu"), {"art": "defekt", "menge": "1"})
        self.assertContains(r, "Bitte Artikel oder Teil angeben")
        boese = SimpleUploadedFile("x.html", b"<script>", content_type="text/html")
        self.client.post(reverse("einkauf:reklamation_neu"), {"art": "defekt", "menge": "1", "bezeichnung": "x", "foto": boese})
        self.assertFalse(Reklamation.objects.exists())


class RetoureTest(Basis):
    def test_abgelehnt_ware_zurueck(self):
        buchen(self.a, D("5"), Lagerbewegung.ZUGANG, "Start")
        r = rk.retoure_entwurf(self.l, self.user)
        self.client.post(reverse("einkauf:retoure", args=[r.pk]), {"aktion": "hinzufuegen", "code": "A1", "menge": "2"})
        self.assertEqual(r.positionen.get().menge, D("2"))
        r = rk.retoure_versenden(r, self.user)
        with self.assertRaises(rk.ReklamationFehler):
            rk.position_hinzufuegen(r, self.a, 1)                               # nach Versand fest
        self.assertEqual(Artikel.objects.get(pk=self.a.pk).bestand, D("3"))
        rk.retoure_abschliessen(r, Retoure.ABGELEHNT, self.user, zurueck_ins_lager=True)
        self.assertEqual(Artikel.objects.get(pk=self.a.pk).bestand, D("5"))

    def test_ohne_lagerbuchung_und_leer(self):
        r = rk.retoure_entwurf(self.l, self.user)
        with self.assertRaises(rk.ReklamationFehler):
            rk.retoure_versenden(r, self.user)
        rk.position_hinzufuegen(r, self.a, 1)
        rk.retoure_versenden(r, self.user, lager_buchen=False)
        self.assertFalse(Lagerbewegung.objects.exists())
        self.assertContains(self.client.get(reverse("einkauf:retouren")), r.nummer)
