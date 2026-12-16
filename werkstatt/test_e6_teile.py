"""E6: Teile bei der Terminbuchung – reservieren, sofort bestellen, Status, Liefertermin, Warnung."""
from decimal import Decimal as D

from django.core import mail
from django.urls import reverse

from artikel.models import Artikel
from einkauf import logik as einkauf_logik
from einkauf.models import AutoBestellung, Bestellposition, Bestellung, Lieferant, Lieferantenartikel
from kern.rollen import WERKSTATT
from lager.models import Lagerbewegung, buchen

from . import auftraege, teile
from .models import Auftrag, AuftragsPosition, Termin, TerminTeil
from .test_termine import Basis
from .tests import benutzer


class TeileTest(Basis):
    def setUp(self):
        super().setUp()
        self.l = Lieferant.objects.create(name="Teile-Nord", email_bestellung="b@teile-nord.example", lieferzeit_tage=1)
        self.filter = Artikel.objects.create(artikelnummer="OF-9", bezeichnung="Ölfilter", vk_netto=D("9"))
        buchen(self.filter, 5, Lagerbewegung.ZUGANG)
        self.belag = Artikel.objects.create(artikelnummer="BB-9", bezeichnung="Bremsbeläge", herstellernummer="0986494104",
                                            vk_netto=D("40"), hauptlieferant=self.l)
        Lieferantenartikel.objects.create(lieferant=self.l, artikel=self.belag, lieferanten_artnr="TN-1", bezeichnung="Beläge",
                                          ek_netto=D("20"), lieferzeit_tage=20)
        self.exot = Artikel.objects.create(artikelnummer="EX-9", bezeichnung="Exot", vk_netto=D("5"))
        self.mech = benutzer("mech6", WERKSTATT)

    def test_zeilen_lesen(self):
        self.assertEqual(teile.zeilen_lesen("2x 0986494104\nÖlfilter\n3 Stk Zündkerzen; 1,5 Liter Öl"),
                         [(D("2"), "0986494104"), (D("1"), "Ölfilter"), (D("3"), "Zündkerzen"), (D("1.5"), "Liter Öl")])

    def test_interne_buchung_reserviert_bestellt_und_warnt(self):
        self.client.force_login(self.mech)
        r = self.client.post(reverse("werkstatt:termin_neu") + f"?kunde={self.kunde.pk}", {
            "kunde": self.kunde.pk, "l": [self.oel.pk], "tag": self.tag.isoformat(), "zeit": self.um(9).isoformat(),
            "teile": "1x OF-9\n2x 0986494104\n1 Spezialschraube"}, follow=True)
        t = Termin.objects.get()
        self.assertEqual(TerminTeil.objects.filter(termin=t).count(), 3)
        a = Auftrag.objects.get(termin=t)
        f = a.positionen.get(artikel=self.filter)
        b = a.positionen.get(artikel=self.belag)
        self.assertEqual((f.teilestatus, b.teilestatus), ("reserviert", "bestellt"))
        bp = Bestellposition.objects.get(werkstattauftrag=a)
        self.assertEqual((bp.artikel, bp.menge, bp.bestellung.status), (self.belag, D("2"), Bestellung.BESTELLT))
        self.assertEqual(len([m for m in mail.outbox if "teile-nord" in m.to[0]]), 1)  # sofort an den Lieferanten
        self.assertGreater(b.liefertermin, self.tag)  # 20 Tage Lieferzeit -> nach dem Termin
        self.assertTrue(teile.verspaetet(b))
        self.assertContains(r, "nach dem Termin")
        self.assertIn("Spezialschraube", a.notiz)
        seite = self.client.get(reverse("werkstatt:auftrag", args=[a.pk]))
        self.assertContains(seite, "nach dem Termin")
        self.assertContains(seite, "reserviert")
        # Wareneingang -> geliefert; fertig -> verbaut
        einkauf_logik.wareneingang(bp.bestellung, {bp.pk: D("2")}, "LS1", False, self.mech)
        b.refresh_from_db()
        self.assertEqual(b.teilestatus, "geliefert")
        auftraege.status_setzen(a, Auftrag.IN_ARBEIT, self.mech)
        auftraege.status_setzen(a, Auftrag.FERTIG, self.mech)
        self.assertEqual(set(a.positionen.exclude(teilestatus="").values_list("teilestatus", flat=True)), {"verbaut"})

    def test_rechtzeitig_und_ohne_lieferant(self):
        Lieferantenartikel.objects.filter(artikel=self.belag).update(lieferzeit_tage=0)
        t = Termin.objects.create(kunde=self.kunde, arbeitsplatz=self.hb1, beginn=self.um(9), ende=self.um(10))
        a = Auftrag.objects.create(kunde=self.kunde, termin=t)
        pos, meldung = teile.teil_mit_beschaffung(a, self.belag, D("1"))
        self.assertEqual(pos.teilestatus, "bestellt")
        self.assertFalse(teile.verspaetet(pos))
        self.assertIn("bestellt", meldung)
        pos, meldung = teile.teil_mit_beschaffung(a, self.exot, D("1"))
        self.assertEqual(pos.teilestatus, AuftragsPosition.FEHLT)
        self.assertTrue(AutoBestellung.objects.filter(artikel=self.exot, status=AutoBestellung.LIEFERANT_FEHLT).exists())
        pos, meldung = teile.teil_mit_beschaffung(a, self.filter, D("2"))
        self.assertEqual((pos.teilestatus, meldung), ("reserviert", None))

    def test_online_buchung_mit_teilen(self):
        daten = {"l": [self.oel.pk], "tag": self.tag.isoformat(), "zeit": self.um(10).isoformat(), "name": "Paul Neu",
                 "email": "paul@example.org", "mobil": "0171 555", "kennzeichen": "ms pn 77", "hersteller": "Opel",
                 "modell": "Astra", "kontaktkanal": "email", "einwilligung": "on", "teile": "2x 0986494104"}
        self.client.post(reverse("termin_buchen"), daten)
        t = Termin.objects.get()
        tt = t.teile.get()
        self.assertEqual((tt.artikel, tt.menge), (self.belag, D("2")))
        self.assertEqual(Auftrag.objects.get(termin=t).positionen.get(artikel=self.belag).teilestatus, "bestellt")
