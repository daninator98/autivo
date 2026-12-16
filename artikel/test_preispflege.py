"""E2b: Kalkulation & Preispflege – Rundung, Staffel, Bezugskosten/Teuerung, Durchschnitts-EK, Preis-Historie,
geplante Preise, KI-Marktpreise (Mock) und die Seiten dazu."""
from datetime import timedelta
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from einkauf import logik as einkauf_logik
from einkauf.models import Bestellposition, Bestellung, Lieferant, Lieferantenartikel
from kern.models import Firma
from lager.models import Lagerbewegung, buchen

from . import kalkulation as k
from .ki_preis import Angebot, Marktpreise
from .models import Artikel, Kalkulationsstufe, Marktpreis, Preisaenderung
from .preispflege import (
    aufschlag_fuer,
    bezugspreis,
    durchschnitts_ek,
    geplante_anwenden,
    preis_aendern,
    preis_runden,
    rundungsstufen,
    vk_vorschlag,
)

RUNDUNG = "10: 0,50: 0,01\n100: 1: 0,10\n100000: 5: 0,10"


class PreisrundungTest(TestCase):
    def test_stufen_lesen_und_fehlerhafte_zeilen_ignorieren(self):
        stufen = rundungsstufen(RUNDUNG + "\nquatsch\n5: 0: 0")
        self.assertEqual(stufen, [(D("10"), D("0.50"), D("0.01")), (D("100"), D("1"), D("0.10")),
                                  (D("100000"), D("5"), D("0.10"))])

    def test_aufrunden_auf_schoene_endung(self):
        stufen = rundungsstufen(RUNDUNG)
        for netto, brutto in ((D("3.50"), D("4.49")), (D("10.50"), D("12.90")), (D("105"), D("129.90"))):
            n = preis_runden(netto, D("19"), stufen)
            self.assertEqual(k.brutto(n, D("19")), brutto)
            self.assertGreaterEqual(n, netto)  # nie unter den Rohpreis

    def test_ohne_regeln_unveraendert(self):
        self.assertEqual(preis_runden(D("17.33"), D("19"), []), D("17.33"))


class KalkulationTest(TestCase):
    def setUp(self):
        f = Firma.laden()
        f.standard_aufschlag_prozent = D("50")
        f.save()
        Kalkulationsstufe.objects.create(art=Kalkulationsstufe.EK_BETRAG, bis_wert=D("5"), aufschlag_prozent=D("120"))
        Kalkulationsstufe.objects.create(art=Kalkulationsstufe.EK_BETRAG, bis_wert=D("50"), aufschlag_prozent=D("60"))
        Kalkulationsstufe.objects.create(art=Kalkulationsstufe.EK_BETRAG, bis_wert=D("100"), aufschlag_prozent=D("40"),
                                         warengruppe="Bremse")
        Kalkulationsstufe.objects.create(art=Kalkulationsstufe.EK_RABATT, bis_wert=D("30"), aufschlag_prozent=D("45"))

    def test_staffel_nach_ek_betrag_warengruppe_zuerst(self):
        filter_ = Artikel(artikelnummer="F", bezeichnung="Filter", warengruppe="Filter", ek_netto=D("4"))
        bremse = Artikel(artikelnummer="B", bezeichnung="Bremse", warengruppe="bremse", ek_netto=D("20"))
        self.assertEqual(aufschlag_fuer(filter_, D("4"))[0], D("120"))
        self.assertEqual(aufschlag_fuer(filter_, D("20"))[0], D("60"))
        self.assertEqual(aufschlag_fuer(bremse, D("20"))[0], D("40"))
        self.assertEqual(aufschlag_fuer(filter_, D("500")), (D("50"), "Standard-Aufschlag"))

    def test_staffel_nach_ek_rabatt_auf_listenpreis(self):
        a = Artikel(artikelnummer="L", bezeichnung="Lichtmaschine", ek_netto=D("80"), uvp_netto=D("100"))
        self.assertEqual(aufschlag_fuer(a, D("80"))[0], D("45"))       # 20 % Rabatt <= 30
        self.assertEqual(aufschlag_fuer(a, D("60"))[0], D("50"))       # 40 % Rabatt: keine Rabatt-Stufe, EK 60 > 50 → Standard

    def test_bezugskosten_und_teuerung(self):
        Kalkulationsstufe.objects.all().delete()
        l = Lieferant.objects.create(name="Fern", bezugskosten_prozent=D("10"), teuerung_prozent=D("5"))
        self.assertEqual(bezugspreis(D("10"), l), D("11.00"))
        self.assertEqual(bezugspreis(D("10")), D("10.00"))
        a = Artikel(artikelnummer="X", bezeichnung="X", ek_netto=D("10"))
        v = vk_vorschlag(a, D("10"), l)
        self.assertEqual((v["bezugspreis"], v["aufschlag"], v["vk_netto"]), (D("11.00"), D("50"), D("17.33")))  # 11×1,5×1,05

    def test_vorschlag_mit_rundung(self):
        f = Firma.laden()
        f.preisrundung = RUNDUNG
        f.save()
        a = Artikel(artikelnummer="F", bezeichnung="Filter", ek_netto=D("4"))
        v = vk_vorschlag(a)                      # 4 × 2,2 = 8,80 netto → 10,47 brutto → 10,90
        self.assertEqual(v["vk_roh"], D("8.80"))
        self.assertEqual(v["vk_brutto"], D("10.90"))

    def test_neuer_artikel_aus_lieferantenangebot_mit_staffel(self):
        l = Lieferant.objects.create(name="Nord", bezugskosten_prozent=D("10"))
        la = Lieferantenartikel.objects.create(lieferant=l, lieferanten_artnr="N1", bezeichnung="Zündkerze",
                                               hersteller="NGK", herstellernummer="BKR6E", ek_netto=D("4"))
        a = einkauf_logik.artikel_aus_angebot(la)
        self.assertEqual(a.ek_netto, D("4.40"))      # inkl. Bezugskosten
        self.assertEqual(a.vk_netto, D("9.68"))      # 4,40 × 2,2 (Stufe bis 5 € EK)


class PreisHistorieTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.user = User.objects.create_user("buero")
        self.a = Artikel.objects.create(artikelnummer="A1", bezeichnung="Bremsscheibe", ek_netto=D("10"), vk_netto=D("20"))

    def test_aenderung_landet_in_historie(self):
        self.assertFalse(self.a.preisaenderungen.exists())        # Anlage ist keine Änderung
        self.a.bezeichnung = "Bremsscheibe vorn"
        self.a.save()
        self.assertFalse(self.a.preisaenderungen.exists())        # nur Preise zählen
        self.a.vk_netto = D("22")
        self.a.save()
        p = self.a.preisaenderungen.get()
        self.assertEqual((p.vk_alt, p.vk_neu, p.ek_alt, p.quelle), (D("20"), D("22"), D("10"), "hand"))
        self.assertFalse(p.geplant)

    def test_sofort_und_geplant(self):
        p = preis_aendern(self.a, vk=D("25"), quelle="kalkulation", benutzer=self.user, notiz="neu kalkuliert")
        self.assertEqual((p.quelle, p.benutzer, p.notiz, p.vk_neu), ("kalkulation", self.user, "neu kalkuliert", D("25")))
        morgen = timezone.localdate() + timedelta(days=1)
        g = preis_aendern(self.a, vk=D("30"), gueltig_ab=morgen, benutzer=self.user)
        self.assertTrue(g.geplant)
        self.a.refresh_from_db()
        self.assertEqual(self.a.vk_netto, D("25"))                 # noch nicht angewendet
        self.assertEqual(geplante_anwenden(), 0)                   # heute nicht fällig
        self.assertEqual(geplante_anwenden(morgen), 1)
        self.a.refresh_from_db()
        g.refresh_from_db()
        self.assertEqual(self.a.vk_netto, D("30"))
        self.assertEqual((g.angewendet_am, g.vk_alt), (timezone.localdate(), D("25")))
        self.assertEqual(self.a.preisaenderungen.count(), 2)       # kein doppelter Eintrag
        self.assertEqual(geplante_anwenden(morgen), 0)             # idempotent

    def test_befehl_preise_anwenden(self):
        Preisaenderung.objects.create(artikel=self.a, ek_alt=D("10"), ek_neu=D("11"), vk_alt=D("20"), vk_neu=None,
                                      quelle="geplant", gueltig_ab=timezone.localdate())
        call_command("preise_anwenden", stdout=mock.MagicMock())
        self.a.refresh_from_db()
        self.assertEqual((self.a.ek_netto, self.a.vk_netto), (D("11"), D("20")))

    def test_durchschnitts_ek(self):
        self.assertEqual(durchschnitts_ek(self.a, D("5"), D("20")), D("20"))  # kein Bestand → neuer EK
        buchen(self.a, D("10"), Lagerbewegung.ZUGANG, "Anfang")
        self.assertEqual(durchschnitts_ek(self.a, D("10"), D("20")), D("15.00"))

    def test_wareneingang_mit_durchschnitt_und_bezugskosten(self):
        f = Firma.laden()
        f.ek_methode = "durchschnitt"
        f.save()
        buchen(self.a, D("10"), Lagerbewegung.ZUGANG, "Anfang")
        l = Lieferant.objects.create(name="Nord", bezugskosten_prozent=D("10"))
        b = Bestellung.objects.create(lieferant=l, status=Bestellung.BESTELLT)
        pos = Bestellposition.objects.create(bestellung=b, artikel=self.a, bezeichnung="Bremsscheibe", menge=D("10"),
                                             ek_netto=D("20"))
        einkauf_logik.wareneingang(b, {pos.pk: D("10")}, "LS-1", True, self.user)
        self.a.refresh_from_db()
        self.assertEqual(self.a.ek_netto, D("16.00"))             # (10×10 + 10×22) / 20
        self.assertEqual(self.a.preisaenderungen.get().quelle, "wareneingang")


class PreisSeitenTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.a = Artikel.objects.create(artikelnummer="A1", bezeichnung="Bremsscheibe", ek_netto=D("10"), vk_netto=D("20"))

    def test_detail_zeigt_kalkulation(self):
        r = self.client.get(reverse("artikel:detail", args=[self.a.pk]))
        self.assertContains(r, 'id="preise"')
        self.assertContains(r, "Standard-Aufschlag")

    def test_preis_setzen_brutto_und_geplant(self):
        url = reverse("artikel:preis_setzen", args=[self.a.pk])
        self.client.post(url, {"vk_brutto": "29,75", "quelle": "kalkulation"})
        self.a.refresh_from_db()
        self.assertEqual(self.a.vk_netto, D("25.00"))
        self.assertEqual(self.a.preisaenderungen.get().quelle, "kalkulation")
        ab = (timezone.localdate() + timedelta(days=7)).isoformat()
        self.client.post(url, {"vk_netto": "27", "gueltig_ab": ab})
        g = self.a.preisaenderungen.get(angewendet_am__isnull=True)
        r = self.client.get(reverse("artikel:detail", args=[self.a.pk]))
        self.assertContains(r, reverse("artikel:preis_geplant_loeschen", args=[g.pk]))
        self.client.post(reverse("artikel:preis_geplant_loeschen", args=[g.pk]))
        self.assertFalse(Preisaenderung.objects.filter(pk=g.pk).exists())

    def test_preis_setzen_ungueltig(self):
        r = self.client.post(reverse("artikel:preis_setzen", args=[self.a.pk]), {"vk_netto": "abc"}, follow=True)
        self.assertContains(r, "gültige Preise")
        self.a.refresh_from_db()
        self.assertEqual(self.a.vk_netto, D("20"))

    def test_marktpreise_per_ki_nur_vorschlag(self):
        erg = Marktpreise(gefunden=True, vorschlag_brutto="27.90", begruendung="Mitte des Marktes.", angebote=[
            Angebot(anbieter="Shop A", preis_brutto="24.99", url="https://a.example/x", hinweis=""),
            Angebot(anbieter="Shop B", preis_brutto="ungültig", url="", hinweis=""),
            Angebot(anbieter="Shop C", preis_brutto="31.50", url="javascript:alert(1)", hinweis="zzgl. Versand")])
        with mock.patch("artikel.ki_preis.ki.extrahiere", return_value=erg) as m:
            r = self.client.post(reverse("artikel:marktpreise", args=[self.a.pk]), follow=True)
        self.assertEqual(m.call_args.args[0], Marktpreise)
        self.assertEqual(list(self.a.marktpreise.order_by("preis_brutto").values_list("anbieter", "url")),
                         [("Shop A", "https://a.example/x"), ("Shop C", "")])
        self.assertContains(r, "Mitte des Marktes.")
        self.assertEqual(self.client.session[f"preisvorschlag_{self.a.pk}"]["brutto"], "27.90")
        self.a.refresh_from_db()
        self.assertEqual(self.a.vk_netto, D("20"))                 # nichts automatisch übernommen

    def test_kalkulationsseite(self):
        r = self.client.post(reverse("artikel:kalkulation"), {
            "stufe-TOTAL_FORMS": "1", "stufe-INITIAL_FORMS": "0",
            "stufe-0-warengruppe": "", "stufe-0-art": "ek_betrag", "stufe-0-bis_wert": "50", "stufe-0-aufschlag_prozent": "80"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Kalkulationsstufe.objects.get().aufschlag_prozent, D("80"))
        r = self.client.get(reverse("artikel:kalkulation"), {"artikel": "A1"})
        self.assertContains(r, "Bremsscheibe")
        self.assertContains(r, "18,00")                            # 10 × 1,8

    def test_kundenansicht_und_rechte(self):
        theke_user = User.objects.create_user("theke")
        self.client.force_login(theke_user)
        self.assertNotEqual(self.client.get(reverse("artikel:kalkulation")).status_code, 200)
        self.assertNotEqual(self.client.post(reverse("artikel:preis_setzen", args=[self.a.pk]), {"vk_netto": "1"}).status_code, 200)
        self.a.refresh_from_db()
        self.assertEqual(self.a.vk_netto, D("20"))
        self.assertFalse(Marktpreis.objects.exists())
