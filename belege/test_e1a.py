"""E1a: Kreditlimit, Skonto, Laufkunde, Kommission, Rabattausweisung."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from kern.models import Firma
from kern.rollen import BUERO, THEKE
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from . import logik
from .models import Beleg


class E1aTest(TestCase):
    def setUp(self):
        f = Firma.laden()
        f.name, f.zahlungsziel_tage = "Demo", 14
        f.save()
        self.chef = User.objects.create_superuser("chef", password="x")
        self.kunde = Kunde.objects.create(name="Werkstatt Müller", zahlungsziel_tage=30, strasse="Hauptstr. 1",
                                          plz="12345", ort="Musterstadt")
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("100"))
        buchen(self.filter, 50, Lagerbewegung.ZUGANG)

    def beleg(self, typ=Beleg.RECHNUNG, kunde="std", menge="1", **kw):
        b = Beleg.objects.create(typ=typ, kunde=self.kunde if kunde == "std" else kunde, **kw)
        logik.artikel_hinzufuegen(b, self.filter, D(menge))
        return b

    def benutzer(self, name, gruppe):
        u = User.objects.create_user(name, password="x")
        u.groups.add(Group.objects.get_or_create(name=gruppe)[0])
        return u

    # ---- Kreditlimit ----
    def test_kreditlimit_ohne_limit_keine_pruefung(self):
        self.assertIsNone(logik.kreditlimit(self.beleg()))

    def test_kreditlimit_blockiert_und_freigabe(self):
        self.kunde.kreditlimit = D("200")
        self.kunde.save()
        logik.abschliessen(self.beleg(), self.chef)                   # 119 € offen
        re = self.beleg()
        k = logik.kreditlimit(re)
        self.assertEqual(k["offen"], D("119.00"))
        self.assertTrue(k["ueber"])
        with self.assertRaises(logik.BelegFehler):
            logik.abschliessen(re, self.chef, kreditlimit_pruefen=True)
        re = logik.abschliessen(re, self.chef, kreditlimit_pruefen=True, kreditlimit_freigabe=True)
        self.assertEqual(re.status, Beleg.ABGESCHLOSSEN)

    def test_kreditlimit_nicht_fuer_angebot(self):
        self.kunde.kreditlimit = D("0")
        self.kunde.save()
        self.assertIsNone(logik.kreditlimit(self.beleg(typ=Beleg.ANGEBOT)))

    def test_kreditlimit_view_theke_gesperrt_buero_darf(self):
        self.kunde.kreditlimit = D("50")
        self.kunde.save()
        re = self.beleg()
        daten = {"details": "1", "kopf-kunde": self.kunde.pk, "kopf-zahlungsart": "", "abschliessen": "1",
                 "kreditlimit_freigabe": "1"}                  # Freigabe-Häkchen einer Theke-Kraft zählt nicht
        url = reverse("belege:detail", args=[re.pk]) + "?details=1"
        self.client.force_login(self.benutzer("theke", THEKE))
        seite = self.client.get(url)
        self.assertContains(seite, "Kreditlimit überschritten")
        self.assertNotContains(seite, "Trotzdem freigeben")
        self.client.post(url, daten, follow=True)
        re.refresh_from_db()
        self.assertEqual(re.status, Beleg.ENTWURF)
        self.client.force_login(self.benutzer("buero", BUERO))
        self.assertContains(self.client.get(url), "Trotzdem freigeben")
        self.client.post(url, daten, follow=True)
        re.refresh_from_db()
        self.assertEqual(re.status, Beleg.ABGESCHLOSSEN)

    # ---- Skonto ----
    def test_skonto_beim_abschluss(self):
        self.kunde.skonto_prozent, self.kunde.skonto_tage = D("2"), 10
        self.kunde.save()
        re = logik.abschliessen(self.beleg(), self.chef)
        self.assertEqual(re.skonto_prozent, D("2"))
        self.assertEqual(re.skonto_bis, timezone.localdate() + timedelta(days=10))
        self.assertEqual(re.skonto_betrag, D("2.38"))
        self.assertEqual(re.skonto_zahlbetrag, D("116.62"))
        druck = self.client_als_chef().get(reverse("belege:druck", args=[re.pk]))
        self.assertContains(druck, "2 % Skonto")
        self.assertContains(druck, "116,62")

    def test_kein_skonto_bei_barzahlung_oder_lastschrift(self):
        self.kunde.skonto_prozent, self.kunde.skonto_tage, self.kunde.zahlungsart = D("2"), 10, "bar"
        self.kunde.save()
        self.assertIsNone(logik.abschliessen(self.beleg(), self.chef).skonto_bis)
        re = logik.abschliessen(self.beleg(zahlungsart="lastschrift"), self.chef)
        self.assertIsNone(re.skonto_bis)

    # ---- Laufkunde ----
    def test_laufkunde_wird_anschrift_und_weitergefuehrt(self):
        au = self.beleg(typ=Beleg.AUFTRAG, kunde=None, laufkunde="Max Muster\nWeg 2\n12345 Ort")
        au = logik.abschliessen(au, self.chef)
        self.assertEqual(au.anschrift, "Max Muster\nWeg 2\n12345 Ort")
        re = logik.weiterfuehren(au, Beleg.RECHNUNG, self.chef)
        self.assertEqual(re.laufkunde, au.laufkunde)
        self.assertContains(self.client_als_chef().get(reverse("belege:druck", args=[re.pk])), "Max Muster")

    def test_ohne_kunde_und_laufkunde_barverkauf(self):
        self.assertEqual(logik.abschliessen(self.beleg(kunde=None), self.chef).anschrift, "Barverkauf")

    # ---- Kommission & Rabattausweisung ----
    def test_kommission_im_druck(self):
        re = self.beleg()
        p = re.positionen.get()
        p.kommission = "Golf Herr Meier"
        p.save()
        self.assertContains(self.client_als_chef().get(reverse("belege:druck", args=[re.pk])), "Kommission: Golf Herr Meier")

    def test_rabatt_ausweisen_aus(self):
        self.kunde.rabatt_ausweisen = False
        self.kunde.save()
        re = self.beleg()
        p = re.positionen.get()
        p.rabatt_prozent = D("10")
        p.save()
        self.assertFalse(re.zeige_rabatt)
        druck = self.client_als_chef().get(reverse("belege:druck", args=[re.pk]))
        self.assertNotContains(druck, "<th class=\"zahl\">Rabatt</th>", html=False)
        self.assertContains(druck, "90,00")
        re = logik.abschliessen(re, self.chef)
        self.kunde.rabatt_ausweisen = True
        self.kunde.save()
        re.refresh_from_db()
        self.assertFalse(re.zeige_rabatt)                              # beim Abschluss festgeschrieben

    def client_als_chef(self):
        self.client.force_login(self.chef)
        return self.client
