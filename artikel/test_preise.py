"""E2a: Preisfindung – Kundengruppen, Rabattregeln, Festpreise, UVP, Aktionspreise, Beleg-Rabatt."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from belege import logik
from belege.models import Beleg
from kasse import logik as kasse_logik  # noqa: F401  (Import prüft, dass die Kasse die Preisfindung nutzt)
from kern.models import Firma
from kunden.models import Kunde, Kundengruppe

from .models import Aktionspreis, Artikel, Festpreis, Rabattregel
from .preise import preis_fuer


class PreisfindungTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.heute = timezone.localdate()
        self.werkstatt = Kundengruppe.objects.create(name="Werkstätten", rabatt_prozent=D("5"))
        self.kunde = Kunde.objects.create(name="Werkstatt Müller", kundengruppe=self.werkstatt)
        self.privat = Kunde.objects.create(name="Privat Meier")
        self.bosch = Artikel.objects.create(artikelnummer="B1", bezeichnung="Bremsbelag", hersteller="Bosch",
                                            warengruppe="Bremse", ek_netto=D("20"), vk_netto=D("40"), uvp_netto=D("50"))
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", hersteller="Mann",
                                             warengruppe="Filter", ek_netto=D("4"), vk_netto=D("10"))

    def test_ohne_kunde_vk(self):
        p = preis_fuer(self.bosch)
        self.assertEqual((p.preis_netto, p.rabatt_prozent, p.quelle), (D("40"), D("0"), "VK"))

    def test_grundrabatt_der_gruppe_und_kundenrabatt(self):
        self.assertEqual(preis_fuer(self.filter, self.kunde).rabatt_prozent, D("5"))
        self.kunde.rabatt_prozent = D("8")
        self.kunde.save()
        self.assertEqual(preis_fuer(self.filter, self.kunde).rabatt_prozent, D("8"))   # Kunde vor Gruppen-Grundrabatt

    def test_genaueste_regel_gewinnt(self):
        Rabattregel.objects.create(kundengruppe=self.werkstatt, warengruppe="Bremse", wert=D("10"))
        Rabattregel.objects.create(kundengruppe=self.werkstatt, hersteller="bosch", warengruppe="Bremse", wert=D("15"))
        self.kunde.rabatt_prozent = D("8")
        self.kunde.save()
        p = preis_fuer(self.bosch, self.kunde)
        self.assertEqual(p.rabatt_prozent, D("15"))                 # spezifische Gruppenregel vor Kundenrabatt
        self.assertIn("Gruppe Werkstätten", p.quelle)
        Rabattregel.objects.create(kunde=self.kunde, wert=D("12"))  # eigene Regel des Kunden geht vor
        self.assertEqual(preis_fuer(self.bosch, self.kunde).rabatt_prozent, D("12"))

    def test_regelarten_uvp_und_ek(self):
        r = Rabattregel.objects.create(kunde=self.kunde, art=Rabattregel.RABATT_UVP, wert=D("30"))
        p = preis_fuer(self.bosch, self.kunde)
        self.assertEqual((p.preis_netto, p.rabatt_prozent, p.effektiv), (D("50"), D("30"), D("35.00")))
        self.assertEqual(preis_fuer(self.filter, self.kunde).preis_netto, D("10"))  # ohne UVP: Rabatt auf VK
        r.art, r.wert = Rabattregel.AUFSCHLAG_EK, D("25")
        r.save()
        p = preis_fuer(self.bosch, self.kunde)
        self.assertEqual((p.preis_netto, p.rabatt_prozent), (D("25.00"), D("0")))

    def test_festpreis_vor_allem(self):
        Festpreis.objects.create(artikel=self.bosch, kundengruppe=self.werkstatt, preis_netto=D("33"))
        Aktionspreis.objects.create(artikel=self.bosch, preis_netto=D("30"), von=self.heute)
        self.assertEqual(preis_fuer(self.bosch, self.kunde).preis_netto, D("33"))
        Festpreis.objects.create(artikel=self.bosch, kunde=self.kunde, preis_netto=D("31"),
                                 gueltig_bis=self.heute - timedelta(days=1))  # abgelaufen
        self.assertEqual(preis_fuer(self.bosch, self.kunde).preis_netto, D("33"))

    def test_aktion_nur_wenn_guenstiger_und_im_zeitraum(self):
        Aktionspreis.objects.create(artikel=self.bosch, preis_netto=D("35"), von=self.heute + timedelta(days=1))
        self.assertEqual(preis_fuer(self.bosch).preis_netto, D("40"))           # noch nicht gültig
        Aktionspreis.objects.create(artikel=self.bosch, preis_netto=D("37"), von=self.heute - timedelta(days=3),
                                    bis=self.heute)
        p = preis_fuer(self.bosch)
        self.assertEqual((p.preis_netto, p.quelle[:6]), (D("37"), "Aktion"))
        Rabattregel.objects.create(kunde=self.kunde, wert=D("20"))              # 32 € < 37 € → Kundenpreis bleibt
        self.assertEqual(preis_fuer(self.bosch, self.kunde).effektiv, D("32.00"))

    def test_beleg_kasse_und_kundenwechsel(self):
        Rabattregel.objects.create(kundengruppe=self.werkstatt, hersteller="Bosch", wert=D("15"))
        Aktionspreis.objects.create(artikel=self.filter, preis_netto=D("8"), von=self.heute)
        re = Beleg.objects.create(typ=Beleg.RECHNUNG)
        p1 = logik.artikel_hinzufuegen(re, self.bosch)
        p2 = logik.artikel_hinzufuegen(re, self.filter)
        self.assertEqual((p2.einzelpreis_netto, p2.preisquelle[:6]), (D("8"), "Aktion"))
        alt = None
        re.kunde = self.kunde
        re.save()
        self.assertEqual(logik.kundenrabatt_uebernehmen(re, alt), 1)
        p1.refresh_from_db()
        self.assertEqual(p1.rabatt_prozent, D("15"))
        # Kasse: Rabatt fest 0, aber Aktionspreis gilt
        bon = Beleg.objects.create(typ=Beleg.KASSENBON)
        p = logik.artikel_hinzufuegen(bon, self.filter, rabatt_prozent=D("0"))
        self.assertEqual(p.einzelpreis_netto, D("8"))

    def test_belegrabatt(self):
        re = Beleg.objects.create(typ=Beleg.RECHNUNG)
        logik.artikel_hinzufuegen(re, self.bosch)                       # 40
        logik.artikel_hinzufuegen(re, self.filter, D("2"))               # 20
        logik.belegrabatt(re, "10")
        logik.belegrabatt(re, "5")                                        # ersetzt
        self.assertEqual(re.positionen.get(artikelnummer=logik.BELEGRABATT_NR).einzelpreis_netto, D("-3.00"))
        self.assertEqual(re.berechne_summen()["netto"], D("57.00"))
        logik.belegrabatt(re, "0")
        self.assertFalse(re.positionen.filter(artikelnummer=logik.BELEGRABATT_NR).exists())


class KonditionenSeitenTest(TestCase):
    def setUp(self):
        Firma.laden()
        self.chef = User.objects.create_superuser("chef", password="x")
        self.client.force_login(self.chef)
        self.kunde = Kunde.objects.create(name="Werkstatt Müller")
        self.a = Artikel.objects.create(artikelnummer="B1", bezeichnung="Bremsbelag", hersteller="Bosch",
                                        ek_netto=D("20"), vk_netto=D("40"))

    def formset(self, prefix, zeilen, **extra):
        d = {f"{prefix}-TOTAL_FORMS": str(len(zeilen)), f"{prefix}-INITIAL_FORMS": "0",
             f"{prefix}-MIN_NUM_FORMS": "0", f"{prefix}-MAX_NUM_FORMS": "1000"}
        for i, z in enumerate(zeilen):
            d.update({f"{prefix}-{i}-{k}": v for k, v in z.items()})
        return d

    def test_konditionen_speichern_und_testen(self):
        url = reverse("kunden:konditionen", args=[self.kunde.pk])
        daten = {**self.formset("regel", [{"hersteller": "Bosch", "art": "rabatt_vk", "wert": "12"}]),
                 **self.formset("fest", [{"artikel_code": "", "preis_netto": ""}])}
        self.assertRedirects(self.client.post(url, daten), url)
        self.assertEqual(self.kunde.regeln.get().wert, D("12"))
        r = self.client.get(url + "?test=B1")
        self.assertContains(r, "35,20")                                    # 40 − 12 %
        daten["fest-0-artikel_code"], daten["fest-0-preis_netto"] = "B1", "30"
        daten["regel-0-hersteller"] = "Bosch"
        daten.update(self.formset("regel", []))
        self.client.post(url, daten)
        self.assertEqual(self.kunde.festpreise.get().preis_netto, D("30"))

    def test_gruppe_anlegen_und_aktion_am_artikel(self):
        r = self.client.post(reverse("kunden:gruppe_neu"), {"gruppe-name": "Händler", "gruppe-rabatt_prozent": "7"})
        g = Kundengruppe.objects.get()
        self.assertRedirects(r, reverse("kunden:gruppe", args=[g.pk]))
        self.assertContains(self.client.get(reverse("kunden:gruppen")), "Händler")
        heute = timezone.localdate()
        self.client.post(reverse("artikel:aktion_neu", args=[self.a.pk]), {"preis_netto": "35", "von": heute.isoformat()})
        self.assertEqual(self.a.aktionspreise.get().preis_netto, D("35"))
        self.assertContains(self.client.get(reverse("artikel:aktionen")), "B1")
        self.assertContains(self.client.get(reverse("artikel:detail", args=[self.a.pk])), "läuft")
