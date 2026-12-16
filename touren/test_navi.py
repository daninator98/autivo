"""Navigation in der Fahrer-App: Route + Abbiegehinweise (OpenRouteService, gemockt), GPS-Spur, Tour starten."""
import json
from datetime import timedelta
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import Group, User
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from kunden.models import Kunde

from . import logik, navigation, routen, zeiten
from .models import Fahrereinstellung, Geopunkt, GpsPunkt, Stopp
from .test_fahrer import FahrerBasis

ORTE = {"Kemptener Str. 50, 87616 Marktoberdorf": [10.6100, 47.7800], "Salzstr. 20, 87616 Marktoberdorf": [10.6200, 47.7790],
        "Hauptstr. 1, 10000 Teilestadt": [10.6170, 47.7760]}

ROUTE = {"features": [{
    "geometry": {"coordinates": [[10.6170, 47.7760], [10.6150, 47.7780], [10.6100, 47.7800]]},
    "properties": {"summary": {"distance": 1500.4, "duration": 130.2}, "segments": [{"steps": [
        {"distance": 700, "duration": 60, "type": 11, "instruction": "Fahren Sie Richtung Norden", "way_points": [0, 1]},
        {"distance": 800, "duration": 70, "type": 1, "instruction": "Biegen Sie rechts ab auf Kemptener Straße",
         "way_points": [1, 2]},
        {"distance": 0, "duration": 0, "type": 10, "instruction": "Sie haben Ihr Ziel erreicht", "way_points": [2, 2]}]}]}}]}


class FalscherDienst:
    """Ersetzt routen._holen: Geocoding aus ORTE, Directions = ROUTE. Zählt die Aufrufe."""

    def __init__(self):
        self.aufrufe = []

    def __call__(self, url, daten=None, kopf=None):
        self.aufrufe.append(url)
        if "/geocode/" in url:
            for adresse, punkt in ORTE.items():
                if adresse.replace(" ", "+").split(",")[0] in url.replace("%2C", ",").replace("%20", "+"):
                    return {"features": [{"geometry": {"coordinates": punkt}}]}
            return {"features": []}
        assert kopf and kopf.get("Authorization") == "ors-test"
        assert daten["language"] == "de" and daten["instructions"] is True
        return ROUTE


@override_settings(ORS_API_KEY="ors-test")
class NaviTest(FahrerBasis):
    def setUp(self):
        super().setUp()
        self.dienst = FalscherDienst()
        p = mock.patch.object(navigation, "_holen", self.dienst)
        p.start()
        self.addCleanup(p.stop)
        self.k1 = Kunde.objects.create(name="Kfz Kemptener", strasse="Kemptener Str. 50", plz="87616", ort="Marktoberdorf")
        self.k2 = Kunde.objects.create(name="Kfz Salz", strasse="Salzstr. 20", plz="87616", ort="Marktoberdorf")
        self.f = logik.fahrt_anlegen(timezone.localdate(), self.wl.benutzer, "Ostallgäu", self.auto)
        self.s1 = logik.kunde_hinzufuegen(self.f, self.k1)
        self.s2 = logik.kunde_hinzufuegen(self.f, self.k2)

    def _starten(self):
        return self.client.post(reverse("touren:fahrer_fahrt", args=[self.f.pk]),
                                {"aktion": "start", "fahrzeug": self.auto.pk, "km_start": "10000"})

    def _route(self, breite=47.7760, laenge=10.6170):
        return self.client.post(reverse("touren:fahrer_navi_route", args=[self.f.pk]),
                                json.dumps({"breite": breite, "laenge": laenge}), content_type="application/json")

    def _spur(self, punkte):
        return self.client.post(reverse("touren:fahrer_spur", args=[self.f.pk]), json.dumps({"punkte": punkte}),
                                content_type="application/json")

    def test_tour_starten_oeffnet_navigation(self):
        self.anmelden()
        seite = self.client.get(reverse("touren:fahrer_fahrt", args=[self.f.pk]))
        self.assertContains(seite, "▶ Tour starten")
        self.assertContains(seite, "Danach öffnet sich die Navigation")
        self.assertNotContains(seite, "google.com/maps")  # alles in der App
        # Navigation vor dem Start -> zurück zur Tour
        self.assertRedirects(self.client.get(reverse("touren:fahrer_navi", args=[self.f.pk])),
                             reverse("touren:fahrer_fahrt", args=[self.f.pk]), fetch_redirect_response=False)
        self.assertRedirects(self._starten(), reverse("touren:fahrer_navi", args=[self.f.pk]), fetch_redirect_response=False)
        navi = self.client.get(reverse("touren:fahrer_navi", args=[self.f.pk]))
        self.assertContains(navi, "Fahrt wird aufgezeichnet")
        self.assertContains(navi, "OpenStreetMap-Mitwirkende")  # Namensnennung ist Pflicht
        self.assertContains(navi, "navi.js")
        daten = navi.context["daten"]
        self.assertTrue(daten["aufzeichnen"])
        self.assertEqual([s["name"] for s in daten["stopps"]], ["Kfz Kemptener", "Kfz Salz"])
        self.assertIn("navi=1", daten["stopps"][0]["url"])
        # Auf der Tour-Seite: Navigation in der App statt Google-Link
        seite = self.client.get(reverse("touren:fahrer_fahrt", args=[self.f.pk]))
        self.assertContains(seite, reverse("touren:fahrer_navi", args=[self.f.pk]))

    @override_settings(ORS_API_KEY="")
    def test_ohne_ors_bleibt_google_link(self):
        self.anmelden()
        self.assertRedirects(self._starten(), reverse("touren:fahrer_fahrt", args=[self.f.pk]), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("touren:fahrer_fahrt", args=[self.f.pk])), "google.com/maps")
        antwort = self._route()
        self.assertEqual(antwort.status_code, 502)
        self.assertIn("ORS_API_KEY", antwort.json()["fehler"])

    def test_route_zum_naechsten_stopp_mit_abbiegehinweisen(self):
        self.anmelden()
        self._starten()
        d = self._route().json()
        self.assertTrue(d["ok"])
        self.assertEqual((d["ziel"]["name"], d["ziel"]["nr"], d["ziel"]["stopp"]), ("Kfz Kemptener", 1, self.s1.pk))
        self.assertEqual(d["punkte"][0], [47.776, 10.617])  # [breite, länge]
        self.assertEqual(d["schritte"][1], {"text": "Biegen Sie rechts ab auf Kemptener Straße", "typ": 1, "meter": 800,
                                            "sekunden": 70, "ab": 1})
        self.assertEqual((d["meter"], d["sekunden"]), (1500, 130))
        # Adresse liegt jetzt im Zwischenspeicher -> kein zweites Geocoding
        self.assertEqual(Geopunkt.objects.count(), 1)
        geocodes = sum("/geocode/" in u for u in self.dienst.aufrufe)
        self._route()
        self.assertEqual(sum("/geocode/" in u for u in self.dienst.aufrufe), geocodes)
        # Stopp 1 abgehakt (aus der Navigation) -> zurück in die Navigation, Route zu Stopp 2
        a = self.client.post(reverse("touren:fahrer_stopp", args=[self.s1.pk]), {"navi": "1"})
        self.assertRedirects(a, reverse("touren:fahrer_navi", args=[self.f.pk]), fetch_redirect_response=False)
        self.assertEqual(self._route().json()["ziel"]["name"], "Kfz Salz")
        # Alle erledigt -> Rückfahrt zur Firma
        Stopp.objects.filter(pk=self.s2.pk).update(angekommen_am=timezone.now())
        ziel = self._route().json()["ziel"]
        self.assertEqual((ziel["name"], ziel["stopp"], ziel["adresse"]), ("Rückfahrt", None, "Hauptstr. 1, 10000 Teilestadt"))

    def test_route_fehler_und_fremde_fahrt(self):
        self.anmelden()
        self._starten()
        self.assertEqual(self._route(breite="x").status_code, 502)
        with mock.patch.object(navigation, "_holen", side_effect=routen.RoutenFehler("Kartendienst meldet Fehler 403")):
            antwort = self._route()
        self.assertEqual(antwort.json(), {"ok": False, "fehler": "Kartendienst meldet Fehler 403"})
        anderer, pin = zeiten.fahrer_anlegen("XY", "Xaver", "Yo")
        self.client.logout()
        self.client.post(reverse("touren:fahrer_anmelden"), {"kuerzel": "XY", "pin": pin})
        self.client.post(reverse("touren:fahrer_pin"), {"neu": "482915", "wiederholung": "482915"})
        self.assertEqual(self._route().status_code, 404)
        self.assertEqual(self._spur([]).status_code, 404)
        self.assertEqual(self.client.get(reverse("touren:fahrer_navi", args=[self.f.pk])).status_code, 404)

    def test_gps_spur_ergibt_km(self):
        self.anmelden()
        # vor dem Start wird nichts gespeichert
        jetzt = int(timezone.now().timestamp() * 1000)
        self.assertEqual(self._spur([{"t": jetzt, "b": 47.776, "l": 10.617, "g": 5}]).json()["gespeichert"], 0)
        self._starten()
        start = int(timezone.now().timestamp() * 1000) - 110000  # Fahrt läuft seit knapp 2 Minuten (Punkte alle 9 s)
        punkte = [{"t": start + i * 9000, "b": 47.776 + i * 0.001, "l": 10.617, "g": 8} for i in range(11)]  # 10 × ~111 m
        punkte.append({"t": start + 11 * 9000, "b": 48.5, "l": 10.617, "g": 8})          # Sprung = Messfehler
        punkte.append({"t": start + 12 * 9000, "b": 47.787, "l": 10.617, "g": 500})      # zu ungenau
        punkte.append({"t": start + 900000, "b": 47.787, "l": 10.617, "g": 8})           # Zeit in der Zukunft
        punkte.append({"t": "kaputt", "b": 1})
        d = self._spur(punkte).json()
        self.assertEqual(d["gespeichert"], 12)
        self.f.refresh_from_db()
        self.assertEqual(self.f.km_gps, D("1.1"))
        self.assertEqual(d["km"], "1.1")
        # Büro sieht GPS-km auf der Fahrt
        self.client.force_login(self.buero)
        self.assertContains(self.client.get(reverse("touren:fahrt", args=[self.f.pk])), "GPS 1,1 km")
        self.assertEqual(navigation.spur_speichern(self.f, self.buero, punkte), 0)  # nur der Fahrer selbst
        # Fahrt beendet -> keine Aufzeichnung mehr
        logik.fahrt_beenden(self.f, "10002")
        self.f.refresh_from_db()
        self.assertEqual(navigation.spur_speichern(self.f, self.wl.benutzer, punkte), 0)

    def test_spur_abschaltbar_und_wird_geloescht(self):
        self.anmelden()
        self._starten()
        e = Fahrereinstellung.laden()
        e.navi_spur = False
        e.save()
        jetzt = int(timezone.now().timestamp() * 1000)
        self.assertEqual(self._spur([{"t": jetzt, "b": 47.776, "l": 10.617, "g": 5}]).json()["gespeichert"], 0)
        self.assertNotContains(self.client.get(reverse("touren:fahrer_navi", args=[self.f.pk])), "Fahrt wird aufgezeichnet")
        e.navi_spur = True
        e.save()
        self._spur([{"t": jetzt, "b": 47.776, "l": 10.617, "g": 5}, {"t": jetzt + 60000, "b": 47.786, "l": 10.617, "g": 5}])
        self.f.refresh_from_db()
        self.assertEqual((GpsPunkt.objects.count(), self.f.km_gps), (2, D("1.1")))
        self.assertEqual(navigation.spur_aufraeumen(timezone.now() + timedelta(days=29)), 0)
        self.assertEqual(navigation.spur_aufraeumen(timezone.now() + timedelta(days=31)), 2)
        self.f.refresh_from_db()
        self.assertEqual(self.f.km_gps, D("1.1"))  # km bleiben

    def test_lager_springer_ohne_aufzeichnung_fremder_fahrt(self):
        lager = User.objects.create_user("lager_n", password="x")
        lager.groups.add(Group.objects.get(name="Lager"))
        self.client.force_login(lager)
        self.f.km_start, self.f.gestartet_am = 10000, timezone.now()
        self.f.save()
        self.assertEqual(self.client.get(reverse("touren:fahrer_navi", args=[self.f.pk])).status_code, 200)
        self.assertFalse(navigation.darf_aufzeichnen(self.f, lager))
