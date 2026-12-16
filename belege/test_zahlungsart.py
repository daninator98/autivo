"""Zahlungsart: Standard am Kunden, im Beleg überschreibbar, beim Abschluss festgeschrieben."""
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from kern.models import Firma
from kunden.models import Fahrzeug, Kunde
from lager.models import Lagerbewegung, buchen
from sepa import logik as sepa_logik
from sepa.models import SepaMandat

from . import logik
from .models import Beleg


class ZahlungsartTest(TestCase):
    def setUp(self):
        f = Firma.laden()
        f.name, f.zahlungsziel_tage = "Demo", 14
        f.save()
        self.chef = User.objects.create_superuser("chef", password="x")
        self.kunde = Kunde.objects.create(name="Werkstatt Müller", zahlungsziel_tage=30)
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10"))
        buchen(self.filter, 50, Lagerbewegung.ZUGANG)

    def rechnung(self, zahlungsart="", abschliessen=True):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde, zahlungsart=zahlungsart)
        logik.artikel_hinzufuegen(re, self.filter, D("1"))
        return logik.abschliessen(re, self.chef) if abschliessen else re

    def test_automatisch_ohne_und_mit_mandat(self):
        self.assertEqual(self.rechnung(abschliessen=False).zahlungsart_wirksam, "rechnung")
        SepaMandat.objects.create(kunde=self.kunde, kontoinhaber="Müller", iban="DE89 3704 0044 0532 0130 00",
                                  unterschrieben_am=date(2026, 11, 1))
        re = self.rechnung()
        self.assertEqual(re.zahlungsart, "")                       # automatisch bleibt automatisch (wie bisher)
        self.assertEqual(re.zahlungsart_wirksam, "lastschrift")
        self.assertEqual(re.faellig_am, timezone.localdate() + timezone.timedelta(days=30))

    def test_kundenstandard_wird_beim_abschluss_festgeschrieben(self):
        self.kunde.zahlungsart = "bar"
        self.kunde.save()
        re = self.rechnung()
        self.assertEqual(re.zahlungsart, "bar")
        self.assertEqual(re.faellig_am, timezone.localdate())      # bar = sofort fällig
        self.kunde.zahlungsart = "rechnung"
        self.kunde.save()
        re.refresh_from_db()
        self.assertEqual(re.zahlungsart_wirksam, "bar")            # alter Beleg bleibt, wie er war

    def test_beleg_ueberschreibt_kunden_und_kette_uebernimmt(self):
        self.kunde.zahlungsart = "lastschrift"
        self.kunde.save()
        au = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=self.kunde, zahlungsart="vorkasse")
        logik.artikel_hinzufuegen(au, self.filter, D("1"))
        au = logik.abschliessen(au, self.chef)
        re = logik.weiterfuehren(au, Beleg.RECHNUNG, self.chef)
        self.assertEqual(re.zahlungsart, "vorkasse")
        re = logik.abschliessen(re, self.chef)
        self.assertEqual(re.faellig_am, timezone.localdate())

    def test_sepa_zieht_ausdruecklich_andere_zahlungsart_nicht_ein(self):
        SepaMandat.objects.create(kunde=self.kunde, kontoinhaber="Müller", iban="DE89 3704 0044 0532 0130 00",
                                  unterschrieben_am=date(2026, 11, 1))
        auto, lastschrift = self.rechnung(), self.rechnung("lastschrift")
        self.rechnung("bar"), self.rechnung("rechnung")
        self.assertEqual({k["rechnung"] for k in sepa_logik.kandidaten()}, {auto, lastschrift})

    def test_druck_und_formular(self):
        self.client.force_login(self.chef)
        re = self.rechnung("karte")
        r = self.client.get(reverse("belege:druck", args=[re.pk]))
        self.assertContains(r, "EC-/Kreditkarte – zahlbar sofort")
        self.assertNotContains(r, "per SEPA-Lastschrift")
        entwurf = self.rechnung("lastschrift", abschliessen=False)
        r = self.client.get(reverse("belege:detail", args=[entwurf.pk]) + "?details=1")
        self.assertContains(r, 'name="kopf-zahlungsart"')
        self.assertContains(r, "kein aktives Mandat")
        r = self.client.get(reverse("belege:detail", args=[re.pk]) + "?details=1")
        self.assertContains(r, "EC-/Kreditkarte")
        r = self.client.get(reverse("kunden:detail", args=[self.kunde.pk]))
        self.assertContains(r, "automatisch")


class FahrzeugDatenTest(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("chef", password="x"))
        self.kunde = Kunde.objects.create(name="Max Muster")

    def test_neue_felder_speichern_und_anzeigen(self):
        r = self.client.post(reverse("kunden:fahrzeug_neu", args=[self.kunde.pk]), {
            "kennzeichen": "B-AB 123", "hersteller": "VW", "modell": "Golf VII", "motorcode": " clha ",
            "getriebecode": "pqk", "km_stand": "123456", "hu_faellig": "2026-01-01"})
        self.assertEqual(r.status_code, 302)
        f = Fahrzeug.objects.get()
        self.assertEqual((f.motorcode, f.getriebecode, f.km_stand), ("CLHA", "PQK", 123456))
        self.assertEqual(f.km_datum, timezone.localdate())          # km-Datum automatisch
        self.assertTrue(f.hu_ueberfaellig)
        r = self.client.get(reverse("kunden:detail", args=[self.kunde.pk]))
        self.assertContains(r, "Motor CLHA")
        self.assertContains(r, "überfällig")
