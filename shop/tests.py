"""Autivo Shop: zwei Testfirmen mit eigenen Domains, Domain-Status, TLS-Freigabe, Vorschau, Bestellung → Auftrag."""
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import Client, override_settings

from artikel.models import Artikel
from belege.models import Beleg
from plattform import mandant as mandanten
from plattform.models import ShopDomain
from plattform.tests.basis import FirmenTestfall
from shop import domains, hosts
from shop.models import Shopbestellung, Shopeinstellung


def shop_buchen(firmen):
    from django.utils import timezone

    from plattform.models import Buchung, Modul

    shop = Modul.objects.get(schluessel="shop")
    for m in firmen:
        Buchung.objects.create(mandant=m, modul=shop, seit=timezone.localdate())


WAGNER, SEEGER = "shop.autoteile-wagner.test", "www.autoteile-seeger.test"
OK = lambda d: (True, "ok")  # noqa: E731
NEIN = lambda d: (False, "nein")  # noqa: E731
RECHT = dict(impressum="Impressum", agb="AGB", widerruf="Widerruf", datenschutz="Datenschutz", versand_text="Versand")


@override_settings(AUTIVO_SHOP_BASIS="autivo.test", AUTIVO_SHOPS=True, ALLOWED_HOSTS=["*"],
                   AUTIVO_APP_HOSTS=["testserver", "localhost"], AUTIVO_APP_URL="https://app.autivo.test")
class ShopTest(FirmenTestfall):
    firmen = [("Autoteile Wagner", "chef@wagner.test", "handel"), ("Autoteile Seeger", "chef@seeger.test", "handel")]

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        shop_buchen(cls.f)
        for m, (name, _, _) in zip(cls.f, cls.firmen):
            with mandanten.aktiv(m):
                from kern.models import Firma

                Firma.objects.update(name=name)
                Artikel.objects.filter(artikelnummer="BS-1").delete()
                Artikel.objects.create(artikelnummer="BS-1", bezeichnung=f"Bremsscheibe {name}", vk_netto=Decimal("50"),
                                       ek_netto=Decimal("20"), steuersatz=Decimal("19"))
                Shopeinstellung.objects.all().delete()
        cls.wagner, cls.seeger = cls.f

    def setUp(self):
        cache.clear()
        for m in self.f:  # Firmen-Datenbanken werden zwischen Tests nicht zurückgerollt
            with mandanten.aktiv(m):
                Artikel.objects.filter(artikelnummer="BS-1").update(im_shop=True, aktiv=True)

    # --- Hilfen ---
    def verbinden(self, m, domain):
        sd = domains.anlegen(m, domain)
        domains.pruefen(sd, dns=OK, tls=OK)
        return sd

    def online(self, m, **felder):
        with mandanten.aktiv(m):
            e = Shopeinstellung.laden()
            for k, v in {**RECHT, "online": True, **felder}.items():
                setattr(e, k, v)
            e.save()

    def get(self, host, pfad="/", client=None, **kw):
        return (client or Client()).get(pfad, HTTP_HOST=host, **kw)

    # --- Tests ---
    def test_modul_ist_gebucht(self):
        from plattform import module

        for m in self.f:
            if module.zugriff("shop", m) != module.VOLL:
                self.skipTest("Modul shop nicht im Paket")  # pragma: no cover

    def test_domain_status_und_eindeutigkeit(self):
        sd = domains.anlegen(self.wagner, "https://Shop.Autoteile-Wagner.test/")
        self.assertEqual(sd.domain, WAGNER)
        self.assertTrue(sd.haupt)
        self.assertEqual(sd.status, ShopDomain.OFFEN)
        domains.pruefen(sd, dns=NEIN, tls=OK)
        self.assertEqual(sd.status, ShopDomain.OFFEN)
        self.assertFalse(sd.tls_erlaubt)
        domains.pruefen(sd, dns=OK, tls=NEIN)
        self.assertEqual(sd.status, ShopDomain.DNS)
        self.assertTrue(sd.tls_erlaubt)
        domains.pruefen(sd, dns=OK, tls=NEIN)
        self.assertEqual(sd.status, ShopDomain.ZERTIFIKAT)
        domains.pruefen(sd, dns=OK, tls=OK)
        self.assertEqual(sd.status, ShopDomain.VERBUNDEN)
        self.assertIsNotNone(sd.verbunden_seit)
        with self.assertRaises(domains.DomainFehler):
            domains.anlegen(self.seeger, WAGNER)  # eine Domain gehört nur einer Firma
        with self.assertRaises(domains.DomainFehler):
            domains.anlegen(self.seeger, "keine domain")

    def test_tls_freigabe_nur_fuer_gepruefte_domains(self):
        sd = domains.anlegen(self.wagner, WAGNER)
        c = Client()
        frage = lambda d: c.get("/_shop/tls-freigabe", {"domain": d}, REMOTE_ADDR="127.0.0.1").status_code  # noqa: E731
        self.assertEqual(frage("fremd.example"), 404)
        self.assertEqual(frage(WAGNER), 404)  # DNS noch nicht geprüft
        domains.pruefen(sd, dns=OK, tls=NEIN)
        self.assertEqual(frage(WAGNER), 200)
        self.assertEqual(frage(f"{self.wagner.kennung}.vorschau.autivo.test"), 200)
        self.assertEqual(frage("gibtsnicht.vorschau.autivo.test"), 404)
        # nur vom Webserver selbst
        self.assertEqual(c.get("/_shop/tls-freigabe", {"domain": WAGNER}, REMOTE_ADDR="8.8.8.8").status_code, 404)

    def test_unbekannte_domain_neutral(self):
        antwort = self.get("unbekannt.example")
        self.assertEqual(antwort.status_code, 404)
        self.assertContains(antwort, "nicht vergeben", status_code=404)
        self.assertNotContains(antwort, "Autoteile", status_code=404)

    def test_offline_ohne_pflichtseiten_und_domain(self):
        sd = domains.anlegen(self.wagner, WAGNER)
        # Domain nicht verbunden -> 503
        self.online(self.wagner)
        self.assertEqual(self.get(WAGNER).status_code, 503)
        domains.pruefen(sd, dns=OK, tls=OK)
        # Pflichtseite fehlt -> 503, auch wenn „online“ gesetzt ist
        self.online(self.wagner, agb="")
        antwort = self.get(WAGNER)
        self.assertEqual(antwort.status_code, 503)
        self.assertEqual(antwort["X-Robots-Tag"], "noindex, nofollow")
        self.online(self.wagner)
        antwort = self.get(WAGNER)
        self.assertContains(antwort, "Autoteile Wagner")
        self.assertContains(antwort, "Shop powered by Autivo")
        self.assertContains(antwort, 'name="viewport"')  # Handy
        self.assertContains(antwort, f'rel="canonical" href="https://{WAGNER}/"')
        self.assertNotContains(antwort, "noindex")

    def test_jede_firma_sieht_nur_eigene_daten(self):
        self.verbinden(self.wagner, WAGNER)
        self.verbinden(self.seeger, SEEGER)
        self.online(self.wagner)
        self.online(self.seeger)
        w = self.get(WAGNER, "/suche/", data={"q": "BS-1"})
        s = self.get(SEEGER, "/suche/", data={"q": "BS-1"})
        self.assertContains(w, "Bremsscheibe Autoteile Wagner")
        self.assertNotContains(w, "Bremsscheibe Autoteile Seeger")
        self.assertContains(s, "Bremsscheibe Autoteile Seeger")
        self.assertNotContains(s, "Bremsscheibe Autoteile Wagner")
        # EK/Marge nie im Shop
        self.assertNotContains(w, "20,00")

    def test_alle_seiten_laufen(self):
        self.verbinden(self.wagner, WAGNER)
        self.online(self.wagner)
        with mandanten.aktiv(self.wagner):
            a = Artikel.objects.get(artikelnummer="BS-1")
            a.warengruppe = "Bremse"
            a.save()
        c = Client()
        for pfad in ("/", "/suche/?q=brems&ansicht=liste&sort=preis_ab", "/kategorie/bremse/", f"/artikel/{a.pk}/",
                     "/merkzettel/", "/konto/anmelden/", "/konto/registrieren/", "/service/widerruf/", "/warenkorb/",
                     "/kategorie/bremse/?seite=99&sort=preis", "/kasse/"):
            antwort = self.get(WAGNER, pfad, client=c, follow=True)
            self.assertEqual(antwort.status_code, 200, pfad)
        self.assertEqual(self.get(WAGNER, "/konto/").status_code, 302)  # Konto nur angemeldet
        c.post("/merkzettel/", {"artikel": a.pk}, HTTP_HOST=WAGNER)
        self.assertContains(self.get(WAGNER, "/merkzettel/", client=c), "Bremsscheibe")
        with mandanten.aktiv(self.wagner):
            a.im_shop = False
            a.save()
        self.assertEqual(self.get(WAGNER, f"/artikel/{a.pk}/", follow=True).status_code, 404)

    def test_weitere_domain_leitet_um(self):
        self.verbinden(self.wagner, WAGNER)
        sd2 = domains.anlegen(self.wagner, "autoteile-wagner.test")
        self.assertFalse(sd2.haupt)
        antwort = self.get("autoteile-wagner.test", "/suche/?q=x")
        self.assertEqual(antwort.status_code, 301)
        self.assertEqual(antwort["Location"], f"https://{WAGNER}/suche/?q=x")

    def test_vorschau_nur_fuer_mitarbeiter_und_noindex(self):
        host = hosts.vorschau_host(self.wagner)
        self.assertEqual(host, f"{self.wagner.kennung}.vorschau.autivo.test")
        antwort = self.get(host)
        self.assertEqual(antwort.status_code, 403)
        self.assertEqual(antwort["X-Robots-Tag"], "noindex, nofollow")
        c = Client()
        # Link mit Token einer anderen Firma gilt nicht
        self.assertEqual(self.get(host, f"/_vorschau/{hosts.vorschau_token(self.seeger.nr, 1)}/", client=c).status_code, 404)
        antwort = self.get(host, f"/_vorschau/{hosts.vorschau_token(self.wagner.nr, 1, 'https://localhost')}/", client=c)
        self.assertEqual(antwort.status_code, 302)
        antwort = self.get(host, client=c)  # Shop offline, ohne Domain: Vorschau geht trotzdem
        self.assertEqual(antwort.status_code, 200)
        self.assertContains(antwort, "Vorschau")
        self.assertContains(antwort, '<meta name="robots" content="noindex, nofollow">')
        # zurück zu Autivo – auf die Adresse, von der aus geöffnet wurde (PC-Programm: gleiches Fenster)
        self.assertContains(antwort, 'href="https://localhost/shop/" class="sh-zurueck"')
        self.assertEqual(antwort["X-Robots-Tag"], "noindex, nofollow")
        self.assertIn("Disallow: /", self.get(host, "/robots.txt").content.decode())
        # Cookie gilt nicht für die Vorschau der anderen Firma
        self.assertEqual(self.get(hosts.vorschau_host(self.seeger), client=c).status_code, 403)
        # Sobald die Domain verbunden ist: Vorschau leitet auf den echten Shop
        self.verbinden(self.wagner, WAGNER)
        antwort = self.get(host, "/suche/", client=c)
        self.assertEqual(antwort.status_code, 302)
        self.assertEqual(antwort["Location"], f"https://{WAGNER}/suche/")

    def test_bestellung_landet_als_auftrag_in_richtiger_firma(self):
        self.verbinden(self.wagner, WAGNER)
        self.online(self.wagner)
        with mandanten.aktiv(self.wagner):
            a = Artikel.objects.get(artikelnummer="BS-1")
            vorher = Beleg.objects.filter(quelle=Beleg.SHOP).count()
        with mandanten.aktiv(self.seeger):
            vorher_seeger = Beleg.objects.filter(quelle=Beleg.SHOP).count()
        c = Client()
        self.assertEqual(c.post("/warenkorb/legen/", {"artikel": a.pk, "menge": "2"}, HTTP_HOST=WAGNER).status_code, 302)
        korb = self.get(WAGNER, "/warenkorb/", client=c)
        self.assertContains(korb, "Bremsscheibe Autoteile Wagner")
        self.assertContains(korb, "119,00")  # 2 × 59,50 brutto
        kasse = self.get(WAGNER, "/kasse/", client=c)
        self.assertContains(kasse, "Zahlungspflichtig bestellen")
        daten = {"lieferart": "abholung", "name": "Max Kunde", "email": "max@kunde.test", "zahlart": "vorkasse",
                 "agb": "1", "absenden": "1"}
        # ohne AGB-Haken keine Bestellung
        ohne = c.post("/kasse/", {**daten, "agb": ""}, HTTP_HOST=WAGNER)
        self.assertContains(ohne, "AGB")
        with self.captureOnCommitCallbacks(execute=True):
            antwort = c.post("/kasse/", daten, HTTP_HOST=WAGNER)
        self.assertEqual(antwort.status_code, 302, getattr(antwort, "context", None) and antwort.context.get("fehler"))
        with mandanten.aktiv(self.wagner):
            b = Shopbestellung.objects.latest("pk")
            self.assertEqual(Beleg.objects.filter(quelle=Beleg.SHOP).count(), vorher + 1)
            au = b.beleg
            self.assertEqual(au.typ, Beleg.AUFTRAG)
            self.assertEqual(au.quelle, Beleg.SHOP)
            self.assertEqual(au.positionen.filter(artikel__artikelnummer="BS-1").first().menge, 2)
            self.assertEqual(b.summe_brutto, Decimal("119.00"))
            self.assertTrue(b.nummer.startswith("S"))
        with mandanten.aktiv(self.seeger):
            self.assertEqual(Beleg.objects.filter(quelle=Beleg.SHOP).count(), vorher_seeger)
        self.assertFalse(Beleg.objects.filter(quelle=Beleg.SHOP).exists())  # Firma 1 unberührt
        seite = self.get(WAGNER, antwort["Location"], client=c)
        self.assertContains(seite, b.nummer)
        # Bestellseite gehört nicht zu Seeger
        self.assertEqual(self.get(SEEGER, antwort["Location"]).status_code, 404)

    def test_honigtopf_und_rechtsseiten(self):
        self.verbinden(self.wagner, WAGNER)
        self.online(self.wagner)
        self.assertContains(self.get(WAGNER, "/info/impressum/"), "Impressum")
        self.assertEqual(self.get(WAGNER, "/info/gibtsnicht/").status_code, 404)
        self.assertIn("Sitemap:", self.get(WAGNER, "/robots.txt").content.decode())
        self.assertContains(self.get(WAGNER, "/sitemap.xml"), "/artikel/")
        with mandanten.aktiv(self.wagner):
            from shop.models import Shopanfrage

            n = Shopanfrage.objects.count()
        antwort = Client().post("/service/retoure/", {"name": "A", "email": "a@b.test", "text": "kaputt"}, HTTP_HOST=WAGNER)
        self.assertIn(antwort.status_code, (200, 302))
        with mandanten.aktiv(self.wagner):
            self.assertEqual(Shopanfrage.objects.count(), n + 1)
            self.assertIsNotNone(Shopanfrage.objects.latest("pk").reklamation)

    def test_domain_pruefung_im_zeitplan(self):
        from django.core.management import call_command

        sd = domains.anlegen(self.wagner, WAGNER)
        with mock.patch("shop.domains.dns_pruefen", OK), mock.patch("shop.domains.tls_pruefen", NEIN):
            call_command("shop_domains_pruefen", verbosity=0)
        sd.refresh_from_db()
        self.assertEqual(sd.status, ShopDomain.DNS)


class ShopEinrichtenTest(FirmenTestfall):
    firmen = [("Autoteile Wagner", "chef@wagner2.test", "handel")]

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        shop_buchen(cls.f)

    def test_seiten_in_autivo(self):
        c = self.anmelden("chef@wagner2.test")
        for pfad in ("/shop/", "/shop/allgemein/", "/shop/recht/", "/shop/zahlung/", "/shop/domain/", "/shop/bestellungen/",
                     "/shop/anfragen/"):
            self.assertEqual(c.get(pfad).status_code, 200, pfad)
        # online schalten verweigert, solange Pflichtseiten/Domain fehlen
        c.post("/shop/", {"aktion": "online"})
        with mandanten.aktiv(self.f[0]):
            self.assertFalse(Shopeinstellung.laden().online)
        c.post("/shop/domain/", {"aktion": "anlegen", "domain": "www.wagner-zwei.test"})
        self.assertTrue(ShopDomain.objects.filter(domain="www.wagner-zwei.test", mandant=self.f[0]).exists())
        self.assertContains(c.get("/shop/domain/?anbieter=strato"), "Strato")


class VorschauZurueckTest(FirmenTestfall):
    firmen = []

    @override_settings(AUTIVO_APP_HOSTS=["app.autivo.test"], AUTIVO_APP_URL="https://app.autivo.test")
    def test_nur_bekannte_adressen(self):
        from django.test import RequestFactory

        def adresse(z):
            r = RequestFactory().get("/")
            r.COOKIES[hosts.VORSCHAU_COOKIE] = hosts.vorschau_cookie(1, 1, z)
            return hosts.zurueck_adresse(r)

        self.assertEqual(adresse("https://app.autivo.test"), "https://app.autivo.test/shop/")
        self.assertEqual(adresse("https://boese.example"), "https://app.autivo.test/shop/")
        self.assertEqual(adresse(""), "https://app.autivo.test/shop/")
        self.assertEqual(adresse("https://app.autivo.test/betreiber/shops/2/"), "https://app.autivo.test/betreiber/shops/2/")
        self.assertEqual(adresse("https://app.autivo.test/kunden/"), "https://app.autivo.test/shop/")
