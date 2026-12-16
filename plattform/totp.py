"""Zwei-Faktor-Anmeldung mit Einmalcodes (TOTP nach RFC 6238, 6 Ziffern, 30 Sekunden) – funktioniert mit jeder
gängigen Authenticator-App. Kein externer Dienst."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote


def neues_geheimnis():
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _code(geheim, zaehler):
    schluessel = base64.b32decode(geheim + "=" * (-len(geheim) % 8))
    digest = hmac.new(schluessel, struct.pack(">Q", zaehler), hashlib.sha1).digest()
    o = digest[-1] & 0x0F
    return f"{(struct.unpack('>I', digest[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def code_jetzt(geheim, zeit=None):
    return _code(geheim, int((zeit or time.time()) // 30))


def pruefen(geheim, code, zeit=None, fenster=1):
    code = "".join(c for c in str(code or "") if c.isdigit())
    if len(code) != 6 or not geheim:
        return False
    schritt = int((zeit or time.time()) // 30)
    return any(hmac.compare_digest(_code(geheim, schritt + d), code) for d in range(-fenster, fenster + 1))


def uri(geheim, konto, aussteller="Autivo"):
    return (f"otpauth://totp/{quote(aussteller)}:{quote(konto)}?secret={geheim}&issuer={quote(aussteller)}"
            "&algorithm=SHA1&digits=6&period=30")


def qr_svg(geheim, konto, aussteller="Autivo"):
    import segno

    return segno.make(uri(geheim, konto, aussteller), error="m").svg_inline(scale=4, border=2)
