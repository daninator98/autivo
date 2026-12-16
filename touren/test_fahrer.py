"""Fahrer-App: PIN-Anmeldung, Arbeitszeit, Touren mit Route, Kilometer, Erinnerung, Korrekturen, Monatsauswertung."""
import io
import json
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from belege.models import Beleg
from kern.models import Firma
from kunden.models import Kunde

from . import auswertung, logik, routen, zeiten
from .models import (
    Arbeitstag,
    Fahrer,
    Fahrereinstellung,
    Fahrzeug,
    Monatsabschluss,
    Pause,
    Stopp,
    Strecke,
    Tourfahrt,
    Zeitkorrektur,
)

# Testkarte: jede Adresse liegt auf einer Linie, Entfernung = Abstand in km
ORTE = {"Hauptstr. 1, 10000 Teilestadt": 0, "Werkstr. 1, 10030 Ost": 30, "Ringstr. 2, 10010 Mitte": 10,
        "Am Hang 3, 10020 Berg": 20, "Tankweg 1, 10005 Tanke": 5}


OPTIMAL = [["Werkstatt Mitte", "Werkstatt Berg", "Werkstatt Ost"], ["Werkstatt Ost", "Werkstatt Berg", "Werkstatt Mitte"]]


class TestKarte:
    name = "test"

    def __init__(self):
        self.abfragen = 0

    def matrix(self, von, nach):
        self.abfragen += 1
        return {(a, b): (abs(ORTE[a] - ORTE[b]) * 1000, abs(ORTE[a] - ORTE[b]) * 60) for a in von for b in nach}


def zeit(tag, stunde, minute=0):
    return timezone.make_aware(datetime(tag.year, tag.month, tag.day, stunde, minute))


class FahrerBasis(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        f = Firma.laden()
        f.strasse, f.plz, f.ort = "Hauptstr. 1", "10000", "Teilestadt"
        f.save()
        self.chef = User.objects.create_user("chef_t", password="x")
        self.chef.groups.add(Group.objects.get(name="Chef"))
        self.buero = User.objects.create_user("buero_t", password="x")
        self.buero.groups.add(Group.objects.get(name="Büro"))
        self.wl, self.pin = zeiten.fahrer_anlegen("wl", "Werner", "Lang", beschaeftigung=Fahrer.MINIJOB,
                                                  stundenlohn=D("14.00"), stundenlimit=D("40"))
        self.auto = Fahrzeug.objects.create(name="Sprinter", kennzeichen="TS-AB 123", km_stand=10000)
        self.karte = TestKarte()

    def anmelden(self, fahrer=None, neue_pin="482915"):
        """Wie am Handy: Kürzel + Start-PIN, dann eigene PIN festlegen."""
        fahrer = fahrer or self.wl
        self.client.post(reverse("touren:fahrer_anmelden"), {"kuerzel": fahrer.kuerzel.lower(), "pin": self.pin})
        self.client.post(reverse("touren:fahrer_pin"), {"neu": neue_pin, "wiederholung": neue_pin})


class AnmeldungTest(FahrerBasis):
    def test_fahrer_wl_mit_kuerzel_und_pin(self):
        self.assertEqual(self.wl.kuerzel, "WL")
        self.assertTrue(self.pin.isdigit() and len(self.pin) == 6)
        self.assertNotIn(self.pin, self.wl.pin_hash)
        self.assertFalse(self.wl.benutzer.has_usable_password())
        self.assertTrue(self.wl.benutzer.groups.filter(name="Fahrer").exists())
        # Seite ohne Login -> Fahrer-Anmeldung
        self.assertRedirects(self.client.get(reverse("touren:fahrer")), reverse("touren:fahrer_anmelden") + "?next=/touren/fahrer/",
                             fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("login")), "Benutzername oder Fahrer-Kürzel")
        # Falsche PIN
        antwort = self.client.post(reverse("touren:fahrer_anmelden"), {"kuerzel": "WL", "pin": "000000"})
        self.assertContains(antwort, "Kürzel oder PIN falsch")
        # Richtige PIN -> muss zuerst eigene PIN festlegen
        antwort = self.client.post(reverse("touren:fahrer_anmelden"), {"kuerzel": "wl", "pin": self.pin})
        self.assertRedirects(antwort, reverse("touren:fahrer_pin"))
        self.assertRedirects(self.client.get(reverse("touren:fahrer")), reverse("touren:fahrer_pin"))
        self.client.post(reverse("touren:fahrer_pin"), {"neu": "1234", "wiederholung": "1234"})  # zu einfach
        self.wl.refresh_from_db()
        self.assertTrue(self.wl.pin_aendern)
        self.client.post(reverse("touren:fahrer_pin"), {"neu": "4829", "wiederholung": "4829"})
        self.wl.refresh_from_db()
        self.assertFalse(self.wl.pin_aendern)
        self.assertContains(self.client.get(reverse("touren:fahrer")), "Arbeit beginnen")
        # Abmelden, mit neuer PIN wieder rein
        self.client.logout()
        self.assertRedirects(self.client.post(reverse("touren:fahrer_anmelden"), {"kuerzel": "WL", "pin": "4829"}),
                             reverse("touren:fahrer"))

    def test_sperre_nach_fehlversuchen(self):
        for _ in range(zeiten.MAX_FEHLVERSUCHE):
            self.client.post(reverse("touren:fahrer_anmelden"), {"kuerzel": "WL", "pin": "999999"})
        antwort = self.client.post(reverse("touren:fahrer_anmelden"), {"kuerzel": "WL", "pin": self.pin})
        self.assertContains(antwort, "Zu viele Fehlversuche")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_kuerzel_eindeutig_und_inaktiv(self):
        with self.assertRaises(zeiten.ZeitFehler):
            zeiten.fahrer_anlegen("WL", "Wilma", "Lenz")
        self.wl.aktiv = False
        self.wl.save()
        with self.assertRaises(zeiten.ZeitFehler):
            zeiten.pin_pruefen("WL", self.pin)

    def test_chef_legt_fahrer_an_pin_einmal_sichtbar(self):
        self.client.force_login(self.chef)
        self.client.post(reverse("touren:fahrer_neu"), {"kuerzel": "jk", "vorname": "Jan", "nachname": "Kurz",
                                                         "beschaeftigung": "teilzeit", "stundenlohn": "15", "aktiv": "on"})
        jk = Fahrer.objects.get(kuerzel="JK")
        seite = self.client.get(reverse("touren:fahrer_stammdaten"))
        self.assertContains(seite, "Nur jetzt sichtbar")
        self.assertNotContains(self.client.get(reverse("touren:fahrer_stammdaten")), "Nur jetzt sichtbar")
        self.assertTrue(jk.pin_aendern)
        # Büro darf keine Fahrer anlegen
        self.client.force_login(self.buero)
        self.assertNotEqual(self.client.get(reverse("touren:fahrer_neu")).status_code, 200)


class ArbeitszeitTest(FahrerBasis):
    def test_beginnen_pause_beenden(self):
        self.anmelden()
        url = reverse("touren:fahrer_zeit")
        self.client.post(url, {"aktion": "beginnen"})
        tag = Arbeitstag.objects.get(fahrer=self.wl)
        self.assertEqual(tag.status, Arbeitstag.LAEUFT)
        self.assertContains(self.client.get(reverse("touren:fahrer")), "Arbeitszeit läuft")
        self.client.post(url, {"aktion": "beginnen"})  # doppelt -> kein zweiter Tag
        self.assertEqual(Arbeitstag.objects.count(), 1)
        self.client.post(url, {"aktion": "pause"})
        tag.refresh_from_db()
        self.assertEqual((tag.status, tag.pausen.count()), (Arbeitstag.PAUSE, 1))
        self.client.post(url, {"aktion": "pause_ende"})
        # Zeiten zurückdatieren, damit die Summen greifbar sind
        Arbeitstag.objects.filter(pk=tag.pk).update(beginn=timezone.now() - timedelta(hours=5))
        Pause.objects.filter(arbeitstag=tag).update(beginn=timezone.now() - timedelta(hours=3),
                                                    ende=timezone.now() - timedelta(hours=2, minutes=30))
        antwort = self.client.post(url, {"aktion": "beenden"})
        self.assertRedirects(antwort, reverse("touren:fahrer_feierabend"))
        tag.refresh_from_db()
        self.assertEqual(tag.status, Arbeitstag.BEENDET)
        self.assertAlmostEqual(tag.netto_sekunden() / 3600, 4.5, places=1)
        seite = self.client.get(reverse("touren:fahrer_feierabend"))
        self.assertContains(seite, "4:30")
        # Feierabend -> abmelden
        self.client.post(reverse("touren:fahrer_feierabend"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_ohne_netz_nachgetragen(self):
        self.anmelden()
        url = reverse("touren:fahrer_zeit")
        vorher = int((timezone.now() - timedelta(minutes=20)).timestamp() * 1000)
        antwort = self.client.post(url, json.dumps({"aktion": "beginnen", "offline_ms": vorher - 5000, "versatz_ms": 5000}),
                                   content_type="application/json")
        self.assertTrue(antwort.json()["ok"])
        tag = Arbeitstag.objects.get()
        self.assertTrue(tag.offline)
        self.assertLess(abs((tag.beginn - (timezone.now() - timedelta(minutes=20))).total_seconds()), 5)
        # Zeit aus der Zukunft wird abgelehnt
        zukunft = int((timezone.now() + timedelta(hours=1)).timestamp() * 1000)
        antwort = self.client.post(url, json.dumps({"aktion": "pause", "offline_ms": zukunft}), content_type="application/json")
        self.assertEqual(antwort.status_code, 409)
        self.assertIn("Zukunft", antwort.json()["fehler"])

    def test_vergessen_abzumelden_erinnerung(self):
        tag = zeiten.stempeln(self.wl, "beginnen")
        Arbeitstag.objects.filter(pk=tag.pk).update(beginn=timezone.now() - timedelta(hours=11))
        with mock.patch("kern.push.an_benutzer") as push:
            call_command("arbeitszeit_pruefen", verbosity=0)
            call_command("arbeitszeit_pruefen", verbosity=0)  # nur einmal erinnern
        self.assertEqual(push.call_count, 1)
        self.assertEqual(push.call_args.args[0], self.wl.benutzer)
        tag.refresh_from_db()
        self.assertEqual(tag.status, Arbeitstag.PRUEFEN)
        self.assertIsNotNone(tag.erinnert_am)
        # Fahrer sieht den Hinweis, kann noch beenden – bleibt aber „zu prüfen“
        self.anmelden()
        self.assertContains(self.client.get(reverse("touren:fahrer")), "seit über 10 Stunden")
        self.client.post(reverse("touren:fahrer_zeit"), {"aktion": "beenden"})
        tag.refresh_from_db()
        self.assertEqual(tag.status, Arbeitstag.PRUEFEN)
        self.assertIsNotNone(tag.ende)
        # Monat lässt sich so nicht abschließen
        with self.assertRaises(zeiten.ZeitFehler):
            zeiten.monat_abschliessen(tag.datum.year, tag.datum.month, self.chef)

    def test_admin_korrigiert_zeit_mit_protokoll(self):
        heute = timezone.localdate()
        tag = Arbeitstag.objects.create(fahrer=self.wl, datum=heute, beginn=zeit(heute, 7), status=Arbeitstag.PRUEFEN)
        self.client.force_login(self.buero)  # Büro darf nur lesen
        self.assertNotEqual(self.client.get(reverse("touren:fahrten_arbeitstag", args=[tag.pk])).status_code, 200)
        self.client.force_login(self.chef)
        url = reverse("touren:fahrten_arbeitstag", args=[tag.pk])
        self.client.post(url, {"beginn": f"{heute}T07:00", "ende": f"{heute}T16:30", "grund": ""})
        self.assertFalse(Zeitkorrektur.objects.exists())  # ohne Grund nichts
        self.client.post(url, {"beginn": f"{heute}T07:00", "ende": f"{heute}T16:30", "neu_beginn": f"{heute}T12:00",
                               "neu_ende": f"{heute}T12:30", "grund": "Abmelden vergessen, laut Fahrer 16:30"})
        tag.refresh_from_db()
        self.assertEqual((tag.status, tag.geaendert), (Arbeitstag.BEENDET, True))
        self.assertEqual(timezone.localtime(tag.ende).strftime("%H:%M"), "16:30")
        self.assertEqual(tag.netto_sekunden(), 9 * 3600)
        k = Zeitkorrektur.objects.get(feld="ende")
        self.assertEqual((k.alt, k.benutzer, k.grund), ("–", self.chef, "Abmelden vergessen, laut Fahrer 16:30"))
        self.assertTrue(Zeitkorrektur.objects.filter(objekt="pause").exists())
        # Protokoll unveränderbar
        k.grund = "anders"
        with self.assertRaises(Exception):
            k.save()
        with self.assertRaises(Exception):
            k.delete()
        # Stundenzettel zeigt den Tag als geändert
        z = auswertung.stundenzettel(self.wl, heute.year, heute.month)
        self.assertTrue(z["zeilen"][0]["geaendert"])

    def test_aufbewahrung_kein_loeschen(self):
        tag = zeiten.stempeln(self.wl, "beginnen")
        with self.assertRaises(zeiten.ZeitFehler):
            tag.delete()


@override_settings(GOOGLE_MAPS_API_KEY="", ORS_API_KEY="")
class TourTest(FahrerBasis):
    def setUp(self):
        super().setUp()
        self.k = {}
        for name, strasse, plz, ort in [("Werkstatt Ost", "Werkstr. 1", "10030", "Ost"),
                                        ("Werkstatt Mitte", "Ringstr. 2", "10010", "Mitte"),
                                        ("Werkstatt Berg", "Am Hang 3", "10020", "Berg")]:
            self.k[name] = Kunde.objects.create(name=name, strasse=strasse, plz=plz, ort=ort, telefon="0123")

    def _tour(self):
        f = logik.fahrt_anlegen(timezone.localdate(), self.wl.benutzer, "Werkstätten", self.auto)
        for name in ("Werkstatt Ost", "Werkstatt Mitte", "Werkstatt Berg"):
            logik.kunde_hinzufuegen(f, self.k[name])
        return f

    def test_tour_mit_3_werkstaetten_optimieren_und_navi(self):
        f = self._tour()
        self.assertEqual(logik.start_von(f), "Hauptstr. 1, 10000 Teilestadt")
        km, minuten = logik.route_berechnen(f, self.karte)
        self.assertEqual(km, D("80.0"))  # 0 -> 30 -> 10 -> 20 -> 0
        logik.optimieren(f, self.karte)
        self.assertIn([s.name for s in f.stopps.all()], OPTIMAL)  # Hin- und Rückweg gleich lang
        f.refresh_from_db()
        self.assertEqual((f.km_berechnet, f.route_anbieter), (D("60.0"), "test"))  # 0->10->20->30->0
        # zweiter Durchlauf: alles aus dem Zwischenspeicher
        abfragen = self.karte.abfragen
        logik.route_berechnen(f, self.karte)
        self.assertEqual(self.karte.abfragen, abfragen)
        self.assertTrue(Strecke.objects.filter(anbieter="test").exists())
        navi = logik.navi_link(f)
        self.assertIn("google.com/maps/dir/", navi)
        self.assertIn("%7CAm+Hang+3%2C+10020+Berg%7C", navi)  # Berg in der Mitte, alle 3 Stopps drin

    def test_optimieren_im_buero_fahrer_darf_nicht(self):
        f = self._tour()
        self.anmelden()
        with mock.patch.object(routen, "anbieter", return_value=self.karte):
            a = self.client.post(reverse("touren:fahrer_fahrt", args=[f.pk]), {"aktion": "optimieren"}, follow=True)
            self.assertContains(a, "Die Tour plant das Büro")
            self.client.force_login(self.buero)
            a = self.client.post(reverse("touren:fahrt", args=[f.pk]), {"aktion": "optimieren"}, follow=True)
            self.assertContains(a, "Reihenfolge optimiert: 60.0 km")
        self.assertIn([s.name for s in f.stopps.all()], OPTIMAL)
        self.client.force_login(self.wl.benutzer)
        seite = self.client.get(reverse("touren:fahrer_fahrt", args=[f.pk]))
        self.assertContains(seite, "Navigation starten")
        self.assertNotContains(seite, "Reihenfolge optimieren")
        self.assertNotContains(seite, 'draggable="true"')

    def test_reihenfolge_drag_and_drop(self):
        f = self._tour()
        ids = [s.pk for s in f.stopps.all()][::-1]
        self.client.force_login(self.buero)
        self.client.post(reverse("touren:fahrt", args=[f.pk]), {"aktion": "reihenfolge", "ids": ",".join(map(str, ids))})
        self.assertEqual([s.pk for s in f.stopps.all()], ids)

    def test_stopps_abhaken_kilometer_und_warnungen(self):
        f = self._tour()
        logik.route_berechnen(f, self.karte)
        # Start kleiner als letzter Stand -> Fehler
        with self.assertRaises(logik.TourFehler):
            logik.fahrt_starten(f, self.wl.benutzer, self.auto, 9990)
        # Lücke -> Warnung, nur mit Bestätigung
        with self.assertRaises(logik.LueckeFehler):
            logik.fahrt_starten(f, self.wl.benutzer, self.auto, 10050)
        self.anmelden()
        url = reverse("touren:fahrer_fahrt", args=[f.pk])
        antwort = self.client.post(url, {"aktion": "start", "fahrzeug": self.auto.pk, "km_start": "10050"})
        self.assertIn("luecke=1", antwort["Location"])
        self.client.post(url, {"aktion": "start", "fahrzeug": self.auto.pk, "km_start": "10050", "luecke_ok": "1"})
        f.refresh_from_db()
        self.assertEqual((f.km_start, f.status), (10050, Tourfahrt.UNTERWEGS))
        self.assertIn("Lücke von 50 km", f.km_hinweis)
        # Stopps abhaken mit Uhrzeit, Notiz
        for s in f.stopps.all():
            self.client.post(reverse("touren:fahrer_stopp", args=[s.pk]), {"status": "angekommen", "notiz": "alles gut"})
        self.assertFalse(f.stopps.filter(angekommen_am__isnull=True).exists())
        self.assertEqual(f.stopps.first().fahrer, self.wl.benutzer)
        # Ende kleiner/gleich Start -> Fehler
        self.client.post(url, {"aktion": "ende", "km_ende": "10040"})
        f.refresh_from_db()
        self.assertIsNone(f.km_ende)
        # Falscher Wert (viel zu viel) -> gespeichert, aber Abweichung markiert
        self.client.post(url, {"aktion": "ende", "km_ende": "10150"})
        f.refresh_from_db()
        self.auto.refresh_from_db()
        self.assertEqual((f.km_gefahren, f.status, self.auto.km_stand), (100, Tourfahrt.FERTIG, 10150))
        self.assertIn("Abweichung +25 % zur berechneten Strecke (80.0 km)", f.km_hinweis)
        # Nächste Fahrt muss beim Endstand beginnen
        f2 = logik.fahrt_anlegen(timezone.localdate(), self.wl.benutzer, "Zweite", self.auto)
        logik.fahrt_starten(f2, self.wl.benutzer, self.auto, 10150)
        self.assertEqual(f2.km_hinweis, "")

    def test_sonderfahrt_und_beleg_zuordnen(self):
        f = self._tour()
        s = logik.sonderstopp_hinzufuegen(f, "Tanken", "Tankweg 1, 10005 Tanke")
        self.assertEqual((s.art, s.name, s.routen_adresse), (Stopp.SONDER, "Tanken", "Tankweg 1, 10005 Tanke"))
        with self.assertRaises(logik.TourFehler):
            logik.sonderstopp_hinzufuegen(f, "", "irgendwo")
        # Lieferschein des Kunden zuordnen, fremder geht nicht
        ls = Beleg.objects.create(typ=Beleg.LIEFERSCHEIN, kunde=self.k["Werkstatt Ost"])
        stopp_ost = f.stopps.get(kunde=self.k["Werkstatt Ost"])
        logik.belege_zuordnen(stopp_ost, [ls])
        self.assertEqual(list(stopp_ost.belege.all()), [ls])
        with self.assertRaises(logik.TourFehler):
            logik.belege_zuordnen(f.stopps.get(kunde=self.k["Werkstatt Berg"]), [ls])
        # Kommissionierliste ohne Lieferstopps bricht nicht
        self.client.force_login(self.buero)
        self.assertEqual(self.client.get(reverse("touren:pickliste", args=[f.pk])).status_code, 200)
        self.assertContains(self.client.get(reverse("touren:fahrt", args=[f.pk])), "Tanken")

    def test_fahrer_sieht_nur_eigene_fahrten(self):
        andere, pin = zeiten.fahrer_anlegen("XY", "Xaver", "Yo")
        fremd = logik.fahrt_anlegen(timezone.localdate(), andere.benutzer, "Fremd")
        stopp = logik.kunde_hinzufuegen(fremd, self.k["Werkstatt Ost"])
        self.anmelden()
        self.assertEqual(self.client.get(reverse("touren:fahrer_fahrt", args=[fremd.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("touren:fahrer_stopp", args=[stopp.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("touren:fahrer")), "Fremd")
        # Auswertung ist für Fahrer gesperrt
        self.assertNotEqual(self.client.get(reverse("touren:fahrten")).status_code, 200)

    def test_standort_nur_wenn_eingeschaltet(self):
        f = self._tour()
        s1, s2 = list(f.stopps.all())[:2]
        logik.ankommen(s1, self.wl.benutzer, breite="52.5", laenge="13.4")
        s1.refresh_from_db()
        self.assertIsNone(s1.breite)
        e = Fahrereinstellung.laden()
        e.standort_beim_abhaken = True
        e.save()
        logik.ankommen(s2, self.wl.benutzer, breite="52.5", laenge="13.4")
        s2.refresh_from_db()
        self.assertEqual(s2.breite, D("52.500000"))


class GoogleTest(TestCase):
    def test_matrix_aus_antwort(self):
        antwort = [{"originIndex": 0, "destinationIndex": 0, "condition": "ROUTE_EXISTS", "distanceMeters": 12300, "duration": "900s"}]
        with mock.patch.object(routen, "_holen", return_value=antwort) as holen:
            m = routen.Google("schluessel").matrix(["A"], ["B"])
        self.assertEqual(m, {("A", "B"): (12300, 900)})
        self.assertEqual(holen.call_args.args[2]["X-Goog-Api-Key"], "schluessel")
        self.assertEqual(holen.call_args.args[1]["origins"], [{"waypoint": {"address": "A"}}])

    def test_fehler_und_ohne_schluessel(self):
        with mock.patch.object(routen, "_holen", return_value=[{"originIndex": 0, "destinationIndex": 0, "condition": "ROUTE_NOT_FOUND"}]):
            with self.assertRaises(routen.RoutenFehler):
                routen.Google("x").matrix(["A"], ["B"])
        with override_settings(GOOGLE_MAPS_API_KEY="", ORS_API_KEY="", AUTIVO_ROUTEN_ANBIETER=""):
            self.assertFalse(routen.eingerichtet())
            with self.assertRaises(routen.RoutenFehler):
                routen.berechnen("A", ["B"], "A")
        with override_settings(GOOGLE_MAPS_API_KEY="", ORS_API_KEY="o", AUTIVO_ROUTEN_ANBIETER=""):
            self.assertEqual(routen.anbieter().name, "ors")


class MonatTest(FahrerBasis):
    def setUp(self):
        super().setUp()
        heute = timezone.localdate()
        self.monat = (heute.replace(day=1) - timedelta(days=1)).replace(day=1)  # Vormonat
        for tag, (von, bis) in zip((self.monat, self.monat + timedelta(days=1)), ((7, 15), (8, 13))):
            a = Arbeitstag.objects.create(fahrer=self.wl, datum=tag, beginn=zeit(tag, von), ende=zeit(tag, bis),
                                          status=Arbeitstag.BEENDET)
            if von == 7:
                Pause.objects.create(arbeitstag=a, beginn=zeit(tag, 12), ende=zeit(tag, 12, 30))
        for i, (start, ende) in enumerate(((10000, 10085), (10085, 10200))):
            f = Tourfahrt.objects.create(datum=self.monat + timedelta(days=i), fahrer=self.wl.benutzer, name="Tour",
                                         fahrzeug=self.auto, km_start=start, km_ende=ende, status=Tourfahrt.FERTIG,
                                         gestartet_am=zeit(self.monat, 8), beendet_am=zeit(self.monat, 12))
            Stopp.objects.create(fahrt=f, art=Stopp.KUNDE, kunde=Kunde.objects.create(name=f"Kunde {i}", strasse="Weg 1", plz="1", ort="O"),
                                 reihenfolge=1, angekommen_am=zeit(self.monat, 9))
        self.param = f"{self.monat:%Y-%m}"

    def test_stundenzettel_und_minijob_warnung(self):
        z = auswertung.stundenzettel(self.wl, self.monat.year, self.monat.month)
        self.assertEqual((z["summe_text"], z["stunden"]), ("12:30", D("12.50")))
        self.assertEqual(z["brutto"], D("175.00"))
        self.assertFalse(z["ueber_limit"])
        self.wl.stundenlimit = D("10")
        self.wl.save()
        self.assertTrue(auswertung.stundenzettel(self.wl, self.monat.year, self.monat.month)["ueber_limit"])
        self.client.force_login(self.buero)
        seite = self.client.get(reverse("touren:fahrten_stundenzettel", args=[self.wl.pk]), {"monat": self.param})
        self.assertContains(seite, "175,00")
        self.assertContains(seite, "Stundenlimit überschritten")
        csv = self.client.get(reverse("touren:fahrten_stundenzettel", args=[self.wl.pk]), {"monat": self.param, "format": "csv"})
        self.assertEqual(csv["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("Brutto;;;;;175,00", csv.content.decode())
        druck = self.client.get(reverse("touren:fahrten_stundenzettel", args=[self.wl.pk]), {"monat": self.param, "druck": "1"})
        self.assertContains(druck, "Unterschrift Mitarbeiter")
        self.assertContains(druck, "counter(pages)")

    def test_fahrtenbuch_kilometergeld(self):
        fb = auswertung.fahrtenbuch(self.auto, self.monat.year, self.monat.month)
        self.assertEqual((fb["km_summe"], fb["km_geld"]), (200, D("60.00")))  # 200 km × 0,30 €
        self.client.force_login(self.buero)
        csv = self.client.get(reverse("touren:fahrten_fahrtenbuch", args=[self.auto.pk]), {"monat": self.param, "format": "csv"})
        inhalt = csv.content.decode()
        self.assertIn("Kunde 0 (Weg 1, 1 O)", inhalt)
        self.assertIn("60,00", inhalt)
        self.assertContains(self.client.get(reverse("touren:fahrten"), {"monat": self.param}), "60,00")

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_monat_abschliessen_sperrt_und_entsperren_protokolliert(self):
        e = Fahrereinstellung.laden()
        e.stb_email, e.stb_automatisch = "stb@example.com", True
        e.save()
        self.client.force_login(self.buero)  # Büro darf nicht abschließen
        self.client.post(reverse("touren:fahrten_monat"), {"monat": self.param, "aktion": "abschliessen"})
        self.assertFalse(Monatsabschluss.objects.exists())
        self.client.force_login(self.chef)
        self.client.post(reverse("touren:fahrten_monat"), {"monat": self.param, "aktion": "abschliessen"})
        self.assertTrue(Monatsabschluss.objects.filter(jahr=self.monat.year, monat=self.monat.month).exists())
        self.assertEqual(len(mail.outbox), 1)
        name, daten, art = mail.outbox[0].attachments[0]  # ein ZIP-Paket
        self.assertEqual((name, art), (f"Mitarbeiter_{self.param}.zip", "application/zip"))
        with zipfile.ZipFile(io.BytesIO(daten)) as z:
            namen = z.namelist()
        self.assertIn(f"Monatsuebersicht_{self.param}.csv", namen)
        self.assertTrue(any(n.startswith("Stundenzettel/WL_Lang_") and n.endswith(".csv") for n in namen))
        self.assertTrue(any(n.startswith("Fahrtenbuch/TS-AB123_") and n.endswith(".csv") for n in namen))
        # gesperrt: keine Korrektur, kein Nachtrag
        tag = Arbeitstag.objects.filter(datum=self.monat).first()
        with self.assertRaises(zeiten.ZeitFehler):
            zeiten.korrigieren(tag, self.chef, "Test", tag.beginn, tag.ende + timedelta(hours=1), [])
        with self.assertRaises(zeiten.ZeitFehler):
            zeiten.nachtragen(self.wl, self.chef, "Test", zeit(self.monat, 7) + timedelta(days=5),
                              zeit(self.monat, 9) + timedelta(days=5))
        # Entsperren nur mit Grund, wird protokolliert
        self.client.post(reverse("touren:fahrten_monat"), {"monat": self.param, "aktion": "entsperren", "grund": ""})
        self.assertTrue(Monatsabschluss.objects.exists())
        self.client.post(reverse("touren:fahrten_monat"), {"monat": self.param, "aktion": "entsperren", "grund": "Fehler im Nachtrag"})
        self.assertFalse(Monatsabschluss.objects.exists())
        k = Zeitkorrektur.objects.get(objekt="monat")
        self.assertEqual((k.neu, k.grund, k.benutzer), ("entsperrt", "Fehler im Nachtrag", self.chef))

    def test_steuerberater_liest_nur(self):
        stb = User.objects.create_user("stb_t", password="x")
        stb.groups.add(Group.objects.get(name="Steuerberater"))
        self.client.force_login(stb)
        self.assertEqual(self.client.get(reverse("touren:fahrten"), {"monat": self.param}).status_code, 200)
        self.assertEqual(self.client.get(reverse("touren:fahrten_fahrtenbuch", args=[self.auto.pk]),
                                         {"monat": self.param, "format": "csv"}).status_code, 200)
        self.client.post(reverse("touren:fahrten_monat"), {"monat": self.param, "aktion": "abschliessen"})
        self.assertFalse(Monatsabschluss.objects.exists())

    def test_zukunft_nicht_abschliessbar(self):
        naechster = (timezone.localdate().replace(day=28) + timedelta(days=10))
        with self.assertRaises(zeiten.ZeitFehler):
            zeiten.monat_abschliessen(naechster.year, naechster.month, self.chef)
        self.assertEqual(auswertung.monat_aus("kaputt"), (timezone.localdate().year, timezone.localdate().month))
        self.assertEqual(auswertung.monat_aus("2026-03"), (2026, 3))


class EinfacheAnmeldungTest(FahrerBasis):
    """Kürzel + PIN direkt auf der normalen Anmeldeseite, PIN vom Chef vergeben, vorhandenen Benutzer übernehmen."""

    def test_chef_vergibt_pin_fahrer_meldet_sich_normal_an(self):
        self.client.force_login(self.chef)
        antwort = self.client.post(reverse("touren:fahrer_neu"), {
            "kuerzel": "lw", "vorname": "Lars", "nachname": "Wagner", "beschaeftigung": "minijob", "stundenlohn": "14",
            "aktiv": "on", "pin": "4711"})
        self.assertRedirects(antwort, reverse("touren:fahrer_stammdaten"))
        lw = Fahrer.objects.get(kuerzel="LW")
        self.assertFalse(lw.pin_aendern)
        self.assertNotContains(self.client.get(reverse("touren:fahrer_stammdaten")), "Nur jetzt sichtbar")
        self.client.logout()
        # normale Anmeldeseite, Kürzel klein geschrieben
        antwort = self.client.post(reverse("login"), {"username": "lw", "password": "4711"})
        self.assertRedirects(antwort, reverse("touren:fahrer"))
        self.assertContains(self.client.get(reverse("touren:fahrer")), "Arbeit beginnen")
        self.client.logout()
        antwort = self.client.post(reverse("login"), {"username": "LW", "password": "1111"})
        self.assertContains(antwort, "falsch")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_zu_einfache_pin_und_doppeltes_kuerzel(self):
        self.client.force_login(self.chef)
        antwort = self.client.post(reverse("touren:fahrer_neu"), {"kuerzel": "AB", "vorname": "A", "nachname": "B",
                                                                   "beschaeftigung": "minijob", "stundenlohn": "14", "pin": "1234"})
        self.assertContains(antwort, "einfache Folge")
        antwort = self.client.post(reverse("touren:fahrer_neu"), {"kuerzel": "WL", "vorname": "A", "nachname": "B",
                                                                   "beschaeftigung": "minijob", "stundenlohn": "14"})
        self.assertContains(antwort, "schon vergeben")
        self.assertEqual(Fahrer.objects.count(), 1)

    def test_vorhandenen_benutzer_als_fahrer(self):
        u = User.objects.create_user("L.Wagner", first_name="Lars", last_name="Wagner")
        self.client.force_login(self.chef)
        self.assertContains(self.client.get(reverse("benutzer_detail", args=[u.pk])), "Als Fahrer einrichten")
        self.assertContains(self.client.get(reverse("benutzer_neu")), "Fahrer mit Kürzel + PIN anlegen")
        seite = self.client.get(reverse("touren:fahrer_neu"), {"benutzer": u.pk})
        self.assertContains(seite, 'value="Lars"')
        self.client.post(reverse("touren:fahrer_neu"), {"kuerzel": "LW", "vorname": "Lars", "nachname": "Wagner", "benutzer": u.pk,
                                                         "beschaeftigung": "teilzeit", "stundenlohn": "15", "aktiv": "on",
                                                         "pin": "5820", "pin_aendern": "on"})
        f = Fahrer.objects.get(kuerzel="LW")
        self.assertEqual(f.benutzer, u)
        self.assertTrue(f.pin_aendern)
        self.assertTrue(u.groups.filter(name="Fahrer").exists())
        self.client.logout()
        self.assertRedirects(self.client.post(reverse("login"), {"username": "LW", "password": "5820"}), reverse("touren:fahrer"),
                             fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse("touren:fahrer")), reverse("touren:fahrer_pin"))

    def test_pin_aendern_durch_chef(self):
        self.client.force_login(self.chef)
        self.client.post(reverse("touren:fahrer_bearbeiten", args=[self.wl.pk]), {
            "vorname": "Werner", "nachname": "Lang", "beschaeftigung": "minijob", "stundenlohn": "14", "aktiv": "on", "pin": "3907"})
        self.wl.refresh_from_db()
        self.assertEqual((self.wl.kuerzel, self.wl.pin_aendern), ("WL", False))
        self.client.logout()
        self.assertRedirects(self.client.post(reverse("login"), {"username": "wl", "password": "3907"}), reverse("touren:fahrer"))

    def test_neue_fahrt_ohne_fahrzeug(self):
        self.client.force_login(self.buero)
        antwort = self.client.post(reverse("touren:fahrt_neu"), {"datum": timezone.localdate().isoformat()})
        f = Tourfahrt.objects.get()
        self.assertRedirects(antwort, reverse("touren:fahrt", args=[f.pk]))
        self.client.post(reverse("touren:fahrt", args=[f.pk]), {"aktion": "kopf", "name": "Heute", "fahrer": self.wl.benutzer.pk,
                                                                "fahrzeug": ""})
        f.refresh_from_db()
        self.assertIsNone(f.fahrzeug)
        self.anmelden()
        # Start ohne Fahrzeug -> Meldung statt Absturz
        antwort = self.client.post(reverse("touren:fahrer_fahrt", args=[f.pk]), {"aktion": "start", "fahrzeug": "", "km_start": "5"},
                                   follow=True)
        self.assertContains(antwort, "Bitte das Fahrzeug wählen")
        self.client.force_login(self.buero)
        self.assertEqual(self.client.post(reverse("touren:fahrt", args=[f.pk]), {"aktion": "kunde", "kunde": ""}).status_code, 302)
        self.assertEqual(self.client.post(reverse("touren:fahrt", args=[f.pk]), {"aktion": "reihenfolge", "ids": ""}).status_code, 302)


class BueroPlantTest(FahrerBasis):
    """Büro teilt Fahrer + Fahrzeug zu und plant offene Bestellungen ein; der Fahrer sieht nur seine Fahrten."""

    def setUp(self):
        super().setUp()
        self.kunde = Kunde.objects.create(name="Werkstatt Ost", strasse="Werkstr. 1", plz="10030", ort="Ost")

    def _beleg(self, typ):
        from artikel.models import Artikel
        from belege import logik as beleg_logik

        artikel = Artikel.objects.get_or_create(artikelnummer="T1", defaults={"bezeichnung": "Teil", "vk_netto": D("10")})[0]
        b = Beleg.objects.create(typ=typ, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(b, artikel, D("1"))
        return beleg_logik.abschliessen(b, self.chef)

    def test_nur_fahrer_sieht_nur_die_fahrer_app(self):
        self.anmelden()
        for url in ("/", "/belege/", reverse("touren:planung"), reverse("touren:fahrten")):
            self.assertRedirects(self.client.get(url), reverse("touren:fahrer"), fetch_redirect_response=False)
        seite = self.client.get(reverse("touren:fahrer"))
        self.assertNotContains(seite, 'id="wechsel"')  # kein Schnellwechsel, keine Suche
        self.assertNotContains(seite, "rahmen.js")
        # Lager-Mitarbeiter mit Fahrer-Rolle behält alles
        lager = User.objects.create_user("lager_t", password="x")
        lager.groups.add(Group.objects.get(name="Lager"), Group.objects.get(name="Fahrer"))
        self.client.force_login(lager)
        self.assertEqual(self.client.get(reverse("touren:planung")).status_code, 200)

    def test_buero_teilt_lw_zu_fahrer_sieht_nur_seine(self):
        morgen = timezone.localdate() + timedelta(days=1)
        self.client.force_login(self.buero)
        seite = self.client.get(reverse("touren:fahrt", args=[logik.fahrt_anlegen(timezone.localdate()).pk]))
        self.assertContains(seite, "WL – Werner Lang")
        f = Tourfahrt.objects.get()
        self.client.post(reverse("touren:fahrt", args=[f.pk]), {"aktion": "kopf", "name": "Ost", "fahrer": self.wl.benutzer.pk,
                                                                "fahrzeug": self.auto.pk, "datum": morgen.isoformat()})
        f.refresh_from_db()
        self.assertEqual((f.fahrer, f.fahrzeug, f.datum), (self.wl.benutzer, self.auto, morgen))
        logik.fahrt_anlegen(timezone.localdate(), None, "Noch offen")  # nicht zugeteilt
        andere, _ = zeiten.fahrer_anlegen("XY", "Xaver", "Yo")
        logik.fahrt_anlegen(timezone.localdate(), andere.benutzer, "Fremde Tour")
        self.anmelden()
        seite = self.client.get(reverse("touren:fahrer"))
        self.assertContains(seite, "Demnächst (1)")
        self.assertContains(seite, "Ost")
        self.assertNotContains(seite, "Noch offen")
        self.assertNotContains(seite, "Fremde Tour")
        self.assertEqual(self.client.get(reverse("touren:fahrer_fahrt", args=[f.pk])).status_code, 200)
        offen = Tourfahrt.objects.get(name="Noch offen")
        self.assertEqual(self.client.get(reverse("touren:fahrer_fahrt", args=[offen.pk])).status_code, 404)

    def test_offene_bestellungen_einplanen(self):
        auftrag = self._beleg(Beleg.AUFTRAG)
        auftrag2 = self._beleg(Beleg.AUFTRAG)
        ls = self._beleg(Beleg.LIEFERSCHEIN)
        self.assertEqual({b.pk for b in logik.planbare_belege()}, {auftrag.pk, auftrag2.pk, ls.pk})
        f = logik.fahrt_anlegen(timezone.localdate(), self.wl.benutzer, "Ost", self.auto)
        self.client.force_login(self.buero)
        self.assertContains(self.client.get(reverse("touren:fahrt", args=[f.pk])), "Offene Lieferungen &amp; Bestellungen einplanen (3)")
        self.client.post(reverse("touren:fahrt", args=[f.pk]), {"aktion": "einplanen", "beleg": [auftrag.pk, auftrag2.pk, ls.pk]})
        arten = sorted(s.art for s in f.stopps.all())
        self.assertEqual(arten, [Stopp.KUNDE, Stopp.LIEFERUNG])  # 2 Aufträge = 1 Kundenstopp
        kundenstopp = f.stopps.get(art=Stopp.KUNDE)
        self.assertEqual({b.pk for b in kundenstopp.belege.all()}, {auftrag.pk, auftrag2.pk})
        self.assertEqual(logik.planbare_belege(), [])
        # Fahrer sieht im Stopp, was mit muss
        self.anmelden()
        self.assertContains(self.client.get(reverse("touren:fahrer_stopp", args=[kundenstopp.pk])), auftrag.nummer)

    def test_fahrer_zwischenstopp_ja_kunde_nein(self):
        f = logik.fahrt_anlegen(timezone.localdate(), self.wl.benutzer, "Ost", self.auto)
        self.anmelden()
        url = reverse("touren:fahrer_fahrt", args=[f.pk])
        self.client.post(url, {"aktion": "kunde", "kunde": self.kunde.pk})
        self.client.post(url, {"aktion": "sonder", "zweck": "Tanken", "adresse": "Tankweg 1, 10005 Tanke"})
        self.assertEqual([s.art for s in f.stopps.all()], [Stopp.SONDER])

    def test_tour_formular_zeigt_kuerzel(self):
        from .forms import TourForm

        form = TourForm()
        self.assertIn("WL – Werner Lang", [label for _, label in form.fields["fahrer"].choices])
