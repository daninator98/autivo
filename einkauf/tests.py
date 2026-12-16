from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from artikel.models import Artikel
from belege import logik as beleg_logik
from belege.models import Beleg
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from . import logik
from .models import Benachrichtigung, Bestellung, Lieferant, Lieferantenartikel

CSV_NORD = (
    "lieferanten_artnr;bezeichnung;hersteller;herstellernummer;ean;ek_netto;verfuegbar;lieferzeit_tage\n"
    "N-1;Bremsbeläge VA;Musterbrems;MB 4471;;23,40;12;\n"
    "N-2;Luftfilter;Filterhaus;FH-LF220;4000000000001;7,40;0;\n"
    "N-3;Kühlerschlauch;Schlauchwerk;SW-99;;14,00;5;\n"
    "N-4;Kaputt;;;;abc;;\n"
).encode("utf-8")
CSV_EXPRESS = (
    "lieferanten_artnr;bezeichnung;hersteller;herstellernummer;ek_netto;verfuegbar;lieferzeit_tage\n"
    "X-1;Bremsbeläge vorne;Musterbrems;MB4471;24,90;40;0\n"
    "X-2;Luftfilter;Filterhaus;FH LF 220;7,95;3;0\n"
).encode("utf-8")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class EinkaufTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("e", password="x")
        self.belag = Artikel.objects.create(artikelnummer="BR-1", bezeichnung="Bremsbeläge", hersteller="Musterbrems",
                                            herstellernummer="MB-4471", mindestbestand=D("4"), vk_netto=D("49"))
        self.luft = Artikel.objects.create(artikelnummer="FI-2", bezeichnung="Luftfilter", hersteller="Filterhaus",
                                           herstellernummer="FH-LF220", ean="4000000000001", mindestbestand=D("6"))
        buchen(self.belag, 1, Lagerbewegung.ZUGANG)
        self.nord = Lieferant.objects.create(name="Nord", email_bestellung="b@nord.example", lieferzeit_tage=1, prioritaet=1)
        self.express = Lieferant.objects.create(name="Express", anbindung=Lieferant.MANUELL, lieferzeit_tage=0, prioritaet=2)
        self.e_nord = logik.preisliste_importieren(self.nord, CSV_NORD)
        logik.preisliste_importieren(self.express, CSV_EXPRESS)

    def test_preisliste_zuordnung(self):
        self.assertEqual(self.e_nord["neu"], 3)
        self.assertEqual(self.e_nord["zugeordnet"], 2)  # Belag über Hersteller+Nr. (Schreibweise egal), Filter über EAN
        self.assertEqual(len(self.e_nord["fehler"]), 1)
        self.assertIsNone(Lieferantenartikel.objects.get(lieferanten_artnr="N-3").artikel)
        # erneuter Import aktualisiert statt doppelt
        e = logik.preisliste_importieren(self.nord, CSV_NORD.replace(b"23,40", b"22,00"))
        self.assertEqual(e["aktualisiert"], 3)
        self.assertEqual(Lieferantenartikel.objects.get(lieferanten_artnr="N-1").ek_netto, D("22.00"))

    def test_preisvergleich_markiert_guenstigste_und_schnellste(self):
        liste = logik.angebote(self.belag)
        self.assertEqual(liste[0].lieferant, self.nord)
        self.assertTrue(liste[0].ist_guenstigste)
        self.assertTrue(next(a for a in liste if a.lieferant == self.express).ist_schnellste)
        # Nord hat Luftfilter nicht vorrätig -> Express ist bestes Angebot
        self.assertEqual(logik.bestes_angebot(self.luft).lieferant, self.express)

    def test_suche_findet_herstellernummer_ohne_trennzeichen(self):
        gruppen = logik.suche("MB4471")
        self.assertEqual(len(gruppen), 1)
        self.assertEqual(len(gruppen[0]["angebote"]), 2)
        self.assertEqual(logik.suche("kühlerschlauch")[0]["artikel"], None)

    def test_bestellvorschlag_und_versand_per_email(self):
        v = {x["artikel"].pk: x for x in logik.bestellvorschlag()}
        self.assertEqual(v[self.belag.pk]["menge"], D("3"))
        for x in v.values():
            logik.in_bestellung_legen(x["angebot"], x["menge"], self.user)
        b = Bestellung.objects.get(lieferant=self.nord)
        self.assertEqual(b.positionen.count(), 1)
        # Bereits bestellt -> kein erneuter Vorschlag
        self.assertNotIn(self.belag.pk, {x["artikel"].pk for x in logik.bestellvorschlag()})
        meldung = logik.versenden(b, self.user)
        b.refresh_from_db()
        self.assertEqual(b.status, Bestellung.BESTELLT)
        self.assertTrue(b.nummer.startswith("BE"))
        self.assertIn("E-Mail", meldung)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["b@nord.example"])
        self.assertIn("N-1", mail.outbox[0].attachments[0][1])
        with self.assertRaises(logik.EinkaufFehler):
            logik.versenden(b, self.user)

    def test_teccom_ohne_freischaltung_faellt_auf_email_zurueck(self):
        self.nord.anbindung = Lieferant.TECCOM
        self.nord.save()
        logik.in_bestellung_legen(Lieferantenartikel.objects.get(lieferanten_artnr="N-1"), 1, self.user)
        logik.versenden(Bestellung.objects.get(lieferant=self.nord), self.user)
        self.assertEqual(Bestellung.objects.get(lieferant=self.nord).versandweg, "email")

    def test_unbekanntes_teil_wird_beim_bestellen_angelegt(self):
        la = Lieferantenartikel.objects.get(lieferanten_artnr="N-3")
        pos = logik.in_bestellung_legen(la, 2, self.user)
        self.assertIsNotNone(pos.artikel)
        self.assertEqual(pos.artikel.vk_netto, D("19.60"))  # 14,00 + 40 % Standardaufschlag
        self.assertEqual(pos.artikel.herstellernummer, "SW-99")

    def test_wareneingang_kundenauftrag_benachrichtigung(self):
        kunde = Kunde.objects.create(name="Werkstatt X", telefon="0123")
        auftrag = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=kunde)
        beleg_logik.artikel_hinzufuegen(auftrag, self.belag, D("5"))
        auftrag = beleg_logik.abschliessen(auftrag, self.user)
        fehl = logik.fehlmengen_fuer_auftrag(auftrag)
        self.assertEqual(fehl[0]["menge"], D("4"))  # 5 benötigt, 1 am Lager
        pos = logik.in_bestellung_legen(fehl[0]["angebot"], fehl[0]["menge"], self.user, kundenbeleg=auftrag)
        self.assertEqual(logik.fehlmengen_fuer_auftrag(auftrag), [])  # schon bestellt
        b = pos.bestellung
        logik.versenden(b, self.user)
        we, n = logik.wareneingang(b, {pos.pk: D("3")}, "LS-1", True, self.user)
        b.refresh_from_db()
        self.assertEqual(b.status, Bestellung.TEILGELIEFERT)
        self.assertEqual(self.belag.bestand, D("4"))
        self.assertEqual(n, 1)
        self.assertIn("Werkstatt X", Benachrichtigung.objects.get().text)
        self.belag.refresh_from_db()
        self.assertEqual(self.belag.ek_netto, D("23.40"))
        with self.assertRaises(logik.EinkaufFehler):
            logik.wareneingang(b, {pos.pk: D("2")}, "", False, self.user)  # nur noch 1 offen
        logik.wareneingang(b, {pos.pk: D("1")}, "LS-2", False, self.user)
        b.refresh_from_db()
        self.assertEqual(b.status, Bestellung.GELIEFERT)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class EinkaufOberflaecheTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.lager = User.objects.create_user("lager", password="x")
        self.lager.groups.add(Group.objects.get(name="Lager"))
        self.theke = User.objects.create_user("theke", password="x")
        self.theke.groups.add(Group.objects.get(name="Theke"))
        self.l = Lieferant.objects.create(name="Nord", email_bestellung="b@nord.example")
        logik.preisliste_importieren(self.l, CSV_NORD, neue_artikel_anlegen=True)

    def test_ablauf(self):
        self.client.force_login(self.theke)
        seite = self.client.get(reverse("einkauf:anfrage"), {"q": "MB 4471"})
        self.assertContains(seite, "N-1")
        la = Lieferantenartikel.objects.get(lieferanten_artnr="N-1")
        self.client.post(reverse("einkauf:in_bestellung"), {"angebot": la.pk, "menge": "2"})
        b = Bestellung.objects.get()
        # Theke darf nicht absenden
        self.client.post(reverse("einkauf:versenden", args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, Bestellung.ENTWURF)
        self.client.force_login(self.lager)
        for name, args in [("einkauf:bestellungen", []), ("einkauf:bestellung", [b.pk]), ("einkauf:druck", [b.pk]),
                           ("einkauf:csv", [b.pk]), ("einkauf:vorschlag", []), ("einkauf:lieferanten", []),
                           ("einkauf:benachrichtigungen", []), ("artikel:detail", [la.artikel_id])]:
            with self.subTest(seite=name):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200)
        self.client.post(reverse("einkauf:versenden", args=[b.pk]), {"weg": "auto"})
        b.refresh_from_db()
        self.assertEqual(b.status, Bestellung.BESTELLT)
        pos = b.positionen.get()
        self.client.post(reverse("einkauf:wareneingang", args=[b.pk]), {f"ein_{pos.pk}": "2", "lieferschein_nr": "77"})
        b.refresh_from_db()
        self.assertEqual(b.status, Bestellung.GELIEFERT)
        self.assertEqual(pos.artikel.bestand, D("2"))
