"""Tests: Feiertage, Slot-Berechnung, Doppelbuchung, Verschieben/Storno, Online-Buchung und Termin-Seiten."""
from datetime import date, time, timedelta

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from kern.rollen import BUERO, WERKSTATT
from kunden.models import Fahrzeug, Kunde

from . import links, reifen, termine
from .feiertage import feiertag
from .models import Arbeitsplatz, Aufgabe, Einstellung, Leistung, Reifensatz, Sperrzeit, Termin
from .standard import standard_anlegen
from .tests import benutzer


def naechster_montag(mindestens_tage=7):
    tag = timezone.localdate() + timedelta(days=mindestens_tage)
    while tag.weekday() != 0 or feiertag(tag, "NW") or feiertag(tag - timedelta(days=2), "NW"):
        tag += timedelta(days=1)
    return tag


class FeiertagTests(TestCase):
    def test_feiertage(self):
        self.assertEqual(feiertag(date(2026, 4, 3), "NW"), "Karfreitag")  # Ostern 2026 = 5.4.
        self.assertEqual(feiertag(date(2026, 6, 4), "NW"), "Fronleichnam")
        self.assertIsNone(feiertag(date(2026, 6, 4), "NI"))
        self.assertEqual(feiertag(date(2026, 11, 18), "SN"), "Buß- und Bettag")
        self.assertEqual(feiertag(date(2026, 10, 31), "NI"), "Reformationstag")
        self.assertIsNone(feiertag(date(2026, 12, 2), "NW"))


class Basis(TestCase):
    def setUp(self):
        cache.clear()
        standard_anlegen()
        e = Einstellung.laden()
        e.mitarbeiter_parallel, e.raster_min = 2, 15
        e.save()
        self.tag = naechster_montag()
        self.oel = Leistung.objects.get(name="Ölwechsel")  # 30 Min., Hebebühne
        self.wechsel = Leistung.objects.get(name="Reifenwechsel")  # 30 Min., Montage
        self.einl = Leistung.objects.get(name="Reifenwechsel mit Einlagerung")
        self.hb1, self.hb2 = Arbeitsplatz.objects.get(name="Hebebühne 1"), Arbeitsplatz.objects.get(name="Hebebühne 2")
        self.kunde = Kunde.objects.create(name="Erika Muster", email="erika@example.org")
        self.fz = Fahrzeug.objects.create(kunde=self.kunde, kennzeichen="MS-AB 123")

    def um(self, h, m=0, tag=None):
        return termine.lokal(tag or self.tag, time(h, m))


class SlotTests(Basis):
    def test_dauer_wird_auf_raster_aufgerundet(self):
        l = Leistung(dauer_min=50)
        self.assertEqual(termine.dauer([l]), timedelta(minutes=60))
        self.assertEqual(termine.dauer([self.oel, self.wechsel]), timedelta(minutes=60))

    def test_oeffnungszeiten_und_mittagspause(self):
        zeiten = [z for z, _ in termine.freie_zeiten(self.tag, [self.oel])]
        self.assertEqual(zeiten[0], self.um(8))
        self.assertIn(self.um(12), zeiten)          # 12:00–12:30 passt noch
        self.assertNotIn(self.um(12, 15), zeiten)   # würde in die Pause reichen
        self.assertIn(self.um(13, 30), zeiten)
        self.assertEqual(zeiten[-1], self.um(17))   # letzte Anfangszeit vor 17:30
        self.assertEqual(termine.freie_zeiten(self.tag + timedelta(days=6), [self.oel]), [])  # Sonntag zu

    def test_feiertag_geschlossen(self):
        self.assertEqual(termine.freie_zeiten(date(2027, 1, 1), [self.oel]), [])

    def test_hebebuehnen_und_mitarbeiter_begrenzen(self):
        termine.buchen(self.kunde, [self.oel], self.um(8))
        termine.buchen(self.kunde, [self.oel], self.um(8))
        frei = dict(termine.freie_zeiten(self.tag, [self.oel]))
        self.assertNotIn(self.um(8), frei)
        self.assertNotIn(self.um(8), dict(termine.freie_zeiten(self.tag, [self.wechsel])))  # 2 Mitarbeiter belegt
        e = Einstellung.laden()
        e.mitarbeiter_parallel = 3
        e.save()
        self.assertEqual(dict(termine.freie_zeiten(self.tag, [self.wechsel]))[self.um(8)].name, "Reifenplatz")

    def test_montage_bevorzugt_reifenplatz_hebebuehne_nur_hebebuehne(self):
        self.assertEqual(dict(termine.freie_zeiten(self.tag, [self.wechsel]))[self.um(8)].art, Arbeitsplatz.MONTAGE)
        self.assertEqual(dict(termine.freie_zeiten(self.tag, [self.oel, self.wechsel]))[self.um(8)].art,
                         Arbeitsplatz.HEBEBUEHNE)

    def test_sperrzeiten(self):
        Sperrzeit.objects.create(von=self.um(8), bis=self.um(10), arbeitsplatz=self.hb1, grund="Wartung")
        self.assertEqual(dict(termine.freie_zeiten(self.tag, [self.oel]))[self.um(8)], self.hb2)
        Sperrzeit.objects.create(von=self.um(13, 30), bis=self.um(17, 30), grund="Betriebsausflug")
        zeiten = [z for z, _ in termine.freie_zeiten(self.tag, [self.oel])]
        self.assertFalse([z for z in zeiten if z >= self.um(13)])

    def test_online_vorlauf_und_horizont(self):
        jetzt = self.um(9)
        online = [z for z, _ in termine.freie_zeiten(self.tag, [self.oel], online=True, jetzt=jetzt)]
        self.assertEqual(online[0], self.um(11))  # 2 Stunden Vorlauf
        intern = [z for z, _ in termine.freie_zeiten(self.tag, [self.oel], jetzt=jetzt)]
        self.assertEqual(intern[0], self.um(9))
        weit = timezone.localdate() + timedelta(days=200)
        self.assertEqual(termine.freie_zeiten(weit, [self.oel], online=True), [])

    def test_tage_mit_freien_zeiten(self):
        tage = termine.tage_mit_freien_zeiten([self.oel], ab=self.tag, anzahl=5)
        self.assertEqual(tage[0][0], self.tag)
        self.assertTrue(all(d.weekday() != 6 for d, _ in tage))


class BuchungTests(Basis):
    def test_keine_doppelbuchung(self):
        Arbeitsplatz.objects.filter(pk=self.hb2.pk).update(aktiv=False)
        termine.buchen(self.kunde, [self.oel], self.um(8))
        with self.assertRaises(termine.TerminFehler):
            termine.buchen(self.kunde, [self.oel], self.um(8))
        with self.assertRaises(termine.TerminFehler):  # überlappend
            termine.buchen(self.kunde, [self.oel], self.um(8, 15))
        termine.buchen(self.kunde, [self.oel], self.um(8, 30))
        self.assertEqual(Termin.objects.count(), 2)

    def test_zweite_buchung_geht_auf_zweite_hebebuehne(self):
        a = termine.buchen(self.kunde, [self.oel], self.um(8))
        b = termine.buchen(self.kunde, [self.oel], self.um(8))
        self.assertEqual({a.arbeitsplatz, b.arbeitsplatz}, {self.hb1, self.hb2})

    def test_nur_rasterzeiten(self):
        with self.assertRaises(termine.TerminFehler):
            termine.buchen(self.kunde, [self.oel], self.um(8, 7))

    def test_stornierter_termin_gibt_platz_frei(self):
        Arbeitsplatz.objects.filter(pk=self.hb2.pk).update(aktiv=False)
        t = termine.buchen(self.kunde, [self.oel], self.um(8))
        termine.stornieren(t)
        termine.buchen(self.kunde, [self.oel], self.um(8))

    def test_verschieben(self):
        t = termine.buchen(self.kunde, [self.oel], self.um(8))
        termine.verschieben(t, self.um(14))
        t.refresh_from_db()
        self.assertEqual((t.beginn, t.ende), (self.um(14), self.um(14, 30)))
        Arbeitsplatz.objects.filter(pk=self.hb2.pk).update(aktiv=False)
        anderer = termine.buchen(self.kunde, [self.oel], self.um(15))
        with self.assertRaises(termine.TerminFehler):
            termine.verschieben(t, anderer.beginn)

    def test_reifenwechsel_erzeugt_aufgabe_am_vortag(self):
        reifen.lagerorte_anlegen("A", 1, 1, 1, 2)
        satz = reifen.einlagern(Reifensatz(kunde=self.kunde, fahrzeug=self.fz, saison=Reifensatz.WINTER))
        t = termine.buchen(self.kunde, [self.einl], self.um(9), fahrzeug=self.fz)
        self.assertEqual(t.reifensatz, satz)
        a = Aufgabe.objects.get(termin=t)
        self.assertIn("A-01-1-1", a.text)
        self.assertEqual(a.faellig_am, self.tag - timedelta(days=2))  # Samstag (Sonntag geschlossen)
        termine.verschieben(t, self.um(9, tag=self.tag + timedelta(days=2)))  # Mittwoch
        self.assertEqual(Aufgabe.objects.get(termin=t).faellig_am, self.tag + timedelta(days=1))
        termine.stornieren(t)
        self.assertFalse(Aufgabe.objects.filter(termin=t).exists())

    def test_frist_fuer_kunden(self):
        t = termine.buchen(self.kunde, [self.oel], self.um(10))
        self.assertTrue(termine.kunde_darf_aendern(t, jetzt=t.beginn - timedelta(hours=25)))
        self.assertFalse(termine.kunde_darf_aendern(t, jetzt=t.beginn - timedelta(hours=23)))

    def test_angefragt_wenn_nicht_sofort_fest(self):
        e = Einstellung.laden()
        e.sofort_fest = False
        e.save()
        self.assertEqual(termine.buchen(self.kunde, [self.oel], self.um(8), quelle=Termin.ONLINE).status, Termin.ANGEFRAGT)
        self.assertEqual(termine.buchen(self.kunde, [self.oel], self.um(9)).status, Termin.GEBUCHT)


class KundeErkennenTests(Basis):
    def test_kennzeichen_schreibweise(self):
        self.assertEqual(termine.kennzeichen_schreibweise("ms ab123"), "MS-AB 123")
        self.assertEqual(termine.kennzeichen_schreibweise("B-X 1E"), "B-X 1E")

    def test_bestehender_kunde_ueber_kennzeichen_und_email(self):
        k, f, sicher = termine.kunde_fuer_buchung("E. Muster", "ERIKA@example.org", "", "msab 123")
        self.assertEqual((k, f, sicher), (self.kunde, self.fz, True))

    def test_nur_email_passt(self):
        k, f, sicher = termine.kunde_fuer_buchung("Erika", "erika@example.org", "", "MS-XY 9")
        self.assertEqual(k, self.kunde)
        self.assertFalse(sicher)
        self.assertEqual(f.kennzeichen, "MS-XY 9")

    def test_neuer_kunde(self):
        k, f, sicher = termine.kunde_fuer_buchung("Neu Mann", "neu@example.org", "0171 123", "ms ab 999", "VW", "Polo")
        self.assertNotEqual(k, self.kunde)
        self.assertTrue(sicher)
        self.assertEqual((f.kennzeichen, f.hersteller), ("MS-AB 999", "VW"))


class OnlineBuchungTests(Basis):
    def daten(self, **extra):
        d = {"l": [self.oel.pk], "tag": self.tag.isoformat(), "zeit": self.um(10).isoformat(), "name": "Paul Neu",
             "email": "paul@example.org", "mobil": "0171 555", "kennzeichen": "ms pn 77", "hersteller": "Opel",
             "modell": "Astra", "kontaktkanal": "whatsapp", "einwilligung": "on"}
        d.update(extra)
        return d

    def test_seiten_schritte(self):
        seite = self.client.get(reverse("termin_buchen"))
        self.assertContains(seite, "Ölwechsel")
        self.assertNotContains(seite, "Erika")  # keine Kundendaten
        seite = self.client.get(reverse("termin_buchen"), {"l": self.oel.pk, "tag": self.tag.isoformat()})
        self.assertContains(seite, self.um(10).isoformat())

    def test_buchen_legt_kunde_fahrzeug_termin_und_einwilligung_an(self):
        antwort = self.client.post(reverse("termin_buchen"), self.daten())
        t = Termin.objects.get()
        self.assertRedirects(antwort, reverse("termin_verwalten", args=[links.termin_token(t)]) + "?neu=1")
        self.assertEqual((t.quelle, t.status, t.beginn), (Termin.ONLINE, Termin.GEBUCHT, self.um(10)))
        self.assertEqual(t.fahrzeug.kennzeichen, "MS-PN 77")
        self.assertEqual(t.kunde.kontaktkanal, "whatsapp")
        self.assertTrue(t.kunde.darf_kontaktieren("whatsapp"))
        self.assertContains(self.client.get(antwort["Location"]), "Dein Termin ist gebucht")

    def test_email_treffer_aendert_keine_einwilligung(self):
        self.client.post(reverse("termin_buchen"), self.daten(email="erika@example.org", kennzeichen="X-Y 1"))
        t = Termin.objects.get()
        self.assertEqual(t.kunde, self.kunde)
        self.assertFalse(self.kunde.darf_kontaktieren("whatsapp"))
        self.kunde.refresh_from_db()
        self.assertEqual(self.kunde.kontaktkanal, "keiner")

    def test_honeypot_und_pflichtfelder(self):
        self.client.post(reverse("termin_buchen"), self.daten(webseite="http://spam"))
        self.client.post(reverse("termin_buchen"), self.daten(email="", mobil=""))
        self.client.post(reverse("termin_buchen"), self.daten(kontaktkanal="email", email=""))
        self.assertFalse(Termin.objects.exists())

    def test_vergebene_zeit(self):
        Arbeitsplatz.objects.filter(pk=self.hb2.pk).update(aktiv=False)
        termine.buchen(self.kunde, [self.oel], self.um(10))
        seite = self.client.post(reverse("termin_buchen"), self.daten())
        self.assertContains(seite, "nicht mehr frei")
        self.assertEqual(Termin.objects.count(), 1)

    def test_nicht_online_buchbare_leistung(self):
        self.oel.online_buchbar = False
        self.oel.save()
        self.client.post(reverse("termin_buchen"), self.daten())
        self.assertFalse(Termin.objects.exists())

    def test_mengenbegrenzung(self):
        for _ in range(11):
            seite = self.client.post(reverse("termin_buchen"), self.daten(webseite="x"))
        self.assertContains(seite, "Zu viele Versuche")

    def test_persoenliche_einladung(self):
        url = links.einladung_link(self.kunde, self.fz)
        pfad = url[url.index("/termin/"):]
        self.assertContains(self.client.get(pfad), "Erika Muster")
        token = pfad.split("einladung=")[1]
        self.client.post(reverse("termin_buchen"), {"einladung": token, "l": [self.oel.pk], "zeit": self.um(11).isoformat()})
        t = Termin.objects.get()
        self.assertEqual((t.kunde, t.fahrzeug), (self.kunde, self.fz))
        manipuliert = token[:-2] + ("aa" if not token.endswith("aa") else "bb")
        self.assertNotContains(self.client.get(reverse("termin_buchen"), {"einladung": manipuliert}), "Erika")


class VerwaltenTests(Basis):
    def test_stornieren_und_verschieben_durch_kunden(self):
        t = termine.buchen(self.kunde, [self.oel], self.um(10), quelle=Termin.ONLINE)
        url = reverse("termin_verwalten", args=[links.termin_token(t)])
        seite = self.client.get(url, {"verschieben": 1, "tag": self.tag.isoformat()})
        self.assertContains(seite, "Termin stornieren")
        self.client.post(url, {"aktion": "verschieben", "zeit": self.um(14).isoformat()})
        t.refresh_from_db()
        self.assertEqual(t.beginn, self.um(14))
        self.client.post(url, {"aktion": "storno"})
        t.refresh_from_db()
        self.assertEqual(t.status, Termin.STORNIERT)

    def test_nach_frist_nur_telefonisch(self):
        jetzt = timezone.now()
        t = Termin.objects.create(kunde=self.kunde, arbeitsplatz=self.hb1, beginn=jetzt + timedelta(hours=5),
                                  ende=jetzt + timedelta(hours=6))
        url = reverse("termin_verwalten", args=[links.termin_token(t)])
        self.assertContains(self.client.get(url), "nur noch telefonisch")
        self.client.post(url, {"aktion": "storno"})
        t.refresh_from_db()
        self.assertEqual(t.status, Termin.GEBUCHT)

    def test_falscher_link(self):
        self.assertEqual(self.client.get(reverse("termin_verwalten", args=["123:abc"])).status_code, 404)


class InterneSeitenTests(Basis):
    def test_kalender_neu_detail(self):
        self.client.force_login(benutzer("mech", WERKSTATT))
        t = termine.buchen(self.kunde, [self.oel], self.um(9), fahrzeug=self.fz)
        seite = self.client.get(reverse("werkstatt:termine"), {"tag": self.tag.isoformat()})
        self.assertContains(seite, "MS-AB 123")
        self.assertContains(seite, "Hebebühne 2")
        antwort = self.client.post(reverse("werkstatt:termin_neu"), {
            "kunde": self.kunde.pk, "l": [self.wechsel.pk], "tag": self.tag.isoformat(), "zeit": self.um(10).isoformat()})
        neu = Termin.objects.exclude(pk=t.pk).get()
        self.assertRedirects(antwort, reverse("werkstatt:termin", args=[neu.pk]))
        self.assertContains(self.client.get(reverse("werkstatt:termin", args=[neu.pk])), "/termin/v/")
        self.client.post(reverse("werkstatt:termin", args=[neu.pk]), {"aktion": "erledigt"})
        neu.refresh_from_db()
        self.assertEqual(neu.status, Termin.ERLEDIGT)
        # Einstellungen nur fürs Büro
        self.assertEqual(self.client.get(reverse("werkstatt:termine_einstellungen")).status_code, 302)

    def test_einstellungen_buero(self):
        self.client.force_login(benutzer("buero", BUERO))
        self.assertContains(self.client.get(reverse("werkstatt:termine_einstellungen")), "Fronleichnam")
        self.client.post(reverse("werkstatt:termine_einstellungen"), {
            "teil": "sperre", "s-von": f"{self.tag}T08:00", "s-bis": f"{self.tag}T18:00", "s-grund": "Urlaub"})
        self.assertEqual(Sperrzeit.objects.get().grund, "Urlaub")
        self.assertEqual(termine.freie_zeiten(self.tag, [self.oel]), [])

    def test_aufgabe_erledigt_stellt_reifen_bereit(self):
        self.client.force_login(benutzer("mech", WERKSTATT))
        reifen.lagerorte_anlegen("A", 1, 1, 1, 1)
        satz = reifen.einlagern(Reifensatz(kunde=self.kunde, fahrzeug=self.fz))
        t = termine.buchen(self.kunde, [self.einl], self.um(9), fahrzeug=self.fz)
        a = t.aufgaben.get()
        self.client.post(reverse("werkstatt:aufgabe_erledigt", args=[a.pk]), {"weiter": "https://boese.example/"})
        satz.refresh_from_db()
        self.assertEqual(satz.status, Reifensatz.ABHOLBEREIT)
        self.assertIsNotNone(Aufgabe.objects.get(pk=a.pk).erledigt_am)
