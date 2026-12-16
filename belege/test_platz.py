"""Belegerfassung (Kunden-Tabs, Positionstabelle per Tastatur): Logik in platz.py und JSON-Views."""
import json
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel
from einkauf.models import Bestellposition, Bestellung, Lieferant, Lieferantenartikel
from kern.models import Benutzereinstellung, Firma
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from . import logik, platz
from .models import Beleg, Position


class Basis(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        firma = Firma.laden()
        for feld, wert in {"name": "Demo", "strasse": "Werkstr. 1", "plz": "10115", "ort": "Berlin",
                           "iban": "DE89370400440532013000", "ust_id": "DE123456789"}.items():
            setattr(firma, feld, wert)
        firma.save()
        self.chef = User.objects.create_superuser("chef", password="x")
        self.theke = User.objects.create_user("theke", password="x")
        self.theke.groups.add(Group.objects.get(name="Theke"))
        self.client.force_login(self.theke)
        self.kunde = Kunde.objects.create(name="Werkstatt Müller", ort="Musterstadt")
        self.kunde2 = Kunde.objects.create(name="Taxi Aasee", ort="Münster")
        self.belag = Artikel.objects.create(artikelnummer="BEL-1", bezeichnung="Bremsbelag vorn", hersteller="ATE",
                                            vk_netto=D("40.00"), ek_netto=D("25.00"), uvp_netto=D("50.00"), ean="4006633000017")
        self.belag2 = Artikel.objects.create(artikelnummer="BEL-2", bezeichnung="Bremsbelag hinten", vk_netto=D("30.00"),
                                             ek_netto=D("18.00"))
        self.batterie = Artikel.objects.create(artikelnummer="BAT-1", bezeichnung="Batterie", vk_netto=D("100.00"),
                                               ek_netto=D("60.00"), pfand_netto=D("7.50"))
        self.leer = Artikel.objects.create(artikelnummer="FIL-0", bezeichnung="Innenraumfilter", vk_netto=D("15.00"),
                                           ek_netto=D("8.00"))
        for a in (self.belag, self.belag2, self.batterie):
            buchen(a, 10, Lagerbewegung.ZUGANG)
        self.lieferant = Lieferant.objects.create(name="Großhandel Süd", prioritaet=5)
        Lieferantenartikel.objects.create(lieferant=self.lieferant, artikel=self.leer, lieferanten_artnr="L-FIL",
                                          bezeichnung="Filter", ek_netto=D("8.00"))

    def auftrag(self, kunde=None):
        return Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=kunde or self.kunde, erstellt_von=self.theke)

    def post(self, name, beleg, daten):
        r = self.client.post(reverse(name, args=[beleg.pk]), json.dumps(daten), content_type="application/json")
        return r, r.json()


class SeitenTest(Basis):
    def test_seiten_und_tabs(self):
        r = self.client.get(reverse("belege:platz_kunde", args=[self.kunde.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, self.kunde.kundennummer)
        self.client.get(reverse("belege:platz_kunde", args=[self.kunde2.pk]))
        self.assertEqual(self.client.session["platz_kunden"], [self.kunde.pk, self.kunde2.pk])
        # ohne Kunde: letzter offener Tab
        self.assertRedirects(self.client.get(reverse("belege:platz")),
                             reverse("belege:platz_kunde", args=[self.kunde2.pk]) + "?reg=auftraege",
                             fetch_redirect_response=False)
        self.client.post(reverse("belege:platz_schliessen", args=[self.kunde2.pk]))
        self.assertEqual(self.client.session["platz_kunden"], [self.kunde.pk])
        for name in ("belege:platz_tasten", "belege:pfandteile"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        for reg in platz.REGISTER:
            with self.subTest(register=reg[0]):
                r = self.client.get(reverse("belege:platz_kunde", args=[self.kunde.pk]) + "?reg=" + reg[0])
                self.assertEqual(r.status_code, 200)

    def test_kundensuche_json(self):
        r = self.client.get(reverse("belege:platz_kundensuche") + "?q=aasee").json()
        self.assertTrue(r["ok"])
        self.assertEqual([t["pk"] for t in r["treffer"]], [self.kunde2.pk])

    def test_rollen(self):
        lager = User.objects.create_user("lager", password="x")
        lager.groups.add(Group.objects.get(name="Lager"))
        self.client.force_login(lager)
        self.assertNotEqual(self.client.get(reverse("belege:platz_kunde", args=[self.kunde.pk])).status_code, 200)
        self.client.logout()
        r = self.client.get(reverse("belege:platz_kunde", args=[self.kunde.pk]))
        self.assertEqual(r.status_code, 302)

    def test_neu_per_f2(self):
        r = self.client.post(reverse("belege:platz_neu", args=[self.kunde.pk, Beleg.AUFTRAG]))
        b = Beleg.objects.get(kunde=self.kunde, typ=Beleg.AUFTRAG)
        self.assertTrue(b.ist_entwurf)
        self.assertIn(f"beleg={b.pk}", r["Location"])


class ZeileTest(Basis):
    def test_artikel_per_nummer_ean_und_mehrere_treffer(self):
        b = self.auftrag()
        p, treffer, _ = platz.zeile_neu(b, self.theke, code="bel-1", menge="2")
        self.assertEqual((p.artikel, p.menge), (self.belag, D("2")))
        p2, _, _ = platz.zeile_neu(b, self.theke, code="4006633000017")
        self.assertEqual(p2.artikel, self.belag)
        p3, treffer, _ = platz.zeile_neu(b, self.theke, code="bremsbelag")
        self.assertIsNone(p3)
        self.assertEqual({a.pk for a in treffer}, {self.belag.pk, self.belag2.pk})
        with self.assertRaises(platz.Fehler):
            platz.zeile_neu(b, self.theke, code="gibtsnicht")

    def test_scan_erhoeht_menge(self):
        b = self.auftrag()
        p, _, _ = platz.zeile_neu(b, self.theke, code="BEL-1", scan=True)
        p2, _, meldung = platz.zeile_neu(b, self.theke, code="4006633000017", scan=True)
        self.assertEqual(p.pk, p2.pk)
        self.assertEqual(p2.menge, D("2"))
        self.assertIn("Menge jetzt 2", meldung)
        self.assertEqual(b.positionen.count(), 1)

    def test_text_und_arbeitslohn(self):
        from werkstatt.models import Einstellung

        e = Einstellung.laden()
        e.stundensatz_netto = D("80.00")
        e.save()
        b = self.auftrag()
        t, _, _ = platz.zeile_neu(b, self.theke, art_="Text", bezeichnung="Kunde bringt Altteil")
        lohn, _, _ = platz.zeile_neu(b, self.theke, art_="Arbeitslohn", bezeichnung="Bremsen prüfen", menge="0,5")
        self.assertEqual((platz.art(t), t.gesamt_netto), ("Text", D("0")))
        self.assertEqual((platz.art(lohn), lohn.einzelpreis_netto, lohn.menge), ("Arbeitslohn", D("80.00"), D("0.5")))
        with self.assertRaises(platz.Fehler):
            platz.zeile_neu(b, self.theke, art_="Text", bezeichnung="  ")

    def test_kein_bestand_bestellen_und_loeschen_bereinigt(self):
        b = self.auftrag()
        p, _, meldung = platz.zeile_neu(b, self.theke, code="FIL-0", menge="2")
        self.assertEqual(p.status, Position.RUECKSTAND)
        self.assertIn("Bestellentwurf", meldung)
        bp = Bestellposition.objects.get(kundenbeleg=b)
        self.assertEqual((bp.artikel, bp.menge, bp.bestellung.status), (self.leer, D("2"), Bestellung.ENTWURF))
        self.assertEqual(platz.status(p, b), ("Angefragt", "angefragt"))
        self.assertEqual(platz.aktion(p), "bestellen")
        # Menge erhöhen -> Bestellmenge wächst mit
        platz.zelle_setzen(b, p.pk, "menge", "3", self.theke)
        self.assertEqual(Bestellposition.objects.get(kundenbeleg=b).menge, D("3"))
        # Position löschen -> Bestellentwurf wieder bereinigt
        platz.loeschen(b, [p.pk])
        self.assertFalse(Bestellposition.objects.filter(kundenbeleg=b, menge__gt=0).exists())

    def test_einreihen_nach_position(self):
        b = self.auftrag()
        platz.zeile_neu(b, self.theke, code="BEL-1")
        platz.zeile_neu(b, self.theke, code="BEL-2")
        p, _, _ = platz.zeile_neu(b, self.theke, code="BAT-1", nach=1)
        nummern = list(b.positionen.filter(ist_pfand=False).order_by("pos").values_list("artikelnummer", flat=True))
        self.assertEqual(nummern, ["BEL-1", "BAT-1", "BEL-2"])
        pfand = b.positionen.get(ist_pfand=True)
        p.refresh_from_db()
        self.assertEqual((p.pos, pfand.pos), (2, 3))                  # Pfand hängt direkt dahinter

    def test_abgeschlossen_gesperrt(self):
        b = self.auftrag()
        p, _, _ = platz.zeile_neu(b, self.theke, code="BEL-1")
        b = logik.abschliessen(b, self.theke)
        with self.assertRaises(platz.Fehler):
            platz.zeile_neu(b, self.theke, code="BEL-2")
        with self.assertRaises(platz.Fehler):
            platz.loeschen(b, [p.pk])


class ZelleTest(Basis):
    def test_menge_rabatt_preise(self):
        b = self.auftrag()
        p, _, _ = platz.zeile_neu(b, self.theke, code="BEL-2")       # ohne Listenpreis
        platz.zelle_setzen(b, p.pk, "menge", "3", self.theke)
        platz.zelle_setzen(b, p.pk, "rabatt", "10", self.theke)
        p.refresh_from_db()
        self.assertEqual((p.menge, p.rabatt_prozent, p.gesamt_netto), (D("3"), D("10"), D("81.00")))
        platz.zelle_setzen(b, p.pk, "ep_brutto", "35,70", self.theke)  # brutto -> netto, Rabatt weg
        p.refresh_from_db()
        self.assertEqual((p.einzelpreis_netto, p.rabatt_prozent, p.preisquelle), (D("30.00"), D("0"), "Hand"))
        platz.zelle_setzen(b, p.pk, "preis_brutto", "107,10", self.theke)  # Gesamtpreis brutto / Menge
        p.refresh_from_db()
        self.assertEqual(p.einzelpreis_netto, D("30.00"))
        platz.zelle_setzen(b, p.pk, "ek", "20", self.theke)
        p.refresh_from_db()
        self.assertEqual(p.ek_netto, D("20.00"))
        with self.assertRaises(platz.Fehler):
            platz.zelle_setzen(b, p.pk, "menge", "abc", self.theke)

    def test_rabatt_auf_listenpreis(self):
        b = self.auftrag()
        p, _, _ = platz.zeile_neu(b, self.theke, code="BEL-1")       # LP 50, VK 40 -> "≈ 20 %"
        self.assertEqual(platz.zeile(p, b, True)["rabatt"], "≈ 20 %")
        platz.zelle_setzen(b, p.pk, "rabatt", "30", self.theke)
        p.refresh_from_db()
        self.assertEqual((p.einzelpreis_netto, p.rabatt_prozent), (D("35.00"), D("0")))

    def test_pfand_folgt_menge(self):
        b = self.auftrag()
        p, _, _ = platz.zeile_neu(b, self.theke, code="BAT-1")
        platz.zelle_setzen(b, p.pk, "menge", "2", self.theke)
        self.assertEqual(b.positionen.get(ist_pfand=True).menge, D("2"))

    def test_view_zelle_und_verschieben(self):
        b = self.auftrag()
        p1, _, _ = platz.zeile_neu(b, self.theke, code="BEL-1")
        p2, _, _ = platz.zeile_neu(b, self.theke, code="BEL-2")
        r, j = self.post("belege:platz_zelle", b, {"pos": p1.pk, "feld": "menge", "wert": "4"})
        self.assertTrue(j["ok"])
        self.assertEqual(j["zeilen"][0]["menge"], "4")
        r, j = self.post("belege:platz_zelle", b, {"pos": p1.pk, "feld": "menge", "wert": "x"})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(j["ok"])
        r, j = self.post("belege:platz_verschieben", b, {"pos": p2.pk, "richtung": "hoch"})
        self.assertEqual([z["artikelnummer"] for z in j["zeilen"]], ["BEL-2", "BEL-1"])
        r, j = self.post("belege:platz_loeschen", b, {"pos": [p1.pk, p2.pk]})
        self.assertEqual(j["zeilen"], [])


class SummenTest(Basis):
    def test_summen_exakt(self):
        b = self.auftrag()
        a, _, _ = platz.zeile_neu(b, self.theke, code="BEL-1", menge="2")   # 80,00 / EK 50,00
        platz.zeile_neu(b, self.theke, code="BAT-1")                      # 100,00 / EK 60,00 + Pfand 7,50
        platz.zelle_setzen(b, a.pk, "rabatt", "10", self.theke)           # LP 50 -> EP 45 ... auf LP gerechnet
        b.refresh_from_db()
        s = platz.summen(b, list(b.positionen.all()), True)
        netto = sum((p.gesamt_netto for p in b.positionen.filter(ist_pfand=False)), D("0"))
        ek = D("2") * D("25.00") + D("60.00")
        self.assertEqual(s["stammdaten_ek"], platz._e(ek))
        self.assertEqual(s["rohertrag"], platz._e(netto - ek))
        from artikel.kalkulation import marge
        self.assertEqual(s["marge"], platz._z(marge(ek, netto)) + " %")
        self.assertEqual(s["artikel"], "3")
        self.assertEqual(s["vk_netto"], platz._e(b.berechne_summen()["netto"]))   # inkl. Pfand
        self.assertEqual(s["listenpreis_brutto"], platz._e(D("119.00")))          # 2 × 50 netto -> brutto

    def test_marge_ohne_pfand_und_anzahlung(self):
        b = self.auftrag()
        platz.zeile_neu(b, self.theke, code="BAT-1")                      # 100 netto, EK 60, Pfand 7,50
        s = platz.summen(b, list(b.positionen.all()), True)
        self.assertEqual((s["rohertrag"], s["marge"]), ("40,00", "40 %"))
        au = logik.abschliessen(b, self.theke)
        az = logik.abschliessen(logik.anzahlungsrechnung(au, D("50"), self.theke), self.theke)
        re = logik.weiterfuehren(au, Beleg.RECHNUNG, self.theke)
        self.assertTrue(re.positionen.filter(artikelnummer=logik.ANZAHLUNG_NR).exists())
        s = platz.summen(re, list(re.positionen.all()), True)
        self.assertEqual((s["rohertrag"], s["marge"]), ("40,00", "40 %"))   # Anzahlungsabzug ändert die Marge nicht
        abzug = re.positionen.get(artikelnummer=logik.ANZAHLUNG_NR)
        self.assertEqual(platz.zeile(abzug, re, True)["art"], "Anzahlung")
        self.assertEqual(platz.zeile(abzug, re, True)["rohertrag"], "")
        self.assertTrue(az.nummer)

    def test_kundenansicht_ohne_interne_zahlen(self):
        b = self.auftrag()
        p, _, _ = platz.zeile_neu(b, self.theke, code="BEL-2")
        platz.zelle_setzen(b, p.pk, "ep_netto", "10", self.theke)          # VK < EK
        intern = platz.daten(b, True)
        self.assertEqual(intern["zeilen"][0]["warnung"], "unter_ek")
        Benutzereinstellung.objects.update_or_create(benutzer=self.theke, defaults={"kundenansicht": True})
        j = self.client.get(reverse("belege:platz_daten", args=[b.pk])).json()
        self.assertFalse(j["intern"])
        for feld in ("ek", "rohertrag", "marge", "lieferant"):
            self.assertNotIn(feld, j["zeilen"][0])
        for feld in ("stammdaten_ek", "rohertrag", "marge"):
            self.assertNotIn(feld, j["summen"])
        self.assertIsNone(j["zeilen"][0]["warnung"])                       # auch keine VK<EK-Markierung
        self.assertIn("ep_brutto", j["zeilen"][0])                          # orange Spalten bleiben
        seite = self.client.get(reverse("belege:platz_kunde", args=[self.kunde.pk]) + f"?beleg={b.pk}")
        self.assertNotContains(seite, '"rohertrag"')
        self.assertNotContains(seite, "18,00")                              # EK steht nirgends im HTML


class VerarbeitenTest(Basis):
    def test_angebot_auftrag_rechnung_mit_anzahlung(self):
        an = Beleg.objects.create(typ=Beleg.ANGEBOT, kunde=self.kunde, erstellt_von=self.theke)
        platz.zeile_neu(an, self.theke, code="BEL-1", menge="2")
        r, j = self.post("belege:platz_verarbeiten", an, {"ziel": Beleg.AUFTRAG})
        self.assertTrue(j["ok"], j)
        an.refresh_from_db()
        self.assertFalse(an.ist_entwurf)
        au = Beleg.objects.get(typ=Beleg.AUFTRAG, kunde=self.kunde)
        self.assertIn(f"beleg={au.pk}", j["url"])
        # Anzahlung nur auf abgeschlossenen Auftrag
        r, j = self.post("belege:platz_anzahlen", au, {"betrag": "20"})
        self.assertEqual(r.status_code, 400)
        r, j = self.post("belege:platz_verarbeiten", au, {"ziel": "abschliessen"})
        self.assertTrue(j["ok"], j)
        r, j = self.post("belege:platz_anzahlen", au, {"betrag": "20,00"})
        self.assertTrue(j["ok"], j)
        self.assertEqual(j["angezahlt"], "20,00")
        r, j = self.post("belege:platz_verarbeiten", au, {"ziel": Beleg.RECHNUNG})
        self.assertTrue(j["ok"], j)
        re = Beleg.objects.filter(typ=Beleg.RECHNUNG, kunde=self.kunde, ist_anzahlung=False).get()
        self.assertTrue(re.ist_entwurf)
        self.assertEqual(re.positionen.filter(artikelnummer=logik.ANZAHLUNG_NR).count(), 1)
        r, j = self.post("belege:platz_verarbeiten", re, {})
        self.assertTrue(j["ok"], j)
        re.refresh_from_db()
        self.assertEqual(re.summe_brutto, D("75.20"))                       # 2 × 40 × 1,19 = 95,20 − 20,00

    def test_leerer_beleg_nicht_abschliessbar(self):
        au = self.auftrag()
        r, j = self.post("belege:platz_verarbeiten", au, {})
        self.assertEqual(r.status_code, 400)

    def test_kopf_felder(self):
        au = self.auftrag()
        for feld, wert in (("besteller", "Herr Kaya"), ("bestellnummer", "PO-4711"), ("bemerkung", "Abholung 14 Uhr")):
            r, j = self.post("belege:platz_kopf", au, {"feld": feld, "wert": wert})
            self.assertTrue(j["ok"], j)
        au.refresh_from_db()
        self.assertEqual((au.besteller, au.bestellnummer, au.bemerkung), ("Herr Kaya", "PO-4711", "Abholung 14 Uhr"))
        r, j = self.post("belege:platz_kopf", au, {"feld": "status", "wert": "x"})
        self.assertEqual(r.status_code, 400)

    def test_kunde_aendern(self):
        au = self.auftrag()
        platz.zeile_neu(au, self.theke, code="BEL-1")
        r, j = self.post("belege:platz_kunde_aendern", au, {"kunde": self.kunde2.pk})
        self.assertTrue(j["ok"], j)
        au.refresh_from_db()
        self.assertEqual(au.kunde, self.kunde2)

    def test_druck_merkt_sich_zeitpunkt(self):
        au = self.auftrag()
        platz.zeile_neu(au, self.theke, code="BEL-1")
        self.client.force_login(self.chef)
        self.assertEqual(self.client.get(reverse("belege:druck", args=[au.pk])).status_code, 200)
        au.refresh_from_db()
        self.assertIsNotNone(au.gedruckt_am)


class RegisterTest(Basis):
    def test_positionen_zeigt_gekauftes(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde, erstellt_von=self.theke)
        platz.zeile_neu(re, self.theke, code="BEL-1", menge="2")
        platz.zeile_neu(re, self.theke, art_="Text", bezeichnung="Hinweis")
        logik.abschliessen(re, self.theke)
        gekauft = list(platz.gekaufte_positionen(self.kunde))
        self.assertEqual([p.artikelnummer for p in gekauft], ["BEL-1"])
        r = self.client.get(reverse("belege:platz_kunde", args=[self.kunde.pk]) + "?reg=positionen")
        self.assertContains(r, "BEL-1")

    def test_pfandsalden(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde, erstellt_von=self.theke)
        platz.zeile_neu(re, self.theke, code="BAT-1", menge="2")
        logik.abschliessen(re, self.theke)
        salden = {s["kunde"]: s for s in platz.pfand_salden()}
        self.assertEqual(salden[self.kunde.pk]["offen"], D("2"))


class UmleitungTest(Basis):
    """Alle Wege zu einem Beleg führen in die Belegerfassung; die alte Seite bleibt nur als Belegdetails (ⓘ)."""

    def test_neu_ohne_kunde_landet_im_laufkunden_tab(self):
        r = self.client.post(reverse("belege:neu", args=[Beleg.RECHNUNG]), follow=True)
        b = Beleg.objects.get(typ=Beleg.RECHNUNG)
        self.assertIsNone(b.kunde)
        self.assertEqual(r.redirect_chain[-1][0], reverse("belege:platz_kunde", args=[0]) + f"?reg=rechnungen&beleg={b.pk}")
        self.assertContains(r, "ohne Kundenkonto")
        self.assertContains(r, 'id="platz-laufkunde"')

    def test_neu_mit_kunde_und_detail_link(self):
        r = self.client.post(reverse("belege:neu", args=[Beleg.AUFTRAG]), {"kunde": self.kunde.pk}, follow=True)
        b = Beleg.objects.get(typ=Beleg.AUFTRAG)
        self.assertEqual(r.redirect_chain[-1][0], reverse("belege:platz_kunde", args=[self.kunde.pk]) + f"?reg=auftraege&beleg={b.pk}")
        self.assertRedirects(self.client.get(reverse("belege:detail", args=[b.pk])),
                             reverse("belege:platz_kunde", args=[self.kunde.pk]) + f"?reg=auftraege&beleg={b.pk}")

    def test_gutschrift_im_register_reklamationen(self):
        gu = Beleg.objects.create(typ=Beleg.GUTSCHRIFT, kunde=self.kunde)
        self.client.force_login(self.chef)                               # Gutschriften: Büro/Chef
        r = self.client.get(reverse("belege:detail", args=[gu.pk]), follow=True)
        self.assertEqual(r.redirect_chain[-1][0], reverse("belege:platz_kunde", args=[self.kunde.pk]) + f"?reg=reklamationen&beleg={gu.pk}")
        self.assertContains(r, "Neue Gutschrift (F2)")
        self.assertContains(r, "Reklamation erfassen")

    def test_belegdetails_nur_kopfdaten(self):
        b = self.auftrag()
        platz.zeile_neu(b, self.theke, code="BEL-1")
        url = reverse("belege:detail", args=[b.pk]) + "?details=1"
        r = self.client.get(url)
        self.assertContains(r, "Belegdetails")
        self.assertContains(r, 'name="kopf-zahlungsart"')
        self.assertNotContains(r, "Artikel hinzufügen")
        r = self.client.post(url, {"details": "1", "kopf-kunde": self.kunde.pk, "kopf-bestellnummer": "PO-1",
                                   "kopf-zahlungsart": ""})
        self.assertRedirects(r, reverse("belege:platz_kunde", args=[self.kunde.pk]) + f"?reg=auftraege&beleg={b.pk}",
                             fetch_redirect_response=False)
        b.refresh_from_db()
        self.assertEqual(b.bestellnummer, "PO-1")
        self.assertEqual(b.positionen.count(), 1)                       # Positionen bleiben unangetastet

    def test_alte_erfassung_gibt_es_nicht_mehr(self):
        b = self.auftrag()
        r = self.client.get(reverse("belege:detail", args=[b.pk]) + "?klassisch=1")
        self.assertRedirects(r, reverse("belege:platz_kunde", args=[self.kunde.pk]) + f"?reg=auftraege&beleg={b.pk}",
                             fetch_redirect_response=False)
        # Ein Positions-Formular ohne details=1 ändert höchstens Kopfdaten, nie Positionen
        platz.zeile_neu(b, self.theke, code="BEL-1")
        self.client.post(reverse("belege:detail", args=[b.pk]), {"kopf-kunde": self.kunde.pk, "kopf-zahlungsart": "",
                                                                 "pos-TOTAL_FORMS": "1", "pos-INITIAL_FORMS": "1",
                                                                 "pos-0-DELETE": "on"})
        self.assertEqual(b.positionen.count(), 1)
        seite = self.client.get(reverse("belege:detail", args=[b.pk]) + "?details=1").content.decode()
        for alt in ("positionen.js", "data-tastatur", f"/belege/{b.pk}/artikel/", f"/belege/{b.pk}/frei/", "Artikel hinzufügen"):
            self.assertNotIn(alt, seite)

    def test_nicht_gefunden_und_dazu_passt(self):
        from artikel.models import Artikelbezug

        b = self.auftrag()
        r = self.client.post(reverse("belege:platz_zeile", args=[b.pk]), {"code": "GIBTSNICHT-9"},
                             content_type="application/json")
        self.assertEqual((r.status_code, r.json()["nicht_gefunden"]), (400, "GIBTSNICHT-9"))
        p, _, _ = platz.zeile_neu(b, self.theke, code="BEL-1")
        zubehoer = Artikel.objects.create(artikelnummer="ZUB-1", bezeichnung="Warnkontakt", vk_netto=D("5"))
        Artikelbezug.objects.create(artikel=p.artikel, ziel=zubehoer, art=Artikelbezug.ZUBEHOER, hinweis="mit tauschen")
        d = self.client.get(reverse("belege:platz_daten", args=[b.pk])).json()["dazu_passt"]
        self.assertEqual([(z["pk"], z["zu"], z["hinweis"]) for z in d], [(zubehoer.pk, "BEL-1", "mit tauschen")])
        platz.zeile_neu(b, self.theke, artikel_pk=zubehoer.pk)          # Klick auf den Vorschlag
        self.assertEqual(self.client.get(reverse("belege:platz_daten", args=[b.pk])).json()["dazu_passt"], [])

    def test_steuerberater_und_anzahlung_bleiben_auf_alter_ansicht(self):
        b = self.auftrag()
        platz.zeile_neu(b, self.theke, code="BEL-1")
        au = logik.abschliessen(b, self.theke)
        az = logik.abschliessen(logik.anzahlungsrechnung(au, D("10"), self.theke), self.theke)
        self.assertEqual(self.client.get(reverse("belege:detail", args=[az.pk])).status_code, 200)
        stb = User.objects.create_user("stb", password="x")
        stb.groups.add(Group.objects.get(name="Steuerberater"))
        self.client.force_login(stb)
        self.assertEqual(self.client.get(reverse("belege:detail", args=[au.pk])).status_code, 200)

    def test_kreditlimit_freigabe_nur_buero(self):
        self.kunde.kreditlimit = D("10")
        self.kunde.save()
        b = self.auftrag()
        platz.zeile_neu(b, self.theke, code="BEL-1")
        r, j = self.post("belege:platz_verarbeiten", b, {"ziel": "abschliessen", "freigabe": "1"})
        self.assertEqual(r.status_code, 400)                             # Theke darf nicht freigeben
        self.assertIn("Kreditlimit", j["fehler"])
        buero = User.objects.create_user("buero", password="x")
        buero.groups.add(Group.objects.get(name="Büro"))
        self.client.force_login(buero)
        r, j = self.post("belege:platz_verarbeiten", b, {"ziel": "abschliessen", "freigabe": "1"})
        self.assertTrue(j["ok"], j)
