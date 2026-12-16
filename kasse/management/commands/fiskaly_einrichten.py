"""Richtet eine fiskaly Cloud-TSE für eine Kasse ein und prüft sie mit einer Trainingsbuchung.

Ablauf (fiskaly SIGN DE API v2):
  1. TSS anlegen                 PUT   /tss/{tss_id}                     -> liefert Admin-PUK
  2. TSS bereitstellen           PATCH /tss/{tss_id} state=UNINITIALIZED
  3. Admin-PIN setzen            PATCH /tss/{tss_id}/admin               (mit PUK)
  4. Als Admin anmelden          POST  /tss/{tss_id}/admin/auth
  5. TSS initialisieren          PATCH /tss/{tss_id} state=INITIALIZED
  6. Kasse als Client anmelden   PUT   /tss/{tss_id}/client/{client_id}
  7. Admin abmelden              POST  /tss/{tss_id}/admin/logout
  8. Trainingsbuchung als Test, danach Kasse auf fiskaly umstellen

Zugangsdaten kommen aus daten/geheim.env (AUTIVO_FISKALY_API_KEY / AUTIVO_FISKALY_API_SECRET).
PUK und PIN werden NICHT gespeichert, sondern einmal angezeigt – sofort sicher aufbewahren!
"""
import secrets
import uuid
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError

from kasse import tse
from kasse.models import Kasse, TseVorgang


class Command(BaseCommand):
    help = "Legt bei fiskaly eine TSE (TSS) und einen Client für eine Kasse an und testet sie."

    def add_arguments(self, parser):
        parser.add_argument("--kasse", type=int, help="ID der Kasse (Standard: erste aktive Kasse)")
        parser.add_argument("--nur-test", action="store_true", help="Nichts anlegen, nur eine Testbuchung machen")
        parser.add_argument("--neu", action="store_true", help="Auch wenn schon eine TSS eingetragen ist, eine neue anlegen")

    def handle(self, *args, **opt):
        kasse = (Kasse.objects.filter(pk=opt["kasse"]) if opt["kasse"] else Kasse.objects.filter(aktiv=True)).order_by("pk").first()
        if kasse is None:
            raise CommandError("Keine Kasse gefunden. Bitte zuerst die Kasse einmal öffnen oder unter „Kassen & ELSTER“ anlegen.")
        try:
            verbindung = tse.FiskalyVerbindung()
            self.stdout.write(f"Kasse: {kasse} ({kasse.seriennummer})")
            self.stdout.write("Umgebung: " + ("TEST (test_-Schlüssel)" if verbindung.ist_test else "PRODUKTIV (live-Schlüssel!)"))
            verbindung.token()
            self.stdout.write(self.style.SUCCESS("✓ Anmeldung bei fiskaly erfolgreich"))
        except tse.TseFehler as e:
            raise CommandError(str(e))

        if opt["nur_test"]:
            self._testbuchung(kasse)
            return
        if kasse.fiskaly_tss_id and not opt["neu"]:
            raise CommandError(f"Für {kasse} ist schon eine TSS eingetragen ({kasse.fiskaly_tss_id}). "
                               "Mit --nur-test prüfen oder mit --neu eine weitere anlegen.")
        self._einrichten(verbindung, kasse)
        self._testbuchung(kasse)

    def _einrichten(self, v, kasse):
        tss_id, client_id = str(uuid.uuid4()), str(uuid.uuid4())
        pin = "".join(secrets.choice("0123456789") for _ in range(10))
        puk = None
        schritt = "TSS anlegen"
        try:
            antwort = v.anfrage("PUT", f"/tss/{tss_id}", {"metadata": {"kasse": kasse.seriennummer}})
            puk = antwort.get("admin_puk")
            # TSS sofort merken, damit sie bei einem Abbruch nicht verloren geht
            Kasse.objects.filter(pk=kasse.pk).update(fiskaly_tss_id=tss_id)
            self.stdout.write(self.style.SUCCESS(f"✓ TSS angelegt: {tss_id}"))

            schritt = "TSS bereitstellen (kann bis zu einer Minute dauern)"
            self.stdout.write(f"… {schritt}")
            v.anfrage("PATCH", f"/tss/{tss_id}", {"state": "UNINITIALIZED"}, timeout=90)
            self.stdout.write(self.style.SUCCESS("✓ TSS bereitgestellt"))

            schritt = "Admin-PIN setzen"
            if not puk:
                raise tse.TseFehler("fiskaly hat keinen Admin-PUK geliefert.")
            v.anfrage("PATCH", f"/tss/{tss_id}/admin", {"admin_puk": puk, "new_admin_pin": pin})
            schritt = "Als Admin anmelden"
            v.anfrage("POST", f"/tss/{tss_id}/admin/auth", {"admin_pin": pin})
            schritt = "TSS initialisieren"
            v.anfrage("PATCH", f"/tss/{tss_id}", {"state": "INITIALIZED"}, timeout=60)
            self.stdout.write(self.style.SUCCESS("✓ TSS initialisiert"))

            schritt = "Kasse als Client anmelden"
            v.anfrage("PUT", f"/tss/{tss_id}/client/{client_id}", {"serial_number": kasse.seriennummer})
            Kasse.objects.filter(pk=kasse.pk).update(fiskaly_client_id=client_id)
            self.stdout.write(self.style.SUCCESS(f"✓ Client angelegt: {client_id}"))

            schritt = "Admin abmelden"
            v.anfrage("POST", f"/tss/{tss_id}/admin/logout", {})
        except tse.TseFehler as e:
            self._zugangsdaten(tss_id, puk, pin if puk else None)
            raise CommandError(f"Fehler beim Schritt „{schritt}“: {e}")
        self._zugangsdaten(tss_id, puk, pin)

    def _zugangsdaten(self, tss_id, puk, pin):
        if not puk:
            return
        self.stdout.write("")
        self.stdout.write(self.style.WARNING("=" * 70))
        self.stdout.write(self.style.WARNING("WICHTIG – nur JETZT sichtbar, wird nirgends gespeichert:"))
        self.stdout.write(f"  TSS-ID:     {tss_id}")
        self.stdout.write(f"  Admin-PUK:  {puk}")
        if pin:
            self.stdout.write(f"  Admin-PIN:  {pin}")
        self.stdout.write("Sofort im Passwortmanager (oder ausgedruckt im Tresor) aufbewahren.")
        self.stdout.write("Ohne PUK/PIN lässt sich die TSE später nicht mehr verwalten.")
        self.stdout.write(self.style.WARNING("=" * 70))
        self.stdout.write("")

    def _testbuchung(self, kasse):
        kasse.refresh_from_db()
        if not (kasse.fiskaly_tss_id and kasse.fiskaly_client_id):
            raise CommandError("TSS-ID oder Client-ID fehlt – Einrichtung nicht abgeschlossen.")
        fisk = tse.FiskalyTSE(kasse)
        v = TseVorgang(kasse=kasse, tx_id=str(uuid.uuid4()), belegart="TRAINING")
        try:
            fisk.starten(v)
            null = {Decimal("19.00"): Decimal("0.00")}
            v.prozessdaten = tse.prozessdaten(null, Decimal("0"), Decimal("0"))
            fisk.beenden(v, receipt={
                "receipt_type": "TRAINING",
                "amounts_per_vat_rate": [{"vat_rate": "NORMAL", "amount": "0.00"}],
                "amounts_per_payment_type": [{"payment_type": "CASH", "amount": "0.00"}],
            })
        except tse.TseFehler as e:
            raise CommandError(f"Testbuchung fehlgeschlagen – Kasse bleibt auf {kasse.get_tse_art_display()}: {e}")
        v.status = TseVorgang.BEENDET
        v.fehler = "Testbuchung bei der Einrichtung (Training)"
        v.qr_daten = getattr(v, "_qr_fiskaly", "") or tse.qr_inhalt(v)
        v.save()
        Kasse.objects.filter(pk=kasse.pk).update(tse_art=Kasse.FISKALY, tse_seriennummer=v.tse_seriennummer)
        self.stdout.write(self.style.SUCCESS("✓ Testbuchung signiert"))
        self.stdout.write(f"  Transaktion {v.transaktionsnummer}, Signaturzähler {v.signaturzaehler}, Algorithmus {v.signatur_algorithmus}")
        self.stdout.write(f"  TSE-Seriennummer: {v.tse_seriennummer}")
        self.stdout.write(self.style.SUCCESS(f"Fertig: {kasse} arbeitet jetzt mit der fiskaly-TSE."))
