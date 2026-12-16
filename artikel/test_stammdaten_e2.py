"""E2c: Sets/Stücklisten, Ersatz & Zubehör, Bestell-/Preiseinheit, Verkaufstext, Umweltbeitrag, Altteilsteuer."""
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from belege import logik
from belege.models import Beleg, Position
from einkauf import logik as einkauf_logik
from kern.models import Firma
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from .models import Artikel, Artikelbezug, Setbestandteil


class SetTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.user = User.objects.create_user("t")
        self.kunde = Kunde.objects.create(name="Werkstatt")
        self.scheibe = Artikel.objects.create(artikelnummer="S1", bezeichnung="Bremsscheibe", ek_netto=D("20"), vk_netto=D("40"))
        self.belag = Artikel.objects.create(artikelnummer="B1", bezeichnung="Bremsbelag", ek_netto=D("15"), vk_netto=D("30"))
        self.set = Artikel.objects.create(artikelnummer="SET1", bezeichnung="Bremsen-Set vorn", vk_netto=D("99"),
                                          verkaufstext="Komplett für eine Achse.")
        Setbestandteil.objects.create(set=self.set, bestandteil=self.scheibe, menge=D("2"))
        Setbestandteil.objects.create(set=self.set, bestandteil=self.belag, menge=D("1"))
        buchen(self.scheibe, D("5"), Lagerbewegung.ZUGANG)
        buchen(self.belag, D("4"), Lagerbewegung.ZUGANG)

    def test_set_bestand_aus_bestandteilen(self):
        self.assertEqual(Artikel.objects.get(pk=self.set.pk).bestand, D("2"))   # 5 Scheiben // 2
        self.assertEqual(Artikel.objects.get(pk=self.set.pk).set_ek, D("55"))

    def test_verkauf_bucht_bestandteile(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        pos = logik.artikel_hinzufuegen(re, self.set, D("1"))
        self.assertEqual(pos.ek_netto, D("55"))                                    # EK aus den Bestandteilen
        self.assertIn("Komplett für eine Achse.", pos.langtext)
        self.assertIn("2× Bremsscheibe", pos.langtext)
        logik.abschliessen(re, self.user)
        self.assertEqual(Artikel.objects.get(pk=self.scheibe.pk).bestand, D("3"))
        self.assertEqual(Artikel.objects.get(pk=self.belag.pk).bestand, D("3"))
        self.assertFalse(self.set.lagerbewegungen.exists())
        r = self.client
        r.force_login(User.objects.create_superuser("chef"))
        self.assertContains(r.get(reverse("belege:druck", args=[re.pk])), "2× Bremsscheibe")

    def test_einkauf_bestellt_bestandteile_und_rundet_auf_vpe(self):
        self.belag.mindestbestand, self.belag.bestelleinheit = D("10"), D("4")
        self.belag.save()
        self.set.mindestbestand = D("5")
        self.set.save()
        vorschlag = {v["artikel"].artikelnummer: v["menge"] for v in einkauf_logik.bestellvorschlag()}
        self.assertEqual(vorschlag, {"B1": D("8")})                                # 6 fehlen → 2 VPE à 4; Set nie
        au = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=self.kunde)
        logik.artikel_hinzufuegen(au, self.set, D("3"))
        fehl = {f["artikel"].artikelnummer: f["menge"] for f in einkauf_logik.fehlmengen_fuer_auftrag(au)}
        self.assertEqual(fehl, {"S1": D("1")})                                     # 6 Scheiben nötig, 5 da

    def test_stueckliste_pflegen(self):
        self.client.force_login(User.objects.create_superuser("chef"))
        url = reverse("artikel:bestandteil", args=[self.set.pk])
        r = self.client.post(url, {"code": "SET1", "menge": "1"}, follow=True)
        self.assertContains(r, "nicht sich selbst")
        neu = Artikel.objects.create(artikelnummer="SET2", bezeichnung="Großes Set")
        r = self.client.post(reverse("artikel:bestandteil", args=[neu.pk]), {"code": "SET1", "menge": "1"}, follow=True)
        self.assertContains(r, "anderes Set")
        r = self.client.post(reverse("artikel:bestandteil", args=[self.scheibe.pk]), {"code": "B1"}, follow=True)
        self.assertContains(r, "selbst Bestandteil")
        self.client.post(url, {"code": "B1", "menge": "2"})
        self.assertEqual(self.set.bestandteile.get(bestandteil=self.belag).menge, D("2"))
        r = self.client.get(reverse("artikel:detail", args=[self.set.pk]))
        self.assertContains(r, "Set – aus den Bestandteilen")
        t = self.set.bestandteile.get(bestandteil=self.belag)
        self.client.post(url, {"loeschen": t.pk})
        self.assertEqual(self.set.bestandteile.count(), 1)

    def test_artikel_mit_eigenem_bestand_wird_kein_set(self):
        self.client.force_login(User.objects.create_superuser("chef"))
        einzel = Artikel.objects.create(artikelnummer="E1", bezeichnung="Einzel")
        buchen(einzel, D("1"), Lagerbewegung.ZUGANG)
        r = self.client.post(reverse("artikel:bestandteil", args=[einzel.pk]), {"code": "S1"}, follow=True)
        self.assertContains(r, "eigenen Lagerbestand")
        self.assertFalse(einzel.bestandteile.exists())


class ZusatzpositionenTest(TestCase):
    def setUp(self):
        f = Firma.laden()
        f.altteilwert_prozent = D("10")
        f.save()
        self.user = User.objects.create_user("t")
        self.kunde = Kunde.objects.create(name="Werkstatt")
        self.oel = Artikel.objects.create(artikelnummer="OEL5", bezeichnung="Motoröl 5 l", vk_netto=D("40"),
                                          ek_netto=D("20"), umweltbeitrag_netto=D("0.50"))
        self.lima = Artikel.objects.create(artikelnummer="LIMA", bezeichnung="Lichtmaschine AT", vk_netto=D("200"),
                                           ek_netto=D("120"), austauschteil=True, pfand_netto=D("50"))
        buchen(self.oel, D("10"), Lagerbewegung.ZUGANG)
        buchen(self.lima, D("2"), Lagerbewegung.ZUGANG)

    def test_umweltbeitrag(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        pos = logik.artikel_hinzufuegen(re, self.oel, D("2"))
        u = pos.pfandpositionen.get()
        self.assertEqual((u.zusatz, u.menge, u.gesamt_netto, u.rohertrag), (Position.UMWELT, D("2"), D("1.00"), D("0")))

    def test_altteilsteuer_nur_steuer_auf_altteilwert(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        pos = logik.artikel_hinzufuegen(re, self.lima, D("1"))
        arten = {p.zusatz: p for p in pos.pfandpositionen.all()}
        self.assertEqual(set(arten), {Position.PFAND, Position.ALTTEIL, Position.ALTTEIL_RUECK})
        self.assertEqual((arten["altteil"].einzelpreis_netto, arten["altteil"].steuersatz), (D("20"), D("19")))
        self.assertEqual((arten["altteil_rueck"].einzelpreis_netto, arten["altteil_rueck"].steuersatz), (D("-20"), D("0")))
        s = re.berechne_summen()
        self.assertEqual(s["netto"], D("250"))                       # 200 + 50 Pfand + 20 − 20
        self.assertEqual(s["steuer"], D("51.30"))                   # 19 % auf 200 + 50 + 20 Altteilwert
        self.assertEqual(re.rohertrag["betrag"], D("80"))            # Zusatzpositionen ohne Rohertrag

    def test_altteilwert_folgt_menge_und_rabatt(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        pos = logik.artikel_hinzufuegen(re, self.lima, D("1"))
        pos.menge, pos.rabatt_prozent = D("2"), D("10")
        pos.save()
        logik.pfand_mitziehen(pos)
        alt = pos.pfandpositionen.get(zusatz=Position.ALTTEIL)
        self.assertEqual((alt.menge, alt.einzelpreis_netto), (D("2"), D("18.00")))
        self.assertEqual(pos.pfandpositionen.get(zusatz=Position.ALTTEIL_RUECK).einzelpreis_netto, D("-18.00"))
        logik.abschliessen(re, self.user)
        self.assertEqual(Artikel.objects.get(pk=self.lima.pk).bestand, D("0"))   # nur die Hauptposition bucht

    def test_weiterfuehren_nimmt_zusatz_mit(self):
        an = Beleg.objects.create(typ=Beleg.ANGEBOT, kunde=self.kunde)
        logik.artikel_hinzufuegen(an, self.oel, D("1"))
        an = logik.abschliessen(an, self.user)
        au = logik.weiterfuehren(an, Beleg.AUFTRAG, self.user)
        self.assertEqual(sorted(au.positionen.values_list("zusatz", flat=True)), ["", "umwelt"])
        self.assertTrue(au.positionen.get(zusatz="umwelt").bezug_id)

    def test_editor_zeigt_art_der_zusatzposition(self):
        self.client.force_login(User.objects.create_superuser("chef"))
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        logik.artikel_hinzufuegen(re, self.oel, D("1"))
        j = self.client.get(reverse("belege:platz_daten", args=[re.pk])).json()
        self.assertIn("Umweltbeitrag", [z["art"] for z in j["zeilen"]])


class BezuegeUndTexteTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.client.force_login(User.objects.create_superuser("chef"))
        self.kunde = Kunde.objects.create(name="Werkstatt")
        self.scheibe = Artikel.objects.create(artikelnummer="S1", bezeichnung="Bremsscheibe", vk_netto=D("40"))
        self.schrauben = Artikel.objects.create(artikelnummer="SCHR", bezeichnung="Radschrauben-Satz", vk_netto=D("8"),
                                                preiseinheit=100)
        self.neu = Artikel.objects.create(artikelnummer="S1N", bezeichnung="Bremsscheibe Nachfolger", vk_netto=D("42"))
        buchen(self.scheibe, D("1"), Lagerbewegung.ZUGANG)

    def test_zubehoer_beidseitig_und_dazu_passt(self):
        self.client.post(reverse("artikel:bezug", args=[self.scheibe.pk]),
                         {"art": "zubehoer", "code": "SCHR", "hinweis": "immer mit tauschen", "beidseitig": "1"})
        self.assertTrue(Artikelbezug.objects.filter(artikel=self.schrauben, ziel=self.scheibe).exists())
        Artikelbezug.objects.create(artikel=self.scheibe, ziel=self.neu, art=Artikelbezug.ERSATZ)
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        logik.artikel_hinzufuegen(re, self.scheibe, D("1"))
        def vorschlaege():
            return {z["bezeichnung"]: z for z in self.client.get(reverse("belege:platz_daten", args=[re.pk])).json()["dazu_passt"]}
        v = vorschlaege()
        self.assertIn("Radschrauben-Satz", v)
        self.assertEqual((v["Radschrauben-Satz"]["hinweis"], v["Radschrauben-Satz"]["ersatz"]), ("immer mit tauschen", False))
        self.assertNotIn("Bremsscheibe Nachfolger", v)                    # Ersatz nur, wenn Bestand fehlt
        buchen(self.scheibe, D("-1"), Lagerbewegung.KORREKTUR)
        self.assertTrue(vorschlaege()["Bremsscheibe Nachfolger"]["ersatz"])
        logik.artikel_hinzufuegen(re, self.schrauben, D("1"))
        self.assertNotIn("Radschrauben-Satz", vorschlaege())             # schon im Beleg
        logik.abschliessen(re, User.objects.get(username="chef"))
        self.assertEqual(self.client.get(reverse("belege:platz_daten", args=[re.pk])).json()["dazu_passt"], [])
        r = self.client.get(reverse("artikel:detail", args=[self.neu.pk]))
        self.assertContains(r, "Ersatz für")

    def test_preiseinheit_anzeige(self):
        r = self.client.get(reverse("artikel:detail", args=[self.schrauben.pk]))
        self.assertContains(r, "952,00")                                   # 8 × 1,19 × 100
        self.assertContains(r, "je 100 Stk")

    def test_verkaufstext_per_ki_nur_nach_bestaetigung(self):
        from .ki_texte import Verkaufstext

        url = reverse("artikel:verkaufstext", args=[self.scheibe.pk])
        with mock.patch("artikel.ki_texte.ki.extrahiere", return_value=Verkaufstext(text="Innenbelüftet, Ø 288 mm.")):
            r = self.client.post(url, {"aktion": "ki"}, follow=True)
        self.assertContains(r, "Innenbelüftet")
        self.scheibe.refresh_from_db()
        self.assertEqual(self.scheibe.verkaufstext, "")                       # noch nicht übernommen
        self.client.post(url, {"aktion": "speichern", "text": "Innenbelüftet, Ø 288 mm."})
        self.scheibe.refresh_from_db()
        self.assertEqual(self.scheibe.verkaufstext, "Innenbelüftet, Ø 288 mm.")
        re = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.kunde)
        self.assertEqual(logik.artikel_hinzufuegen(re, self.scheibe).langtext, "Innenbelüftet, Ø 288 mm.")

    def test_formular_ohne_neue_felder_nutzt_standard(self):
        r = self.client.post(reverse("artikel:neu"), {"artikelnummer": "X1", "bezeichnung": "X", "einheit": "Stk",
                                                      "steuersatz": "19.00", "ek_netto": "1", "vk_netto": "2",
                                                      "pfand_netto": "0", "mindestbestand": "0", "aktiv": "on"})
        self.assertEqual(r.status_code, 302)
        a = Artikel.objects.get(artikelnummer="X1")
        self.assertEqual((a.bestelleinheit, a.preiseinheit, a.umweltbeitrag_netto), (D("1"), 1, D("0")))
