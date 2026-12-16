"""PC-Programm/Handy-Apps/Web-App: Manifest, Service Worker, Geräte-Token, Abmelden überall, CORS, Push."""
import io
import json
import urllib.error
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Group, User
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase
from django.utils import timezone

from . import geraete, push
from .models import Geraet, Protokoll, Zugang
from .passwort import startpasswort_setzen

PW = "Grüner Tee am Morgen!"


def bearer(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


class Basis(TestCase):
    def setUp(self):
        cache.clear()
        call_command("einrichten", verbosity=0)
        self.u = User.objects.create_user("theke.eins", password=PW)
        self.u.groups.add(Group.objects.get(name="Theke"))
        self.client.force_login(self.u)

    def token_holen(self, client=None, **daten):
        c = client or self.client
        r = c.post("/api/app/geraet/", json.dumps({"name": "Pixel 9", "plattform": "android", "version": "1.0.0", **daten}),
                   content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["token"]


class PwaTest(Basis):
    def test_manifest_service_worker_offline_ohne_anmeldung(self):
        c = Client()
        m = c.get("/manifest.webmanifest")
        self.assertEqual(m.status_code, 200)
        self.assertEqual(m["Content-Type"], "application/manifest+json")
        daten = m.json()
        self.assertEqual(daten["display"], "standalone")
        self.assertTrue(any(i["purpose"] == "maskable" for i in daten["icons"]))
        sw = c.get("/sw.js")
        self.assertEqual(sw["Service-Worker-Allowed"], "/")
        self.assertIn("autivo-1.", sw.content.decode())                     # Version eingesetzt
        self.assertContains(c.get("/offline/"), "Keine Verbindung")
        k = c.get("/api/app/konfig.json").json()
        self.assertEqual(k["name"], "Autivo")
        self.assertIn("min_app_version", k)

    def test_seiten_verweisen_auf_manifest_und_app_js(self):
        r = self.client.get("/")
        self.assertContains(r, 'rel="manifest"')
        self.assertContains(r, "js/app.js")
        self.assertContains(r, 'data-benutzer="theke.eins"')
        self.assertIn("camera=(self)", r["Permissions-Policy"])
        self.assertContains(Client().get("/anmelden/"), 'rel="manifest"')


class GeraetTest(Basis):
    def test_token_ablauf(self):
        token = self.token_holen()
        self.assertTrue(token.startswith("atv_"))
        g = Geraet.objects.get()
        self.assertNotIn(token, g.token_hash)                               # nur Hash gespeichert
        self.assertEqual((g.plattform, g.name, g.app_version), ("android", "Pixel 9", "1.0.0"))
        self.assertTrue(Protokoll.objects.filter(modell="Zugang", aktion="Gerät angemeldet").exists())

        app = Client()                                                      # App nach Neustart: nur das Token
        ich = app.get("/api/app/ich/", **bearer(token)).json()
        self.assertEqual((ich["benutzer"], ich["geraet"]), ("theke.eins", "Pixel 9"))
        self.assertIn("Theke", ich["rollen"])
        self.assertEqual(app.get("/belege/").status_code, 302)              # Token gilt nicht für die Oberfläche
        self.assertEqual(app.get("/belege/", **bearer(token)).status_code, 302)
        r = app.post("/api/app/sitzung/", json.dumps({"weiter": "/kasse/"}), content_type="application/json", **bearer(token))
        self.assertEqual(r.json(), {"ok": True, "weiter": "/kasse/"})
        self.assertEqual(app.get("/belege/").status_code, 200)              # jetzt normale Sitzung
        self.assertEqual(app.session["geraet"], g.pk)
        r = app.post("/api/app/sitzung/", json.dumps({"weiter": "//boese.example"}), content_type="application/json",
                     **bearer(token))
        self.assertEqual(r.json()["weiter"], "/")

    def test_push_kennung_und_abmelden(self):
        token = self.token_holen()
        app = Client()
        r = app.post("/api/app/push/", json.dumps({"push_token": "fcm-123"}), content_type="application/json", **bearer(token))
        self.assertEqual(r.json(), {"ok": True})
        self.assertEqual(Geraet.objects.get().push_token, "fcm-123")
        self.assertEqual(app.post("/api/app/abmelden/", **bearer(token)).json(), {"ok": True})
        g = Geraet.objects.get()
        self.assertIsNotNone(g.widerrufen_am)
        self.assertEqual(g.push_token, "")
        r = app.get("/api/app/ich/", **bearer(token))
        self.assertEqual(r.status_code, 401)
        self.assertTrue(r.json()["neu_anmelden"])

    def test_ungueltig_abgelaufen_gesperrt(self):
        token = self.token_holen()
        for falsch in ("atv_falsch", "irgendwas"):
            self.assertEqual(Client().get("/api/app/ich/", **bearer(falsch)).status_code, 401)
        Geraet.objects.update(laeuft_ab=timezone.now() - timedelta(minutes=1))
        self.assertEqual(Client().get("/api/app/ich/", **bearer(token)).status_code, 401)
        Geraet.objects.update(laeuft_ab=timezone.now() + timedelta(days=1))
        User.objects.filter(pk=self.u.pk).update(is_active=False)
        self.assertEqual(Client().post("/api/app/sitzung/", **bearer(token)).status_code, 401)

    def test_token_erzeugt_kein_weiteres_token_und_braucht_csrf(self):
        token = self.token_holen()
        r = Client().post("/api/app/geraet/", "{}", content_type="application/json", **bearer(token))
        self.assertEqual(r.status_code, 401)
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.u)
        self.assertEqual(c.post("/api/app/geraet/", "{}", content_type="application/json").status_code, 403)
        self.assertEqual(Client().post("/api/app/geraet/", "{}", content_type="application/json").status_code, 401)

    def test_regeln_gelten_auch_in_der_app(self):
        """Pflicht zur Passwortänderung und Steuerberater-Regeln greifen auch beim Token."""
        token = self.token_holen()
        admin = User.objects.create_superuser("chef.admin", password="Sehr-Sicheres-Admin-PW-7")
        startpasswort_setzen(self.u, admin)                                   # Zurücksetzen widerruft Geräte
        self.assertEqual(Client().get("/api/app/ich/", **bearer(token)).status_code, 401)
        Zugang.objects.filter(benutzer=self.u).update(muss_aendern=True)
        _, neu = geraete.geraet_anlegen(self.u, "Neu")
        r = Client().post("/api/app/sitzung/", **bearer(neu))
        self.assertEqual(r.status_code, 403)
        self.assertTrue(r.json()["passwort_aendern"])
        self.assertTrue(Client().get("/api/app/ich/", **bearer(neu)).json()["passwort_aendern"])

    def test_passwort_aendern_meldet_andere_geraete_ab(self):
        self.token_holen()                                                  # dieses Gerät (Sitzung)
        _, anderes = geraete.geraet_anlegen(self.u, "Laptop", "windows")
        r = self.client.post("/passwort/", {"aktuelles": PW, "neu1": "Sommerwind-am-Hafen7", "neu2": "Sommerwind-am-Hafen7"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Client().get("/api/app/ich/", **bearer(anderes)).status_code, 401)
        self.assertEqual(Geraet.objects.filter(widerrufen_am__isnull=True).count(), 1)


class UeberallAbmeldenTest(Basis):
    def test_selbst_ueberall_abmelden(self):
        token = self.token_holen()
        zweiter = Client()
        zweiter.force_login(self.u)
        self.assertContains(self.client.get("/geraete/"), "Pixel 9")
        r = self.client.post("/geraete/", {"aktion": "alle"})
        self.assertRedirects(r, "/anmelden/", fetch_redirect_response=False)
        self.assertEqual(zweiter.get("/belege/").status_code, 302)          # anderer Browser abgemeldet
        self.assertEqual(Client().get("/api/app/ich/", **bearer(token)).status_code, 401)
        self.assertFalse(any(str(s.get_decoded().get("_auth_user_id")) == str(self.u.pk) for s in Session.objects.all()))

    def test_einzelnes_geraet_abmelden(self):
        token = self.token_holen()
        g = Geraet.objects.get()
        self.client.post("/geraete/", {"geraet": g.pk})
        self.assertEqual(Client().get("/api/app/ich/", **bearer(token)).status_code, 401)
        andere = User.objects.create_user("fremd", password=PW)
        fremdes, _ = geraete.geraet_anlegen(andere, "Fremd")
        self.assertEqual(self.client.post("/geraete/", {"geraet": fremdes.pk}).status_code, 404)

    def test_chef_meldet_mitarbeiter_ueberall_ab(self):
        token = self.token_holen()
        chef = User.objects.create_user("chef", password=PW)
        chef.groups.add(Group.objects.get(name="Chef"))
        c = Client()
        c.force_login(chef)
        self.assertContains(c.get(f"/benutzer/{self.u.pk}/"), "Pixel 9")
        c.post(f"/benutzer/{self.u.pk}/geraete-abmelden/")
        self.assertEqual(Client().get("/api/app/ich/", **bearer(token)).status_code, 401)
        self.assertEqual(self.client.get("/belege/").status_code, 302)
        self.assertEqual(self.client.post(f"/benutzer/{chef.pk}/geraete-abmelden/").status_code, 302)  # Theke darf nicht
        self.assertEqual(c.get("/belege/").status_code, 200)


class CorsTest(Basis):
    def test_nur_eigene_apps(self):
        for origin in ("capacitor://localhost", "https://localhost", "http://tauri.localhost", "tauri://localhost"):
            r = Client().options("/api/app/ich/", HTTP_ORIGIN=origin)
            self.assertEqual(r.status_code, 204)
            self.assertEqual(r["Access-Control-Allow-Origin"], origin)
            self.assertNotIn("Access-Control-Allow-Credentials", r)
        r = Client().options("/api/app/ich/", HTTP_ORIGIN="https://boese.example")
        self.assertNotIn("Access-Control-Allow-Origin", r)
        r = Client().get("/belege/", HTTP_ORIGIN="capacitor://localhost")    # Oberfläche nie per CORS
        self.assertNotIn("Access-Control-Allow-Origin", r)


class PushTest(Basis):
    def setUp(self):
        super().setUp()
        self.w = User.objects.create_user("werkstatt.eins", password=PW)
        self.w.groups.add(Group.objects.get(name="Werkstatt"))
        g, _ = geraete.geraet_anlegen(self.w, "Tablet Werkstatt", "android")
        Geraet.objects.filter(pk=g.pk).update(push_token="fcm-w")
        g2, _ = geraete.geraet_anlegen(self.u, "Theke-Handy", "ios")
        Geraet.objects.filter(pk=g2.pk).update(push_token="fcm-t")

    def test_ziele_nach_rolle(self):
        self.assertEqual([t for _, t in push.ziele_fuer_rollen("Werkstatt")], ["fcm-w"])
        self.assertEqual(sorted(t for _, t in push.ziele_fuer_rollen("Werkstatt", "Theke")), ["fcm-t", "fcm-w"])

    def test_ohne_einrichtung_passiert_nichts(self):
        with mock.patch.object(push, "_alle_senden") as senden, self.captureOnCommitCallbacks(execute=True):
            push.an_rollen(["Werkstatt"], "Test", "Text")
        senden.assert_not_called()

    def test_versand_nach_commit_im_hintergrund(self):
        class SofortThread:
            def __init__(self, target, args, daemon):
                self.target, self.args = target, args

            def start(self):
                self.target(*self.args)

        with mock.patch.object(push, "eingerichtet", return_value=True), \
                mock.patch.object(push.threading, "Thread", SofortThread), \
                mock.patch.object(push, "_senden", return_value=True) as senden:
            with self.captureOnCommitCallbacks(execute=True):
                push.an_rollen(["Werkstatt"], "Teil eingetroffen", "Bremsscheibe", "/werkstatt/")
        senden.assert_called_once()
        self.assertEqual(senden.call_args.args[1:], ("fcm-w", "Teil eingetroffen", "Bremsscheibe", "/werkstatt/"))

    def test_abgemeldete_kennung_wird_entfernt(self):
        g = Geraet.objects.get(push_token="fcm-w")
        fehler = urllib.error.HTTPError("u", 404, "NOT_FOUND", {}, io.BytesIO(b"{}"))
        with mock.patch.object(push, "_dienstkonto", return_value={"project_id": "p"}), \
                mock.patch.object(push, "_zugriffstoken", return_value="zt"), \
                mock.patch.object(push.urllib.request, "urlopen", side_effect=fehler):
            self.assertFalse(push._senden(g.pk, "fcm-w", "T", "x", "/"))
        self.assertEqual(Geraet.objects.get(pk=g.pk).push_token, "")

    def test_fehler_stoert_nie(self):
        with mock.patch.object(push, "_senden", side_effect=OSError("kein Netz")):
            self.assertEqual(push._alle_senden([(1, "x")], "T", "x", "/"), 0)


class DownloadTest(TestCase):
    """Installer/Updates: öffentlich, aber nur Dateien direkt in daten/downloads/pc|android."""

    def setUp(self):
        import tempfile
        from pathlib import Path

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        wurzel = self.wurzel = Path(self.tmp.name)
        (wurzel / "pc").mkdir()
        (wurzel / "pc" / "latest.json").write_text('{"version": "1.0.0"}', encoding="utf-8")
        (wurzel / "pc" / "Autivo_1.0.0_x64-setup.exe").write_bytes(b"MZ")
        (wurzel / "geheim.env").write_text("X=1", encoding="utf-8")
        einst = self.settings(DOWNLOADS_ROOT=wurzel)
        einst.enable()
        self.addCleanup(einst.disable)

    def test_update_datei_ohne_cache(self):
        r = self.client.get("/downloads/pc/latest.json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Cache-Control"], "no-cache")
        self.assertIn(b"1.0.0", b"".join(r.streaming_content))
        r.close()

    def test_installer_als_download(self):
        r = self.client.get("/downloads/pc/Autivo_1.0.0_x64-setup.exe")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        r.close()

    def test_nichts_ausserhalb(self):
        for url in ("/downloads/geheim.env/x", "/downloads/pc/..%2Fgeheim.env", "/downloads/pc/.versteckt",
                    "/downloads/sonst/latest.json", "/downloads/pc/fehlt.exe"):
            self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_meine_geraete_zeigt_downloads(self):
        (self.wurzel / "pc" / "aktuell.txt").write_text("Autivo_1.0.0_x64-setup.exe\n", encoding="utf-8")
        u = User.objects.create_user("dl", password="Sehr-langes-Passwort-1")
        self.client.force_login(u)
        r = self.client.get("/geraete/")
        self.assertContains(r, "/downloads/pc/Autivo_1.0.0_x64-setup.exe")
        self.assertContains(r, "Zum Home-Bildschirm")
        self.assertContains(r, "Noch nicht bereitgestellt")  # kein Android-Paket im Test-Ordner
