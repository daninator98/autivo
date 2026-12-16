"""TSE-Anbindung (KassenSichV).

Zwei Varianten mit derselben Schnittstelle:
- SimulationsTSE: rechnet lokal, damit sich die Kasse ohne Vertrag entwickeln und testen lässt.
  Ihre Signaturen sind wertlos und der Bon trägt den Hinweis "TSE-SIMULATION".
- FiskalyTSE: Cloud-TSE von fiskaly (SIGN DE, API v2). Zugangsdaten nur über Umgebungsvariablen
  AUTIVO_FISKALY_API_KEY / AUTIVO_FISKALY_API_SECRET (nie in der Datenbank).
  Vor dem Echtbetrieb gegen die fiskaly-Testumgebung prüfen!
"""
import base64
import hashlib
import hmac
import json
import os
import urllib.error
import urllib.request
import uuid
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Kasse, TseVorgang

ZEITFORMAT = "unixTime"
SIM_ALGORITHMUS = "SIMULATION-HMAC-SHA256"

# Steuersätze -> Position im Prozessdaten-String und fiskaly-Bezeichnung
MWST = [
    (Decimal("19.00"), "NORMAL"),
    (Decimal("7.00"), "REDUCED_1"),
    (Decimal("10.70"), "SPECIAL_RATE_1"),
    (Decimal("5.50"), "SPECIAL_RATE_2"),
    (Decimal("0.00"), "NULL"),
]


class TseFehler(Exception):
    """TSE nicht erreichbar oder Antwort fehlerhaft -> Notfallbetrieb."""


def fmt(betrag):
    return f"{Decimal(betrag).quantize(Decimal('0.01')):.2f}"


def prozessdaten(brutto_je_satz, bar, unbar):
    """Kassenbeleg-V1: Beleg^19%_7%_10,7%_5,5%_0%^Betrag:Bar_Betrag:Unbar"""
    betraege = "_".join(fmt(brutto_je_satz.get(satz, 0)) for satz, _ in MWST)
    zahlungen = []
    if bar:
        zahlungen.append(f"{fmt(bar)}:Bar")
    if unbar:
        zahlungen.append(f"{fmt(unbar)}:Unbar")
    return f"Beleg^{betraege}^{'_'.join(zahlungen) or '0.00:Bar'}"


def qr_inhalt(v):
    """QR-Code-Inhalt nach DSFinV-K (Anhang I), Version V0."""
    teile = [
        "V0", v.kasse.seriennummer, v.vorgangsart, v.prozessdaten, str(v.transaktionsnummer or ""),
        str(v.signaturzaehler or ""), _iso(v.start), _iso(v.ende), v.signatur_algorithmus, v.zeitformat,
        v.signatur, v.public_key,
    ]
    return ";".join(teile)


def _iso(zeit):
    return zeit.strftime("%Y-%m-%dT%H:%M:%S.000Z") if zeit else ""


class SimulationsTSE:
    def __init__(self, kasse):
        self.kasse = kasse
        self._schluessel = hashlib.sha256(f"autivo-sim-{kasse.seriennummer}".encode()).digest()

    def _zaehler(self, feld):
        with transaction.atomic():
            k = Kasse.objects.select_for_update().get(pk=self.kasse.pk)
            wert = getattr(k, feld) + 1
            setattr(k, feld, wert)
            k.save(update_fields=[feld])
            return wert

    def starten(self, vorgang):
        vorgang.transaktionsnummer = self._zaehler("sim_transaktion")
        vorgang.signaturzaehler = self._zaehler("sim_signatur")
        vorgang.start = timezone.now()

    def beenden(self, vorgang, abbruch=False):
        vorgang.ende = timezone.now()
        vorgang.signaturzaehler = self._zaehler("sim_signatur")
        daten = f"{vorgang.transaktionsnummer}|{vorgang.signaturzaehler}|{vorgang.prozessdaten}|{vorgang.ende.timestamp()}"
        vorgang.signatur = base64.b64encode(hmac.new(self._schluessel, daten.encode(), hashlib.sha256).digest()).decode()
        vorgang.signatur_algorithmus = SIM_ALGORITHMUS
        vorgang.zeitformat = ZEITFORMAT
        vorgang.tse_seriennummer = f"SIMULATION-{self.kasse.seriennummer}"
        vorgang.public_key = "SIMULATION"


_TOKEN_CACHE = {}


class FiskalyVerbindung:
    """HTTP-Zugang zur fiskaly SIGN DE API v2. Schlüssel nur aus Umgebungsvariablen / daten/geheim.env."""

    def __init__(self):
        self.basis = os.environ.get("AUTIVO_FISKALY_URL", "https://kassensichv-middleware.fiskaly.com/api/v2").rstrip("/")
        self.key = os.environ.get("AUTIVO_FISKALY_API_KEY", "")
        self.secret = os.environ.get("AUTIVO_FISKALY_API_SECRET", "")
        if not (self.key and self.secret):
            raise TseFehler("fiskaly ist nicht vollständig eingerichtet: API-Schlüssel/Geheimnis fehlen (daten/geheim.env).")

    @property
    def ist_test(self):
        return self.key.startswith("test_")

    def anfrage(self, methode, pfad, daten=None, auth=True, timeout=15):
        kopf = {"Content-Type": "application/json"}
        if auth:
            kopf["Authorization"] = f"Bearer {self.token()}"
        req = urllib.request.Request(
            self.basis + pfad, method=methode, headers=kopf,
            data=json.dumps(daten).encode() if daten is not None else None,
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as antwort:
                return json.loads(antwort.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 401 and auth:
                _TOKEN_CACHE.pop(self.key, None)
            raise TseFehler(f"fiskaly HTTP {e.code} bei {methode} {pfad.split('?')[0]}: {e.read()[:400].decode(errors='replace')}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise TseFehler(f"fiskaly nicht erreichbar: {e}") from e

    def token(self):
        import time

        gemerkt = _TOKEN_CACHE.get(self.key)
        if gemerkt and gemerkt[1] > time.time():
            return gemerkt[0]
        antwort = self.anfrage("POST", "/auth", {"api_key": self.key, "api_secret": self.secret}, auth=False)
        gueltig = int(antwort.get("access_token_expires_in", 600))
        _TOKEN_CACHE[self.key] = (antwort["access_token"], time.time() + max(gueltig - 60, 30))
        return antwort["access_token"]


class FiskalyTSE:
    def __init__(self, kasse):
        self.kasse = kasse
        if not (kasse.fiskaly_tss_id and kasse.fiskaly_client_id):
            raise TseFehler("fiskaly ist nicht vollständig eingerichtet: TSS-ID oder Client-ID fehlt (manage.py fiskaly_einrichten).")
        self.verbindung = FiskalyVerbindung()

    def _anfrage(self, methode, pfad, daten=None):
        return self.verbindung.anfrage(methode, pfad, daten)

    def _pfad(self, vorgang, revision):
        return f"/tss/{self.kasse.fiskaly_tss_id}/tx/{vorgang.tx_id}?tx_revision={revision}"

    def starten(self, vorgang):
        a = self._anfrage("PUT", self._pfad(vorgang, 1), {"state": "ACTIVE", "client_id": self.kasse.fiskaly_client_id})
        vorgang.transaktionsnummer = a.get("number")
        vorgang.start = _zeit(a.get("time_start")) or timezone.now()

    def beenden(self, vorgang, abbruch=False, receipt=None):
        daten = {"state": "CANCELLED" if abbruch else "FINISHED", "client_id": self.kasse.fiskaly_client_id}
        if receipt is not None:
            daten["schema"] = {"standard_v1": {"receipt": receipt}}
        a = self._anfrage("PUT", self._pfad(vorgang, 2), daten)
        sig = a.get("signature") or {}
        vorgang.transaktionsnummer = a.get("number", vorgang.transaktionsnummer)
        vorgang.start = _zeit(a.get("time_start")) or vorgang.start
        vorgang.ende = _zeit(a.get("time_end")) or timezone.now()
        vorgang.signatur = sig.get("value", "")
        vorgang.signaturzaehler = sig.get("counter")
        vorgang.signatur_algorithmus = sig.get("algorithm", "")
        vorgang.public_key = sig.get("public_key", "")
        vorgang.zeitformat = (a.get("log") or {}).get("timestamp_format", ZEITFORMAT)
        vorgang.tse_seriennummer = a.get("tss_serial_number", "")
        vorgang._qr_fiskaly = a.get("qr_code_data", "")


def _zeit(wert):
    if wert in (None, ""):
        return None
    from datetime import datetime
    from datetime import timezone as tz
    return datetime.fromtimestamp(int(wert), tz=tz.utc)


def tse_fuer(kasse):
    return SimulationsTSE(kasse) if kasse.ist_simulation else FiskalyTSE(kasse)


# --- Öffentliche Funktionen -------------------------------------------------------------

def vorgang_starten(kasse, belegart="RECEIPT", vorgangsart="Kassenbeleg-V1"):
    """Startet eine TSE-Transaktion. Fällt die TSE aus, wird der Ausfall vermerkt und weitergearbeitet."""
    v = TseVorgang(kasse=kasse, tx_id=str(uuid.uuid4()), belegart=belegart, vorgangsart=vorgangsart)
    try:
        tse_fuer(kasse).starten(v)
    except TseFehler as e:
        v.status, v.fehler, v.start = TseVorgang.AUSFALL, str(e), timezone.now()
    v.save()
    return v


def vorgang_beenden(v, prozess, brutto_je_satz=None, bar=Decimal("0"), unbar=Decimal("0"), abbruch=False):
    """Beendet (signiert) die Transaktion. Gibt den gespeicherten TseVorgang zurück."""
    v.prozessdaten = prozess
    if v.status == TseVorgang.AUSFALL:
        v.ende = timezone.now()
        v.save()
        return v
    tse = tse_fuer_sicher(v.kasse)
    try:
        if tse is None:
            raise TseFehler("TSE nicht verfügbar")
        if isinstance(tse, FiskalyTSE):
            receipt = None
            if not abbruch:
                receipt = {
                    "receipt_type": v.belegart,
                    "amounts_per_vat_rate": [
                        {"vat_rate": name, "amount": fmt(brutto_je_satz.get(satz, 0))}
                        for satz, name in MWST if brutto_je_satz and brutto_je_satz.get(satz)
                    ],
                    "amounts_per_payment_type": (
                        ([{"payment_type": "CASH", "amount": fmt(bar)}] if bar else [])
                        + ([{"payment_type": "NON_CASH", "amount": fmt(unbar)}] if unbar else [])
                    ),
                }
            tse.beenden(v, abbruch=abbruch, receipt=receipt)
        else:
            tse.beenden(v, abbruch=abbruch)
        v.status = TseVorgang.ABGEBROCHEN if abbruch else TseVorgang.BEENDET
    except TseFehler as e:
        v.status, v.fehler, v.ende = TseVorgang.AUSFALL, str(e), timezone.now()
    if v.tse_seriennummer and v.kasse.tse_seriennummer != v.tse_seriennummer:
        Kasse.objects.filter(pk=v.kasse.pk).update(tse_seriennummer=v.tse_seriennummer)
    v.qr_daten = getattr(v, "_qr_fiskaly", "") or (qr_inhalt(v) if v.status == TseVorgang.BEENDET else "")
    v.save()
    return v


def tse_fuer_sicher(kasse):
    try:
        return tse_fuer(kasse)
    except TseFehler:
        return None
