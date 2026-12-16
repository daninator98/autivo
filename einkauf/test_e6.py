"""E6: Automatische Bestellung bei Bestand 0 und Wareneingang nach der Zwei-Knopf-Methode."""
import shutil
import tempfile
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel
from belege import logik as beleg_logik
from belege.models import Beleg
from kern.models import Firma
from kunden.models import Kunde
from lager.models import Lagerbewegung, Lagerplatz, bestand, buchen

from . import annahme, codes, logik
from .models import (
    Annahme,
    AnnahmeZeile,
    AutoBestellung,
    Benachrichtigung,
    Bestellposition,
    Bestellung,
    Lieferant,
    Lieferantenartikel,
)

Z = AnnahmeZeile


class Basis(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.user = User.objects.create_user("lager6", password="x", is_superuser=True)
        self.l = Lieferant.objects.create(name="Nordgrosso", email_bestellung="bestellung@nordgrosso.example",
                                          anbindung=Lieferant.EMAIL, lieferzeit_tage=1)
        self.platz = Lagerplatz.objects.create(bezeichnung="A-01")
        self.a = Artikel.objects.create(artikelnummer="OF-1", bezeichnung="Ölfilter", ean="4006381333931", vk_netto=D("10"),
                                        ek_netto=D("4"), hauptlieferant=self.l, standard_lagerplatz=self.platz)
        Lieferantenartikel.objects.create(lieferant=self.l, artikel=self.a, lieferanten_artnr="NG-OF1", bezeichnung="Ölfilter",
                                          ek_netto=D("4.20"))

    def verkaufen(self, artikel, menge):
        ls = Beleg.objects.create(typ=Beleg.LIEFERSCHEIN)
        beleg_logik.artikel_hinzufuegen(ls, artikel, D(menge))
        return beleg_logik.abschliessen(ls, self.user)


class AutomatikTest(Basis):
    def test_bestand_null_legt_bestellung_an(self):
        buchen(self.a, 2, Lagerbewegung.ZUGANG)
        self.verkaufen(self.a, 1)
        self.assertFalse(Bestellposition.objects.exists())  # Bestand 1: noch nichts
        self.verkaufen(self.a, 1)
        pos = Bestellposition.objects.get()
        self.assertEqual((pos.bestellung.lieferant, pos.bestellung.status, pos.menge, pos.ek_netto, pos.lieferanten_artnr),
                         (self.l, Bestellung.ENTWURF, D("1"), D("4.20"), "NG-OF1"))
        self.assertEqual(AutoBestellung.objects.get().status, AutoBestellung.VORBEREITET)
        # Keine Doppelbestellung: Zugang + erneuter Abgang auf 0 -> 1 ist schon unterwegs
        buchen(self.a, 1, Lagerbewegung.ZUGANG)
        buchen(self.a, -1, Lagerbewegung.KORREKTUR, "Bruch")
        self.assertEqual(Bestellposition.objects.get().menge, D("1"))
        # Minusbestand wird ausgeglichen, gleiche Sammelbestellung je Lieferant
        self.verkaufen(self.a, 2)  # Bestand -2 -> 1 + 2 - 1 unterwegs = 2 dazu
        self.assertEqual(Bestellposition.objects.get().menge, D("3"))
        self.assertEqual(Bestellung.objects.count(), 1)

    def test_standardmenge_und_vpe(self):
        self.a.auto_bestellmenge, self.a.bestelleinheit = D("5"), D("4")
        self.a.save()
        buchen(self.a, 1, Lagerbewegung.ZUGANG)
        buchen(self.a, -1, Lagerbewegung.INVENTUR, "Inventur")
        self.assertEqual(Bestellposition.objects.get().menge, D("8"))

    def test_lieferant_fehlt_einmal(self):
        b = Artikel.objects.create(artikelnummer="X-1", bezeichnung="Exot", vk_netto=D("5"))
        self.verkaufen(b, 1)
        self.verkaufen(b, 1)
        self.assertEqual(AutoBestellung.objects.filter(status=AutoBestellung.LIEFERANT_FEHLT).count(), 1)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("einkauf:automatik")), "Exot")
        b.hauptlieferant = self.l
        b.save()
        e = AutoBestellung.objects.get()
        self.client.post(reverse("einkauf:automatik"), {"eintrag": e.pk, "aktion": "nochmal"})
        self.assertEqual(Bestellposition.objects.get(artikel=b).menge, D("3"))  # 1 + Minusbestand 2
        self.assertFalse(AutoBestellung.objects.filter(status=AutoBestellung.LIEFERANT_FEHLT).exists())

    def test_aus_und_direkt_senden(self):
        f = Firma.laden()
        f.auto_bestellung = Firma.AUTO_AUS
        f.save()
        self.verkaufen(self.a, 1)
        self.assertFalse(Bestellposition.objects.exists())
        f.auto_bestellung = Firma.AUTO_SENDEN
        f.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.verkaufen(self.a, 1)
        b = Bestellung.objects.get()
        self.assertEqual(b.status, Bestellung.BESTELLT)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(AutoBestellung.objects.get().status, AutoBestellung.BESTELLT)

    def test_fehler_blockiert_verkauf_nie(self):
        with mock.patch("einkauf.automatik.ausloesen", side_effect=RuntimeError("kaputt")):
            ls = self.verkaufen(self.a, 1)
        self.assertEqual(ls.status, Beleg.ABGESCHLOSSEN)
        self.assertEqual(self.a.bestand, D("-1"))


class AnnahmeTest(Basis):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        Firma.objects.update(auto_bestellung=Firma.AUTO_AUS)  # hier nicht stören
        self.b = Artikel.objects.create(artikelnummer="BB-2", bezeichnung="Bremsbelag", herstellernummer="0 986 494 104",
                                        vk_netto=D("30"), hauptlieferant=self.l)
        self.c = Artikel.objects.create(artikelnummer="ZK-3", bezeichnung="Zündkerze", vk_netto=D("6"))
        self.kunde = Kunde.objects.create(name="Werkstatt Ost", email="ost@example.org", kontaktkanal="email")
        au = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=self.kunde)
        beleg_logik.artikel_hinzufuegen(au, self.a, D("2"))
        self.auftrag = beleg_logik.abschliessen(au, self.user)
        angebot = Lieferantenartikel.objects.get(artikel=self.a)
        self.kpos = logik.in_bestellung_legen(angebot, D("2"), self.user, kundenbeleg=self.auftrag)
        self.lpos = Bestellposition.objects.create(bestellung=self.kpos.bestellung, artikel=self.a, bezeichnung="Ölfilter",
                                                   menge=D("3"), ek_netto=D("4.20"))
        from werkstatt.models import Auftrag, AuftragsPosition

        self.wauftrag = Auftrag.objects.create(kunde=self.kunde)
        self.wpos = AuftragsPosition.objects.create(auftrag=self.wauftrag, art=AuftragsPosition.TEIL, artikel=self.b,
                                                    bezeichnung="Bremsbelag", menge=D("1"), teilestatus=AuftragsPosition.BESTELLT)
        self.bpos = Bestellposition.objects.create(bestellung=self.kpos.bestellung, artikel=self.b, bezeichnung="Bremsbelag",
                                                   menge=D("1"), ek_netto=D("15"), werkstattauftrag=self.wauftrag)
        logik.versenden(self.kpos.bestellung, self.user, weg="manuell")
        self.an = Annahme.objects.create(lieferant=self.l, lieferschein_nr="LS-77", benutzer=self.user)

    def test_codes(self):
        self.assertEqual(codes.art_der_eingabe("4006381333931"), codes.ART_EAN)
        self.assertEqual(codes.art_der_eingabe("OF-1"), codes.ART_NUMMER)
        self.assertEqual(codes.finde("4006381333931"), [self.a])           # Barcode
        self.assertEqual(codes.finde("of-1"), [self.a])                    # eigene Art.-Nr. per Hand
        self.assertEqual(codes.finde("0986494104"), [self.b])              # Herstellernummer ohne Leerzeichen
        self.assertEqual(codes.finde("NG-OF1"), [self.a])                  # Lieferanten-Art.-Nr.
        self.assertEqual(codes.finde("4012345678901"), [])
        codes.merken("4012345678901", self.c)
        self.assertEqual(codes.finde("4012345678901"), [self.c])
        self.assertEqual(Artikel.objects.get(pk=self.c.pk).ean, "4012345678901")

    def test_vier_ziele_aufteilung_und_abschluss(self):
        # Ölfilter: 5 Stück per Scan -> 2 Kunde (Abholregal), 3 Lager
        for _ in range(3):
            annahme.erfassen(self.an, self.a, D("1"), "4006381333931")
        offen = annahme.erfassen(self.an, self.a, D("2"), "4006381333931")  # mehrfach scannen zählt hoch
        self.assertEqual([(z.ziel, z.menge) for z in offen], [(Z.KUNDE, D("2")), (Z.LAGER, D("3"))])
        self.assertEqual(offen[0].kundenbeleg, self.auftrag)
        self.assertEqual(offen[1].lagerplatz, self.platz)
        # Bremsbelag per Herstellernummer: Werkstatt wartet -> Vorschlag Werkstatt; anderer Artikel bestätigt den vorigen
        offen = annahme.erfassen(self.an, self.b, D("1"), "0986494104")
        self.assertEqual([(z.ziel, z.werkstattauftrag) for z in offen], [(Z.WERKSTATT, self.wauftrag)])
        self.assertEqual(self.an.zeilen.filter(bestaetigt=True).count(), 2)
        annahme.bestaetigen(self.an)
        # Zündkerze per Art.-Nr.: nicht bestellt -> Lager, von Hand auf Laden
        offen = annahme.erfassen(self.an, self.c, D("4"), "ZK-3")
        self.assertEqual(offen[0].ziel, Z.LAGER)
        annahme.bestaetigen(self.an, ziel=Z.LADEN)
        abgleich = {x["artikel"]: x["status"] for x in annahme.abgleich(self.an)}
        self.assertEqual(abgleich[self.c], "nicht_bestellt")
        self.assertEqual(abgleich[self.a], "ok")

        erg = annahme.abschliessen(self.an, self.user)
        self.assertEqual((erg["kunden"], erg["ohne_bestellung"]), (1, 1))
        for p in (self.kpos, self.lpos, self.bpos):
            p.refresh_from_db()
        self.assertEqual((self.kpos.geliefert, self.lpos.geliefert, self.bpos.geliefert), (D("2"), D("3"), D("1")))
        self.assertEqual(Bestellung.objects.get().status, Bestellung.GELIEFERT)
        self.assertEqual((self.a.bestand, self.b.bestand, self.c.bestand), (D("5"), D("1"), D("4")))
        self.assertEqual(bestand(self.c, annahme.laden_platz()), D("4"))   # Ziel Laden
        self.assertEqual(bestand(self.a, self.platz), D("5"))              # Kunde + Lager am Standardplatz
        self.wpos.refresh_from_db()
        self.assertEqual(self.wpos.teilestatus, "geliefert")
        self.assertTrue(Benachrichtigung.objects.filter(beleg=self.auftrag).exists())
        from werkstatt.models import Nachricht

        n = Nachricht.objects.get(ausloeser="ware_da")
        self.assertEqual((n.kunde, n.status), (self.kunde, Nachricht.WARTEND))
        self.assertIn("Ölfilter", n.text)
        with self.assertRaises(annahme.AnnahmeFehler):
            annahme.erfassen(self.an, self.a)

    def test_lernt_aus_korrekturen(self):
        self.assertEqual(annahme.standardziel(self.c), Z.LAGER)
        for _ in range(2):
            annahme.erfassen(self.an, self.c, D("1"))
            annahme.bestaetigen(self.an, ziel=Z.LADEN)
        self.assertEqual(annahme.standardziel(self.c), Z.LADEN)
        self.assertEqual(annahme.erfassen(self.an, self.c)[0].ziel, Z.LADEN)

    def test_abgleich_mit_lieferschein(self):
        self.an.soll = annahme.soll_aus_zeilen([
            {"artnr": "NG-OF1", "ean": "", "hnr": "", "bezeichnung": "Ölfilter", "menge": D("5")},
            {"artnr": "??", "ean": "", "hnr": "", "bezeichnung": "Unbekannt", "menge": D("1")}])
        self.an.save()
        annahme.erfassen(self.an, self.a, D("6"))
        annahme.erfassen(self.an, self.c, D("1"))
        status = {(x["artikel"].pk if x["artikel"] else None): x["status"] for x in annahme.abgleich(self.an)}
        self.assertEqual(status[self.a.pk], "zu_viel")
        self.assertEqual(status[self.c.pk], "falsch")
        self.assertEqual(status[None], "unbekannt")

    def test_auto_bestaetigen(self):
        Firma.objects.update(wareneingang_auto_bestaetigen=True)
        annahme.erfassen(self.an, self.c)
        self.assertFalse(annahme.offen(self.an))

    def test_seiten_scan_ean_artnr_mehrere_unbekannt(self):
        self.client.force_login(self.user)
        url = reverse("einkauf:annahme", args=[self.an.pk])
        self.client.post(url, {"aktion": "erfassen", "code": "4006381333931", "menge": "1"})  # Scan/EAN
        seite = self.client.get(url)
        self.assertContains(seite, "Abholregal – Werkstatt Ost")
        self.client.post(url, {"aktion": "erfassen", "code": ""})  # Enter im leeren Feld = Knopf 2
        self.assertFalse(annahme.offen(self.an))
        # Art.-Nr. von Hand, dann Ziel „Werkstatt“ ohne Auswahl -> Auswahlliste
        self.client.post(url, {"aktion": "erfassen", "code": "ZK-3"})
        r = self.client.post(url, {"aktion": "ziel", "ziel": "werkstatt"})
        self.assertIn("waehle=werkstatt", r["Location"])
        self.assertContains(self.client.get(r["Location"]), self.wauftrag.nummer)
        self.client.post(url, {"aktion": "ziel", "ziel": "werkstatt", "auftrag": self.wauftrag.pk})
        self.assertEqual(self.an.zeilen.get(artikel=self.c).werkstattauftrag, self.wauftrag)
        # mehrere Treffer
        Artikel.objects.create(artikelnummer="ZK-4", bezeichnung="Zündkerze lang", herstellernummer="BKR6E", vk_netto=D("7"))
        Artikel.objects.create(artikelnummer="ZK-5", bezeichnung="Zündkerze kurz", herstellernummer="BKR6E", vk_netto=D("7"))
        r = self.client.post(url, {"aktion": "erfassen", "code": "BKR6E"})
        self.assertIn("mehrere=1", r["Location"])
        self.assertContains(self.client.get(r["Location"]), "Zündkerze lang")
        # unbekannt -> suchen -> zuordnen (gemerkt)
        r = self.client.post(url, {"aktion": "erfassen", "code": "4099999999999"})
        self.assertIn("unbekannt=1", r["Location"])
        self.assertContains(self.client.get(r["Location"].split("#")[0] + "&such=Bremsbelag"), "BB-2")
        self.client.post(url, {"aktion": "zuordnen", "code": "4099999999999", "artikel": self.b.pk, "menge": "1"})
        self.assertEqual(codes.finde("4099999999999"), [self.b])
        # Abschluss-Seite, Etiketten, Abschluss per Klick
        self.assertContains(self.client.get(reverse("einkauf:annahme_abschluss", args=[self.an.pk])), "Abgleich")
        self.assertContains(self.client.get(reverse("einkauf:annahme_etiketten", args=[self.an.pk])), "Abholregal")
        self.client.post(reverse("einkauf:annahme_abschluss", args=[self.an.pk]))
        self.an.refresh_from_db()
        self.assertEqual(self.an.status, Annahme.ABGESCHLOSSEN)

    def test_foto_mit_ki(self):
        from . import lieferschein as ls

        antwort = ls.LsDaten(ist_lieferschein=True, lieferant_name="Nordgrosso GmbH & Co. KG", lieferschein_nr="LS-900",
                             lieferschein_datum="2026-12-03",
                             positionen=[ls.LsZeile(artnr="NG-OF1", bezeichnung="Ölfilter", menge=3)])
        self.client.force_login(self.user)
        foto = SimpleUploadedFile("lieferschein.jpg", b"\xff\xd8\xff\xe0" + b"0" * 64, content_type="image/jpeg")
        with self.settings(MEDIA_ROOT=self.media), mock.patch("einkauf.lieferschein.ki.extrahiere", return_value=antwort):
            r = self.client.post(reverse("einkauf:annahmen"), {"foto": foto, "ki": "1"})
            a = Annahme.objects.latest("pk")
            self.assertRedirects(r, reverse("einkauf:annahme", args=[a.pk]), fetch_redirect_response=False)
            self.assertEqual((a.lieferant, a.lieferschein_nr, str(a.lieferschein_datum)), (self.l, "LS-900", "2026-12-03"))
            self.assertEqual(a.soll[0]["artikel"], self.a.pk)
            self.assertEqual(self.client.get(reverse("einkauf:annahme_foto", args=[a.pk])).status_code, 200)
        # von Hand ohne Foto
        self.client.post(reverse("einkauf:annahmen"), {"lieferant": self.l.pk, "lieferschein_nr": "H-1"})
        self.assertTrue(Annahme.objects.filter(lieferschein_nr="H-1", lieferant=self.l).exists())
