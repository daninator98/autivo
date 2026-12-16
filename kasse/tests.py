import io
import zipfile
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel
from belege.models import Beleg
from lager.models import Lagerbewegung, buchen

from . import dsfinvk, logik, tse
from .models import Kasse, Kassenbewegung, Kassenvorgang, Tagesabschluss, TseVorgang


class KassenTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("k", password="x")
        self.kasse = Kasse.objects.create(name="K1", seriennummer="TEST-K1")
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10.00"), ean="4001")
        self.batterie = Artikel.objects.create(artikelnummer="B1", bezeichnung="Batterie", vk_netto=D("100.00"),
                                               pfand_netto=D("7.50"))
        buchen(self.filter, 10, Lagerbewegung.ZUGANG)
        buchen(self.batterie, 5, Lagerbewegung.ZUGANG)

    def _bon(self, *artikel):
        bon = logik.neuer_bon(self.kasse, self.user)
        for a in artikel:
            logik.artikel_scannen(bon, a)
        return Beleg.objects.get(pk=bon.pk)

    def test_barverkauf_mit_tse_und_rueckgeld(self):
        bon = self._bon(self.filter, self.filter)  # zweimal gescannt -> Menge 2
        self.assertEqual(bon.positionen.get().menge, D("2"))
        self.assertIsNotNone(bon.kassenvorgang.tse.start)  # TSE startet beim ersten Artikel
        bon = logik.bezahlen(bon, Kassenvorgang.BAR, "30", self.user)
        kv = bon.kassenvorgang
        kv.refresh_from_db()
        self.assertEqual(bon.summe_brutto, D("23.80"))
        self.assertEqual(kv.rueckgeld, D("6.20"))
        t = kv.tse
        self.assertEqual(t.status, TseVorgang.BEENDET)
        self.assertTrue(t.signatur)
        self.assertGreater(t.signaturzaehler, 1)
        self.assertEqual(t.prozessdaten, "Beleg^23.80_0.00_0.00_0.00_0.00^23.80:Bar")
        self.assertTrue(t.qr_daten.startswith("V0;TEST-K1;Kassenbeleg-V1;Beleg^23.80"))
        self.assertEqual(self.filter.bestand, D("8"))
        self.assertTrue(bon.nummer.startswith("BO"))

    def test_zu_wenig_gegeben(self):
        bon = self._bon(self.batterie)
        with self.assertRaises(logik.KassenFehler):
            logik.bezahlen(bon, Kassenvorgang.BAR, "50", self.user)

    def test_kartenzahlung_und_pfand(self):
        bon = logik.bezahlen(self._bon(self.batterie), Kassenvorgang.KARTE, None, self.user)
        self.assertEqual(bon.summe_brutto, D("127.93"))  # (100 + 7,50) × 1,19 = 127,925 -> 127,93
        self.assertIn(":Unbar", bon.kassenvorgang.tse.prozessdaten)

    def test_abbruch_protokolliert_tse(self):
        bon = self._bon(self.filter)
        tx = bon.kassenvorgang.tse
        logik.abbrechen(bon)
        self.assertFalse(Beleg.objects.filter(pk=bon.pk).exists())
        tx.refresh_from_db()
        self.assertEqual(tx.status, TseVorgang.ABGEBROCHEN)
        self.assertIn("1x F1", tx.fehler)
        self.assertEqual(self.filter.bestand, D("10"))

    def test_storno(self):
        bon = logik.bezahlen(self._bon(self.batterie), Kassenvorgang.BAR, None, self.user)
        self.assertEqual(self.batterie.bestand, D("4"))
        storno = logik.stornieren(bon.kassenvorgang, self.user)
        self.assertEqual(storno.summe_brutto, D("-127.93"))
        self.assertEqual(self.batterie.bestand, D("5"))
        self.assertEqual(storno.kassenvorgang.tse.status, TseVorgang.BEENDET)
        with self.assertRaises(logik.KassenFehler):
            logik.stornieren(Kassenvorgang.objects.get(beleg=bon), self.user)
        with self.assertRaises(logik.KassenFehler):
            logik.stornieren(storno.kassenvorgang, self.user)

    def test_tse_ausfall_notfallbetrieb(self):
        self.kasse.tse_art = Kasse.FISKALY  # ohne Zugangsdaten -> nicht erreichbar
        self.kasse.save()
        bon = logik.bezahlen(self._bon(self.filter), Kassenvorgang.BAR, None, self.user)
        t = bon.kassenvorgang.tse
        self.assertEqual(t.status, TseVorgang.AUSFALL)
        self.assertIn("nicht vollständig eingerichtet", t.fehler)
        self.assertEqual(bon.status, Beleg.ABGESCHLOSSEN)  # Verkauf geht trotzdem

    def test_tagesabschluss(self):
        logik.geldtransit(self.kasse, Kassenbewegung.EINLAGE, "100", "Wechselgeld", self.user)
        logik.bezahlen(self._bon(self.filter), Kassenvorgang.BAR, None, self.user)            # 11,90 bar
        logik.bezahlen(self._bon(self.batterie), Kassenvorgang.KARTE, None, self.user)       # 127,93 Karte
        self.kasse.trainingsmodus = True
        self.kasse.save()
        logik.bezahlen(self._bon(self.filter), Kassenvorgang.BAR, None, self.user)            # Training, zählt nicht
        logik.geldtransit(self.kasse, Kassenbewegung.ENTNAHME, "50", "Bank", self.user)
        z = logik.offene_zahlen(self.kasse)
        self.assertEqual(z["bar_soll"], D("61.90"))
        self.assertEqual(z["anzahl_training"], 1)
        a = logik.tagesabschluss(self.kasse, D("61.80"), {"50": 1, "10": 1, "1": 1, "0.50": 1, "0.20": 1, "0.10": 1}, "", self.user)
        self.assertEqual(a.nummer, 1)
        self.assertEqual(a.umsatz_brutto, D("139.83"))
        self.assertEqual(a.differenz, D("-0.10"))
        self.assertEqual(Kassenvorgang.objects.filter(abschluss=a).count(), 3)
        # Nächster Tag startet mit dem gezählten Bestand
        self.assertEqual(logik.offene_zahlen(self.kasse)["anfangsbestand"], D("61.80"))
        with self.assertRaises(ValueError):
            a.save()

    def test_abschluss_mit_offenem_bon_verboten(self):
        self._bon(self.filter)
        with self.assertRaises(logik.KassenFehler):
            logik.tagesabschluss(self.kasse, 0, {}, "", self.user)

    def test_dsfinvk_export(self):
        bon = logik.bezahlen(self._bon(self.batterie), Kassenvorgang.BAR, None, self.user)
        logik.stornieren(bon.kassenvorgang, self.user)
        a = logik.tagesabschluss(self.kasse, D("0"), {}, "", self.user)
        z = zipfile.ZipFile(io.BytesIO(dsfinvk.export_zip([a])))
        self.assertIn("transactions.csv", z.namelist())
        transaktionen = z.read("transactions.csv").decode().strip().splitlines()
        self.assertEqual(len(transaktionen), 3)  # Kopf + Bon + Storno
        lines = z.read("lines.csv").decode()
        self.assertIn('"Pfand"', lines)
        self.assertIn("TSE-SIMULATION", z.read("LIESMICH.txt").decode())


class KassenOberflaecheTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.theke = User.objects.create_user("theke", password="x")
        self.theke.groups.add(Group.objects.get(name="Theke"))
        self.buero = User.objects.create_user("buero", password="x")
        self.buero.groups.add(Group.objects.get(name="Büro"))
        Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10.00"), ean="4001")

    def test_kassieren_ueber_oberflaeche(self):
        self.client.force_login(self.theke)
        self.assertEqual(self.client.get(reverse("kasse:kasse")).status_code, 200)
        self.client.post(reverse("kasse:scannen"), {"suche": "4001", "menge": "1"})  # EAN-Scan
        seite = self.client.get(reverse("kasse:kasse"))
        self.assertContains(seite, "Ölfilter")
        antwort = self.client.post(reverse("kasse:bezahlen"), {"zahlart": "bar", "gegeben": "20"})
        bon = Beleg.objects.get(typ=Beleg.KASSENBON)
        self.assertRedirects(antwort, f"/kasse/bon/{bon.pk}/?drucken=1", fetch_redirect_response=False)
        bonseite = self.client.get(f"/kasse/bon/{bon.pk}/")
        self.assertContains(bonseite, "Signaturzähler")
        self.assertContains(bonseite, "<svg")  # QR-Code
        self.assertContains(bonseite, "TSE-SIMULATION")
        for name in ["kasse:bons", "kasse:kassenbuch", "kasse:geld"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        # Theke darf nicht stornieren und keinen Z-Bon machen
        self.client.post(reverse("kasse:storno", args=[bon.kassenvorgang.pk]))
        self.assertFalse(Kassenvorgang.objects.filter(storno_von__isnull=False).exists())
        self.assertRedirects(self.client.get(reverse("kasse:abschluss")), reverse("start"))

    def test_buero_abschluss_und_export(self):
        self.client.force_login(self.buero)
        self.client.post(reverse("kasse:scannen"), {"suche": "F1"})
        self.client.post(reverse("kasse:bezahlen"), {"zahlart": "karte"})
        self.assertEqual(self.client.get(reverse("kasse:abschluss")).status_code, 200)
        self.client.post(reverse("kasse:abschluss"), {"n_10": "0", "bemerkung": ""})
        a = Tagesabschluss.objects.get()
        self.assertEqual(a.umsatz_karte, D("11.90"))
        self.assertEqual(self.client.get(reverse("kasse:zbon", args=[a.pk])).status_code, 200)
        export = self.client.get(reverse("kasse:export", args=[a.pk]))
        self.assertEqual(export["Content-Type"], "application/zip")
        self.assertEqual(self.client.get(reverse("kasse:elster")).status_code, 200)

    def test_belegseiten_leiten_kassenbons_um(self):
        self.client.force_login(self.buero)
        self.client.post(reverse("kasse:scannen"), {"suche": "F1"})
        bon = Beleg.objects.get(typ=Beleg.KASSENBON)
        self.assertRedirects(self.client.get(reverse("belege:detail", args=[bon.pk])), reverse("kasse:kasse"))


class TseHilfsTest(TestCase):
    def test_prozessdaten_format(self):
        p = tse.prozessdaten({D("19.00"): D("11.90"), D("7.00"): D("2.14")}, D("10"), D("4.04"))
        self.assertEqual(p, "Beleg^11.90_2.14_0.00_0.00_0.00^10.00:Bar_4.04:Unbar")
