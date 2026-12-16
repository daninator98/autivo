"""DATEV-Export gegen die Formatbeschreibung (Header, 125 Spalten, Feldformate) und die Buchungslogik prüfen."""
import re
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from belege import logik as beleg_logik
from belege.models import Beleg, Zahlung
from einkauf.models import Eingangsrechnung, Lieferant
from kasse import logik as kasse_logik
from kasse.models import Kasse, Kassenbewegung, Kassenvorgang
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from . import datev
from .models import DatevExport, Firma

# Ausdrücke aus der DATEV-Formatbeschreibung (Developer Portal)
FELD = {
    0: r"^(?!0{1,10}\,00)\d{1,10}\,\d{2}$",   # Umsatz
    1: r'^["](S|H)["]$',                       # Soll/Haben
    6: r"^(?!0{1,9}$)(\d{1,9})$",              # Konto
    7: r"^(?!0{1,9}$)(\d{1,9})$",              # Gegenkonto
    9: r"^(\d{4})$",                           # Belegdatum TTMM
    10: r'^(["][\w$&%*+\-\/]{0,36}["])$',       # Belegfeld 1
    13: r'^(["].{0,60}["])$',                   # Buchungstext
}


class DatevTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("d", password="x", first_name="Dana", last_name="Muster")
        f = Firma.laden()
        f.datev_beraternummer, f.datev_mandantennummer, f.datev_kontenrahmen = "29098", "55003", "03"
        f.save()
        self.heute = timezone.localdate()
        self.kunde = Kunde.objects.create(name="Werkstatt Müller & Söhne")  # K10001
        self.a19 = Artikel.objects.create(artikelnummer="F1", bezeichnung="Filter", vk_netto=D("100.00"), pfand_netto=D("10.00"))
        self.a7 = Artikel.objects.create(artikelnummer="B1", bezeichnung="Buch", vk_netto=D("20.00"), steuersatz=D("7.00"))
        buchen(self.a19, 50, Lagerbewegung.ZUGANG)

    def _rechnung(self):
        re_ = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(re_, self.a19, D("1"))
        beleg_logik.artikel_hinzufuegen(re_, self.a7, D("1"))
        return beleg_logik.abschliessen(re_, self.user)

    def test_datei_entspricht_dem_format(self):
        re_ = self._rechnung()
        Zahlung.objects.create(rechnung=re_, datum=self.heute, betrag=D("100.00"), art=Zahlung.UEBERWEISUNG)
        daten, name, liste, hinweise = datev.stapel(self.heute.replace(day=1), self.heute, "DM")
        self.assertTrue(name.startswith("EXTF_Buchungsstapel_"))
        text = daten.decode("cp1252")
        zeilen = text.split("\r\n")
        kopf = zeilen[0].split(";")
        self.assertEqual(len(kopf), 31)
        self.assertEqual(kopf[:5], ['"EXTF"', "700", "21", '"Buchungsstapel"', "13"])
        self.assertRegex(kopf[5], r"^20\d{15}$")  # YYYYMMDDHHMMSSFFF
        self.assertEqual(kopf[10:14], ["29098", "55003", f"{self.heute.year}0101", "4"])
        self.assertEqual(kopf[26], '"03"')
        self.assertEqual(len(zeilen[1].split(";")), 125)
        buchungszeilen = [z for z in zeilen[2:] if z]
        self.assertEqual(len(buchungszeilen), 3)  # 19 %, 7 %, Zahlung
        for z in buchungszeilen:
            felder = z.split(";")
            self.assertEqual(len(felder), 125)
            for i, muster in FELD.items():
                self.assertRegex(felder[i], muster, f"Feld {i + 1}: {felder[i]}")
        erste = buchungszeilen[0].split(";")
        self.assertEqual(erste[0], "130,90")         # (100 + 10 Pfand) × 1,19
        self.assertEqual(erste[6:8], ["10001", "8400"])  # Debitor an Erlöse 19 %
        self.assertEqual(erste[10], f'"{re_.nummer}"')
        self.assertIn("Müller", buchungszeilen[0])     # Umlaute in cp1252 erhalten
        zahlung = buchungszeilen[2].split(";")
        self.assertEqual(zahlung[6:8], ["1200", "10001"])  # Bank an Debitor
        self.assertEqual(zahlung[10], f'"{re_.nummer}"')    # OPOS-Ausgleich über Belegfeld 1

    def test_gutschrift_haben_und_skr04(self):
        f = Firma.laden()
        f.datev_kontenrahmen = "04"
        f.datev_konten = "erloes_7=4310\nunsinn=1"
        f.save()
        re_ = self._rechnung()
        gu = beleg_logik.abschliessen(beleg_logik.weiterfuehren(re_, Beleg.GUTSCHRIFT, self.user), self.user)
        liste, _ = datev.buchungen(self.heute, self.heute)
        gu_buchungen = [b for b in liste if b.beleg == gu.nummer]
        self.assertTrue(all(b.sh == "H" for b in gu_buchungen))
        self.assertEqual({b.gegenkonto for b in gu_buchungen}, {4400, 4310})

    def test_kasse_tagesabschluss(self):
        k = Kasse.objects.create(name="K1", seriennummer="K1")
        kasse_logik.geldtransit(k, Kassenbewegung.EINLAGE, "100", "Wechselgeld", self.user)
        bon = kasse_logik.neuer_bon(k, self.user)
        kasse_logik.artikel_scannen(bon, self.a19)
        kasse_logik.bezahlen(bon, Kassenvorgang.BAR, None, self.user)
        bon2 = kasse_logik.neuer_bon(k, self.user)
        kasse_logik.artikel_scannen(bon2, self.a7)
        kasse_logik.bezahlen(bon2, Kassenvorgang.KARTE, None, self.user)
        kasse_logik.tagesabschluss(k, D("230.80"), {}, "", self.user)  # Soll 230,90 -> 0,10 Fehlbetrag
        liste, _ = datev.buchungen(self.heute, self.heute, ["kasse"])
        paare = {(b.konto, b.sh, b.gegenkonto, b.betrag) for b in liste}
        self.assertIn((1000, "S", 8400, D("130.90")), paare)   # bar 19 %
        self.assertIn((1360, "S", 8300, D("21.40")), paare)    # Karte 7 % über Geldtransit
        self.assertIn((1000, "S", 1360, D("100.00")), paare)   # Einlage
        self.assertIn((1000, "H", 4900, D("0.10")), paare)     # Fehlbetrag
        self.assertTrue(all(re.fullmatch(r"[\w$&%*+\-/]{1,36}", b.beleg) for b in liste))

    def test_eingangsrechnung(self):
        l = Lieferant.objects.create(name="Nord")
        Eingangsrechnung.objects.create(
            lieferant=l, rechnungsnummer="GH 2026/0815", datum=self.heute, netto=D("100"), steuer=D("19"), brutto=D("119"),
            positionen=[{"bezeichnung": "x", "gesamt_netto": "100.00", "steuersatz": "19"}], quelle="manuell",
            datei="x.xml", status=Eingangsrechnung.GEPRUEFT)
        Eingangsrechnung.objects.create(lieferant=l, rechnungsnummer="offen", datum=self.heute, brutto=D("5"),
                                        quelle="manuell", datei="y.xml")  # nicht geprüft -> nicht exportiert
        liste, _ = datev.buchungen(self.heute, self.heute, ["eingang"])
        self.assertEqual(len(liste), 1)
        b = liste[0]
        self.assertEqual((b.konto, b.sh, b.gegenkonto, b.betrag), (70000 + l.pk, "H", 3400, D("119.00")))
        self.assertEqual(b.beleg, "GH2026/0815")  # Leerzeichen entfernt

    def test_rundungsdifferenz_eingang(self):
        l = Lieferant.objects.create(name="Rund")
        Eingangsrechnung.objects.create(
            lieferant=l, rechnungsnummer="R1", datum=self.heute, netto=D("100"), steuer=D("19"), brutto=D("119.02"),
            positionen=[{"bezeichnung": "x", "gesamt_netto": "100.00", "steuersatz": "19"}], quelle="manuell",
            datei="x.xml", status=Eingangsrechnung.GEPRUEFT)
        liste, _ = datev.buchungen(self.heute, self.heute, ["eingang"])
        paare = {(b.gegenkonto, b.betrag) for b in liste}
        self.assertEqual(paare, {(3400, D("119.00")), (4900, D("0.02"))})

    def test_zip_mit_belegen(self):
        import io
        import zipfile

        self._rechnung()
        daten, name, liste, hinweise = datev.belege_zip(self.heute.replace(day=1), self.heute, "DM", ["rechnungen"])
        self.assertTrue(name.endswith("_mit_Belegen.zip"))
        namen = zipfile.ZipFile(io.BytesIO(daten)).namelist()
        self.assertTrue(any(n.startswith("EXTF_Buchungsstapel_") for n in namen))

    def test_pruefungen(self):
        f = Firma.laden()
        f.datev_beraternummer = ""
        f.save()
        with self.assertRaises(datev.DatevFehler):
            datev.stapel(self.heute, self.heute)
        f.datev_beraternummer = "29098"
        f.save()
        with self.assertRaises(datev.DatevFehler):
            datev.stapel(date(2025, 12, 1), date(2026, 1, 31))  # über zwei Wirtschaftsjahre

    def test_oberflaeche_und_protokoll(self):
        call_command("einrichten", verbosity=0)
        chef = User.objects.create_user("chef", password="x", is_superuser=True)
        self.client.force_login(chef)
        self._rechnung()
        von = self.heute.replace(day=1).isoformat()
        seite = self.client.get(reverse("datev"), {"von": von, "bis": self.heute.isoformat(), "rechnungen": "1"})
        self.assertContains(seite, "Ausgangsrechnung")
        antwort = self.client.post(reverse("datev"), {"von": von, "bis": self.heute.isoformat(), "rechnungen": "1"})
        self.assertEqual(antwort.status_code, 200)
        self.assertIn("EXTF_Buchungsstapel", antwort["Content-Disposition"])
        self.assertEqual(DatevExport.objects.get().anzahl, 2)
        seite = self.client.get(reverse("datev"), {"von": von, "bis": self.heute.isoformat(), "rechnungen": "1"})
        self.assertContains(seite, "überschneidet sich")
