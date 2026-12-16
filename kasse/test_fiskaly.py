"""fiskaly-Anbindung mit nachgebauten API-Antworten testen (kein Netzwerk, keine echten Schlüssel)."""
import io
import os
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from artikel.models import Artikel

from . import logik, tse
from .models import Kasse, Kassenvorgang, TseVorgang

FAKE_ENV = {"AUTIVO_FISKALY_API_KEY": "test_dummy", "AUTIVO_FISKALY_API_SECRET": "dummy"}


class FakeFiskaly:
    """Merkt sich alle Aufrufe und antwortet wie die fiskaly API v2."""

    def __init__(self):
        self.aufrufe = []
        self.tx_nummer = 0
        self.sig = 10

    def __call__(self, verbindung, methode, pfad, daten=None, auth=True, timeout=15):
        self.aufrufe.append((methode, pfad.split("?")[0], daten))
        if pfad == "/auth":
            return {"access_token": "tok", "access_token_expires_in": 3600}
        if methode == "PUT" and pfad.startswith("/tss/") and pfad.count("/") == 2:
            return {"_id": pfad.split("/")[2], "state": "CREATED", "admin_puk": "PUK123456"}
        if "/tx/" in pfad:
            if "tx_revision=1" in pfad:
                self.tx_nummer += 1
                return {"number": self.tx_nummer, "time_start": 1764700000, "state": "ACTIVE"}
            self.sig += 1
            return {
                "number": self.tx_nummer, "time_start": 1764700000, "time_end": 1764700042, "state": daten["state"],
                "tss_serial_number": "abc123serial", "qr_code_data": "V0;FAKE-QR",
                "signature": {"value": "U0lHTkFUVVI=", "counter": self.sig, "algorithm": "ecdsa-plain-SHA384",
                              "public_key": "UFVCS0VZ"},
                "log": {"timestamp_format": "unixTime"},
            }
        return {}


@mock.patch.dict(os.environ, FAKE_ENV)
class FiskalyTest(TestCase):
    def setUp(self):
        tse._TOKEN_CACHE.clear()
        self.user = User.objects.create_user("f", password="x")
        self.kasse = Kasse.objects.create(name="K1", seriennummer="AUTIVO-K1")
        self.artikel = Artikel.objects.create(artikelnummer="F1", bezeichnung="Filter", vk_netto=D("10.00"))
        self.fake = FakeFiskaly()

    def test_einrichtung_und_verkauf(self):
        ausgabe = io.StringIO()
        fake = self.fake
        with mock.patch.object(tse.FiskalyVerbindung, "anfrage", lambda v, *a, **k: fake(v, *a, **k)):
            call_command("fiskaly_einrichten", stdout=ausgabe)
            self.kasse.refresh_from_db()
            self.assertEqual(self.kasse.tse_art, Kasse.FISKALY)
            self.assertTrue(self.kasse.fiskaly_tss_id and self.kasse.fiskaly_client_id)
            self.assertEqual(self.kasse.tse_seriennummer, "abc123serial")
            schritte = [(m, p.replace(self.kasse.fiskaly_tss_id, "T").replace(self.kasse.fiskaly_client_id, "C"))
                        for m, p, _ in self.fake.aufrufe if p != "/auth"]
            self.assertEqual(schritte[:7], [
                ("PUT", "/tss/T"), ("PATCH", "/tss/T"), ("PATCH", "/tss/T/admin"), ("POST", "/tss/T/admin/auth"),
                ("PATCH", "/tss/T"), ("PUT", "/tss/T/client/C"), ("POST", "/tss/T/admin/logout"),
            ])
            text = ausgabe.getvalue()
            self.assertIn("PUK123456", text)  # einmal angezeigt …
            self.assertNotIn("PUK123456", str(Kasse.objects.values().get()))  # … aber nicht gespeichert
            self.assertEqual(TseVorgang.objects.get().belegart, "TRAINING")

            # Ein echter Verkauf über fiskaly
            bon = logik.neuer_bon(self.kasse, self.user)
            logik.artikel_scannen(bon, self.artikel)
            bon = logik.bezahlen(bon, Kassenvorgang.BAR, "20", self.user)
        t = bon.kassenvorgang.tse
        self.assertEqual(t.status, TseVorgang.BEENDET)
        self.assertEqual(t.signatur, "U0lHTkFUVVI=")
        self.assertEqual(t.qr_daten, "V0;FAKE-QR")
        abschluss = self.fake.aufrufe[-1][2]
        self.assertEqual(abschluss["state"], "FINISHED")
        receipt = abschluss["schema"]["standard_v1"]["receipt"]
        self.assertEqual(receipt["amounts_per_vat_rate"], [{"vat_rate": "NORMAL", "amount": "11.90"}])
        self.assertEqual(receipt["amounts_per_payment_type"], [{"payment_type": "CASH", "amount": "11.90"}])
        # Token wurde zwischengespeichert: nur eine Anmeldung für alles
        self.assertEqual(sum(1 for _, p, _ in self.fake.aufrufe if p == "/auth"), 1)

    def test_fehler_bei_einrichtung_zeigt_puk_und_bleibt_simulation(self):
        def kaputt(verbindung, methode, pfad, daten=None, auth=True, timeout=15):
            if pfad.endswith("/admin"):
                raise tse.TseFehler("HTTP 400")
            return self.fake(verbindung, methode, pfad, daten, auth, timeout)

        ausgabe = io.StringIO()
        with mock.patch.object(tse.FiskalyVerbindung, "anfrage", kaputt):
            with self.assertRaises(Exception) as fehler:
                call_command("fiskaly_einrichten", stdout=ausgabe)
        self.assertIn("Admin-PIN setzen", str(fehler.exception))
        self.assertIn("PUK123456", ausgabe.getvalue())
        self.kasse.refresh_from_db()
        self.assertEqual(self.kasse.tse_art, Kasse.SIMULATION)
        self.assertTrue(self.kasse.fiskaly_tss_id)  # TSS-ID gemerkt, nichts geht verloren

    def test_netzwerkausfall_fuehrt_zu_notfallbetrieb(self):
        self.kasse.tse_art, self.kasse.fiskaly_tss_id, self.kasse.fiskaly_client_id = Kasse.FISKALY, "t", "c"
        self.kasse.save()

        def offline(*a, **k):
            raise tse.TseFehler("fiskaly nicht erreichbar: timeout")

        with mock.patch.object(tse.FiskalyVerbindung, "anfrage", offline):
            bon = logik.neuer_bon(self.kasse, self.user)
            logik.artikel_scannen(bon, self.artikel)
            bon = logik.bezahlen(bon, Kassenvorgang.KARTE, None, self.user)
        self.assertEqual(bon.kassenvorgang.tse.status, TseVorgang.AUSFALL)
        self.assertEqual(bon.status, "abgeschlossen")
