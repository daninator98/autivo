from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.contrib.messages import get_messages
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from artikel.models import Artikel
from belege import logik
from belege.models import Beleg
from einkauf.models import Lieferant, Lieferantenartikel
from kunden.models import Kunde
from lager.models import Lagerbewegung, buchen

from .models import PortalZugang


class PortalTest(TestCase):
    def setUp(self):
        call_command("einrichten", verbosity=0)
        self.buero = User.objects.create_user("buero", password="x")
        self.buero.groups.add(Group.objects.get(name="Büro"))
        self.werkstatt = Kunde.objects.create(name="Werkstatt A", typ=Kunde.WERKSTATT, rabatt_prozent=D("10"),
                                              strasse="Weg 1", plz="11111", ort="Ort", email="a@werkstatt.example")
        self.andere = Kunde.objects.create(name="Werkstatt B", typ=Kunde.WERKSTATT)
        self.filter = Artikel.objects.create(artikelnummer="F1", bezeichnung="Ölfilter", vk_netto=D("10.00"), ek_netto=D("4.11"))
        self.batterie = Artikel.objects.create(artikelnummer="B1", bezeichnung="Batterie", vk_netto=D("100.00"), pfand_netto=D("7.50"))
        buchen(self.filter, 5, Lagerbewegung.ZUGANG)
        l = Lieferant.objects.create(name="Nord", lieferzeit_tage=1)
        Lieferantenartikel.objects.create(lieferant=l, artikel=self.batterie, lieferanten_artnr="X", bezeichnung="B",
                                          ek_netto=D("60"), verfuegbar=D("3"))
        # Zugang über die interne Verwaltung anlegen
        self.client.force_login(self.buero)
        antwort = self.client.post(reverse("kunden:portalzugang", args=[self.werkstatt.pk]),
                                   {"aktion": "anlegen", "benutzername": "werkstatt-a"})
        text = " ".join(str(m) for m in get_messages(antwort.wsgi_request))
        self.passwort = text.split("Start-Passwort: ")[1].split(" ")[0]
        self.client.logout()

    def _anmelden(self):
        antwort = self.client.post(reverse("login"), {"username": "werkstatt-a", "password": self.passwort})
        self.assertRedirects(antwort, reverse("start"), fetch_redirect_response=False)
        if User.objects.get(username="werkstatt-a").zugang.muss_aendern:
            # Erstanmeldung: erst eigenes Passwort festlegen
            neu = "Grüner Tee am Morgen!"
            antwort = self.client.post(reverse("passwort_festlegen"), {"aktuelles": self.passwort, "neu1": neu, "neu2": neu})
            self.assertRedirects(antwort, reverse("portal:start"), fetch_redirect_response=False)
            self.passwort = neu

    def test_erstanmeldung_erzwingt_eigenes_passwort(self):
        antwort = self.client.post(reverse("login"), {"username": "werkstatt-a", "password": self.passwort})
        self.assertEqual(antwort.status_code, 302)                       # Startpasswort gilt, Anmeldung klappt
        for url in ("/portal/", "/portal/teile/", "/portal/warenkorb/"):
            self.assertRedirects(self.client.get(url), reverse("passwort_festlegen"), fetch_redirect_response=False)
        seite = self.client.get(reverse("passwort_festlegen"))
        self.assertContains(seite, "Eigenes Passwort festlegen")
        self.assertNotContains(seite, "Belegerfassung")                  # kein internes Menü
        self.client.logout()
        self._anmelden()
        self.assertEqual(self.client.get("/portal/").status_code, 200)

    def test_trennung_vom_internen_bereich(self):
        self._anmelden()
        for url in ["/", "/artikel/", "/kunden/", "/belege/", "/lager/", "/einkauf/", "/kasse/", "/datev/",
                    "/verwaltung/", f"/kunden/{self.werkstatt.pk}/", "/firma/"]:
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), reverse("portal:start"), fetch_redirect_response=False)
        seite = self.client.get(reverse("portal:artikel"), {"q": "Ölfilter"})
        self.assertNotContains(seite, "4,11")  # kein Einkaufspreis
        self.assertNotContains(seite, "Nord")  # kein Lieferant

    def test_fremde_belege_unsichtbar(self):
        fremd = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.andere)
        logik.artikel_hinzufuegen(fremd, self.filter)
        fremd = logik.abschliessen(fremd, self.buero)
        intern_entwurf = Beleg.objects.create(typ=Beleg.ANGEBOT, kunde=self.werkstatt)
        self._anmelden()
        for name in ["portal:beleg", "portal:druck", "portal:xrechnung"]:
            self.assertEqual(self.client.get(reverse(name, args=[fremd.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("portal:beleg", args=[intern_entwurf.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("portal:belege")), fremd.nummer)

    def test_preise_verfuegbarkeit_bestellung(self):
        self._anmelden()
        seite = self.client.get(reverse("portal:artikel"), {"q": "F1"})
        self.assertContains(seite, "9,00 €")           # 10 € − 10 % Kundenrabatt
        self.assertContains(seite, "sofort ab Lager")
        seite = self.client.get(reverse("portal:artikel"), {"q": "Batterie"})
        self.assertContains(seite, "morgen lieferbar")  # nicht am Lager, aber beim Großhändler
        self.client.post(reverse("portal:warenkorb"), {"aktion": "hinzu", "artikel": self.filter.pk, "menge": "2"})
        self.client.post(reverse("portal:warenkorb"), {"aktion": "hinzu", "artikel": self.batterie.pk, "menge": "1"})
        self.client.post(reverse("portal:warenkorb"), {"aktion": "hinzu", "artikel": self.filter.pk, "menge": "1"})
        korb = self.client.get(reverse("portal:warenkorb"))
        self.assertEqual(korb.context["positionen"][0]["menge"], D("3"))
        antwort = self.client.post(reverse("portal:warenkorb"),
                                   {"aktion": "absenden", "fahrzeug": "WOB-XY 1", "referenz": "Auftrag 4711"})
        auftrag = Beleg.objects.get(quelle=Beleg.PORTAL)
        self.assertRedirects(antwort, reverse("portal:beleg", args=[auftrag.pk]))
        self.assertEqual((auftrag.typ, auftrag.status, auftrag.kunde), (Beleg.AUFTRAG, Beleg.ENTWURF, self.werkstatt))
        self.assertEqual(auftrag.positionen.count(), 3)  # 2 Artikel + Pfand
        self.assertEqual(auftrag.positionen.get(artikel=self.filter).rabatt_prozent, D("10"))
        self.assertIn("Auftrag 4711", auftrag.bemerkung)
        self.assertEqual(self.client.session["warenkorb"], {})
        self.assertContains(self.client.get(reverse("portal:beleg", args=[auftrag.pk])), "Eingegangen")
        # Intern erscheint sie als Webbestellung; Abschluss = bestätigt
        self.client.logout()
        self.client.force_login(self.buero)
        self.assertContains(self.client.get(reverse("dashboard")), "Neue Webbestellungen")
        logik.abschliessen(auftrag, self.buero)
        self.client.logout()
        self._anmelden()
        self.assertContains(self.client.get(reverse("portal:beleg", args=[auftrag.pk])), "Bestätigt")

    def test_rechnung_offene_posten_und_downloads(self):
        re_ = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=self.werkstatt)
        logik.artikel_hinzufuegen(re_, self.filter, D("2"))
        re_ = logik.abschliessen(re_, self.buero)
        self._anmelden()
        start = self.client.get(reverse("portal:start"))
        self.assertContains(start, re_.nummer)
        self.assertEqual(self.client.get(reverse("portal:druck", args=[re_.pk])).status_code, 200)
        # E-Rechnung braucht vollständige Firmendaten -> freundliche Meldung statt Fehler
        self.assertRedirects(self.client.get(reverse("portal:xrechnung", args=[re_.pk])),
                             reverse("portal:beleg", args=[re_.pk]))
        self.client.post(reverse("portal:nachbestellen", args=[re_.pk]))
        self.assertEqual(self.client.session["warenkorb"], {str(self.filter.pk): "2.00"})

    def test_gesperrter_zugang(self):
        PortalZugang.objects.update(aktiv=False)
        self.client.post(reverse("login"), {"username": "werkstatt-a", "password": self.passwort})
        antwort = self.client.get(reverse("portal:start"))
        self.assertRedirects(antwort, reverse("login"), fetch_redirect_response=False)
        self.assertFalse(self.client.session.get("_auth_user_id"))

    def test_interne_benutzer_nicht_im_portal(self):
        self.client.force_login(self.buero)
        self.assertRedirects(self.client.get(reverse("portal:start")), reverse("start"))

    def test_passwort_aendern(self):
        self._anmelden()
        self.client.post(reverse("portal:passwort"), {"old_password": self.passwort, "new_password1": "Neu-Sicher-2026!",
                                                      "new_password2": "Neu-Sicher-2026!"})
        self.assertTrue(User.objects.get(username="werkstatt-a").check_password("Neu-Sicher-2026!"))
