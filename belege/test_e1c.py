"""E1c: Positionsstatus – Reservierung, Rückstand, Nein-Verkauf."""
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel
from kern.models import Firma
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from . import logik
from .models import Beleg, NeinVerkauf, Position


class E1cTest(TestCase):
    def setUp(self):
        f = Firma.laden()
        f.name = "Demo"
        f.save()
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.kunde = Kunde.objects.create(name="Werkstatt Müller")
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10"))
        self.bremse = Artikel.objects.create(artikelnummer="B1", bezeichnung="Bremsscheibe", vk_netto=D("50"))
        buchen(self.filter, 5, Lagerbewegung.ZUGANG)

    def auftrag(self):
        au = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=self.kunde)
        p1 = logik.artikel_hinzufuegen(au, self.filter, D("2"))
        p2 = logik.artikel_hinzufuegen(au, self.bremse, D("2"))
        return au, p1, p2

    def post_editor(self, beleg, aktionen):
        """Aktion je Position wie in der Belegerfassung (Spalte „Aktion“) setzen."""
        wert = {Position.RESERVIERT: "reservieren", Position.RUECKSTAND: "bestellen", Position.VERKAUF: ""}
        r = None
        for pk, aktion in aktionen.items():
            r = self.client.post(reverse("belege:platz_zelle", args=[beleg.pk]),
                                 {"pos": pk, "feld": "aktion", "wert": wert.get(aktion, aktion)},
                                 content_type="application/json")
            self.assertEqual(r.status_code, 200, r.content)
        return r

    def test_reservierung_mindert_freien_bestand(self):
        au, p1, _ = self.auftrag()
        self.post_editor(au, {p1.pk: Position.RESERVIERT})
        p1.refresh_from_db()
        self.assertEqual(p1.status, Position.RESERVIERT)
        self.assertEqual(self.filter.bestand, D("5"))
        self.assertEqual(self.filter.frei, D("3"))
        au = logik.abschliessen(au, self.chef)
        self.assertEqual(self.filter.frei, D("3"))                 # Auftrag abgeschlossen: weiter zurückgelegt
        logik.weiterfuehren(au, Beleg.RECHNUNG, self.chef)
        self.assertEqual(self.filter.frei, self.filter.bestand)    # in Rechnung übernommen: Reservierung erledigt

    def test_rueckstand_bleibt_offen_und_wird_nachgeliefert(self):
        au, p1, p2 = self.auftrag()
        self.post_editor(au, {p2.pk: Position.RUECKSTAND})
        au = logik.abschliessen(au, self.chef)
        re = logik.weiterfuehren(au, Beleg.RECHNUNG, self.chef)
        self.assertEqual([p.artikelnummer for p in re.positionen.all()], ["F1"])
        self.assertEqual(re.positionen.get().quelle_id, p1.pk)
        seite = self.client.get(reverse("belege:rueckstaende"))
        self.assertContains(seite, "Bremsscheibe")
        self.assertContains(seite, "wartet")                         # kein Bestand
        buchen(self.bremse, 4, Lagerbewegung.ZUGANG)
        self.assertContains(self.client.get(reverse("belege:rueckstaende")), "lieferbar")
        r = self.client.post(reverse("belege:rueckstand_liefern", args=[au.pk, "LS"]))
        ls = Beleg.objects.get(typ=Beleg.LIEFERSCHEIN)
        self.assertRedirects(r, reverse("belege:detail", args=[ls.pk]), fetch_redirect_response=False)
        self.assertEqual([p.artikelnummer for p in ls.positionen.all()], ["B1"])
        self.assertEqual(ls.vorgaenger, au)
        self.assertNotContains(self.client.get(reverse("belege:rueckstaende")), "Bremsscheibe")
        self.client.post(reverse("belege:rueckstand_liefern", args=[au.pk, "LS"]))  # nichts mehr offen
        self.assertEqual(Beleg.objects.filter(typ=Beleg.LIEFERSCHEIN).count(), 1)

    def test_nein_verkauf_entfernt_position_und_protokolliert(self):
        an = Beleg.objects.create(typ=Beleg.ANGEBOT, kunde=self.kunde)
        p = logik.artikel_hinzufuegen(an, self.bremse, D("2"))
        logik.artikel_hinzufuegen(an, self.filter, D("1"))
        r = self.post_editor(an, {p.pk: "nein:zu_teuer"})
        self.assertContains(r, "Nein-Verkauf erfasst")
        self.assertFalse(Position.objects.filter(pk=p.pk).exists())
        self.assertEqual(an.positionen.count(), 1)
        n = NeinVerkauf.objects.get()
        self.assertEqual((n.grund, n.artikel, n.menge, n.preis_netto, n.kunde), ("zu_teuer", self.bremse, D("2"), D("50"), self.kunde))
        seite = self.client.get(reverse("belege:nein_verkaeufe"))
        self.assertContains(seite, "Bremsscheibe")
        self.assertContains(seite, "Zu teuer")

    def test_status_nur_im_auftrag_waehlbar(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        logik.artikel_hinzufuegen(re, self.filter, D("1"))
        wahl = [t for _, t in self.client.get(reverse("belege:platz_daten", args=[re.pk])).json()["zeilen"][0]["aktionen"]]
        self.assertNotIn("Reservieren", wahl)
        self.assertTrue(any(t.startswith("Nein-Verkauf") for t in wahl))
        au, _, _ = self.auftrag()
        wahl = [t for _, t in self.client.get(reverse("belege:platz_daten", args=[au.pk])).json()["zeilen"][0]["aktionen"]]
        self.assertIn("Reservieren", wahl)

    def test_rueckstand_im_druck(self):
        au, _, p2 = self.auftrag()
        self.post_editor(au, {p2.pk: Position.RUECKSTAND})
        self.assertContains(self.client.get(reverse("belege:druck", args=[au.pk])), "wird nachgeliefert")
