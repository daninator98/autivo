"""Tests: Benachrichtigungen – Kanalwahl, Einwilligung, Warteschlange, Versand, Erinnerungen, Abmelden, Seiten."""
import json
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from kern.rollen import BUERO, THEKE

from . import auftraege, ereignisse, erinnerungen, nachrichten, reifen
from .models import Auftrag, Nachricht, Reifensatz, Vorlage
from .test_termine import Basis
from .tests import benutzer

MAIL = override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")


@MAIL
class KanalTests(Basis):
    def test_ohne_kontaktkanal_keine_nachricht(self):
        n = nachrichten.einreihen(self.kunde, "termin_bestaetigt")
        self.assertEqual(n.status, Nachricht.UEBERSPRUNGEN)
        self.assertIn("keiner", n.fehler)

    def test_service_nachricht_ohne_einwilligung_werbung_nur_mit(self):
        self.kunde.kontaktkanal = "email"
        self.kunde.save()
        self.assertEqual(nachrichten.einreihen(self.kunde, "auftrag_fertig").status, Nachricht.WARTEND)
        werbung = nachrichten.einreihen(self.kunde, "saison_winter")
        self.assertEqual(werbung.status, Nachricht.UEBERSPRUNGEN)
        self.kunde.einwilligung_erteilen("email", "theke")
        self.assertEqual(nachrichten.einreihen(self.kunde, "saison_winter").status, Nachricht.WARTEND)

    def test_whatsapp_ohne_zugang_weicht_auf_email_aus(self):
        self.kunde.kontaktkanal, self.kunde.mobil = "whatsapp", "0171 1234567"
        self.kunde.save()
        n = nachrichten.einreihen(self.kunde, "auftrag_fertig")
        self.assertEqual((n.kanal, n.empfaenger), ("email", "erika@example.org"))

    def test_platzhalter_und_doppelte_nachricht(self):
        self.kunde.kontaktkanal = "email"
        self.kunde.save()
        n = nachrichten.einreihen(self.kunde, "termin_bestaetigt", link="https://x/y", schluessel="k1")
        self.assertIn("Erika Muster", n.text)
        self.assertIn("https://x/y", n.text)
        self.assertEqual(nachrichten.einreihen(self.kunde, "termin_bestaetigt", schluessel="k1"), n)
        self.assertEqual(Nachricht.objects.count(), 1)

    def test_unbekannter_platzhalter_in_vorlage_bricht_nicht(self):
        self.kunde.kontaktkanal = "email"
        self.kunde.save()
        Vorlage.objects.filter(ausloeser="auftrag_fertig").update(text="Hallo {name} {gibtsnicht} {")
        self.assertEqual(nachrichten.einreihen(self.kunde, "auftrag_fertig").status, Nachricht.WARTEND)


@MAIL
class EreignisTests(Basis):
    def setUp(self):
        super().setUp()
        self.kunde.kontaktkanal = "email"
        self.kunde.save()
        reifen.lagerorte_anlegen("A", 1, 1, 2, 2)
        from . import termine

        self.termin = termine.buchen(self.kunde, [self.oel], self.um(9), fahrzeug=self.fz)

    def test_buchung_bestaetigung_und_erinnerung(self):
        ereignisse.termin_gebucht(self.termin)
        self.assertTrue(Nachricht.objects.filter(ausloeser="termin_bestaetigt", termin=self.termin).exists())
        erinnerung = Nachricht.objects.get(ausloeser="termin_erinnerung")
        self.assertEqual(erinnerung.senden_ab, self.termin.beginn - timedelta(hours=24))
        ereignisse.termin_gebucht(self.termin)  # doppelt aufgerufen -> keine doppelten Nachrichten
        self.assertEqual(Nachricht.objects.count(), 2)

    def test_erinnerung_entfaellt_bei_storno(self):
        ereignisse.termin_gebucht(self.termin)
        from . import termine

        termine.stornieren(self.termin)
        ereignisse.termin_storniert(self.termin)
        erinnerung = Nachricht.objects.get(ausloeser="termin_erinnerung")
        erinnerung.senden_ab = timezone.now() - timedelta(minutes=1)
        erinnerung.save()
        nachrichten.faellige_senden()
        erinnerung.refresh_from_db()
        self.assertEqual(erinnerung.status, Nachricht.UEBERSPRUNGEN)
        self.assertTrue(Nachricht.objects.filter(ausloeser="termin_storniert").exists())

    def test_auftrag_in_arbeit_und_fertig_mit_betrag(self):
        ereignisse.termin_gebucht(self.termin)
        a = Auftrag.objects.get(termin=self.termin)
        for s in (Auftrag.ANGENOMMEN, Auftrag.IN_ARBEIT, Auftrag.FERTIG):
            auftraege.status_setzen(a, s)
        self.assertTrue(Nachricht.objects.filter(ausloeser="auftrag_in_arbeit", auftrag=a).exists())
        fertig = Nachricht.objects.get(ausloeser="auftrag_fertig", auftrag=a)
        self.assertIn("€", fertig.text)
        self.assertIn("MS-AB 123", fertig.text)

    def test_zusatzarbeit_schickt_freigabelink(self):
        ereignisse.termin_gebucht(self.termin)
        a = Auftrag.objects.get(termin=self.termin)
        z = auftraege.zusatzarbeit_anfragen(a, "Bremsscheiben vorne", Decimal("249.90"))
        n = Nachricht.objects.get(ausloeser="zusatzarbeit")
        self.assertIn("/freigabe/", n.text)
        self.assertIn("249,90", n.text)
        self.assertEqual(n.auftrag, z.auftrag)


@MAIL
class VersandTests(Basis):
    def setUp(self):
        super().setUp()
        self.kunde.kontaktkanal = "email"
        self.kunde.save()

    def test_email_mit_abmeldelink(self):
        n = nachrichten.einreihen(self.kunde, "auftrag_fertig")
        self.assertEqual(nachrichten.faellige_senden(), (1, 0, 0))
        n.refresh_from_db()
        self.assertEqual(n.status, Nachricht.GESENDET)
        self.assertEqual(mail.outbox[0].to, ["erika@example.org"])
        self.assertIn("/nachrichten/abmelden/", mail.outbox[0].body)

    def test_spaetere_nachricht_wartet(self):
        nachrichten.einreihen(self.kunde, "auftrag_fertig", senden_ab=timezone.now() + timedelta(hours=2))
        self.assertEqual(nachrichten.faellige_senden(), (0, 0, 0))
        self.assertEqual(len(mail.outbox), 0)

    def test_fehler_wird_wiederholt_dann_fehler(self):
        n = nachrichten.einreihen(self.kunde, "auftrag_fertig")
        with mock.patch("django.core.mail.EmailMessage.send", side_effect=OSError("SMTP weg")):
            for _ in range(3):
                Nachricht.objects.filter(pk=n.pk).update(senden_ab=None)
                nachrichten.faellige_senden()
        n.refresh_from_db()
        self.assertEqual((n.status, n.versuche), (Nachricht.FEHLER, 3))
        self.assertIn("SMTP weg", n.fehler)

    @override_settings(WHATSAPP_TOKEN="t", WHATSAPP_PHONE_NUMBER_ID="123")
    def test_whatsapp_vorlage_wird_an_meta_geschickt(self):
        Vorlage.objects.filter(ausloeser="auftrag_fertig").update(whatsapp_vorlage="fahrzeug_fertig")
        self.kunde.kontaktkanal, self.kunde.mobil = "whatsapp", "0171 1234567"
        self.kunde.save()
        n = nachrichten.einreihen(self.kunde, "auftrag_fertig")
        self.assertEqual(n.kanal, "whatsapp")
        antwort = mock.MagicMock()
        antwort.__enter__.return_value.read.return_value = b'{"messages":[{"id":"wamid.1"}]}'
        with mock.patch("urllib.request.urlopen", return_value=antwort) as urlopen:
            nachrichten.faellige_senden()
        daten = json.loads(urlopen.call_args[0][0].data)
        self.assertEqual(daten["to"], "491711234567")
        self.assertEqual(daten["template"]["name"], "fahrzeug_fertig")
        n.refresh_from_db()
        self.assertEqual((n.status, n.extern_id), (Nachricht.GESENDET, "wamid.1"))


@MAIL
class AbmeldenTests(Basis):
    def test_abmeldelink_stoppt_alles(self):
        self.kunde.kontaktkanal = "email"
        self.kunde.save()
        self.kunde.einwilligung_erteilen("email", "theke")
        n = nachrichten.einreihen(self.kunde, "saison_winter")
        url = reverse("nachrichten_abmelden", args=[nachrichten.abmelde_token(self.kunde)])
        self.assertContains(self.client.get(url), "keine Nachrichten mehr")
        self.client.post(url)
        self.kunde.refresh_from_db()
        n.refresh_from_db()
        self.assertEqual(self.kunde.kontaktkanal, "keiner")
        self.assertFalse(self.kunde.darf_kontaktieren("email"))
        self.assertEqual(n.status, Nachricht.UEBERSPRUNGEN)

    def test_gefaelschter_link(self):
        self.assertEqual(self.client.get(reverse("nachrichten_abmelden", args=["falsch"])).status_code, 404)


@MAIL
class SaisonTests(Basis):
    def setUp(self):
        super().setUp()
        self.kunde.kontaktkanal = "email"
        self.kunde.save()
        self.kunde.einwilligung_erteilen("email", "online")
        reifen.lagerorte_anlegen("A", 1, 1, 2, 2)
        self.satz = Reifensatz(kunde=self.kunde, fahrzeug=self.fz, saison=Reifensatz.WINTER, breite=205, querschnitt=55,
                               zoll=Decimal("16"), profil_vl=Decimal("3.0"), profil_vr=Decimal("3.5"),
                               profil_hl=Decimal("5"), profil_hr=Decimal("5"))
        reifen.einlagern(self.satz, notiz="Test")

    def test_stichtag_und_fenster(self):
        self.assertEqual(erinnerungen.faellige_saison(date(2026, 10, 1)), Reifensatz.WINTER)
        self.assertEqual(erinnerungen.faellige_saison(date(2026, 3, 20)), Reifensatz.SOMMER)
        self.assertIsNone(erinnerungen.faellige_saison(date(2026, 7, 1)))

    def test_einmal_je_satz_und_jahr_mit_profilhinweis(self):
        self.assertEqual(erinnerungen.saison_erinnern(date(2026, 10, 2)), 1)
        self.assertEqual(erinnerungen.saison_erinnern(date(2026, 10, 3)), 0)
        n = Nachricht.objects.get(ausloeser="saison_winter")
        self.assertEqual(n.status, Nachricht.WARTEND)
        self.assertIn("205/55", n.text)
        self.assertIn("gering", n.text)
        self.assertIn("einladung=", n.text)


@MAIL
class SeitenTests(Basis):
    def test_uebersicht_vorlage_und_kundenkarte(self):
        u = benutzer("buero", BUERO)
        self.client.force_login(u)
        self.kunde.kontaktkanal = "email"
        self.kunde.save()
        nachrichten.einreihen(self.kunde, "auftrag_fertig")
        self.assertContains(self.client.get(reverse("werkstatt:nachrichten")), "Erika Muster")
        v = Vorlage.objects.get(ausloeser="auftrag_fertig")
        self.assertEqual(self.client.get(reverse("werkstatt:nachricht_vorlage", args=[v.pk])).status_code, 200)
        self.client.post(reverse("werkstatt:nachrichten_senden"))
        self.assertEqual(len(mail.outbox), 1)
        seite = self.client.get(reverse("kunden:detail", args=[self.kunde.pk]))
        self.assertContains(seite, "Nachrichten an den Kunden")
        self.client.post(reverse("werkstatt:kunde_kontakt", args=[self.kunde.pk]), {"aktion": "einwilligen", "kanal": "email"})
        self.assertTrue(self.kunde.darf_kontaktieren("email"))
        self.assertEqual(self.kunde.einwilligung("email").erfasst_von, u)
        self.client.post(reverse("werkstatt:kunde_kontakt", args=[self.kunde.pk]), {"aktion": "kanal", "kanal": "whatsapp"})
        self.kunde.refresh_from_db()
        self.assertEqual(self.kunde.kontaktkanal, "email")  # ohne Handynummer nicht möglich

    def test_theke_darf_keine_vorlagen_aendern(self):
        self.client.force_login(benutzer("theke", THEKE))
        v = Vorlage.objects.get(ausloeser="auftrag_fertig")
        self.assertNotEqual(self.client.get(reverse("werkstatt:nachricht_vorlage", args=[v.pk])).status_code, 200)
