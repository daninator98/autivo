"""Tests: Preiskalkulation (cent-genau), Artikelformular in beide Richtungen, EK-Festhalten in Belegen, Rohertrag,
Auswertung und Kundenansicht (interne Zahlen serverseitig weggelassen, nie auf Ausdrucken)."""
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from belege import logik
from belege.auswertung import auswerten, summe
from belege.models import Beleg, Position
from kern.models import Benutzereinstellung, Firma, kundenansicht_aktiv
from kern.rollen import STEUERBERATER
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from . import kalkulation as k
from .forms import ArtikelForm
from .models import Artikel


class KalkulationTests(TestCase):
    def test_kennzahlen(self):
        z = k.kennzahlen(D("189.00"), D("289.00"), D("19"))
        self.assertEqual((z["ek_brutto"], z["vk_brutto"], z["rohertrag"]), (D("224.91"), D("343.91"), D("100.00")))
        self.assertEqual((z["marge"], z["aufschlag"]), (D("34.6"), D("52.9")))

    def test_richtungen_und_rundung(self):
        self.assertEqual(k.vk_aus_aufschlag("10", "40"), D("14.00"))
        self.assertEqual(k.vk_aus_marge("10", "20"), D("12.50"))
        self.assertEqual(k.netto("59,90", 19), D("50.34"))
        self.assertEqual(k.brutto(D("50.34"), 19), D("59.90"))
        self.assertEqual(k.brutto(D("0.10"), 19), D("0.12"))      # 0,119 -> kaufmännisch 0,12
        self.assertEqual(k.brutto(D("10.50"), 7), D("11.24"))     # 11,235 -> 11,24 (nicht 11,23 wie bei Float)
        self.assertEqual(k.d("1 234,5"), D("1234.5"))
        with self.assertRaises(ValueError):
            k.vk_aus_marge(10, 100)

    def test_ohne_ek_oder_vk(self):
        self.assertIsNone(k.aufschlag(0, 10))
        self.assertIsNone(k.marge(5, 0))

    def test_warnungen(self):
        self.assertIn("unter dem EK", k.warnung(10, 9, D("10")))
        self.assertIn("Mindestmarge", k.warnung(10, D("10.50"), D("10")))
        self.assertIsNone(k.warnung(10, 12, D("10")))
        Firma.objects.update_or_create(pk=1, defaults={"name": "Test", "mindestmarge_prozent": D("25")})
        self.assertIn("25,0 %".replace(",", "."), k.warnung(10, 12).replace(",", "."))


class ArtikelFormTests(TestCase):
    def setUp(self):
        self.a = Artikel.objects.create(artikelnummer="AN-1", bezeichnung="Anlasser", ek_netto=D("189.00"),
                                        vk_netto=D("289.00"))

    def daten(self, **aenderung):
        form = ArtikelForm(instance=self.a)
        d = {name: form.initial.get(name, getattr(self.a, name, "")) for name in form.fields if name != "bild"}
        d = {n: ("" if v is None else v) for n, v in d.items()}
        d["aktiv"] = "on"
        d["steuersatz"] = "19.00"
        d.update(aenderung)
        return d

    def speichern(self, intern=True, **aenderung):
        form = ArtikelForm(self.daten(**aenderung), instance=self.a, intern=intern)
        self.assertTrue(form.is_valid(), form.errors)
        return form.save()

    def test_unveraendert_speichern_aendert_keine_preise(self):
        a = self.speichern()
        self.assertEqual((a.ek_netto, a.vk_netto, a.steuersatz), (D("189.00"), D("289.00"), D("19.00")))

    def test_vk_brutto_eingeben(self):
        self.assertEqual(self.speichern(vk_brutto="299,00").vk_netto, D("251.26"))

    def test_ek_brutto_eingeben(self):
        self.assertEqual(self.speichern(ek_brutto="119,00").ek_netto, D("100.00"))

    def test_aufschlag_und_marge_eingeben(self):
        self.assertEqual(self.speichern(aufschlag="50").vk_netto, D("283.50"))
        self.assertEqual(self.speichern(marge="40").vk_netto, D("315.00"))

    def test_vk_netto_hat_vorrang(self):
        self.assertEqual(self.speichern(vk_netto="300", vk_brutto="1,00").vk_netto, D("300.00"))

    def test_kundenansicht_ohne_ek_felder_ek_bleibt(self):
        form = ArtikelForm(instance=self.a, intern=False)
        self.assertNotIn("ek_netto", form.fields)
        self.assertNotIn("marge", form.fields)
        self.assertNotIn("notiz", form.fields)
        a = self.speichern(intern=False, vk_netto="300")
        self.assertEqual((a.ek_netto, a.vk_netto), (D("189.00"), D("300.00")))


class BelegRohertragTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("t", password="x")
        self.kunde = Kunde.objects.create(name="Werkstatt Test")
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", ek_netto=D("4.00"),
                                             vk_netto=D("10.00"))
        self.batterie = Artikel.objects.create(artikelnummer="B1", bezeichnung="Batterie", ek_netto=D("60"),
                                               vk_netto=D("100.00"), pfand_netto=D("7.50"))
        buchen(self.filter, 50, Lagerbewegung.ZUGANG)
        buchen(self.batterie, 10, Lagerbewegung.ZUGANG)

    def rechnung(self, typ=Beleg.RECHNUNG, **kw):
        return Beleg.objects.create(typ=typ, kunde=self.kunde, erstellt_von=self.user, **kw)

    def test_ek_wird_beim_hinzufuegen_festgehalten(self):
        re = self.rechnung()
        p = logik.artikel_hinzufuegen(re, self.filter, D("3"))
        self.filter.ek_netto = D("9.00")
        self.filter.save()
        p.refresh_from_db()
        self.assertEqual((p.ek_netto, p.rohertrag), (D("4.00"), D("18.00")))

    def test_pfand_und_freie_position(self):
        re = self.rechnung()
        logik.artikel_hinzufuegen(re, self.batterie)
        pfand = re.positionen.get(ist_pfand=True)
        self.assertEqual(pfand.rohertrag, D("0"))
        logik.freie_position(re, "Arbeitslohn", D("1"), D("50"), D("19"), ek_netto=D("0"))
        logik.freie_position(re, "Unklar", D("1"), D("5"), D("19"))  # EK unbekannt
        r = re.rohertrag
        self.assertEqual((r["betrag"], r["ohne_ek"]), (D("90.00"), 1))
        self.assertEqual(r["marge"], D("60.0"))  # 90 / 150

    def test_auswertung_tag_monat_mit_gutschrift_und_alten_positionen(self):
        from django.utils import timezone

        tag = timezone.localdate()  # abschliessen setzt das Belegdatum auf heute
        re = self.rechnung(datum=tag)
        logik.artikel_hinzufuegen(re, self.filter, D("10"))          # Umsatz 100, Rohertrag 60
        alt = Position.objects.create(beleg=re, pos=9, bezeichnung="Altbestand", menge=D("1"),
                                      einzelpreis_netto=D("20"))     # wie vor der Kalkulation: EK leer
        logik.abschliessen(re, self.user)
        gu = self.rechnung(typ=Beleg.GUTSCHRIFT, datum=tag, vorgaenger=re, ware_zurueck=True)
        logik.artikel_hinzufuegen(gu, self.filter, D("1"))            # -10 Umsatz, -6 Rohertrag
        logik.abschliessen(gu, self.user)
        tage = auswerten(tag.replace(day=1), tag, "tag")
        self.assertEqual(len(tage), 1)
        z = tage[0]
        self.assertEqual((z["umsatz"], z["rohertrag"], z["ohne_ek"]), (D("110.00"), D("54.00"), 1))
        self.assertEqual(z["marge"], D("60.0"))
        self.assertIsNone(alt.ek_netto)
        monate = auswerten(date(tag.year, 1, 1), date(tag.year, 12, 31), "monat")
        self.assertEqual(summe(monate)["rohertrag"], D("54.00"))


class KundenansichtTests(TestCase):
    def setUp(self):
        from django.core.management import call_command

        call_command("einrichten", verbosity=0)
        self.chef = User.objects.create_user("chef", password="x", is_superuser=True, is_staff=True)
        self.a = Artikel.objects.create(artikelnummer="AN-1", bezeichnung="Anlasser", ek_netto=D("189.77"),
                                        vk_netto=D("289.00"), notiz="Geheimer Händlerhinweis")
        self.client.force_login(self.chef)

    def umschalten(self, weiter="/artikel/"):
        return self.client.post(reverse("kundenansicht"), {"weiter": weiter})

    def test_umschalten_bleibt_gespeichert(self):
        self.assertRedirects(self.umschalten(), "/artikel/", fetch_redirect_response=False)
        self.assertTrue(kundenansicht_aktiv(self.chef))
        self.client.logout()
        self.client.force_login(self.chef)
        self.assertContains(self.client.get(reverse("artikel:liste")), "Kundenansicht aktiv")
        self.umschalten()
        self.assertFalse(Benutzereinstellung.fuer(self.chef).kundenansicht)

    def test_fremde_weiterleitung_wird_ignoriert(self):
        self.assertRedirects(self.umschalten("https://boese.example/"), "/", fetch_redirect_response=False)

    def test_interne_werte_stehen_nicht_im_html(self):
        seiten = [reverse("artikel:liste"), reverse("artikel:detail", args=[self.a.pk]),
                  reverse("artikel:bearbeiten", args=[self.a.pk]), reverse("suche") + "?q=Anlasser"]
        for url in seiten:
            with self.subTest(url=url, modus="intern"):
                self.assertContains(self.client.get(url), "189,77")
        self.umschalten()
        for url in seiten:
            with self.subTest(url=url, modus="kunde"):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200)
                html = r.content.decode()
                for verraeter in ("189,77", "189.77", "Rohertrag", "Marge", "Aufschlag", "EK netto", "Geheimer Händlerhinweis"):
                    self.assertNotIn(verraeter, html)
                self.assertIn("289,00", html)  # VK bleibt sichtbar

    def test_beleg_intern_mit_rohertrag_ausdruck_nie(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, erstellt_von=self.chef)
        logik.artikel_hinzufuegen(re, self.a)
        self.assertIn("rohertrag", self.client.get(reverse("belege:platz_daten", args=[re.pk])).json()["summen"])
        druck = self.client.get(reverse("belege:druck", args=[re.pk])).content.decode()
        for verraeter in ("189,77", "Rohertrag", "Marge", "EK netto"):
            self.assertNotIn(verraeter, druck)
        self.umschalten()
        detail = self.client.get(reverse("belege:detail", args=[re.pk])).content.decode()
        self.assertNotIn("Rohertrag", detail)
        self.assertNotIn("189,77", detail)

    def test_auswertung_in_kundenansicht_leer(self):
        self.assertContains(self.client.get(reverse("belege:auswertung")), "Je Tag")
        self.umschalten()
        r = self.client.get(reverse("belege:auswertung"))
        self.assertNotContains(r, "Je Tag")
        self.assertContains(r, "in der Kundenansicht ausgeblendet")

    def test_steuerberater_darf_umschalten(self):
        sb = User.objects.create_user("sb", password="x")
        sb.groups.add(Group.objects.get(name=STEUERBERATER))
        self.client.force_login(sb)
        self.client.post(reverse("kundenansicht"), {"weiter": "/"})
        self.assertTrue(kundenansicht_aktiv(sb))
