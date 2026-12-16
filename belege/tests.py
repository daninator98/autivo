from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from kern.models import Protokoll
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen, inventur

from . import logik
from .models import Beleg, BelegGesperrt, Zahlung


class BelegLogikTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("t", password="x")
        self.kunde = Kunde.objects.create(name="Werkstatt Test", rabatt_prozent=D("10"), zahlungsziel_tage=30)
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10.00"))
        self.batterie = Artikel.objects.create(
            artikelnummer="B1", bezeichnung="Batterie", vk_netto=D("100.00"), pfand_netto=D("7.50")
        )
        buchen(self.filter, 20, Lagerbewegung.ZUGANG)
        buchen(self.batterie, 5, Lagerbewegung.ZUGANG)

    def _rechnung(self):
        return Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde, erstellt_von=self.user)

    def test_pfand_wird_automatisch_hinzugefuegt(self):
        re = self._rechnung()
        logik.artikel_hinzufuegen(re, self.batterie, D("2"))
        pfand = re.positionen.get(ist_pfand=True)
        self.assertEqual(pfand.menge, D("2"))
        self.assertEqual(pfand.einzelpreis_netto, D("7.50"))
        self.assertEqual(pfand.rabatt_prozent, 0)  # Kein Rabatt auf Pfand

    def test_kundenwechsel_uebernimmt_rabatt(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG)
        logik.artikel_hinzufuegen(re, self.batterie, D("1"))
        hand = logik.artikel_hinzufuegen(re, self.filter, D("1"), rabatt_prozent=D("5"))
        re.kunde = self.kunde
        re.save()
        self.assertEqual(logik.kundenrabatt_uebernehmen(re, None), 1)
        self.assertEqual(re.positionen.get(artikel=self.batterie).rabatt_prozent, D("10"))
        self.assertEqual(re.positionen.get(ist_pfand=True).rabatt_prozent, 0)
        hand.refresh_from_db()
        self.assertEqual(hand.rabatt_prozent, D("5"))  # von Hand gesetzt, bleibt

    def test_kundenrabatt_und_summen(self):
        re = self._rechnung()
        logik.artikel_hinzufuegen(re, self.filter, D("3"))  # 3 × 10 € − 10 % = 27,00
        s = re.berechne_summen()
        self.assertEqual(s["netto"], D("27.00"))
        self.assertEqual(s["steuer"], D("5.13"))
        self.assertEqual(s["brutto"], D("32.13"))

    def test_abschluss_vergibt_lueckenlose_nummern_und_bucht_lager(self):
        r1, r2 = self._rechnung(), self._rechnung()
        logik.artikel_hinzufuegen(r1, self.filter, D("2"))
        logik.artikel_hinzufuegen(r2, self.batterie, D("1"))
        logik.abschliessen(r2, self.user)
        logik.abschliessen(r1, self.user)
        r1.refresh_from_db(); r2.refresh_from_db()
        self.assertEqual(r2.nummer, "RE10001")
        self.assertEqual(r1.nummer, "RE10002")
        self.assertEqual(self.filter.bestand, D("18"))
        self.assertEqual(self.batterie.bestand, D("4"))
        self.assertEqual(r1.faellig_am, timezone.localdate() + timezone.timedelta(days=30))
        self.assertEqual(r1.anschrift.splitlines()[0], "Werkstatt Test")

    def test_entwurf_ohne_positionen_kann_nicht_abgeschlossen_werden(self):
        with self.assertRaises(logik.BelegFehler):
            logik.abschliessen(self._rechnung(), self.user)

    def test_abgeschlossener_beleg_ist_unveraenderbar(self):
        re = self._rechnung()
        pos = logik.artikel_hinzufuegen(re, self.filter, D("1"))
        logik.abschliessen(re, self.user)
        re.refresh_from_db()
        re.bemerkung = "geändert"
        with self.assertRaises(BelegGesperrt):
            re.save()
        pos.refresh_from_db()
        pos.menge = D("5")
        with self.assertRaises(BelegGesperrt):
            pos.save()
        with self.assertRaises(BelegGesperrt):
            re.delete()
        with self.assertRaises(BelegGesperrt):
            logik.artikel_hinzufuegen(re, self.filter)

    def test_kette_lieferschein_rechnung_bucht_nur_einmal(self):
        ls = Beleg.objects.create(typ=Beleg.LIEFERSCHEIN, kunde=self.kunde)
        logik.artikel_hinzufuegen(ls, self.batterie, D("2"))
        logik.abschliessen(ls, self.user)
        self.assertEqual(self.batterie.bestand, D("3"))
        re = logik.weiterfuehren(Beleg.objects.get(pk=ls.pk), Beleg.RECHNUNG, self.user)
        self.assertEqual(re.positionen.count(), 2)
        pfand = re.positionen.get(ist_pfand=True)
        self.assertEqual(pfand.bezug.beleg_id, re.pk)  # Pfandbezug zeigt auf die neue Position
        logik.abschliessen(re, self.user)
        self.assertEqual(self.batterie.bestand, D("3"))  # keine doppelte Buchung

    def test_gutschrift_bucht_zurueck_und_reduziert_offenen_betrag(self):
        re = self._rechnung()
        logik.artikel_hinzufuegen(re, self.filter, D("2"))
        re = logik.abschliessen(re, self.user)
        gu = logik.weiterfuehren(re, Beleg.GUTSCHRIFT, self.user)
        gu = logik.abschliessen(gu, self.user)
        self.assertEqual(self.filter.bestand, D("20"))
        re.refresh_from_db()
        self.assertEqual(re.offen, D("0"))

    def test_offene_posten_mit_teilzahlung(self):
        re = self._rechnung()
        logik.artikel_hinzufuegen(re, self.filter, D("10"))  # 90,00 netto → 107,10 brutto
        re = logik.abschliessen(re, self.user)
        Zahlung.objects.create(rechnung=re, datum=timezone.localdate(), betrag=D("100.00"))
        self.assertEqual(re.offen, D("7.10"))

    def test_barverkauf_ueber_250_euro_braucht_kunden(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG)
        logik.artikel_hinzufuegen(re, self.batterie, D("3"))
        with self.assertRaises(logik.BelegFehler):
            logik.abschliessen(re, self.user)

    def test_falsche_kette_wird_abgelehnt(self):
        an = Beleg.objects.create(typ=Beleg.ANGEBOT, kunde=self.kunde)
        logik.artikel_hinzufuegen(an, self.filter)
        with self.assertRaises(logik.BelegFehler):
            logik.weiterfuehren(an, Beleg.AUFTRAG, self.user)  # Angebot noch nicht abgeschlossen
        an = logik.abschliessen(an, self.user)
        with self.assertRaises(logik.BelegFehler):
            logik.weiterfuehren(an, Beleg.GUTSCHRIFT, self.user)


class LagerTest(TestCase):
    def test_inventur_bucht_differenz_und_buchungen_sind_unveraenderbar(self):
        a = Artikel.objects.create(artikelnummer="X", bezeichnung="X")
        b = buchen(a, 10, Lagerbewegung.ZUGANG)
        from lager.models import Lagerplatz
        korrektur = inventur(a, Lagerplatz.standard(), D("7"))
        self.assertEqual(korrektur.menge, D("-3"))
        self.assertEqual(a.bestand, D("7"))
        with self.assertRaises(ValueError):
            b.delete()
        b.menge = D("1")
        with self.assertRaises(ValueError):
            b.save()


class ProtokollTest(TestCase):
    def test_aenderungen_werden_protokolliert(self):
        a = Artikel.objects.create(artikelnummer="P1", bezeichnung="Alt", vk_netto=D("1"))
        a.vk_netto = D("2")
        a.save()
        eintrag = Protokoll.objects.filter(objekt_id=str(a.pk), aktion="geändert").first()
        self.assertEqual(eintrag.aenderungen["VK netto"], ["1.00", "2"])


class OberflaecheTest(TestCase):
    """Rauchtest: alle Hauptseiten laden für den Chef, Rollen werden durchgesetzt."""

    def setUp(self):
        from django.core.management import call_command
        call_command("einrichten", verbosity=0)
        self.chef = User.objects.create_user("chef", password="x", is_superuser=True, is_staff=True)
        self.lager = User.objects.create_user("lager", password="x")
        self.lager.groups.add(Group.objects.get(name="Lager"))
        self.artikel = Artikel.objects.create(artikelnummer="A1", bezeichnung="Teil", vk_netto=D("5"), pfand_netto=D("1"))

    def test_seiten_laden(self):
        self.client.force_login(self.chef)
        for name in ["start", "artikel:liste", "artikel:neu", "artikel:import", "lager:journal", "lager:buchung",
                     "lager:inventur", "lager:mindestbestand", "lager:plaetze", "kunden:liste", "kunden:neu",
                     "belege:liste", "belege:offene_posten", "firma", "protokoll"]:
            with self.subTest(seite=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_rechnung_ueber_oberflaeche(self):
        self.client.force_login(self.chef)
        antwort = self.client.post(reverse("belege:neu", args=["RE"]))
        beleg = Beleg.objects.get()
        self.assertRedirects(antwort, reverse("belege:detail", args=[beleg.pk]), fetch_redirect_response=False)
        self.client.post(reverse("belege:platz_zeile", args=[beleg.pk]), {"code": "A1", "menge": "2"},
                         content_type="application/json")
        self.assertEqual(beleg.positionen.count(), 2)  # Artikel + Pfand
        self.assertEqual(self.client.get(reverse("belege:detail", args=[beleg.pk]), follow=True).status_code, 200)
        self.assertEqual(self.client.get(reverse("belege:druck", args=[beleg.pk])).status_code, 200)
        r = self.client.post(reverse("belege:platz_verarbeiten", args=[beleg.pk]), {"ziel": "abschliessen"},
                             content_type="application/json")
        self.assertTrue(r.json()["ok"], r.content)
        beleg.refresh_from_db()
        self.assertEqual(beleg.status, Beleg.ABGESCHLOSSEN)
        self.assertEqual(beleg.summe_brutto, D("14.28"))  # (10 + 2) × 1,19
        self.assertEqual(self.client.get(reverse("belege:detail", args=[beleg.pk]), follow=True).status_code, 200)

    def test_rolle_lager_darf_keine_belege(self):
        self.client.force_login(self.lager)
        self.assertRedirects(self.client.get(reverse("belege:liste")), reverse("start"))
        self.assertEqual(self.client.get(reverse("lager:journal")).status_code, 200)

    def test_anmeldung_erforderlich(self):
        antwort = self.client.get(reverse("start"))
        self.assertEqual(antwort.status_code, 302)
        self.assertIn(reverse("login"), antwort.url)
