"""App „Mitarbeiter“: Zeiterfassung für alle, Heute, gefahrene Strecke (nur Chef), Monat + Paket für den Steuerberater."""
import io
import zipfile
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import Group, User
from django.urls import reverse
from django.utils import timezone

from touren import logik as tour_logik
from touren import navigation, zeiten
from touren.models import Arbeitstag, Fahrzeug, GpsPunkt
from touren.test_fahrer import FahrerBasis

from . import logik


def benutzer(name, *rollen):
    u = User.objects.create_user(name, password="x", first_name=name.capitalize(), last_name="Test")
    for r in rollen:
        u.groups.add(Group.objects.get(name=r))
    return u


class MitarbeiterTest(FahrerBasis):
    def setUp(self):
        super().setUp()
        self.theke = benutzer("tina", "Theke")
        self.stb = benutzer("stb", "Steuerberater")
        self.monat = f"{timezone.localdate():%Y-%m}"

    def _zeiterfassung_fuer_tina(self):
        self.client.force_login(self.chef)
        antwort = self.client.post(reverse("touren:fahrer_neu"), {
            "art": "mitarbeiter", "benutzer": self.theke.pk, "kuerzel": "TT", "vorname": "Tina", "nachname": "Theke",
            "beschaeftigung": "teilzeit", "stundenlohn": "15.00", "aktiv": "on"})
        self.assertRedirects(antwort, reverse("touren:fahrer_stammdaten"), fetch_redirect_response=False)
        return self.theke.fahrer_profil

    def test_zeiterfassung_fuer_theke_ohne_fahrer_rolle_und_ohne_pin(self):
        # ohne Profil: Hinweis statt Knöpfe
        self.client.force_login(self.theke)
        self.assertContains(self.client.get(reverse("mitarbeiter:start")), "noch keine Zeiterfassung eingerichtet")
        # Mitarbeiter-Art braucht einen Benutzer
        self.client.force_login(self.chef)
        a = self.client.post(reverse("touren:fahrer_neu"), {"art": "mitarbeiter", "kuerzel": "XX", "vorname": "X", "nachname": "Y",
                                                            "beschaeftigung": "minijob", "stundenlohn": "13", "aktiv": "on"})
        self.assertContains(a, "Bitte den Benutzer wählen")
        tt = self._zeiterfassung_fuer_tina()
        self.assertFalse(tt.ist_fahrer)
        self.assertFalse(self.theke.groups.filter(name="Fahrer").exists())
        self.assertEqual(tt.pin_hash, "")
        with self.assertRaises(zeiten.ZeitFehler):  # keine Anmeldung per Kürzel ohne PIN
            zeiten.pin_pruefen("TT", "")
        stamm = self.client.get(reverse("touren:fahrer_stammdaten"))
        self.assertContains(stamm, "Login tina")
        self.assertContains(self.client.get(reverse("touren:fahrer_bearbeiten", args=[tt.pk])), "stundenlohn")
        self.assertNotContains(self.client.get(reverse("touren:fahrer_bearbeiten", args=[tt.pk])), 'name="pin"')
        # Tina stempelt im normalen Programm
        self.client.force_login(self.theke)
        seite = self.client.get(reverse("mitarbeiter:start"))
        self.assertContains(seite, "▶ Arbeit beginnen")
        self.assertNotContains(seite, "Wer ist da")  # Theke sieht nur sich selbst
        for aktion, text in (("beginnen", "Arbeit begonnen"), ("pause", "Pause begonnen"), ("pause_ende", "Pause beendet"),
                             ("beenden", "Feierabend")):
            a = self.client.post(reverse("mitarbeiter:stempeln"), {"aktion": aktion}, follow=True)
            self.assertContains(a, text)
        tag = Arbeitstag.objects.get(fahrer=tt)
        self.assertEqual((tag.status, tag.pausen.count()), (Arbeitstag.BEENDET, 1))
        self.assertContains(self.client.post(reverse("mitarbeiter:stempeln"), {"aktion": "pause"}, follow=True), 'class="error"')

    def test_heute_fuer_buero(self):
        self._zeiterfassung_fuer_tina()
        zeiten.stempeln(self.theke.fahrer_profil, "beginnen")
        zeiten.stempeln(self.wl, "beginnen")
        zeiten.stempeln(self.wl, "pause")
        f = tour_logik.fahrt_anlegen(timezone.localdate(), self.wl.benutzer, "Ostallgäu", self.auto)
        zeilen = {z["f"].kuerzel: z["status"] for z in logik.anwesenheit()}
        self.assertEqual(zeilen, {"TT": logik.DA, "WL": logik.PAUSE})
        self.client.force_login(self.buero)
        seite = self.client.get(reverse("mitarbeiter:start"))
        self.assertContains(seite, "Wer ist da")
        self.assertContains(seite, "🟢 arbeitet")
        self.assertContains(seite, "☕ Pause")
        self.assertContains(seite, "Ostallgäu")
        self.assertContains(seite, "WL – Werner Lang")
        self.assertNotContains(seite, "🗺 Strecke")  # nicht gestartet + nur Chef
        # Vortag: niemand da
        gestern = (timezone.localdate() - timedelta(days=1)).isoformat()
        self.assertContains(self.client.get(reverse("mitarbeiter:start"), {"tag": gestern}), "Keine Touren an diesem Tag")
        self.assertEqual({z["status"] for z in logik.anwesenheit(timezone.localdate() - timedelta(days=1))}, {logik.NICHT_DA})
        self.assertEqual(f.stopps.count(), 0)

    def test_strecke_nur_fuer_chef(self):
        f = tour_logik.fahrt_anlegen(timezone.localdate(), self.wl.benutzer, "Ostallgäu", self.auto)
        self.client.force_login(self.chef)
        self.assertEqual(self.client.get(reverse("mitarbeiter:strecke", args=[f.pk])).status_code, 404)  # nicht gestartet
        tour_logik.fahrt_starten(f, self.wl.benutzer, self.auto, 10000)
        jetzt = timezone.now()
        navigation.spur_speichern(f, self.wl.benutzer, [
            {"t": (jetzt - timedelta(seconds=60)).timestamp() * 1000, "b": 47.776, "l": 10.617, "g": 5},
            {"t": jetzt.timestamp() * 1000, "b": 47.786, "l": 10.617, "g": 5}])
        seite = self.client.get(reverse("mitarbeiter:strecke", args=[f.pk]))
        self.assertContains(seite, "Gefahrene Strecke – Ostallgäu")
        self.assertEqual(len(seite.context["daten"]["spur"]), 2)
        self.assertContains(seite, "karte.js")
        self.assertContains(self.client.get(reverse("mitarbeiter:start")), "🗺 Strecke")
        for u in (self.buero, self.stb, self.theke):
            self.client.force_login(u)
            self.assertNotEqual(self.client.get(reverse("mitarbeiter:strecke", args=[f.pk])).status_code, 200)
        # nach der Löschfrist: Hinweis, km bleiben
        navigation.spur_aufraeumen(jetzt + timedelta(days=31))
        self.client.force_login(self.chef)
        self.assertContains(self.client.get(reverse("mitarbeiter:strecke", args=[f.pk])), "gelöscht worden")
        self.assertFalse(GpsPunkt.objects.exists())

    def test_monat_und_paket_fuer_steuerberater(self):
        self._zeiterfassung_fuer_tina()
        zeiten.stempeln(self.theke.fahrer_profil, "beginnen")
        tag = Arbeitstag.objects.get(fahrer=self.theke.fahrer_profil)
        Arbeitstag.objects.filter(pk=tag.pk).update(beginn=timezone.now() - timedelta(hours=4))
        zeiten.stempeln(self.theke.fahrer_profil, "beenden")
        f = tour_logik.fahrt_anlegen(timezone.localdate(), self.wl.benutzer, "Ostallgäu", self.auto)
        tour_logik.fahrt_starten(f, self.wl.benutzer, self.auto, 10000)
        tour_logik.fahrt_beenden(f, 10042)
        m = logik.monatsuebersicht(timezone.localdate().year, timezone.localdate().month)
        self.assertEqual((m["km"], m["km_geld"]), (42, D("12.60")))
        tina = next(r for r in m["leute"] if r["f"].kuerzel == "TT")
        self.assertEqual((tina["art"], tina["z"]["stunden"], tina["z"]["brutto"]), ("Mitarbeiter", D("4.00"), D("60.00")))
        csv = logik.monatsuebersicht_csv(m)
        self.assertEqual(csv.count("﻿"), 1)
        self.assertIn("TT;Tina Theke;Mitarbeiter", csv)
        # Steuerberater: Monat + Paket lesen, keine Anwesenheit, kein Versand
        self.client.force_login(self.stb)
        start = self.client.get(reverse("mitarbeiter:start"))
        self.assertContains(start, "Monat &amp; Steuerberater")
        self.assertNotContains(start, "Wer ist da")
        self.assertNotContains(start, "Arbeit beginnen")
        seite = self.client.get(reverse("mitarbeiter:monat"), {"monat": self.monat})
        self.assertContains(seite, "Paket herunterladen")
        self.assertNotContains(seite, "✉ An")
        antwort = self.client.get(reverse("mitarbeiter:paket"), {"monat": self.monat})
        self.assertEqual(antwort["Content-Type"], "application/zip")
        self.assertIn(f"Mitarbeiter_{self.monat}.zip", antwort["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(antwort.content)) as z:
            namen = z.namelist()
            stz = z.read(f"Stundenzettel/TT_Theke_{self.monat}.csv").decode("utf-8-sig")
        self.assertIn(f"Monatsuebersicht_{self.monat}.csv", namen)
        self.assertTrue(any(n.startswith(f"Monatsuebersicht_{self.monat}.") and not n.endswith(".csv") for n in namen))
        self.assertIn(f"Fahrtenbuch/TS-AB123_{self.monat}.csv", namen)
        self.assertNotIn(f"Stundenzettel/WL_Lang_{self.monat}.csv", namen)  # WL ohne Arbeitszeit im Monat
        self.assertIn("4:00", stz)
        self.assertRedirects(self.client.post(reverse("mitarbeiter:paket"), {"monat": self.monat}), reverse("start"),
                             fetch_redirect_response=False)  # Steuerberater kann nur lesen, nichts senden

    def test_paket_per_mail(self):
        from django.core import mail
        from django.test import override_settings

        from touren.models import Fahrereinstellung

        f = tour_logik.fahrt_anlegen(timezone.localdate(), self.wl.benutzer, "Ostallgäu", self.auto)
        tour_logik.fahrt_starten(f, self.wl.benutzer, self.auto, 10000)
        tour_logik.fahrt_beenden(f, 10010)
        self.client.force_login(self.buero)
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            a = self.client.post(reverse("mitarbeiter:paket"), {"monat": self.monat}, follow=True)
            self.assertContains(a, "Keine E-Mail-Adresse")
            e = Fahrereinstellung.laden()
            e.stb_email = "stb@example.com"
            e.save()
            a = self.client.post(reverse("mitarbeiter:paket"), {"monat": self.monat}, follow=True)
            self.assertContains(a, "an die Steuerberatung gesendet")
            self.assertEqual(mail.outbox[0].attachments[0][0], f"Mitarbeiter_{self.monat}.zip")

    def test_app_auf_der_startseite(self):
        self.client.force_login(self.theke)
        self.assertContains(self.client.get(reverse("alle_apps")), "Mitarbeiter")
        self.assertEqual(Fahrzeug.objects.count(), 1)
        # Reine Fahrer bleiben in ihrer App
        self.anmelden()
        self.assertRedirects(self.client.get(reverse("mitarbeiter:start")), reverse("touren:fahrer"), fetch_redirect_response=False)


class TagesberichtTest(FahrerBasis):
    def setUp(self):
        super().setUp()
        self.theke = benutzer("tina", "Theke")
        self.stb = benutzer("stb", "Steuerberater")
        self.tt = zeiten.mitarbeiter_anlegen(self.theke, "TT", "Tina", "Theke", stundenlohn=D("15"))
        self.gestern = timezone.localdate() - timedelta(days=1)
        beginn = timezone.make_aware(timezone.datetime.combine(self.gestern, timezone.datetime.min.time())) + timedelta(hours=8)
        # Tina gestern 8:00–16:30 mit 30 min Pause, WL hat das Ende vergessen
        zeiten.nachtragen(self.tt, self.chef, "Test", beginn, beginn + timedelta(hours=8, minutes=30),
                          [(beginn + timedelta(hours=4), beginn + timedelta(hours=4, minutes=30))])
        Arbeitstag.objects.create(fahrer=self.wl, datum=self.gestern, beginn=beginn + timedelta(hours=1))

    def test_tagesbericht_inhalt(self):
        b = logik.tagesbericht(self.gestern)
        zeilen = {z["f"].kuerzel: z for z in b["zeilen"]}
        self.assertEqual(zeilen["TT"]["netto_text"], "8:00")
        self.assertEqual(zeilen["TT"]["pausen_liste"], ["12:00–12:30"])
        self.assertIn("nachträglich geändert", zeilen["TT"]["hinweis"])
        self.assertIn("Ende fehlt", zeilen["WL"]["hinweis"])
        self.assertEqual(b["stunden"], D("8.00"))
        csv = logik.tagesbericht_csv([b])
        self.assertIn(f"{self.gestern:%d.%m.%Y};TT;Tina Theke;Mitarbeiter;08:00;16:30;0:30;12:00–12:30;8:00;8,00", csv)

    def test_druck_pdf_csv_fuer_buero_und_steuerberater(self):
        url = reverse("mitarbeiter:tagesbericht")
        tag = self.gestern.isoformat()
        for u in (self.buero, self.stb):
            self.client.force_login(u)
            druck = self.client.get(url, {"tag": tag, "druck": "1"})
            self.assertContains(druck, "Tagesbericht Mitarbeiter")
            self.assertContains(druck, "Tina Theke")
            self.assertContains(druck, "← Zurück")  # öffnet im selben Fenster, kein „Schließen“
            self.assertNotContains(druck, "window.close")
            csv = self.client.get(url, {"tag": tag, "format": "csv"})
            self.assertEqual(csv["Content-Disposition"], f'attachment; filename="Tagesbericht_{tag}.csv"')
            self.assertEqual(self.client.get(url, {"tag": tag, "pdf": "1"}).status_code, 200)
        self.client.force_login(self.theke)
        self.assertNotEqual(self.client.get(url, {"tag": tag}).status_code, 200)
        # Links auf der Tagesübersicht und im Monat
        self.client.force_login(self.buero)
        self.assertContains(self.client.get(reverse("mitarbeiter:start"), {"tag": tag}), "🖨 Tagesbericht")
        monat = self.client.get(reverse("mitarbeiter:monat"), {"monat": f"{self.gestern:%Y-%m}"})
        self.assertContains(monat, f"?tag={tag}&amp;pdf=1")

    def test_tagesberichte_im_paket(self):
        _, _, namen = logik.paket(self.gestern.year, self.gestern.month)
        self.assertIn(f"Tagesberichte/Tagesberichte_{self.gestern:%Y-%m}.csv", namen)
        self.assertTrue(any(n.startswith(f"Tagesberichte/{self.gestern:%Y-%m-%d}.") for n in namen))

    def test_stundenzettel_druck_im_selben_fenster(self):
        self.client.force_login(self.buero)
        seite = self.client.get(reverse("touren:fahrten_stundenzettel", args=[self.tt.pk]), {"monat": f"{self.gestern:%Y-%m}"})
        self.assertContains(seite, "&pdf=1")
        self.assertNotContains(seite, 'target="_blank"')
        druck = self.client.get(reverse("touren:fahrten_stundenzettel", args=[self.tt.pk]),
                                {"monat": f"{self.gestern:%Y-%m}", "druck": "1"})
        self.assertContains(druck, f'href="/touren/fahrten/stundenzettel/{self.tt.pk}/?monat={self.gestern:%Y-%m}">← Zurück')
