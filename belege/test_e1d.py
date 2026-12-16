"""E1d: Liefer-/Rechnungsadressen und Sammelrechnung."""
from datetime import date, timedelta
from decimal import Decimal as D
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from kern.models import Firma
from kunden.models import Adresse, Kunde
from lager.models import Lagerbewegung, buchen

from . import logik
from .models import Beleg


class AdressenTest(TestCase):
    def setUp(self):
        f = Firma.laden()
        f.name = "Demo"
        f.save()
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.kunde = Kunde.objects.create(name="Autohaus Kern", strasse="Hauptstr. 1", plz="11111", ort="A-Stadt")
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10"))
        buchen(self.filter, 50, Lagerbewegung.ZUGANG)

    def beleg(self, typ=Beleg.RECHNUNG, **kw):
        b = Beleg.objects.create(typ=typ, kunde=self.kunde, **kw)
        logik.artikel_hinzufuegen(b, self.filter, D("1"))
        return b

    def test_adresse_anlegen_und_standard_einmalig(self):
        url = reverse("kunden:adresse_neu", args=[self.kunde.pk])
        daten = {"art": "rechnung", "name": "Kern Zentrale", "strasse": "Ring 5", "plz": "22222", "ort": "B-Stadt",
                 "land": "DE", "standard": "on"}
        self.assertRedirects(self.client.post(url, daten), reverse("kunden:detail", args=[self.kunde.pk]))
        self.client.post(url, {**daten, "name": "Kern Buchhaltung"})
        self.assertEqual(list(self.kunde.adressen.filter(standard=True).values_list("name", flat=True)), ["Kern Buchhaltung"])
        self.assertContains(self.client.get(reverse("kunden:detail", args=[self.kunde.pk])), "Kern Buchhaltung")

    def test_rechnungsadresse_wird_anschrift_lieferanschrift_festgeschrieben(self):
        Adresse.objects.create(kunde=self.kunde, art="rechnung", name="Kern Zentrale", strasse="Ring 5", plz="22222",
                               ort="B-Stadt", standard=True)
        filiale = Adresse.objects.create(kunde=self.kunde, art="liefer", name="Kern Filiale", strasse="Weg 9", plz="33333", ort="C-Dorf")
        re = self.beleg(lieferadresse=filiale)
        self.assertContains(self.client.get(reverse("belege:druck", args=[re.pk])), "Kern Zentrale")
        re = logik.abschliessen(re, self.chef)
        self.assertIn("Kern Zentrale", re.anschrift)
        self.assertIn("Kern Filiale", re.lieferanschrift)
        druck = self.client.get(reverse("belege:druck", args=[re.pk]))
        self.assertContains(druck, "Lieferanschrift:")
        self.assertContains(druck, "C-Dorf")
        # Lieferschein bekommt die Kundenanschrift, nicht die Rechnungsadresse
        ls = logik.abschliessen(self.beleg(typ=Beleg.LIEFERSCHEIN), self.chef)
        self.assertIn("Autohaus Kern", ls.anschrift)

    def test_lieferadresse_im_editor_nur_eigene(self):
        eigene = Adresse.objects.create(kunde=self.kunde, art="liefer", name="Filiale", strasse="Weg 9", plz="3", ort="C")
        fremd_kunde = Kunde.objects.create(name="Fremd")
        fremde = Adresse.objects.create(kunde=fremd_kunde, art="liefer", name="Fremd-Lager", strasse="X", plz="4", ort="D")
        au = self.beleg(typ=Beleg.AUFTRAG)
        seite = self.client.get(reverse("belege:detail", args=[au.pk]) + "?details=1")
        self.assertContains(seite, "Filiale")
        self.assertNotContains(seite, "Fremd-Lager")
        self.assertTrue(eigene.pk and fremde.pk)

    def test_benutzte_adresse_nicht_loeschbar(self):
        a = Adresse.objects.create(kunde=self.kunde, art="liefer", name="Filiale", strasse="Weg 9", plz="3", ort="C")
        logik.abschliessen(self.beleg(lieferadresse=a), self.chef)
        self.client.post(reverse("kunden:adresse_loeschen", args=[self.kunde.pk, a.pk]))
        self.assertTrue(Adresse.objects.filter(pk=a.pk).exists())


class SammelrechnungTest(TestCase):
    def setUp(self):
        f = Firma.laden()
        f.name = "Demo"
        f.save()
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.kunde = Kunde.objects.create(name="Werkstatt Müller")
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10"))
        buchen(self.filter, 50, Lagerbewegung.ZUGANG)

    def lieferschein(self, menge="1", kunde=None):
        ls = Beleg.objects.create(typ=Beleg.LIEFERSCHEIN, kunde=kunde or self.kunde)
        logik.artikel_hinzufuegen(ls, self.filter, D(menge))
        return logik.abschliessen(ls, self.chef)

    def test_sammelrechnung_ohne_doppelte_lagerbuchung(self):
        ls1, ls2 = self.lieferschein("2"), self.lieferschein("3")
        self.assertEqual(self.filter.bestand, D("45"))
        r = self.client.post(reverse("belege:sammelrechnung"), {"lieferschein": [ls1.pk, ls2.pk]})
        re = Beleg.objects.get(typ=Beleg.RECHNUNG)
        self.assertRedirects(r, reverse("belege:detail", args=[re.pk]), fetch_redirect_response=False)
        self.assertEqual([p.menge for p in re.positionen.all()], [D("2"), D("3")])
        self.assertIn(ls1.nummer, re.bemerkung)
        re = logik.abschliessen(re, self.chef)
        self.assertEqual(self.filter.bestand, D("45"))              # Lager nur einmal (durch die Lieferscheine)
        self.assertEqual(re.summe_netto, D("50.00"))
        druck = self.client.get(reverse("belege:druck", args=[re.pk]))
        self.assertContains(druck, f"Lieferschein {ls1.nummer} vom")
        self.assertContains(druck, f"Lieferschein {ls2.nummer} vom")

    def test_lieferschein_nie_doppelt_abgerechnet(self):
        ls = self.lieferschein()
        logik.sammelrechnung([ls], self.chef)                         # Entwurf reicht schon
        self.assertFalse(logik.offene_lieferscheine().exists())
        with self.assertRaises(logik.BelegFehler):
            logik.sammelrechnung([ls], self.chef)
        ls2 = self.lieferschein()
        logik.weiterfuehren(ls2, Beleg.RECHNUNG, self.chef)          # normaler Weg zählt auch
        self.assertFalse(logik.offene_lieferscheine().exists())

    def test_nur_ein_kunde_je_sammelrechnung(self):
        anderer = Kunde.objects.create(name="Andere GmbH")
        with self.assertRaises(logik.BelegFehler):
            logik.sammelrechnung([self.lieferschein(), self.lieferschein(kunde=anderer)], self.chef)

    def test_intervall_befehl(self):
        self.kunde.sammelrechnung = "monat"
        self.kunde.save()
        ls_alt = self.lieferschein()
        Beleg.objects.filter(pk=ls_alt.pk).update(datum=timezone.localdate().replace(day=1) - timedelta(days=3))
        self.lieferschein()                                           # aktueller Monat: noch nicht fällig
        ohne_intervall = Kunde.objects.create(name="Einzeln")
        self.lieferschein(kunde=ohne_intervall)
        out = StringIO()
        call_command("sammelrechnungen", stdout=out)
        self.assertIn("1 Sammelrechnung", out.getvalue())
        re = Beleg.objects.get(typ=Beleg.RECHNUNG)
        self.assertEqual(re.positionen.get().quelle.beleg_id, ls_alt.pk)
        call_command("sammelrechnungen", stdout=StringIO())         # idempotent
        self.assertEqual(Beleg.objects.filter(typ=Beleg.RECHNUNG).count(), 1)

    def test_faellig_bis(self):
        self.assertEqual(logik.faellig_bis("woche", date(2026, 12, 3)), date(2026, 11, 30))
        self.assertEqual(logik.faellig_bis("monat", date(2026, 12, 3)), date(2026, 12, 1))
        self.assertIsNone(logik.faellig_bis("", date(2026, 12, 3)))
