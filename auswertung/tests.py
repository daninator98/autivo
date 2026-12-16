"""E4: Lagerwert, Lageranalyse, Zählliste, Verdichtung, Einkaufskonditionen, Provision, Bonus, Listen."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from artikel.models import Artikel, Preisaenderung
from belege import logik
from belege.models import Beleg, NeinVerkauf, Position
from einkauf.models import Bestellposition, Bestellung, Lieferant, Lieferantenartikel, Wareneingang, WareneingangPosition
from kern.models import Firma
from kern.rollen import BUERO, STEUERBERATER, THEKE
from kunden.models import Bonusstaffel, Kunde, Kundengruppe, Vertreter
from lager.models import Lagerbewegung, buchen

from . import bonus, einkauf, lager, verdichtung


class Basis(TestCase):
    def setUp(self):
        Firma.laden()
        self.user = User.objects.create_superuser("chef")
        self.client.force_login(self.user)
        self.filter_ = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", warengruppe="Filter",
                                              hersteller="Mann", ek_netto=D("4"), vk_netto=D("10"))
        self.belag = Artikel.objects.create(artikelnummer="B1", bezeichnung="Belag", warengruppe="Bremse",
                                            hersteller="ATE", ek_netto=D("20"), vk_netto=D("40"))
        self.gruppe = Kundengruppe.objects.create(name="Werkstätten", rabatt_prozent=D("10"))
        self.meier = Kunde.objects.create(name="Meier", kundengruppe=self.gruppe)
        self.huber = Kunde.objects.create(name="Huber")

    def rechnung(self, kunde, *zeilen, typ=Beleg.RECHNUNG):
        b = Beleg.objects.create(typ=typ, kunde=kunde, erstellt_von=self.user)
        for i, (artikel, menge, preis) in enumerate(zeilen, start=1):
            Position.objects.create(beleg=b, pos=i, artikel=artikel, artikelnummer=artikel.artikelnummer,
                                    bezeichnung=artikel.bezeichnung, menge=D(menge), einzelpreis_netto=D(preis),
                                    ek_netto=artikel.ek_netto, steuersatz=artikel.steuersatz)
        return logik.abschliessen(b, self.user)


class LagerTest(Basis):
    def test_lagerwert_stichtag_mit_preishistorie(self):
        buchen(self.filter_, D("10"), Lagerbewegung.ZUGANG, "Start")
        bewegung = buchen(self.belag, D("2"), Lagerbewegung.ZUGANG, "Start")
        Lagerbewegung.objects.filter(pk=bewegung.pk).update(zeit=timezone.now() - timedelta(days=10))
        buchen(self.belag, D("-3"), Lagerbewegung.KORREKTUR, "zu viel")              # heute negativ
        heute = timezone.localdate()
        Preisaenderung.objects.create(artikel=self.belag, ek_alt=D("18"), ek_neu=D("20"), gueltig_ab=heute - timedelta(days=2),
                                      angewendet_am=heute - timedelta(days=2))
        zeilen, gruppen, summe = lager.lagerwert(heute - timedelta(days=5))
        self.assertEqual([(z["artikel"].pk, z["ek"], z["wert"]) for z in zeilen], [(self.belag.pk, D("18"), D("36.00"))])
        zeilen, _, summe = lager.lagerwert(heute)
        self.assertEqual(summe, D("40.00"))                                          # Filter 10 × 4, Belag −1 → 0
        self.assertTrue(next(z for z in zeilen if z["artikel"].pk == self.belag.pk)["negativ"])
        r = self.client.get(reverse("auswertung:lagerwert"), {"format": "csv"})
        self.assertIn("F1;Ölfilter;Filter;10,00;4,00;40,00", r.content.decode("utf-8-sig"))
        self.assertContains(self.client.get(reverse("auswertung:lagerwert"), {"druck": "1"}), "Lagerwert zum")

    def test_analyse_ladenhueter_und_abc(self):
        alt = buchen(self.belag, D("4"), Lagerbewegung.ZUGANG, "alt")
        Lagerbewegung.objects.filter(pk=alt.pk).update(zeit=timezone.now() - timedelta(days=300))
        buchen(self.filter_, D("10"), Lagerbewegung.ZUGANG, "neu")
        self.rechnung(self.huber, (self.filter_, "6", "10"))
        z = {x["artikel"].pk: x for x in lager.analyse(365, 180)}
        self.assertTrue(z[self.belag.pk]["ladenhueter"])
        self.assertFalse(z[self.filter_.pk]["ladenhueter"])
        self.assertEqual((z[self.filter_.pk]["absatz"], z[self.filter_.pk]["abc"], z[self.belag.pk]["abc"]), (D("6"), "A", "–"))
        self.assertEqual(z[self.filter_.pk]["umschlag"], D("1.5"))                  # 6 verkauft / 4 Bestand
        r = self.client.get(reverse("auswertung:lageranalyse"))
        self.assertContains(r, "Belag")
        self.assertNotContains(r, "Ölfilter")

    def test_zaehlliste(self):
        buchen(self.filter_, D("3"), Lagerbewegung.ZUGANG, "x")
        r = self.client.get(reverse("auswertung:zaehlliste"), {"druck": "1", "soll": "1"})
        self.assertContains(r, "Inventur-Zählliste")
        self.assertContains(r, "Ölfilter")
        self.assertContains(r, "3,00")
        self.assertNotContains(self.client.get(reverse("auswertung:zaehlliste"), {"druck": "1"}), "3,00")   # blind


class VerdichtungTest(Basis):
    def test_nach_kunde_warengruppe_mit_gutschrift(self):
        self.rechnung(self.meier, (self.filter_, "2", "10"), (self.belag, "1", "40"))
        self.rechnung(self.huber, (self.belag, "1", "40"))
        gs = Beleg.objects.create(typ=Beleg.GUTSCHRIFT, kunde=self.huber, erstellt_von=self.user, ware_zurueck=True)
        Position.objects.create(beleg=gs, artikel=self.belag, bezeichnung="Belag", menge=D("1"), einzelpreis_netto=D("40"),
                                ek_netto=D("20"))
        logik.abschliessen(gs, self.user)
        zeilen, summe = verdichtung.verdichten(timezone.localdate(), timezone.localdate(), "kunde")
        werte = {z["name"]: (z["umsatz"], z["rohertrag"]) for z in zeilen}
        self.assertEqual(werte[str(self.meier)], (D("60.00"), D("32.00")))
        self.assertEqual(werte[str(self.huber)], (D("0.00"), D("0.00")))
        self.assertEqual(summe["umsatz"], D("60.00"))
        zeilen, _ = verdichtung.verdichten(timezone.localdate(), timezone.localdate(), "warengruppe")
        self.assertEqual({z["name"]: z["menge"] for z in zeilen}, {"Filter": D("2"), "Bremse": D("1")})
        csv = self.client.get(reverse("auswertung:verdichtung"), {"nach": "hersteller", "format": "csv"}).content.decode("utf-8-sig")
        self.assertIn("Mann;20,00", csv)

    def test_provision(self):
        v = Vertreter.objects.create(name="Außendienst Nord", provision_prozent=D("5"))
        self.meier.vertreter = v
        self.meier.save()
        self.rechnung(self.meier, (self.belag, "2", "40"))
        z = verdichtung.provisionen(timezone.localdate(), timezone.localdate())[0]
        self.assertEqual((z["umsatz"], z["provision"]), (D("80.00"), D("4.00")))
        v.basis = Vertreter.ROHERTRAG
        v.save()
        self.assertEqual(verdichtung.provisionen(timezone.localdate(), timezone.localdate())[0]["provision"], D("2.00"))
        r = self.client.get(reverse("auswertung:provision"), {"vertreter": v.pk})
        self.assertContains(r, "Kunden von Außendienst Nord")


class BonusTest(Basis):
    def test_staffel_gutschrift_einmalig(self):
        Bonusstaffel.objects.create(kundengruppe=self.gruppe, ab_umsatz=D("50"), prozent=D("2"))
        Bonusstaffel.objects.create(kundengruppe=self.gruppe, ab_umsatz=D("150"), prozent=D("3"))
        self.rechnung(self.meier, (self.belag, "5", "40"))
        jahr = timezone.localdate().year
        z = bonus.vorschlag(jahr)[0]
        self.assertEqual((z["umsatz"], z["prozent"], z["betrag"]), (D("200.00"), D("3"), D("6.00")))
        self.client.post(reverse("auswertung:bonus") + f"?jahr={jahr}", {"aktion": "gutschrift", "kunde": [self.meier.pk]})
        gs = Beleg.objects.get(typ=Beleg.GUTSCHRIFT)
        self.assertEqual((gs.status, gs.positionen.get().einzelpreis_netto, gs.positionen.get().artikelnummer),
                         (Beleg.ENTWURF, D("6.00"), f"BONUS-{jahr}"))
        self.assertTrue(bonus.vorschlag(jahr)[0]["schon"])
        with self.assertRaises(bonus.BonusFehler):
            bonus.gutschrift_erzeugen(self.meier, jahr, self.user)
        logik.abschliessen(gs, self.user)
        self.assertEqual(bonus.vorschlag(jahr)[0]["umsatz"], D("200.00"))        # Bonus mindert die Grundlage nicht

    def test_kundenstaffel_vor_gruppe_und_staffel_anlegen(self):
        self.client.post(reverse("auswertung:bonus"), {"aktion": "staffel", "kundennummer": self.meier.kundennummer,
                                                       "ab_umsatz": "0", "prozent": "1,5"})
        Bonusstaffel.objects.create(kundengruppe=self.gruppe, ab_umsatz=D("0"), prozent=D("9"))
        self.rechnung(self.meier, (self.belag, "1", "40"))
        z = bonus.vorschlag(timezone.localdate().year)[0]
        self.assertEqual((z["prozent"], z["betrag"]), (D("1.5"), D("0.60")))


class EinkaufTest(Basis):
    def test_konditionen(self):
        nord = Lieferant.objects.create(name="Nord", lieferzeit_tage=1)
        sued = Lieferant.objects.create(name="Süd")
        Lieferantenartikel.objects.create(lieferant=nord, artikel=self.belag, lieferanten_artnr="N", bezeichnung="x", ek_netto=D("20"))
        Lieferantenartikel.objects.create(lieferant=sued, artikel=self.belag, lieferanten_artnr="S", bezeichnung="x", ek_netto=D("25"))
        b = Bestellung.objects.create(lieferant=nord, nummer="BE-1", status=Bestellung.GELIEFERT,
                                      bestellt_am=timezone.now() - timedelta(days=3))
        p = Bestellposition.objects.create(bestellung=b, artikel=self.belag, bezeichnung="x", menge=D("2"), ek_netto=D("20"))
        we = Wareneingang.objects.create(bestellung=b)
        WareneingangPosition.objects.create(wareneingang=we, bestellposition=p, artikel=self.belag, menge=D("2"), ek_netto=D("20"))
        z = {x["lieferant"].name: x for x in einkauf.konditionen(timezone.localdate() - timedelta(days=30), timezone.localdate())}
        self.assertEqual((z["Nord"]["einkauf"], z["Nord"]["bestellungen"], z["Nord"]["puenktlich"]), (D("40.00"), 1, 0))
        self.assertEqual((z["Nord"]["guenstigst_anteil"], z["Süd"]["guenstigst_anteil"], z["Süd"]["abweichung"]), (100, 0, D("25.0")))
        self.assertContains(self.client.get(reverse("auswertung:konditionen")), "Nord")


class ListenUndRechteTest(Basis):
    def test_preisliste_kunde_ohne_interne_zahlen(self):
        r = self.client.get(reverse("auswertung:preisliste"), {"kunde": self.meier.kundennummer, "warengruppe": "Bremse"})
        self.assertContains(r, "36,00")                                              # 40 − 10 % Gruppe
        self.assertNotContains(r, "20,00")                                           # EK nie
        druck = self.client.get(reverse("auswertung:preisliste"), {"kunde": self.meier.kundennummer, "zeigen": "1", "druck": "1"})
        self.assertContains(druck, "Preisliste für Meier")

    def test_kundenliste_csv_und_nein_verkauf(self):
        v = Vertreter.objects.create(name="Nord")
        self.meier.vertreter = v
        self.meier.save()
        csv = self.client.get(reverse("auswertung:kundenliste"), {"vertreter": v.pk, "format": "csv"}).content.decode("utf-8-sig")
        self.assertIn("Meier", csv)
        self.assertNotIn("Huber", csv)
        NeinVerkauf.objects.create(grund=NeinVerkauf.GRUENDE[0][0], artikelnummer="X", bezeichnung="Teil", menge=D("2"),
                                   preis_netto=D("15"))
        self.assertContains(self.client.get(reverse("belege:nein_verkaeufe")), "30,00")
        self.assertIn("30,00", self.client.get(reverse("auswertung:nein_verkauf_csv"), {"format": "csv"}).content.decode("utf-8-sig"))

    def test_kundenansicht_und_rollen(self):
        self.client.post(reverse("kundenansicht"))
        self.assertContains(self.client.get(reverse("auswertung:lagerwert")), "interne Zahlen")
        sb = User.objects.create_user("stb")
        sb.groups.add(Group.objects.get_or_create(name=STEUERBERATER)[0])
        self.client.force_login(sb)
        self.assertEqual(self.client.get(reverse("auswertung:lagerwert")).status_code, 200)
        self.assertRedirects(self.client.get(reverse("auswertung:verdichtung")), reverse("start"), fetch_redirect_response=False)
        theke = User.objects.create_user("theke")
        theke.groups.add(Group.objects.get_or_create(name=THEKE)[0])
        self.client.force_login(theke)
        self.assertEqual(self.client.get(reverse("auswertung:kundenliste")).status_code, 200)
        self.assertNotEqual(self.client.get(reverse("auswertung:bonus")).status_code, 200)
        buero = User.objects.create_user("buero")
        buero.groups.add(Group.objects.get_or_create(name=BUERO)[0])
        self.client.force_login(buero)
        self.assertContains(self.client.get(reverse("auswertung:start")), "Jahresbonus")
