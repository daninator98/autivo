"""E3b: Wareneingang mit 2 Knöpfen, Lieferschein-Import (CSV/Excel/KI), Wareneingangsliste, Dateiformate."""
import io
import zipfile
from datetime import timedelta
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel
from kern.models import Firma

from . import importformate as fmt
from . import lieferschein as ls
from .models import Bestellposition, Bestellung, Lieferant, WareneingangPosition


def xlsx(zeilen):
    """Minimale .xlsx-Datei (Texte als sharedStrings, Zahlen direkt)."""
    geteilt, xml_zeilen = [], []
    for r, zeile in enumerate(zeilen, 1):
        zellen = []
        for c, wert in enumerate(zeile):
            ref = f"{chr(65 + c)}{r}"
            if isinstance(wert, (int, float)):
                zellen.append(f'<c r="{ref}"><v>{wert}</v></c>')
            else:
                geteilt.append(wert)
                zellen.append(f'<c r="{ref}" t="s"><v>{len(geteilt) - 1}</v></c>')
        xml_zeilen.append(f'<row r="{r}">{"".join(zellen)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as z:
        z.writestr("xl/sharedStrings.xml", f'<sst {ns}>' + "".join(f"<si><t>{s}</t></si>" for s in geteilt) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData>{"".join(xml_zeilen)}</sheetData></worksheet>')
    return puffer.getvalue()


class FormateTest(TestCase):
    def test_csv_trennzeichen(self):
        self.assertEqual(fmt.tabelle("a.csv", b"artnr,menge\nX1,2\n"), [["artnr", "menge"], ["X1", "2"]])
        self.assertEqual(fmt.tabelle("a.csv", "Art-Nr;Menge\nX1;2,5\n".encode("cp1252")), [["Art-Nr", "Menge"], ["X1", "2,5"]])

    def test_xlsx(self):
        zeilen = fmt.tabelle("ls.xlsx", xlsx([["Artikelnummer", "Menge"], ["X1", 3], ["4006633123456", 1.5]]))
        self.assertEqual(zeilen, [["Artikelnummer", "Menge"], ["X1", "3"], ["4006633123456", "1.5"]])

    def test_xls_und_kaputt(self):
        with self.assertRaises(fmt.FormatFehler):
            fmt.tabelle("alt.xls", b"\xd0\xcf\x11\xe0 altes Format")
        with self.assertRaises(fmt.FormatFehler):
            fmt.tabelle("x.xlsx", b"PK kaputt")

    def test_datanorm(self):
        roh = ("V;040;Test GmbH;\n"
               "A;N;4711;00;Bremsbelag;vorne;1;0;Stk;2599;;BR;\n"
               "A;N;4712;00;Kerze;;1;2;Stk;45000;;ZU;\n"
               "B;N;4711;;;;;;;;;4006633123457;\n").encode("cp850")
        self.assertTrue(fmt.ist_datanorm(roh))
        a = {x["lieferanten_artnr"]: x for x in fmt.datanorm(roh)}
        self.assertEqual((a["4711"]["ek_netto"], a["4711"]["bezeichnung"], a["4711"]["ean"]), ("25.99", "Bremsbelag vorne",
                                                                                               "4006633123457"))
        self.assertEqual(a["4712"]["ek_netto"], "4.50")      # 450,00 je 100 Stück


class Basis(TestCase):
    def setUp(self):
        Firma.laden()
        self.user = User.objects.create_superuser("chef")
        self.client.force_login(self.user)
        self.l = Lieferant.objects.create(name="Nord")
        self.a = Artikel.objects.create(artikelnummer="A1", bezeichnung="Filter", ean="4006633123456")
        self.b = Artikel.objects.create(artikelnummer="A2", bezeichnung="Belag")
        jetzt = timezone.now()
        self.alt = Bestellung.objects.create(lieferant=self.l, nummer="BE-1", status=Bestellung.BESTELLT,
                                             bestellt_am=jetzt - timedelta(days=3))
        self.neu = Bestellung.objects.create(lieferant=self.l, nummer="BE-2", status=Bestellung.BESTELLT, bestellt_am=jetzt)
        self.p1 = Bestellposition.objects.create(bestellung=self.alt, artikel=self.a, lieferanten_artnr="N-1",
                                                 bezeichnung="Filter", menge=D("2"), ek_netto=D("5"))
        self.p2 = Bestellposition.objects.create(bestellung=self.neu, artikel=self.a, lieferanten_artnr="N-1",
                                                 bezeichnung="Filter", menge=D("3"), ek_netto=D("5"))
        self.p3 = Bestellposition.objects.create(bestellung=self.neu, artikel=self.b, lieferanten_artnr="N-2",
                                                 bezeichnung="Belag", menge=D("1"), ek_netto=D("20"))


class WareneingangKnoepfeTest(Basis):
    def test_komplett_wie_bestellt(self):
        self.client.post(reverse("einkauf:wareneingang", args=[self.neu.pk]), {"komplett": "1", f"ein_{self.p2.pk}": "0"})
        self.neu.refresh_from_db()
        self.assertEqual(self.neu.status, Bestellung.GELIEFERT)
        self.assertEqual(Artikel.objects.get(pk=self.b.pk).bestand, D("1"))
        we = self.neu.wareneingaenge.get()
        self.assertEqual(we.wert, D("35.00"))
        self.assertEqual(we.positionen.count(), 2)

    def test_mit_abweichung(self):
        self.client.post(reverse("einkauf:wareneingang", args=[self.neu.pk]), {f"ein_{self.p2.pk}": "1", f"ein_{self.p3.pk}": "0"})
        self.neu.refresh_from_db()
        self.assertEqual(self.neu.status, Bestellung.TEILGELIEFERT)
        self.assertEqual(WareneingangPosition.objects.get().menge, D("1"))


class LieferscheinTest(Basis):
    def test_zuordnung_aelteste_zuerst_und_ueberlieferung(self):
        zuordnung, unbekannt = ls.zuordnen(self.l, [
            {"artnr": "", "ean": "4006633123456", "hnr": "", "bezeichnung": "", "menge": D("6"), "bestellnummer": ""},
            {"artnr": "XYZ", "ean": "", "hnr": "", "bezeichnung": "fremd", "menge": D("1"), "bestellnummer": ""}])
        self.assertEqual({z["pos"].pk: z["menge"] for z in zuordnung}, {self.p1.pk: D("2"), self.p2.pk: D("3")})
        self.assertEqual([(u["menge"], u["grund"]) for u in unbekannt],
                         [(D("1"), "mehr geliefert als offen"), (D("1"), "nicht bestellt / nicht erkannt")])

    def test_bestellnummer_hat_vorrang(self):
        zuordnung, _ = ls.zuordnen(self.l, [{"artnr": "N-1", "menge": D("2"), "bestellnummer": "BE-2"}])
        self.assertEqual([(z["pos"].pk, z["menge"]) for z in zuordnung], [(self.p2.pk, D("2"))])

    def test_csv_import_alles_buchen(self):
        datei = SimpleUploadedFile("ls.csv", "Art-Nr;Menge;Lieferschein\nN-2;1;LS-77\nN-1;5;LS-77\n".encode())
        r = self.client.post(reverse("einkauf:lieferschein"), {"lieferant": self.l.pk, "datei": datei})
        self.assertRedirects(r, reverse("einkauf:lieferschein_vorschau"))
        seite = self.client.get(reverse("einkauf:lieferschein_vorschau"))
        self.assertContains(seite, "LS-77")
        self.assertContains(seite, "Alle Positionen passen")
        self.client.post(reverse("einkauf:lieferschein_vorschau"), {"aktion": "alles", "ek_uebernehmen": "1"})
        for b in (self.alt, self.neu):
            b.refresh_from_db()
            self.assertEqual(b.status, Bestellung.GELIEFERT)
        self.assertEqual(set(WareneingangPosition.objects.values_list("wareneingang__lieferschein_nr", flat=True)), {"LS-77"})
        self.assertNotIn("lieferschein", self.client.session)
        liste = self.client.get(reverse("einkauf:wareneingaenge"))
        self.assertContains(liste, "LS-77")
        self.assertContains(liste, "45,00")
        csv = self.client.get(reverse("einkauf:wareneingaenge"), {"format": "csv"}).content.decode("utf-8-sig")
        self.assertIn("BE-2;LS-77;A2;Belag;1,00;20,00;20,00", csv)

    def test_geaenderte_mengen_und_verwerfen(self):
        datei = SimpleUploadedFile("ls.xlsx", xlsx([["Artikel", "Liefermenge"], ["N-2", 1]]))
        self.client.post(reverse("einkauf:lieferschein"), {"lieferant": self.l.pk, "datei": datei, "lieferschein_nr": "L9"})
        self.client.post(reverse("einkauf:lieferschein_vorschau"), {"aktion": "angepasst", f"ein_{self.p3.pk}": "0"})
        self.assertFalse(WareneingangPosition.objects.exists())                 # Menge 0 -> nichts zu buchen
        self.client.post(reverse("einkauf:lieferschein_vorschau"), {"aktion": "verwerfen"})
        self.assertNotIn("lieferschein", self.client.session)

    def test_unlesbare_spalten(self):
        datei = SimpleUploadedFile("ls.csv", b"foo;bar\n1;2\n")
        r = self.client.post(reverse("einkauf:lieferschein"), {"lieferant": self.l.pk, "datei": datei}, follow=True)
        self.assertContains(r, "Spalten nicht erkannt")

    def test_pdf_per_ki(self):
        antwort = ls.LsDaten(ist_lieferschein=True, lieferant_name="Nord", lieferschein_nr="K-5", bestellnummer="BE-2",
                             positionen=[ls.LsZeile(artnr="N-2", menge=1)])
        with mock.patch("einkauf.lieferschein.ki.extrahiere", return_value=antwort):
            daten = ls.lesen("ls.pdf", b"%PDF-1.4 test", self.user)
        self.assertEqual((daten["lieferschein_nr"], daten["zeilen"][0]["artnr"], daten["zeilen"][0]["menge"]),
                         ("K-5", "N-2", D("1")))
        with mock.patch("einkauf.lieferschein.ki.extrahiere",
                        return_value=ls.LsDaten(ist_lieferschein=False)), self.assertRaises(ls.LieferscheinFehler):
            ls.lesen("x.pdf", b"%PDF-1.4", self.user)
