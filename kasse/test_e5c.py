"""E5c: Mehrzweck-Gutschein (Verkauf ohne USt, Einlösung als Anrechnung, Restwert, Storno, DSFinV-K, DATEV), Bonbreite."""
import csv
import io
import zipfile
from datetime import date, timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel
from belege.models import Beleg, Position
from lager.models import Lagerbewegung, buchen

from . import dsfinvk, gutscheine, logik
from .models import Gutschein, Kasse, Kassenvorgang


class GutscheinTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("kasse", password="x", is_superuser=True)
        self.kasse = Kasse.objects.create(name="K1", seriennummer="TEST-GS")
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10.00"))  # 11,90 brutto
        buchen(self.filter, 50, Lagerbewegung.ZUGANG)

    def _bon(self):
        return logik.neuer_bon(self.kasse, self.user)

    def _gutschein_verkaufen(self, wert="50"):
        bon = self._bon()
        gutscheine.verkaufen(bon, D(wert))
        bon = logik.bezahlen(Beleg.objects.get(pk=bon.pk), Kassenvorgang.BAR, None, self.user)
        return Gutschein.objects.get(verkauf=bon.kassenvorgang), bon

    def test_verkauf_ohne_ust(self):
        g, bon = self._gutschein_verkaufen("50")
        self.assertEqual(bon.summe_brutto, D("50.00"))
        self.assertEqual(bon.summe_steuer, D("0.00"))
        self.assertEqual((g.wert, g.restwert, g.status), (D("50.00"), D("50.00"), "gültig"))
        self.assertEqual(g.gueltig_bis, date(date.today().year + 3, 12, 31))
        self.assertRegex(g.code, r"^GS-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.assertIn("50.00", bon.kassenvorgang.tse.prozessdaten.split("^")[1].split("_")[-1])  # 0-%-Feld (nicht steuerbar)

    def test_teil_einloesung_restwert_und_mwst_auf_ware(self):
        g, _ = self._gutschein_verkaufen("20")
        bon = self._bon()
        logik.artikel_scannen(bon, self.filter)  # 11,90
        gutscheine.einloesen(bon, g.code.lower().replace("-", " "))  # Schreibweise egal
        bon = logik.bezahlen(Beleg.objects.get(pk=bon.pk), Kassenvorgang.BAR, None, self.user)
        self.assertEqual(bon.summe_brutto, D("0.00"))
        self.assertEqual(bon.summe_steuer, D("1.90"))  # USt auf die Ware fällt voll an
        self.assertEqual(Gutschein.objects.get(pk=g.pk).restwert, D("8.10"))
        # Zweite Einlösung: Rest 8,10 auf 2 × 11,90 -> 15,70 bar
        bon2 = self._bon()
        logik.artikel_scannen(bon2, self.filter, D("2"))
        gutscheine.einloesen(bon2, g.code)
        bon2 = logik.bezahlen(Beleg.objects.get(pk=bon2.pk), Kassenvorgang.BAR, "20", self.user)
        self.assertEqual(bon2.summe_brutto, D("15.70"))
        self.assertEqual(bon2.kassenvorgang.rueckgeld, D("4.30"))
        g.refresh_from_db()
        self.assertEqual((g.restwert, g.status), (D("0.00"), "eingelöst"))
        with self.assertRaises(gutscheine.GutscheinFehler):
            gutscheine.einloesen(self._bon(), g.code)

    def test_sperren_ablauf_doppelt_unbekannt(self):
        g, _ = self._gutschein_verkaufen("30")
        bon = self._bon()
        logik.artikel_scannen(bon, self.filter)
        gutscheine.einloesen(bon, g.code)
        with self.assertRaises(gutscheine.GutscheinFehler):
            gutscheine.einloesen(bon, g.code)  # zweimal auf denselben Bon
        with self.assertRaises(gutscheine.GutscheinFehler):
            gutscheine.einloesen(bon, "GS-AAAA-BBBB")
        Gutschein.objects.filter(pk=g.pk).update(gesperrt=True)
        with self.assertRaises(logik.KassenFehler):
            logik.bezahlen(Beleg.objects.get(pk=bon.pk), Kassenvorgang.BAR, None, self.user)  # beim Bezahlen erneut geprüft
        Gutschein.objects.filter(pk=g.pk).update(gesperrt=False, gueltig_bis=date.today() - timedelta(days=1))
        with self.assertRaises(gutscheine.GutscheinFehler):
            gutscheine.einloesen(self._bon(), g.code)

    def test_bon_wird_negativ_nach_entfernen_der_ware(self):
        g, _ = self._gutschein_verkaufen("30")
        bon = self._bon()
        logik.artikel_scannen(bon, self.filter)
        gutscheine.einloesen(bon, g.code)
        bon.positionen.get(artikel=self.filter).delete()
        with self.assertRaises(logik.KassenFehler):
            logik.bezahlen(Beleg.objects.get(pk=bon.pk), Kassenvorgang.BAR, None, self.user)

    def test_storno(self):
        g, verkauf = self._gutschein_verkaufen("25")
        # Einlösung stornieren -> Restwert wieder da
        bon = self._bon()
        logik.artikel_scannen(bon, self.filter)
        gutscheine.einloesen(bon, g.code)
        bon = logik.bezahlen(Beleg.objects.get(pk=bon.pk), Kassenvorgang.BAR, None, self.user)
        self.assertEqual(g.restwert, D("13.10"))
        with self.assertRaises(logik.KassenFehler):  # angebrochener Gutschein: Verkauf nicht stornierbar
            logik.stornieren(verkauf.kassenvorgang, self.user)
        logik.stornieren(bon.kassenvorgang, self.user)
        self.assertEqual(g.restwert, D("25.00"))
        # jetzt ist der Verkauf stornierbar -> Gutschein 0 und gesperrt
        logik.stornieren(verkauf.kassenvorgang, self.user)
        g.refresh_from_db()
        self.assertEqual((g.restwert, g.gesperrt), (D("0.00"), True))
        self.assertEqual(list(g.buchungen.values_list("art", flat=True)),
                         ["verkauf", "einloesung", "storno", "storno"])

    def test_buchungen_unveraenderbar(self):
        g, _ = self._gutschein_verkaufen("10")
        b = g.buchungen.get()
        with self.assertRaises(ValueError):
            b.save()
        with self.assertRaises(ValueError):
            b.delete()

    def test_training_legt_keinen_gutschein_an(self):
        self.kasse.trainingsmodus = True
        self.kasse.save()
        bon = self._bon()
        gutscheine.verkaufen(bon, D("10"))
        logik.bezahlen(Beleg.objects.get(pk=bon.pk), Kassenvorgang.BAR, None, self.user)
        self.assertFalse(Gutschein.objects.exists())

    def test_tagesabschluss_dsfinvk_datev(self):
        g, _ = self._gutschein_verkaufen("50")
        bon = self._bon()
        logik.artikel_scannen(bon, self.filter)
        gutscheine.einloesen(bon, g.code)
        logik.bezahlen(Beleg.objects.get(pk=bon.pk), Kassenvorgang.BAR, None, self.user)
        z = logik.offene_zahlen(self.kasse)
        self.assertEqual((z["gutschein_verkauf"], z["gutschein_einloesung"]), (D("50.00"), D("11.90")))
        self.assertEqual(z["umsatz_bar"], D("50.00"))  # Geld: nur der Gutscheinverkauf
        self.assertEqual([s["satz"] for s in z["je_steuersatz"]], ["19.00"])  # Gutscheine nicht im Steuersatz-Umsatz
        a = logik.tagesabschluss(self.kasse, "50.00", {}, "", self.user)
        self.assertEqual((a.gutschein_verkauf, a.gutschein_einloesung), (D("50.00"), D("11.90")))

        daten = zipfile.ZipFile(io.BytesIO(dsfinvk.export_zip([a])))
        gv = list(csv.DictReader(io.StringIO(daten.read("businesscases.csv").decode()), delimiter=";"))
        typen = {(z["GV_TYP"], z["UST_SCHLUESSEL"]): z["Z_UMS_BRUTTO"] for z in gv}
        self.assertEqual(typen[("MehrzweckgutscheinKauf", "5")], "50.00")
        self.assertEqual(typen[("MehrzweckgutscheinEinloesung", "5")], "-11.90")
        self.assertEqual(typen[("Umsatz", "1")], "11.90")
        zeilen = list(csv.DictReader(io.StringIO(daten.read("lines.csv").decode()), delimiter=";"))
        self.assertIn(g.code, [z["GUTSCHEIN_NR"] for z in zeilen])

        from kern import datev

        buchungen, _ = datev.buchungen(a.ende.date(), a.ende.date(), teile=("kasse",))
        k = datev.konten()
        paare = {(b.konto, b.gegenkonto, b.betrag) for b in buchungen}
        self.assertIn((k["kasse"], k["erloes_19"], D("11.90")), paare)
        self.assertIn((k["kasse"], k["gutschein"], D("50.00")), paare)
        self.assertIn((k["gutschein"], k["kasse"], D("11.90")), paare)
        self.assertFalse(any(b.gegenkonto == k["erloes_0"] for b in buchungen))

    def test_kasse_oberflaeche(self):
        self.client.force_login(self.user)
        self.client.post(reverse("kasse:gutschein_verkaufen"), {"betrag": "15,00"})
        self.client.post(reverse("kasse:bezahlen"), {"zahlart": "bar"})
        g = Gutschein.objects.get()
        self.assertContains(self.client.get(reverse("kasse:gutschein_druck", args=[g.pk])), g.code)
        self.assertContains(self.client.get(reverse("kasse:gutscheine"), {"q": g.code.replace("-", "")}), g.code)
        # QR an der Kasse scannen = einlösen
        self.client.post(reverse("kasse:scannen"), {"suche": "F1"})
        self.client.post(reverse("kasse:scannen"), {"suche": g.code})
        bon = logik.offener_bon(self.kasse)
        einl = bon.positionen.get(zusatz=Position.GS_EINL)
        self.assertEqual(einl.einzelpreis_netto, D("-11.90"))
        self.client.post(reverse("kasse:position", args=[einl.pk]), {"aktion": "plus"})  # Gutscheinzeile: nur entfernen
        self.assertFalse(bon.positionen.filter(zusatz=Position.GS_EINL).exists())
        # Sperren (Büro)
        self.client.post(reverse("kasse:gutschein", args=[g.pk]), {"aktion": "sperren", "notiz": "verloren"})
        g.refresh_from_db()
        self.assertTrue(g.gesperrt)

    def test_bonbreite(self):
        self.kasse.bon_breite = 58
        self.kasse.save()
        bon = self._bon()
        logik.artikel_scannen(bon, self.filter)
        bon = logik.bezahlen(Beleg.objects.get(pk=bon.pk), Kassenvorgang.BAR, None, self.user)
        self.client.force_login(self.user)
        seite = self.client.get(reverse("kasse:bon", args=[bon.pk]))
        self.assertContains(seite, "size: 58mm auto")
        self.assertContains(seite, "Vielen Dank für Ihren Einkauf!")
