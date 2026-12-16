"""Welche Firma gehört zu diesem Host? Shop-Domains (zentral, eindeutig) und Vorschau-Adressen <kennung>.vorschau.<Basis>."""
from dataclasses import dataclass

from django.conf import settings
from django.core import signing
from django.core.cache import cache

VORSCHAU_COOKIE = "autivo_shopvorschau"
VORSCHAU_SALZ = "autivo.shopvorschau"


@dataclass
class ShopHost:
    art: str  # "shop" | "vorschau" | "umleiten"
    mandant: object
    domain: object = None  # plattform.ShopDomain (Hauptdomain des Shops), falls vorhanden
    ziel: str = ""  # bei "umleiten": Hauptdomain

    @property
    def vorschau(self):
        return self.art == "vorschau"


def host_von(request):
    """Host aus dem Kopf, ohne Django-Hostprüfung (die macht ShopHostMiddleware selbst)."""
    roh = request.META.get("HTTP_X_FORWARDED_HOST") if settings.USE_X_FORWARDED_HOST else None
    roh = (roh or request.META.get("HTTP_HOST") or "").split(",")[0].strip().lower()
    if roh.startswith("["):
        return roh.split("]")[0] + "]"
    return roh.rsplit(":", 1)[0] if roh.count(":") == 1 else roh


def vorschau_basis():
    return f".vorschau.{settings.AUTIVO_SHOP_BASIS}" if settings.AUTIVO_SHOP_BASIS else ""


def vorschau_host(mandant):
    return f"{mandant.kennung}{vorschau_basis()}" if vorschau_basis() else ""


def _laden(**filter_):
    from django.db import DatabaseError

    from plattform.models import Mandant, ShopDomain

    try:
        if "kennung" in filter_:
            return Mandant.objects.select_related("grundpaket").filter(**filter_).first(), None
        sd = ShopDomain.objects.select_related("mandant__grundpaket").filter(**filter_).first()
        return (sd.mandant, sd) if sd else (None, None)
    except DatabaseError:
        return None, None


def erkennen(host):
    """-> ShopHost oder None (kein Shop-Host). Ergebnis 60 s zwischengespeichert (Domains ändern sich selten)."""
    if not host:
        return None
    schluessel = f"shophost:{host}"
    treffer = cache.get(schluessel)
    if treffer is not None:
        return treffer or None
    ergebnis = _erkennen(host)
    cache.set(schluessel, ergebnis or False, 60)
    return ergebnis


def vergessen(host, mandant=None):
    """Zwischenspeicher für einen Host leeren – mit `mandant` auch die Vorschau-Adresse der Firma."""
    cache.delete(f"shophost:{host}")
    if mandant is not None and vorschau_host(mandant):
        cache.delete(f"shophost:{vorschau_host(mandant)}")


def _erkennen(host):
    from plattform.models import ShopDomain

    basis = vorschau_basis()
    if basis and host.endswith(basis):
        kennung = host[: -len(basis)]
        m, _ = _laden(kennung=kennung) if kennung and "." not in kennung else (None, None)
        if m is None:
            return None
        haupt = ShopDomain.objects.filter(mandant=m, haupt=True).first()
        return ShopHost("vorschau", m, haupt)
    m, sd = _laden(domain=host)
    if m is None:
        return None
    if sd.haupt:
        return ShopHost("shop", m, sd)
    haupt = ShopDomain.objects.filter(mandant=m, haupt=True).first()
    if haupt is None:
        return ShopHost("shop", m, sd)
    return ShopHost("umleiten", m, haupt, ziel=haupt.domain)


# --- Vorschau-Zugang: Mitarbeiter öffnen die Vorschau aus Autivo heraus (signierter, kurzlebiger Link) ---------------

def vorschau_token(mandant_nr, benutzer_pk, zurueck=""):
    """zurueck = Adresse von Autivo, von der aus die Vorschau geöffnet wurde (PC-Programm/Browser nutzen verschiedene)."""
    return signing.dumps({"m": mandant_nr, "u": benutzer_pk, "z": zurueck}, salt=VORSCHAU_SALZ + ".link")


def zurueck_adresse(request):
    """Rücksprung nach Autivo: aus dem Vorschau-Cookie, nur zu bekannten App-Adressen; sonst AUTIVO_APP_URL."""
    from urllib.parse import urlsplit

    from django.http.request import validate_host

    try:
        d = signing.loads(request.COOKIES.get(VORSCHAU_COOKIE, ""), salt=VORSCHAU_SALZ, max_age=12 * 3600)
    except signing.BadSignature:
        d = {}
    z = d.get("z") or ""
    teile = urlsplit(z)
    if teile.scheme in ("https", "http") and teile.hostname and validate_host(teile.hostname, settings.AUTIVO_APP_HOSTS):
        pfad = teile.path if teile.path.startswith(("/shop/", "/betreiber/")) else "/shop/"
        return f"{teile.scheme}://{teile.netloc}{pfad}"
    return f"{settings.AUTIVO_APP_URL}/shop/" if settings.AUTIVO_APP_URL else ""


def vorschau_token_lesen(token):
    try:
        return signing.loads(token, salt=VORSCHAU_SALZ + ".link", max_age=300)
    except signing.BadSignature:
        return None


def vorschau_cookie(mandant_nr, benutzer_pk, zurueck=""):
    return signing.dumps({"m": mandant_nr, "u": benutzer_pk, "z": zurueck}, salt=VORSCHAU_SALZ)


def vorschau_erlaubt(request, mandant_nr):
    try:
        d = signing.loads(request.COOKIES.get(VORSCHAU_COOKIE, ""), salt=VORSCHAU_SALZ, max_age=12 * 3600)
    except signing.BadSignature:
        return False
    return d.get("m") == mandant_nr
