"""Bestpreis-Vergleich: zwei Preislisten, Live-Abfrage (Simulation), Übernehmen/Bestellen, Auto-Günstigster, Kundenansicht."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from belege import logik as beleg_logik
from belege.models import Beleg
from kern.models import Benutzereinstellung, Firma
from kern.tresor import TresorFehler, entschluesseln, verschluesseln
from kunden.models import Kunde

from . import bestpreis, logik
from .models import Bestellposition, Lieferant, Lieferantenvorrang, Lieferantenzugang


def csv(*zeilen):
    kopf = "Artikelnummer;Bezeichnung;Hersteller;Herstellernummer;EAN;EK;Bestand;Lieferzeit;Gültig bis\n"
    return (kopf + "\n".join(zeilen) + "\n").encode("utf-8")


class BestpreisTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        cache.clear()
        self.chef = User.objects.create_user("chef_bp", password="x", is_superuser=True)
        self.a = Artikel.objects.create(artikelnummer="BS1", bezeichnung="Bremsscheibe", hersteller="ATE",
                                        herstellernummer="24.0122-0101.1", ean="4006633000017", vk_netto=D("50"), ek_netto=D("0"))
        self.l1 = Lieferant.objects.create(name="Großhandel Nord", lieferzeit_tage=1, versandkosten=D("5"), versandfrei_ab=D("100"))
        self.l2 = Lieferant.objects.create(name="Großhandel Süd", lieferzeit_tage=2)
        bis = (timezone.localdate() + timedelta(days=30)).strftime("%d.%m.%Y")
        e1 = logik.preisliste_importieren(self.l1, csv(f"N-1;Bremsscheibe vorn;ATE;24.0122-0101.1;;30,00;8;1;{bis}"), dateiname="n.csv")
        e2 = logik.preisliste_importieren(self.l2, csv("S-9;Scheibe;;;4006633000017;27,50;0;3;"), dateiname="s.csv")
        self.assertEqual((e1["zugeordnet"], e2["zugeordnet"]), (1, 1))  # über HNr bzw. EAN zusammengeführt
        self.kunde = Kunde.objects.create(name="Werkstatt Test")
        self.beleg = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=self.kunde)
        self.pos = beleg_logik.artikel_hinzufuegen(self.beleg, self.a, D("1"))

    def test_zwei_preislisten_sortierung_und_markierung(self):
        z = bestpreis.angebote(self.a, D("1"))
        self.assertEqual([x["lieferant"] for x in z], [self.l1, self.l2])  # Süd hat keinen Bestand -> nicht lieferbar
        self.assertTrue(z[0]["guenstigster"] and z[0]["schnellster"] and z[0]["bester"])
        self.assertEqual(z[0]["versand"], D("5"))
        self.assertEqual(z[0]["marge"], D("40.00"))
        self.assertEqual(z[0]["gueltig_bis"], timezone.localdate() + timedelta(days=30))
        self.assertEqual(len(bestpreis.angebote(self.a, D("1"), nur_bestand=True)), 1)
        # Süd bekommt Bestand -> günstiger, Nord bleibt schneller
        self.l2.artikel.update(verfuegbar=D("5"))
        z = bestpreis.angebote(self.a, D("1"))
        g = next(x for x in z if x["guenstigster"])
        s = next(x for x in z if x["schnellster"])
        self.assertEqual((g["lieferant"], s["lieferant"]), (self.l2, self.l1))
        self.assertEqual(bestpreis.sortieren(z, "zeit")[0]["lieferant"], self.l1)
        # Vorrang je Kunde schlägt den Preis
        Lieferantenvorrang.objects.create(lieferant=self.l1, kunde=self.kunde)
        b = next(x for x in bestpreis.angebote(self.a, D("1"), kunde=self.kunde) if x["bester"])
        self.assertEqual(b["lieferant"], self.l1)
        # abgelaufener Preis zählt nicht als lieferbar
        self.l1.artikel.update(gueltig_bis=timezone.localdate() - timedelta(days=1))
        self.assertFalse(next(x for x in bestpreis.angebote(self.a) if x["lieferant"] == self.l1)["lieferbar"])

    def test_uebernehmen_vk_halten_und_kalkulieren(self):
        la = self.l1.artikel.get()
        bestpreis.uebernehmen(self.pos, la.pk, "halten", self.chef)
        self.pos.refresh_from_db()
        self.assertEqual((self.pos.lieferant, self.pos.ek_netto, self.pos.einzelpreis_netto), (self.l1, D("30.00"), D("50.00")))
        self.a.refresh_from_db()
        self.assertEqual(self.a.ek_netto, D("30.00"))  # Artikel hatte keinen EK -> Historie
        self.assertTrue(self.a.preisaenderungen.exists())
        bestpreis.uebernehmen(self.pos, self.l2.artikel.get().pk, "kalkulieren", self.chef)
        self.pos.refresh_from_db()
        self.assertEqual(self.pos.lieferant, self.l2)
        self.assertNotEqual(self.pos.einzelpreis_netto, D("50.00"))
        self.assertGreater(self.pos.einzelpreis_netto, D("27.50"))

    def test_bestellen_aus_position(self):
        bp = bestpreis.bestellen(self.pos, self.l1.artikel.get().pk, self.chef)
        self.assertEqual((bp.bestellung.lieferant, bp.kundenbeleg, bp.menge), (self.l1, self.beleg, D("1")))
        bestpreis.bestellen(self.pos, self.l1.artikel.get().pk, self.chef)
        self.assertEqual(Bestellposition.objects.get().menge, D("2"))

    def test_automatisch_guenstigster(self):
        Firma.objects.update(bestpreis_automatisch=True)
        self.l2.artikel.update(verfuegbar=D("5"))
        p = beleg_logik.artikel_hinzufuegen(self.beleg, self.a, D("1"))
        self.assertIsNotNone(bestpreis.automatisch(p))
        p.refresh_from_db()
        self.assertEqual((p.lieferant, p.ek_netto), (self.l2, D("27.50")))

    def test_live_simulation_und_zugang_verschluesselt(self):
        z = Lieferantenzugang.objects.create(lieferant=self.l1, adapter="simulation", aktiv=True, benutzer="K123")
        z.geheim_setzen("geheimes-passwort")
        z.save()
        z.refresh_from_db()
        self.assertNotIn("geheimes-passwort", z.geheim)
        self.assertEqual(z.geheim_lesen(), "geheimes-passwort")
        zeile = next(x for x in bestpreis.angebote(self.a) if x["lieferant"] == self.l1)
        self.assertEqual(zeile["quelle"], "live")
        # Manipulierte Daten werden erkannt
        with self.assertRaises(TresorFehler):
            entschluesseln(verschluesseln("abc", "x")[:-4] + "AAAA", "x")

    def test_views_belegerfassung_und_kundenansicht(self):
        self.client.force_login(self.chef)
        r = self.client.get(reverse("belege:platz_verfuegbarkeit", args=[self.beleg.pk]), {"pos": self.pos.pk, "sort": "preis"}).json()
        self.assertTrue(r["ok"])
        self.assertEqual(r["angebote"][0]["ek"], "30,00")
        r = self.client.post(reverse("belege:platz_bestpreis", args=[self.beleg.pk]),
                             {"pos": self.pos.pk, "angebot": self.l1.artikel.get().pk, "aktion": "uebernehmen"},
                             content_type="application/json").json()
        self.assertTrue(r["ok"], r)
        self.assertTrue(any(z.get("lieferant", "").startswith("⚖ Großhandel Nord") for z in r["zeilen"]))
        r = self.client.post(reverse("belege:platz_bestpreis", args=[self.beleg.pk]),
                             {"pos": self.pos.pk, "angebot": self.l1.artikel.get().pk, "aktion": "bestellen"},
                             content_type="application/json").json()
        self.assertIn("Bestellung bei Großhandel Nord", r["meldung"])
        # Kundenansicht: keine EK/Marge, kein Übernehmen
        Benutzereinstellung.objects.update_or_create(benutzer=self.chef, defaults={"kundenansicht": True})
        r = self.client.get(reverse("belege:platz_verfuegbarkeit", args=[self.beleg.pk]), {"pos": self.pos.pk}).json()
        self.assertNotIn("ek", r["angebote"][0])
        self.assertNotIn("marge", r["angebote"][0])
        r = self.client.post(reverse("belege:platz_bestpreis", args=[self.beleg.pk]),
                             {"pos": self.pos.pk, "angebot": 1, "aktion": "uebernehmen"}, content_type="application/json")
        self.assertEqual(r.status_code, 403)

    def test_zugang_seite(self):
        self.client.force_login(self.chef)
        url = reverse("einkauf:lieferant_zugang", args=[self.l1.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"aktion": "zugang", "adapter": "simulation", "benutzer": "K1", "geheim": "pw123", "aktiv": "1"})
        z = Lieferantenzugang.objects.get(lieferant=self.l1)
        self.assertTrue(z.aktiv and z.hat_geheim)
        self.assertNotContains(self.client.get(url), "pw123")
        r = self.client.post(url, {"aktion": "testen"}, follow=True)
        self.assertContains(r, "Verbindung OK")
