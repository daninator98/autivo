"""Tests: Werkstattaufträge aus Terminen, Status, Reifen beim Wechsel, Zusatzarbeiten mit Kundenfreigabe, Seiten."""
from decimal import Decimal

from django.urls import reverse

from kern.rollen import LAGER, WERKSTATT

from . import auftraege, ereignisse, links, reifen, termine
from .auftraege import AuftragFehler
from .models import Auftrag, AuftragsPosition, Reifenlagerort, Reifensatz, Termin, Zusatzarbeit
from .test_termine import Basis
from .tests import benutzer


class AuftragBasis(Basis):
    def setUp(self):
        super().setUp()
        reifen.lagerorte_anlegen("A", 1, 1, 2, 2)
        self.termin = termine.buchen(self.kunde, [self.einl], self.um(9), fahrzeug=self.fz)
        ereignisse.termin_gebucht(self.termin)
        self.auftrag = Auftrag.objects.get(termin=self.termin)


class AuftragAnlageTests(AuftragBasis):
    def test_auftrag_aus_termin_mit_positionen(self):
        a = self.auftrag
        self.assertEqual(a.status, Auftrag.GEPLANT)
        self.assertTrue(a.nummer.startswith("W"))
        self.assertEqual((a.kunde, a.fahrzeug), (self.kunde, self.fz))
        p = a.positionen.get()
        self.assertEqual(p.leistung, self.einl)
        self.assertEqual(p.gesamt_brutto, self.einl.preis_ab)  # netto gespeichert, brutto wieder gleich

    def test_aus_termin_ist_idempotent(self):
        ereignisse.termin_gebucht(self.termin)
        auftraege.aus_termin(self.termin)
        self.assertEqual(Auftrag.objects.filter(termin=self.termin).count(), 1)
        self.assertEqual(self.auftrag.positionen.count(), 1)

    def test_anfrage_bekommt_erst_nach_bestaetigung_einen_auftrag(self):
        t = termine.buchen(self.kunde, [self.oel], self.um(14), quelle=Termin.ONLINE)
        t.status = Termin.ANGEFRAGT
        t.save(update_fields=["status"])
        ereignisse.termin_gebucht(t)
        self.assertFalse(Auftrag.objects.filter(termin=t).exists())
        t.status = Termin.GEBUCHT
        t.save(update_fields=["status"])
        ereignisse.termin_gebucht(t)
        self.assertTrue(Auftrag.objects.filter(termin=t).exists())

    def test_auftraege_sicherstellen_zieht_alte_termine_nach(self):
        t = termine.buchen(self.kunde, [self.oel], self.um(15))
        self.assertFalse(Auftrag.objects.filter(termin=t).exists())
        auftraege.auftraege_sicherstellen(self.um(0), self.um(23))
        self.assertTrue(Auftrag.objects.filter(termin=t).exists())


class StatusTests(AuftragBasis):
    def test_ablauf_bis_abgeholt_erledigt_termin(self):
        mech = benutzer("mech", WERKSTATT)
        a = self.auftrag
        for erwartet in (Auftrag.ANGENOMMEN, Auftrag.IN_ARBEIT, Auftrag.FERTIG, Auftrag.ABGEHOLT):
            auftraege.status_setzen(a, auftraege.NAECHSTER[a.status], mech)
            self.assertEqual(a.status, erwartet)
        self.assertEqual(a.mechaniker, mech)  # bei „in Arbeit“ automatisch eingetragen
        self.termin.refresh_from_db()
        self.assertEqual(self.termin.status, Termin.ERLEDIGT)
        with self.assertRaises(AuftragFehler):
            auftraege.status_setzen(a, Auftrag.IN_ARBEIT)
        with self.assertRaises(AuftragFehler):
            auftraege.position_hinzufuegen(a, AuftragsPosition.LOHN, "Nachträglich", 1, 10)

    def test_unbekannter_status(self):
        with self.assertRaises(AuftragFehler):
            auftraege.status_setzen(self.auftrag, "quatsch")

    def test_terminstorno_storniert_geplanten_auftrag(self):
        termine.stornieren(self.termin)
        ereignisse.termin_storniert(self.termin)
        self.auftrag.refresh_from_db()
        self.assertEqual(self.auftrag.status, Auftrag.STORNIERT)

    def test_nicht_erschienen_storniert_auftrag_aber_nicht_begonnenen(self):
        auftraege.status_setzen(self.auftrag, Auftrag.IN_ARBEIT)
        ereignisse.termin_nicht_erschienen(self.termin)
        self.auftrag.refresh_from_db()
        self.assertEqual(self.auftrag.status, Auftrag.IN_ARBEIT)  # läuft schon -> bleibt

    def test_auftrag_storno_storniert_termin(self):
        auftraege.status_setzen(self.auftrag, Auftrag.STORNIERT)
        self.termin.refresh_from_db()
        self.assertEqual(self.termin.status, Termin.STORNIERT)
        self.assertEqual(termine.freie_zeiten(self.tag, [self.einl])[0][0], self.um(8))


class ReifenwechselTests(AuftragBasis):
    def satz(self, **extra):
        daten = {"kunde": self.kunde, "fahrzeug": self.fz, "saison": Reifensatz.WINTER, "breite": 205, "querschnitt": 55,
                 "zoll": 16}
        daten.update(extra)
        return Reifensatz(**daten)

    def test_montiert_gibt_platz_frei(self):
        s = reifen.einlagern(self.satz())
        platz = s.lagerort
        auftraege.reifen_montiert(self.auftrag, s)
        s.refresh_from_db()
        self.assertEqual(s.status, Reifensatz.AUSGELAGERT)
        self.assertIn(platz, Reifenlagerort.freie())
        with self.assertRaises(AuftragFehler):
            auftraege.reifen_montiert(self.auftrag, s)

    def test_abmontierten_satz_mit_neuem_profil_einlagern_gebuehr_einmal(self):
        alt = reifen.einlagern(self.satz(saison=Reifensatz.SOMMER, profil_vl=Decimal("6")))
        reifen.auslagern(alt)
        ort = Reifenlagerort.vorschlag()
        profile = {"profil_vl": Decimal("4.5"), "profil_vr": Decimal("4.4"), "profil_hl": None, "profil_hr": Decimal("5")}
        auftraege.reifen_einlagern(self.auftrag, alt, ort, profile)
        alt.refresh_from_db()
        self.assertEqual((alt.status, alt.lagerort, alt.profil_vl, alt.profil_min),
                         (Reifensatz.EINGELAGERT, ort, Decimal("4.5"), Decimal("4.4")))
        neu = auftraege.reifen_einlagern(self.auftrag, self.satz(anzahl=4), None, {})
        self.assertEqual(neu.kunde, self.kunde)
        self.assertNotEqual(neu.lagerort, ort)
        self.assertEqual(self.auftrag.positionen.filter(art=AuftragsPosition.EINLAGERUNG).count(), 1)

    def test_fremder_satz_wird_abgelehnt(self):
        from kunden.models import Kunde

        fremd = reifen.einlagern(self.satz(kunde=Kunde.objects.create(name="Fremd"), fahrzeug=None))
        reifen.auslagern(fremd)
        with self.assertRaises(AuftragFehler):
            auftraege.reifen_einlagern(self.auftrag, fremd, None, {})


class ZusatzarbeitTests(AuftragBasis):
    def setUp(self):
        super().setUp()
        self.z = auftraege.zusatzarbeit_anfragen(self.auftrag, "Bremsscheiben vorne erneuern", Decimal("249.90"))
        self.url = reverse("zusatz_freigabe", args=[links.freigabe_token(self.z)])

    def test_kunde_gibt_frei_position_entsteht(self):
        r = self.client.get(self.url)
        self.assertContains(r, "Bremsscheiben vorne erneuern")
        self.assertContains(r, "249,90")
        r = self.client.post(self.url, {"antwort": "ja"})
        self.assertContains(r, "freigegeben")
        self.z.refresh_from_db()
        self.assertEqual(self.z.status, Zusatzarbeit.FREIGEGEBEN)
        p = self.auftrag.positionen.get(art=AuftragsPosition.SONSTIGES)
        self.assertEqual(p.gesamt_brutto, Decimal("249.90"))
        self.client.post(self.url, {"antwort": "nein"})  # zweite Antwort ändert nichts mehr
        self.z.refresh_from_db()
        self.assertEqual(self.z.status, Zusatzarbeit.FREIGEGEBEN)

    def test_kunde_lehnt_ab(self):
        self.client.post(self.url, {"antwort": "nein"})
        self.z.refresh_from_db()
        self.assertEqual(self.z.status, Zusatzarbeit.ABGELEHNT)
        self.assertFalse(self.auftrag.positionen.filter(art=AuftragsPosition.SONSTIGES).exists())

    def test_manipulierter_link(self):
        self.assertEqual(self.client.get(self.url[:-3] + "xyz/").status_code, 404)
        self.assertEqual(self.client.get(reverse("zusatz_freigabe", args=["abc"])).status_code, 404)


class SeitenTests(AuftragBasis):
    def setUp(self):
        super().setUp()
        self.mech = benutzer("mech", WERKSTATT)
        self.client.force_login(self.mech)

    def test_tafel_und_auftrag(self):
        r = self.client.get(reverse("werkstatt:tafel") + f"?tag={self.tag:%Y-%m-%d}")
        self.assertContains(r, "MS-AB 123")
        self.assertContains(r, "Fahrzeug angenommen")
        url = reverse("werkstatt:auftrag", args=[self.auftrag.pk])
        self.assertContains(self.client.get(url), self.auftrag.nummer)
        self.client.post(url, {"aktion": "weiter"})
        self.client.post(url, {"aktion": "position", "art": "teil", "bezeichnung": "Ventil", "menge": "4", "preis": "2,50"})
        self.auftrag.refresh_from_db()
        self.assertEqual(self.auftrag.status, Auftrag.ANGENOMMEN)
        self.assertEqual(self.auftrag.positionen.get(art="teil").gesamt_brutto, Decimal("10.00"))

    def test_einlagern_ueber_seite(self):
        url = reverse("werkstatt:auftrag", args=[self.auftrag.pk])
        ort = Reifenlagerort.vorschlag()
        r = self.client.post(url, {"aktion": "einlagern", "satz": "neu", "ein-lagerort": ort.pk, "ein-profil_vl": "3.5",
                                   "neu-saison": Reifensatz.SOMMER, "neu-anzahl": 4, "neu-dimension": "205/55 R16"},
                             follow=True)
        s = Reifensatz.objects.get(kunde=self.kunde)
        self.assertEqual((s.lagerort, s.breite), (ort, 205))
        self.assertContains(r, "Etikett drucken")

    def test_auftrag_ohne_termin(self):
        r = self.client.post(reverse("werkstatt:auftrag_neu"), {"kunde": self.kunde.pk, "fahrzeug": self.fz.pk,
                                                               "l": [self.oel.pk]})
        a = Auftrag.objects.exclude(pk=self.auftrag.pk).get()
        self.assertRedirects(r, reverse("werkstatt:auftrag", args=[a.pk]))
        self.assertEqual((a.status, a.termin), (Auftrag.ANGENOMMEN, None))

    def test_rollen(self):
        self.client.force_login(benutzer("lager", LAGER))
        self.assertEqual(self.client.get(reverse("werkstatt:tafel")).status_code, 302)
