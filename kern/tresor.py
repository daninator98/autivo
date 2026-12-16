"""Verschlüsselte Ablage kleiner Geheimnisse in der Datenbank (z. B. Lieferanten-Zugangsdaten je Firma).

Schlüssel: `AUTIVO_TRESOR_SCHLUESSEL` aus `daten/geheim.env` (beliebig lange Zufallszeichenkette); ohne ihn wird er aus
`SECRET_KEY` abgeleitet. Je Firma wird ein eigener Unterschlüssel gebildet (Kennung der Firma als Salz), damit Daten
einer Firma nie mit dem Schlüssel einer anderen lesbar sind.

Verfahren: ist das Paket `cryptography` installiert, Fernet (AES-128-CBC + HMAC-SHA256, Präfix „f1:“). Sonst
HMAC-SHA256 im Zählermodus als Schlüsselstrom mit Encrypt-then-MAC (Präfix „h1:“) – nur Standardbibliothek.
Beide Formate bleiben lesbar.
"""
import base64
import hashlib
import hmac
import os
import secrets

from django.conf import settings


class TresorFehler(Exception):
    pass


def _grundschluessel():
    return (os.environ.get("AUTIVO_TRESOR_SCHLUESSEL") or settings.SECRET_KEY).encode()


def _schluessel(zweck):
    from plattform import mandant

    salz = f"autivo-tresor|{mandant.aktuelle_nr()}|{zweck}".encode()
    return hashlib.pbkdf2_hmac("sha256", _grundschluessel(), salz, 50_000)


def _fernet(k):
    try:
        from cryptography.fernet import Fernet
    except ImportError:
        return None
    return Fernet(base64.urlsafe_b64encode(k))


def _strom(k, nonce, laenge):
    aus, zaehler = b"", 0
    while len(aus) < laenge:
        aus += hmac.new(k, b"strom" + nonce + zaehler.to_bytes(8, "big"), hashlib.sha256).digest()
        zaehler += 1
    return aus[:laenge]


def verschluesseln(text, zweck="allgemein"):
    if not text:
        return ""
    k = _schluessel(zweck)
    f = _fernet(k)
    if f is not None:
        return "f1:" + f.encrypt(text.encode()).decode()
    daten = text.encode()
    nonce = secrets.token_bytes(16)
    chiffre = bytes(a ^ b for a, b in zip(daten, _strom(k, nonce, len(daten)), strict=True))
    mac = hmac.new(k, b"mac" + nonce + chiffre, hashlib.sha256).digest()
    return "h1:" + base64.urlsafe_b64encode(nonce + mac + chiffre).decode()


def entschluesseln(wert, zweck="allgemein"):
    if not wert:
        return ""
    k = _schluessel(zweck)
    if wert.startswith("f1:"):
        f = _fernet(k)
        if f is None:
            raise TresorFehler("Zum Lesen wird das Paket „cryptography“ benötigt.")
        try:
            return f.decrypt(wert[3:].encode()).decode()
        except Exception as e:
            raise TresorFehler("Entschlüsseln fehlgeschlagen (falscher Schlüssel?).") from e
    if wert.startswith("h1:"):
        roh = base64.urlsafe_b64decode(wert[3:].encode())
        nonce, mac, chiffre = roh[:16], roh[16:48], roh[48:]
        if not hmac.compare_digest(mac, hmac.new(k, b"mac" + nonce + chiffre, hashlib.sha256).digest()):
            raise TresorFehler("Entschlüsseln fehlgeschlagen (falscher Schlüssel oder Daten verändert).")
        return bytes(a ^ b for a, b in zip(chiffre, _strom(k, nonce, len(chiffre)), strict=True)).decode()
    raise TresorFehler("Unbekanntes Format.")
