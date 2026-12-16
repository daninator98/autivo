"""Strikte Datentrennung: Firma A sieht und ändert nie Daten von Firma B – auch nicht mit fremden IDs im Link."""
from django.contrib.auth.models import User
from django.test import Client

from kunden.models import Kunde
from plattform import mandant as mandanten
from plattform.middleware import COOKIE, cookie_wert
from plattform.models import Anmeldename

from .basis import FirmenTestfall


class TrennungTest(FirmenTestfall):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.kunde1 = Kunde.objects.create(name="Kunde von Firma Eins")
        with mandanten.aktiv(cls.f[0]):
            cls.kunde_a = Kunde.objects.create(name="Kunde von Handel A")

    def test_eigene_datenbank_je_firma(self):
        self.assertFalse(Kunde.objects.filter(name="Kunde von Handel A").exists())
        with mandanten.aktiv(self.f[0]):
            self.assertTrue(Kunde.objects.filter(name="Kunde von Handel A").exists())
            self.assertFalse(Kunde.objects.filter(name="Kunde von Firma Eins").exists())
        with mandanten.aktiv(self.f[1]):
            self.assertEqual(Kunde.objects.count(), 0)

    def test_benutzerverzeichnis(self):
        self.assertEqual(Anmeldename.objects.get(name="chef@handel.test").mandant, self.f[0])
        self.assertEqual(Anmeldename.objects.get(name="chef1").mandant.nr, 1)
        self.assertFalse(User.objects.filter(username="chef@handel.test").exists())

    def test_anmeldung_landet_in_eigener_firma(self):
        c = self.anmelden("chef@handel.test")
        self.assertIn(COOKIE, c.cookies)
        seite = c.get("/kunden/")
        self.assertContains(seite, "Kunde von Handel A")
        self.assertNotContains(seite, "Kunde von Firma Eins")

    def test_fremde_id_liefert_nichts(self):
        c = self.anmelden("chef@handel.test")
        # ID des Kunden von Firma 1 ist in Firma A unbekannt (eigene Datenbank) -> 404 oder anderer Datensatz
        antwort = c.get(f"/kunden/{self.kunde1.pk}/")
        self.assertNotContains(antwort, "Kunde von Firma Eins", status_code=antwort.status_code)

    def test_sitzung_gilt_nicht_in_anderer_firma(self):
        c = self.anmelden("chef@handel.test")
        # Firmen-Cookie auf Firma B fälschen (richtig signiert): Sitzung von A ist in B unbekannt -> Anmeldung nötig
        c.cookies[COOKIE] = cookie_wert(self.f[1].nr)
        antwort = c.get("/kunden/")
        self.assertEqual(antwort.status_code, 302)
        self.assertIn("/anmelden/", antwort["Location"])

    def test_gefaelschtes_cookie_wird_ignoriert(self):
        c = Client()
        c.cookies[COOKIE] = "2:gefaelscht"
        self.assertEqual(c.get("/anmelden/").status_code, 200)

    def test_firma_eins_unveraendert(self):
        c = self.anmelden("chef1")
        seite = c.get("/kunden/")
        self.assertContains(seite, "Kunde von Firma Eins")
        self.assertNotContains(seite, "Kunde von Handel A")

    def test_nummernkreise_getrennt(self):
        nr1 = Kunde.objects.get(pk=self.kunde1.pk).kundennummer
        with mandanten.aktiv(self.f[0]):
            nra = Kunde.objects.get(name="Kunde von Handel A").kundennummer
        self.assertEqual(nr1, nra)  # beide Firmen beginnen ihren eigenen Nummernkreis
