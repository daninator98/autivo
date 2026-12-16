"""Tests: Dashboard „Heute“ auf der Startseite."""
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from belege import logik
from belege.models import Beleg
from kern.rollen import BUERO, LAGER, WERKSTATT

from . import auftraege, ereignisse, heute, termine
from .models import Aufgabe, Auftrag
from .test_termine import Basis
from .tests import benutzer


class HeuteTests(Basis):
    def setUp(self):
        super().setUp()
        self.t = termine.buchen(self.kunde, [self.oel], self.um(9), fahrzeug=self.fz)
        ereignisse.termin_gebucht(self.t)
        self.a = Auftrag.objects.get(termin=self.t)

    def test_kennzahlen_des_tages(self):
        auftraege.status_setzen(self.a, Auftrag.ANGENOMMEN)
        auftraege.status_setzen(self.a, Auftrag.IN_ARBEIT)
        auftraege.status_setzen(self.a, Auftrag.FERTIG)
        Aufgabe.objects.create(text="Reifen holen", faellig_am=self.tag)
        h = heute.heute(self.tag)
        self.assertEqual(len(h["termine"]), 1)
        self.assertEqual(dict((s, n) for s, _, n in h["auftraege"])[Auftrag.FERTIG], 1)
        self.assertEqual(h["abholbereit"], [self.a])
        self.assertEqual(len(h["aufgaben"]), 1)

    def test_umsatz_und_rohertrag_mit_kasse(self):
        art = Artikel.objects.create(artikelnummer="X1", bezeichnung="Teil", ek_netto=Decimal("6"), vk_netto=Decimal("10"))
        u = benutzer("buero", BUERO)
        for typ in (Beleg.RECHNUNG, Beleg.KASSENBON):
            b = Beleg.objects.create(typ=typ, kunde=self.kunde if typ == Beleg.RECHNUNG else None)
            logik.artikel_hinzufuegen(b, art, Decimal("1"))
            logik.abschliessen(b, u)
        s = heute.umsatz_heute(timezone.localdate())
        self.assertEqual(s["umsatz"], Decimal("20.00"))
        self.assertEqual(s["rohertrag"], Decimal("8.00"))

    def test_dashboard_zeigt_block_nur_mit_rolle(self):
        self.client.force_login(benutzer("mech", WERKSTATT))
        self.assertContains(self.client.get(reverse("dashboard")), "Heute in der Werkstatt")
        self.assertNotContains(self.client.get(reverse("start")), "Heute in der Werkstatt")  # Startseite: nur Icons
        self.client.force_login(benutzer("lager", LAGER))
        self.assertNotContains(self.client.get(reverse("dashboard")), "Heute in der Werkstatt")

    def test_aufgabe_erledigt_fuehrt_zur_startseite(self):
        a = Aufgabe.objects.create(text="Reifen holen", faellig_am=timezone.localdate())
        self.client.force_login(benutzer("mech", WERKSTATT))
        antwort = self.client.post(reverse("werkstatt:aufgabe_erledigt", args=[a.pk]), {"weiter": "/"})
        self.assertRedirects(antwort, "/", fetch_redirect_response=False)
