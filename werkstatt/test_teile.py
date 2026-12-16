"""Tests: Teile im Werkstattauftrag – Reservierung, verfügbarer Bestand, Rechnung über belege.logik, Lagerbuchung."""
from decimal import Decimal

from django.urls import reverse

from artikel.models import Artikel
from belege import logik
from belege.models import Beleg
from kern.rollen import THEKE, WERKSTATT
from lager.models import Lagerbewegung, buchen

from . import auftraege, ereignisse, termine
from .auftraege import AuftragFehler
from .models import Auftrag, LeistungsTeil, Reservierung, verfuegbar
from .test_termine import Basis
from .tests import benutzer


class TeileBasis(Basis):
    def setUp(self):
        super().setUp()
        self.filter = Artikel.objects.create(artikelnummer="OF-1", bezeichnung="Ölfilter", hersteller="Mann",
                                             ek_netto=Decimal("4.00"), vk_netto=Decimal("10.00"))
        buchen(self.filter, Decimal("3"), Lagerbewegung.ZUGANG, "Start")
        self.termin = termine.buchen(self.kunde, [self.oel], self.um(9), fahrzeug=self.fz)
        ereignisse.termin_gebucht(self.termin)
        self.a = Auftrag.objects.get(termin=self.termin)


class ReservierungTests(TeileBasis):
    def test_teil_reserviert_bestand_bleibt(self):
        p, fehlt = auftraege.teil_hinzufuegen(self.a, self.filter, Decimal("2"))
        self.filter.refresh_from_db()
        self.assertEqual(fehlt, 0)
        self.assertEqual(self.filter.bestand, Decimal("3"))
        self.assertEqual(verfuegbar(self.filter), Decimal("1"))
        self.assertEqual((p.einzelpreis_netto, p.ek_netto), (Decimal("10.00"), Decimal("4.00")))

    def test_fehlmenge_wird_gemeldet(self):
        _, fehlt = auftraege.teil_hinzufuegen(self.a, self.filter, Decimal("5"))
        self.assertEqual(fehlt, Decimal("2"))

    def test_kundenrabatt(self):
        self.kunde.rabatt_prozent = Decimal("10")
        self.kunde.save()
        p, _ = auftraege.teil_hinzufuegen(self.a, self.filter)
        self.assertEqual(p.einzelpreis_netto, Decimal("9.00"))

    def test_position_loeschen_gibt_frei(self):
        p, _ = auftraege.teil_hinzufuegen(self.a, self.filter, Decimal("2"))
        auftraege.position_entfernen(self.a, p)
        self.assertEqual(verfuegbar(self.filter), Decimal("3"))

    def test_storno_gibt_frei(self):
        auftraege.teil_hinzufuegen(self.a, self.filter, Decimal("2"))
        auftraege.status_setzen(self.a, Auftrag.STORNIERT)
        self.assertEqual(verfuegbar(self.filter), Decimal("3"))

    def test_leistung_mit_teilen_bringt_teile_mit(self):
        LeistungsTeil.objects.create(leistung=self.oel, artikel=self.filter, menge=Decimal("1"))
        t = termine.buchen(self.kunde, [self.oel], self.um(11), fahrzeug=self.fz)
        ereignisse.termin_gebucht(t)
        a = Auftrag.objects.get(termin=t)
        self.assertTrue(a.positionen.filter(artikel=self.filter).exists())
        self.assertTrue(Reservierung.objects.filter(auftrag=a, artikel=self.filter).exists())


class RechnungTests(TeileBasis):
    def test_rechnung_aus_auftrag_bucht_lager_beim_abschluss(self):
        auftraege.teil_hinzufuegen(self.a, self.filter, Decimal("2"))
        u = benutzer("theke", THEKE)
        beleg = auftraege.rechnung_erstellen(self.a, u)
        self.assertEqual(beleg.typ, Beleg.RECHNUNG)
        self.assertEqual(beleg.kunde, self.kunde)
        self.assertIn(self.a.nummer, beleg.bemerkung)
        self.assertIn("MS-AB 123", beleg.bemerkung)
        self.assertEqual(beleg.positionen.count(), 2)  # Lohn Ölwechsel + Filter
        self.assertEqual(auftraege.summen(self.a)["brutto"], beleg.summen["brutto"])
        self.assertFalse(auftraege.offen_fuer_aenderungen(Auftrag.objects.get(pk=self.a.pk)))
        self.assertEqual(verfuegbar(self.filter), Decimal("1"))  # Entwurf: noch reserviert
        logik.abschliessen(beleg, u)
        self.filter.refresh_from_db()
        self.assertEqual(self.filter.bestand, Decimal("1"))
        self.assertEqual(verfuegbar(self.filter), Decimal("1"))  # nicht doppelt abgezogen
        self.assertEqual(auftraege.rechnung_erstellen(self.a, u), beleg)  # kein zweiter Beleg

    def test_ohne_positionen_keine_rechnung(self):
        self.a.positionen.all().delete()
        with self.assertRaises(AuftragFehler):
            auftraege.rechnung_erstellen(self.a, None)


class SeitenTests(TeileBasis):
    def test_teil_suchen_hinzufuegen_rechnung(self):
        self.client.force_login(benutzer("theke", THEKE))
        url = reverse("werkstatt:auftrag", args=[self.a.pk])
        self.assertContains(self.client.get(url + "?tq=lfilt"), "OF-1")
        self.client.post(url, {"aktion": "teil", "artikel": self.filter.pk, "menge": "1"})
        self.assertTrue(self.a.positionen.filter(artikel=self.filter).exists())
        antwort = self.client.post(url, {"aktion": "rechnung"})
        self.a.refresh_from_db()
        self.assertRedirects(antwort, reverse("belege:detail", args=[self.a.beleg_id]), fetch_redirect_response=False)

    def test_werkstatt_darf_keine_rechnung(self):
        self.client.force_login(benutzer("mech", WERKSTATT))
        self.client.post(reverse("werkstatt:auftrag", args=[self.a.pk]), {"aktion": "rechnung"})
        self.a.refresh_from_db()
        self.assertIsNone(self.a.beleg_id)
