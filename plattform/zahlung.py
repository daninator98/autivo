"""Zahlungsanbieter für die Abos (austauschbar).

- Simulation (Standard, ohne Schlüssel): verhält sich wie ein Anbieter im Testmodus – „Zahlungsdaten hinterlegen“
  bestätigt sofort, Rechnungen erzeugt `abos_pruefen` selbst. Für Entwicklung, Tests und Vorführung.
- Stripe: Checkout (Karte + SEPA-Lastschrift), wiederkehrende Abrechnung, anteilige Berechnung beim Dazubuchen,
  Kündigung zum Periodenende. Schlüssel nur in daten/geheim.env (STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET).
  Live-Schlüssel (sk_live_…) werden abgewiesen, solange AUTIVO_ZAHLUNG_LIVE nicht 1 ist.
"""
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import preise
from .models import AboRechnung, Ereignis, Mandant, Zaehler


class ZahlungFehler(Exception):
    pass


def rechnung_anlegen(m, positionen, von, bis, bezahlt=False, anbieter_id="", rabatt_prozent=None):
    """Eigene Abo-Rechnung (fortlaufende Nummer AV-JJJJ-00001). Beträge netto, 19 % MwSt."""
    netto = preise.runden(sum((Decimal(p["summe"]) for p in positionen), Decimal("0")))
    rabatt = preise.runden(netto * Decimal(rabatt_prozent if rabatt_prozent is not None else m.rabatt_prozent) / 100)
    netto -= rabatt
    mwst = preise.runden(netto * preise.MWST_SATZ / 100)
    with transaction.atomic(using="zentrale"):
        nr = Zaehler.ziehe(f"rechnung-{von.year}")
        return AboRechnung.objects.create(
            nummer=f"AV-{von.year}-{nr:05d}", mandant=m, von=von, bis=bis, netto=netto, mwst=mwst, brutto=netto + mwst,
            positionen=[{**p, "einzel": str(p["einzel"]), "summe": str(p["summe"])} for p in positionen]
            + ([{"name": "Rabatt", "menge": 1, "einzel": str(-rabatt), "summe": str(-rabatt)}] if rabatt else []),
            bezahlt=bezahlt, anbieter_id=anbieter_id)


class Simulation:
    name = "Simulation (Testmodus)"
    testmodus = True

    def checkout_url(self, request, m, erfolg_url, abbruch_url):
        from django.urls import reverse

        return reverse("plattform:zahlung_simulation")

    def bestaetigt(self, m, zahlungsart="SEPA-Lastschrift (Simulation)"):
        """Zahlungsdaten hinterlegt -> Abo läuft ab heute, erste Rechnung."""
        heute = timezone.localdate()
        m.zahlungsart = zahlungsart
        m.anbieter_kunde = m.anbieter_kunde or f"sim_kunde_{m.nr}"
        m.anbieter_abo = m.anbieter_abo or f"sim_abo_{m.nr}"
        abo_aktivieren(m, heute)
        r = preise.fuer_mandant(m)
        rechnung_anlegen(m, r["positionen"], heute, m.periode_bis, bezahlt=True, anbieter_id="sim")

    def addon_gebucht(self, m, buchung):
        heute = timezone.localdate()
        feld = "preis_jahr" if m.intervall == "jahr" else "preis_monat"
        betrag = preise.anteilig(getattr(buchung.modul, feld) * buchung.menge, heute, m.periode_bis, m.intervall)
        if betrag > 0:
            rechnung_anlegen(m, [{"schluessel": buchung.modul.schluessel, "name": f"{buchung.modul.name} (anteilig bis "
                                  f"{m.periode_bis:%d.%m.%Y})", "menge": buchung.menge, "einzel": betrag,
                                  "summe": betrag}], heute, m.periode_bis, bezahlt=True, anbieter_id="sim")

    def addon_gekuendigt(self, m, buchung):
        pass

    def kuendigen(self, m):
        pass

    def verlaengern(self, m):
        """Neuer Abrechnungszeitraum (vom Zeitplan-Befehl abos_pruefen)."""
        start = m.periode_bis + timedelta(days=1)
        m.periode_bis = preise.periode_ende(start, m.intervall)
        m.save(update_fields=["periode_bis"])
        r = preise.fuer_mandant(m, heute=start)
        return rechnung_anlegen(m, r["positionen"], start, m.periode_bis, bezahlt=True, anbieter_id="sim")


class Stripe:
    name = "Stripe"
    API = "https://api.stripe.com/v1/"
    verlaengert_selbst = True

    def __init__(self, schluessel):
        if schluessel.startswith(("sk_live_", "rk_live_")) and not settings.AUTIVO_ZAHLUNG_LIVE:
            raise ZahlungFehler("Live-Schlüssel hinterlegt, aber AUTIVO_ZAHLUNG_LIVE ist nicht 1 – bitte erst bewusst "
                                "live schalten (siehe LIESMICH).")
        self.schluessel = schluessel
        self.testmodus = schluessel.startswith(("sk_test_", "rk_test_"))

    def _anfrage(self, methode, pfad, daten=None):
        rumpf = urllib.parse.urlencode(daten or {}, doseq=True).encode() if daten else None
        url = self.API + pfad + (("?" + urllib.parse.urlencode(daten)) if methode == "GET" and daten else "")
        req = urllib.request.Request(url, data=None if methode == "GET" else rumpf, method=methode, headers={
            "Authorization": f"Bearer {self.schluessel}", "Content-Type": "application/x-www-form-urlencoded",
            "Stripe-Version": "2024-06-20"})
        try:
            with urllib.request.urlopen(req, timeout=20) as antwort:
                return json.loads(antwort.read().decode())
        except urllib.error.HTTPError as f:
            try:
                text = json.loads(f.read().decode()).get("error", {}).get("message", "")
            except ValueError:
                text = ""
            raise ZahlungFehler(f"Stripe: {text or f.code}")
        except urllib.error.URLError as f:
            raise ZahlungFehler(f"Stripe nicht erreichbar: {f.reason}")

    def produkt(self, modul):
        if not modul.stripe_produkt:
            p = self._anfrage("POST", "products", {"name": f"Autivo – {modul.name}", "metadata[modul]": modul.schluessel})
            modul.stripe_produkt = p["id"]
            modul.save(update_fields=["stripe_produkt"])
        return modul.stripe_produkt

    def _preisdaten(self, praefix, modul, m):
        betrag = modul.preis_jahr if m.intervall == "jahr" else modul.preis_monat
        return {f"{praefix}[price_data][currency]": "eur", f"{praefix}[price_data][product]": self.produkt(modul),
                f"{praefix}[price_data][unit_amount]": str(int(preise.runden(betrag) * 100)),
                f"{praefix}[price_data][recurring][interval]": "year" if m.intervall == "jahr" else "month",
                f"{praefix}[price_data][tax_behavior]": "exclusive"}

    def checkout_url(self, request, m, erfolg_url, abbruch_url):
        from .models import Modul

        daten = {"mode": "subscription", "success_url": erfolg_url, "cancel_url": abbruch_url,
                 "payment_method_types[]": ["card", "sepa_debit"], "client_reference_id": str(m.nr),
                 "metadata[mandant]": str(m.nr), "subscription_data[metadata][mandant]": str(m.nr),
                 "billing_address_collection": "required", "locale": "de"}
        if m.anbieter_kunde:
            daten["customer"] = m.anbieter_kunde
        elif m.email:
            daten["customer_email"] = m.email
        r = preise.fuer_mandant(m)
        module = {mod.schluessel: mod for mod in Modul.objects.all()}
        for i, p in enumerate(r["positionen"]):
            daten.update(self._preisdaten(f"line_items[{i}]", module[p["schluessel"]], m))
            daten[f"line_items[{i}][quantity]"] = str(p["menge"])
        if m.rabatt_prozent:
            coupon = self._anfrage("POST", "coupons", {"percent_off": str(m.rabatt_prozent), "duration": "forever",
                                                       "name": f"Rabatt {m.rabatt_prozent} %"})
            daten["discounts[0][coupon]"] = coupon["id"]
        sitzung = self._anfrage("POST", "checkout/sessions", daten)
        return sitzung["url"]

    def addon_gebucht(self, m, buchung):
        if not m.anbieter_abo:
            return
        daten = {"subscription": m.anbieter_abo, "quantity": str(buchung.menge), "proration_behavior": "create_prorations"}
        daten.update({k.replace("x[price_data]", "price_data"): v for k, v in self._preisdaten("x", buchung.modul, m).items()})
        item = self._anfrage("POST", "subscription_items", daten)
        buchung.anbieter_id = item["id"]
        buchung.save(update_fields=["anbieter_id"])

    def addon_gekuendigt(self, m, buchung):
        if buchung.anbieter_id:  # zum Periodenende: Stripe rechnet ab dann nicht mehr ab
            self._anfrage("DELETE", f"subscription_items/{buchung.anbieter_id}?proration_behavior=none")

    def kuendigen(self, m):
        if m.anbieter_abo:
            self._anfrage("POST", f"subscriptions/{m.anbieter_abo}", {"cancel_at_period_end": "true"})


def anbieter():
    if settings.STRIPE_SECRET_KEY:
        return Stripe(settings.STRIPE_SECRET_KEY)
    return Simulation()


def abo_aktivieren(m, start):
    m.status = Mandant.AKTIV
    m.test_bis = None
    m.gekuendigt_zum = None
    m.abgelaufen_seit = None
    m.periode_bis = preise.periode_ende(start, m.intervall)
    m.save()
    Ereignis.objects.create(mandant=m, wer="Zahlung", art="abo_aktiv", text=f"Abo aktiv bis {m.periode_bis:%d.%m.%Y}")


# ---------- Stripe-Webhook ----------

def signatur_pruefen(rumpf, kopf, geheim, toleranz=300):
    """Stripe-Signatur (Header Stripe-Signature: t=…,v1=…) prüfen."""
    teile = dict(t.split("=", 1) for t in (kopf or "").split(",") if "=" in t)
    try:
        zeit = int(teile.get("t", "0"))
    except ValueError:
        return False
    if not geheim or abs(time.time() - zeit) > toleranz:
        return False
    erwartet = hmac.new(geheim.encode(), f"{zeit}.".encode() + rumpf, hashlib.sha256).hexdigest()
    signaturen = [v for k, v in (t.split("=", 1) for t in (kopf or "").split(",") if "=" in t) if k == "v1"]
    return any(hmac.compare_digest(erwartet, s) for s in signaturen)


def webhook_verarbeiten(ereignis):
    """Stripe-Ereignis anwenden. -> Text fürs Protokoll."""
    art = ereignis.get("type", "")
    obj = (ereignis.get("data") or {}).get("object") or {}
    nr = (obj.get("metadata") or {}).get("mandant") or obj.get("client_reference_id")
    m = None
    if nr:
        m = Mandant.objects.filter(nr=int(nr)).first()
    elif obj.get("customer"):
        m = Mandant.objects.filter(anbieter_kunde=obj["customer"]).first()
    if m is None and obj.get("subscription"):
        m = Mandant.objects.filter(anbieter_abo=obj["subscription"]).first()
    if m is None:
        return f"{art}: keine Firma zugeordnet"
    if art == "checkout.session.completed":
        m.anbieter_kunde = obj.get("customer") or m.anbieter_kunde
        m.anbieter_abo = obj.get("subscription") or m.anbieter_abo
        m.zahlungsart = "Stripe"
        m.save()
        abo_aktivieren(m, timezone.localdate())
    elif art == "invoice.paid":
        von = datetime.fromtimestamp(obj.get("period_start", time.time())).date()
        bis = datetime.fromtimestamp(obj.get("period_end", time.time())).date()
        if not AboRechnung.objects.filter(anbieter_id=obj.get("id", "")).exists():
            betrag = Decimal(obj.get("subtotal", 0)) / 100
            rechnung_anlegen(m, [{"name": "Autivo-Abo laut Stripe-Rechnung", "menge": 1, "einzel": betrag,
                                  "summe": betrag}], von, bis, bezahlt=True, anbieter_id=obj.get("id", ""),
                             rabatt_prozent=0)
        if m.status in (Mandant.TEST, Mandant.ABGELAUFEN):
            abo_aktivieren(m, von)
        elif bis and (m.periode_bis is None or bis > m.periode_bis):
            m.periode_bis = bis
            m.save(update_fields=["periode_bis"])
    elif art == "invoice.payment_failed":
        Ereignis.objects.create(mandant=m, wer="Stripe", art="zahlung_fehlgeschlagen", text=obj.get("id", ""))
    elif art == "customer.subscription.deleted":
        m.status = Mandant.ABGELAUFEN
        m.abgelaufen_seit = timezone.localdate()
        m.save()
    Ereignis.objects.create(mandant=m, wer="Stripe", art="webhook", text=art)
    return f"{art}: Firma {m.nr}"
