"""E5d: Touren, Fahrten, Kommissionierliste, Fahrer-App mit Zustellnachweis."""
import base64
import shutil
import tempfile
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from belege import logik as beleg_logik
from belege.models import Beleg
from kunden.models import Kunde
from lager.models import Lagerbewegung, Lagerplatz, buchen

from . import logik
from .models import Stopp, Tour, Tourfahrt

# 1×1-PNG
PNG = "data:image/png;base64," + base64.b64encode(
    bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                  "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")).decode()


class TourTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.buero = User.objects.create_user("buero_t", password="x", is_superuser=True)
        self.fahrer = User.objects.create_user("fahrer_t", password="x")
        self.fahrer.groups.add(Group.objects.get(name="Fahrer"))
        self.tour = Tour.objects.create(name="Nord", wochentage="0,1,2,3,4,5,6", fahrer=self.fahrer)
        self.kunde = Kunde.objects.create(name="Werkstatt Nord", strasse="Weg 1", plz="11111", ort="Nordstadt",
                                          mobil="0171 1", wunschtour=self.tour)
        self.fremd = Kunde.objects.create(name="Abholer", ort="Hier")
        platz = Lagerplatz.objects.create(bezeichnung="A-01")
        self.a = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10"), standard_lagerplatz=platz)
        self.b = Artikel.objects.create(artikelnummer="Z9", bezeichnung="Zündkerze", vk_netto=D("5"))
        buchen(self.a, 20, Lagerbewegung.ZUGANG)
        buchen(self.b, 20, Lagerbewegung.ZUGANG)
        self.ls1 = self._ls(self.kunde, (self.a, 2), (self.b, 4))
        self.ls2 = self._ls(self.kunde, (self.a, 1))
        self.ls_fremd = self._ls(self.fremd, (self.b, 1))

    def _ls(self, kunde, *positionen):
        ls = Beleg.objects.create(typ=Beleg.LIEFERSCHEIN, kunde=kunde)
        for artikel, menge in positionen:
            beleg_logik.artikel_hinzufuegen(ls, artikel, D(menge))
        return beleg_logik.abschliessen(ls, self.buero)

    def test_vorschlaege_und_planung(self):
        self.assertEqual(set(logik.offene_belege(self.tour)), {self.ls1, self.ls2})
        self.client.force_login(self.buero)
        heute = timezone.localdate().isoformat()
        seite = self.client.get(reverse("touren:planung"), {"datum": heute})
        self.assertContains(seite, self.ls1.nummer)
        self.assertContains(seite, "Abholer")  # Kunde ohne Tour wird gesondert gezeigt
        self.client.post(reverse("touren:planung"), {"datum": heute, "tour": self.tour.pk, "aktion": "zuordnen",
                                                     "beleg": [self.ls1.pk, self.ls2.pk]})
        fahrt = Tourfahrt.objects.get()
        self.assertEqual(fahrt.fahrer, self.fahrer)
        self.assertEqual([s.beleg for s in fahrt.stopps.all()], [self.ls1, self.ls2])
        self.assertFalse(logik.offene_belege(self.tour).exists())
        # per Belegnummer dazu, Reihenfolge ändern
        self.client.post(reverse("touren:planung"), {"datum": heute, "tour": self.tour.pk, "aktion": "nummer",
                                                     "nummer": self.ls_fremd.nummer})
        letzter = fahrt.stopps.last()
        self.client.post(reverse("touren:planung"), {"datum": heute, "stopp": letzter.pk, "aktion": "hoch"})
        self.assertEqual([s.beleg for s in fahrt.stopps.all()], [self.ls1, self.ls_fremd, self.ls2])
        # Gleicher Beleg auf eine andere Fahrt -> Fehler
        andere = Tour.objects.create(name="Süd")
        with self.assertRaises(logik.TourFehler):
            logik.zuordnen(logik.fahrt_fuer(andere, timezone.localdate()), [self.ls1])

    def test_pickliste(self):
        fahrt = logik.fahrt_fuer(self.tour, timezone.localdate())
        logik.zuordnen(fahrt, [self.ls1, self.ls2])
        sammel, kisten = logik.pickliste(fahrt)
        filter_zeile = next(z for z in sammel if z["nummer"] == "F1")
        self.assertEqual((filter_zeile["menge"], filter_zeile["lagerplatz"], filter_zeile["kisten"]), (D("3"), "A-01", [1, 2]))
        self.assertEqual(sammel[0]["nummer"], "F1")  # mit Lagerplatz zuerst
        self.assertEqual(len(kisten), 2)
        self.client.force_login(self.buero)
        self.assertContains(self.client.get(reverse("touren:pickliste", args=[fahrt.pk])), "Kiste 2")

    def test_fahrer_app_zustellen(self):
        fahrt = logik.fahrt_fuer(self.tour, timezone.localdate())
        logik.zuordnen(fahrt, [self.ls1, self.ls2])
        s1, s2 = fahrt.stopps.all()
        self.client.force_login(self.fahrer)
        # Startseite der Fahrer-App zeigt „Meine Tour heute“ mit der Fahrt
        self.assertContains(self.client.get(reverse("touren:fahrer")), reverse("touren:fahrer_fahrt", args=[fahrt.pk]))
        seite = self.client.get(reverse("touren:fahrer_stopp", args=[s1.pk]))
        self.assertContains(seite, "Nordstadt")
        self.assertContains(seite, "tel:0171 1")
        with self.settings(MEDIA_ROOT=self.media):
            # Zugestellt ohne Unterschrift/Foto geht nicht
            self.client.post(reverse("touren:fahrer_stopp", args=[s1.pk]), {"status": "geliefert"})
            s1.refresh_from_db()
            self.assertEqual(s1.status, Stopp.OFFEN)
            self.client.post(reverse("touren:fahrer_stopp", args=[s1.pk]),
                             {"status": "geliefert", "empfaenger": "Herr Nord", "unterschrift": PNG})
            s1.refresh_from_db()
            self.assertEqual((s1.status, s1.empfaenger, s1.fahrer), (Stopp.GELIEFERT, "Herr Nord", self.fahrer))
            self.assertTrue(s1.unterschrift.name.endswith(".png"))
            fahrt.refresh_from_db()
            self.assertEqual(fahrt.status, Tourfahrt.UNTERWEGS)
            foto = SimpleUploadedFile("ware.jpg", b"\xff\xd8\xff\xe0fakejpeg", content_type="image/jpeg")
            self.client.post(reverse("touren:fahrer_stopp", args=[s2.pk]), {"status": "nicht_da", "foto": foto})
            s2.refresh_from_db()
            self.assertEqual(s2.status, Stopp.NICHT_ANGETROFFEN)
            fahrt.refresh_from_db()
            self.assertEqual(fahrt.status, Tourfahrt.FERTIG)  # alle Stopps erledigt
            # Nachweis im Büro und am Beleg
            self.client.force_login(self.buero)
            self.assertEqual(self.client.get(reverse("touren:stopp_datei", args=[s1.pk, "unterschrift"])).status_code, 200)
            self.assertContains(self.client.get(reverse("belege:detail", args=[self.ls1.pk]) + "?details=1"), "Herr Nord")
        # nicht angetroffen -> wieder planbar
        self.assertEqual(list(logik.offene_belege(self.tour)), [self.ls2])

    def test_unterschrift_wird_geprueft(self):
        fahrt = logik.fahrt_fuer(self.tour, timezone.localdate())
        logik.zuordnen(fahrt, [self.ls1])
        s = fahrt.stopps.get()
        for falsch in ("data:text/html;base64,PGgxPg==", "data:image/png;base64,PGgxPg=="):
            with self.assertRaises(logik.TourFehler):
                logik.zustellen(s, Stopp.GELIEFERT, self.fahrer, unterschrift=falsch)

    def test_fahrer_sieht_nur_fahrer_app(self):
        self.client.force_login(self.fahrer)
        for url in (reverse("touren:planung"), reverse("kasse:kasse"), reverse("start")):
            self.assertRedirects(self.client.get(url), reverse("touren:fahrer"), fetch_redirect_response=False)
        app = self.client.get(reverse("touren:fahrer"))
        self.assertContains(app, "Meine Tour heute")
        self.assertNotContains(app, "Kasse</span>")

    def test_tour_formular(self):
        self.client.force_login(self.buero)
        self.client.post(reverse("touren:tour_neu"), {"name": "Süd", "tage": ["1", "3"], "abfahrt": "10:30", "aktiv": "on"})
        t = Tour.objects.get(name="Süd")
        self.assertEqual((t.wochentage, t.tage_text), ("1,3", "Di, Do"))
