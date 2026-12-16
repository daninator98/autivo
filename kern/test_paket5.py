"""Paket 5: Sendungsnummern, Auslaufartikel, mehrere EAN/OE im Import, Rechte kopieren, Mehrjahresvergleich,
Nachtrag zum Lieferschein."""
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone

from artikel.importer import importiere
from artikel.models import Artikel, Vergleichsnummer, Zusatzcode, finde_per_code
from belege import logik as beleg_logik
from belege.models import Beleg, Sendung
from einkauf import automatik
from einkauf.logik import bestellvorschlag
from lager.models import Lagerbewegung, buchen

from .models import Benutzereinstellung, Protokoll
from .test_wuensche import Grundlage, benutzer


class Paket5Test(Grundlage):
    def _beleg(self, typ, menge="1", artikel=None, kunde=None):
        b = Beleg.objects.create(typ=typ, kunde=kunde or self.kunde)
        beleg_logik.artikel_hinzufuegen(b, artikel or self.filter, D(menge))
        return beleg_logik.abschliessen(b, self.chef)

    # --- Sendungsnummern ---
    def test_sendungsnummer(self):
        ls = self._beleg(Beleg.LIEFERSCHEIN)
        self.client.force_login(self.theke)
        self.client.post(reverse("belege:sendung", args=[ls.pk]), {"dienst": "dhl", "nummer": "0034 0434 1234"})
        s = Sendung.objects.get()
        self.assertEqual(s.nummer, "003404341234")
        self.assertIn("piececode=003404341234", s.link)
        seite = self.client.get(reverse("belege:detail", args=[ls.pk]), {"details": "1"})
        self.assertContains(seite, "003404341234")
        self.client.post(reverse("belege:sendung", args=[ls.pk]), {"loeschen": str(s.pk)})
        self.assertFalse(Sendung.objects.exists())
        entwurf = Beleg.objects.create(typ=Beleg.LIEFERSCHEIN, kunde=self.kunde)
        self.assertEqual(self.client.post(reverse("belege:sendung", args=[entwurf.pk]), {"nummer": "1"}).status_code, 404)

    # --- Auslauf ---
    def test_auslauf_keine_nachbestellung_und_inaktiv_bei_null(self):
        a = Artikel.objects.create(artikelnummer="AUS-1", bezeichnung="Altes Teil", vk_netto=D("5"),
                                   mindestbestand=D("5"), auslauf=True)
        buchen(a, 2, Lagerbewegung.ZUGANG)
        self.assertNotIn(a, [v["artikel"] for v in bestellvorschlag()])
        self.assertIsNone(automatik.ausloesen(a, modus="vorschlag"))
        buchen(a, -1, Lagerbewegung.ABGANG)
        a.refresh_from_db()
        self.assertTrue(a.aktiv)
        buchen(a, -1, Lagerbewegung.ABGANG)
        a.refresh_from_db()
        self.assertFalse(a.aktiv)

    # --- Import ---
    def test_import_mehrere_ean_und_oe(self):
        csv = ("artikelnummer;bezeichnung;ean;weitere_eans;oe_nummern\n"
               "IMP-1;Bremsscheibe;4006633000011 | 4006633000028;4006633000035;VW 1K0615301AA, BMW 34116794300\n")
        neu, _, fehler = importiere(csv.encode())
        self.assertEqual((neu, fehler), (1, []))
        a = Artikel.objects.get(artikelnummer="IMP-1")
        self.assertEqual(a.ean, "4006633000011")
        self.assertEqual(set(a.zusatzcodes.values_list("code", flat=True)), {"4006633000028", "4006633000035"})
        self.assertEqual(finde_per_code("4006633000035"), a)
        oe = a.vergleichsnummern.filter(art=Vergleichsnummer.OE)
        self.assertEqual(set(oe.values_list("marke", flat=True)), {"VW", "BMW"})
        # erneuter Import legt nichts doppelt an
        importiere(csv.encode())
        self.assertEqual(Zusatzcode.objects.filter(artikel=a).count(), 2)

    def test_weitere_eans_im_formular(self):
        self.client.force_login(self.chef)
        seite = self.client.get(reverse("artikel:bearbeiten", args=[self.filter.pk]))
        self.assertContains(seite, "Weitere EANs")
        self.assertContains(seite, "Auslaufartikel")

    # --- Rechte kopieren ---
    def test_rechte_uebernehmen(self):
        vorlage = benutzer("vorlage", "Theke", "Lager")
        e = Benutzereinstellung.fuer(vorlage)
        e.start_layout = {"elemente": [{"k": "kasse"}]}
        e.save()
        neu = benutzer("neu1", "Werkstatt")
        self.client.force_login(self.chef)
        self.client.post(reverse("benutzer_rechte", args=[neu.pk]), {"wie": str(vorlage.pk)})
        self.assertEqual(set(neu.groups.values_list("name", flat=True)), {"Theke", "Lager"})
        self.assertEqual(Benutzereinstellung.fuer(neu).start_layout, {"elemente": [{"k": "kasse"}]})
        self.assertTrue(Protokoll.objects.filter(aktion="rechte_kopiert", objekt_id=str(neu.pk)).exists())
        self.client.post(reverse("benutzer_rechte", args=[neu.pk]), {"rollen": ["Büro"]})
        self.assertEqual(list(neu.groups.values_list("name", flat=True)), ["Büro"])
        # eigene Rollen und Administratoren: nicht hier
        self.client.post(reverse("benutzer_rechte", args=[self.chef.pk]), {"rollen": []})
        self.assertTrue(User.objects.get(pk=self.chef.pk).is_superuser)
        # neuer Benutzer mit Vorlage
        self.client.post(reverse("benutzer_neu"), {"username": "neu2", "wie": str(vorlage.pk), "rollen": ["Fahrer"]})
        self.assertEqual(set(User.objects.get(username="neu2").groups.values_list("name", flat=True)),
                         {"Theke", "Lager", "Fahrer"})

    # --- Jahresvergleich ---
    def test_jahresvergleich(self):
        from auswertung import jahresvergleich as jv

        re_ = self._beleg(Beleg.RECHNUNG, "2")
        heute = timezone.localdate()
        d = jv.vergleich(heute.year, 3, stichtag=heute)
        self.assertEqual(d["jahre"], [heute.year - 2, heute.year - 1, heute.year])
        self.assertEqual(d["summe"][-1], re_.summe_netto)
        self.assertEqual(d["bis_heute"][-1], re_.summe_netto)
        self.assertIsNone(d["summe_diff"])  # kein Vorjahresumsatz
        from kunden.models import Kunde

        self.assertEqual(jv.vergleich(heute.year, 2, kunde=Kunde.objects.create(name="Andere"))["summe"][-1], D("0"))
        self.client.force_login(self.chef)
        self.assertContains(self.client.get(reverse("auswertung:jahresvergleich"), {"kunde": self.kunde.pk}), self.kunde.name)
        csv = self.client.get(reverse("auswertung:jahresvergleich"), {"format": "csv"})
        self.assertIn("Veränderung %", csv.content.decode())
        self.assertEqual(jv._bis_tag(2025, date(2024, 2, 29)), date(2025, 2, 28))

    # --- Nachtrag ---
    def test_nachtrag_zum_lieferschein(self):
        ls = self._beleg(Beleg.LIEFERSCHEIN)
        self.client.force_login(self.theke)
        antwort = self.client.post(reverse("belege:nachtrag", args=[ls.pk]))
        neu = Beleg.objects.exclude(pk=ls.pk).get(typ=Beleg.LIEFERSCHEIN)
        self.assertEqual((neu.status, neu.vorgaenger, neu.kunde), (Beleg.ENTWURF, ls, self.kunde))
        self.assertIn(ls.nummer, neu.bemerkung)
        self.assertEqual(antwort.status_code, 302)
        beleg_logik.artikel_hinzufuegen(neu, self.ate, D("1"))
        neu = beleg_logik.abschliessen(neu, self.chef)
        self.assertEqual(set(beleg_logik.offene_lieferscheine(self.kunde)), {ls, neu})
        with self.assertRaises(beleg_logik.BelegFehler):
            beleg_logik.nachtrag(Beleg.objects.create(typ=Beleg.LIEFERSCHEIN, kunde=self.kunde), self.chef)
