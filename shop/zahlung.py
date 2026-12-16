"""Online-Zahlung im Shop – das Geld geht direkt an die Firma (Stripe Connect / Mollie Connect).

Plattform-Schlüssel nur in daten/geheim.env (SHOP_STRIPE_SECRET_KEY, SHOP_STRIPE_WEBHOOK_SECRET, SHOP_MOLLIE_KEY).
Live-Schlüssel nur mit AUTIVO_ZAHLUNG_LIVE=1. Ohne Schlüssel: Simulation (Testseite mit „Zahlung simulieren“).
"""
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.utils import timezone

from .models import Shopbestellung


class ZahlungFehler(Exception):
    pass


def modus(einstellung):
    """'stripe' | 'mollie' | 'simulation'"""
    if einstellung.zahlung_online == "stripe" and settings.SHOP_STRIPE_SECRET_KEY and einstellung.zahlung_konto:
        return "stripe"
    if einstellung.zahlung_online == "mollie" and settings.SHOP_MOLLIE_KEY and einstellung.zahlung_konto:
        return "mollie"
    return "simulation"


def _live_pruefen(schluessel):
    if "_live_" in schluessel and not settings.AUTIVO_ZAHLUNG_LIVE:
        raise ZahlungFehler("Live-Schlüssel hinterlegt, aber AUTIVO_ZAHLUNG_LIVE ist nicht 1.")


def starten(b, einstellung, basis_url):
    """-> URL, zu der der Kunde zum Bezahlen geht."""
    art = modus(einstellung)
    if art == "simulation":
        return f"{basis_url}/zahlung/{b.token}/"
    if art == "stripe":
        return _stripe_checkout(b, einstellung, basis_url)
    raise ZahlungFehler("Mollie Connect ist vorbereitet, aber noch nicht freigeschaltet – bitte Stripe oder Vorkasse nutzen.")


def _stripe_checkout(b, einstellung, basis_url):
    schluessel = settings.SHOP_STRIPE_SECRET_KEY
    _live_pruefen(schluessel)
    daten = {
        "mode": "payment", "client_reference_id": b.nummer, "customer_email": b.email,
        "success_url": f"{basis_url}/bestellung/{b.token}/?bezahlt=1", "cancel_url": f"{basis_url}/bestellung/{b.token}/",
        "line_items[0][quantity]": "1", "line_items[0][price_data][currency]": "eur",
        "line_items[0][price_data][unit_amount]": str(int(b.zu_zahlen * 100)),
        "line_items[0][price_data][product_data][name]": f"Bestellung {b.nummer}",
        "metadata[bestellung]": b.token,
    }
    req = urllib.request.Request(
        "https://api.stripe.com/v1/checkout/sessions", data=urllib.parse.urlencode(daten).encode(), method="POST",
        headers={"Authorization": f"Bearer {schluessel}", "Stripe-Account": einstellung.zahlung_konto,
                 "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=20) as antwort:
            sitzung = json.loads(antwort.read().decode())
    except (urllib.error.URLError, ValueError) as e:
        raise ZahlungFehler(f"Zahlungsanbieter nicht erreichbar: {e}") from e
    b.zahlung_ref = sitzung.get("id", "")[:120]
    b.save(update_fields=["zahlung_ref"])
    return sitzung["url"]


def bezahlt(b, ref=""):
    if b.bezahlt_am:
        return b
    b.bezahlt_am, b.status, b.status_seit = timezone.now(), Shopbestellung.BEZAHLT, timezone.now()
    if ref:
        b.zahlung_ref = ref[:120]
    b.save(update_fields=["bezahlt_am", "status", "status_seit", "zahlung_ref"])
    if b.beleg_id and b.beleg.ist_entwurf:
        b.beleg.bemerkung = (b.beleg.bemerkung + f"\nOnline bezahlt am {timezone.localtime(b.bezahlt_am):%d.%m.%Y %H:%M}"
                             f" ({b.zu_zahlen:.2f} €, Ref. {b.zahlung_ref or '–'}).").strip()
        b.beleg.save(update_fields=["bemerkung"])
    return b


def stripe_signatur_ok(kopf, rumpf, geheimnis, toleranz=300):
    teile = dict(t.split("=", 1) for t in (kopf or "").split(",") if "=" in t)
    try:
        zeit = int(teile.get("t", "0"))
    except ValueError:
        return False
    if abs(time.time() - zeit) > toleranz:
        return False
    erwartet = hmac.new(geheimnis.encode(), f"{zeit}.".encode() + rumpf, hashlib.sha256).hexdigest()
    return hmac.compare_digest(erwartet, teile.get("v1", ""))
