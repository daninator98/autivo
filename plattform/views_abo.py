"""Einstellungen → Abo & Module (nur Chef): Paket, Add-ons dazubuchen/kündigen, Zahlungsdaten, Rechnungen,
Kündigung, Datenexport, Support-Freigabe."""
import json

from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from kern.rollen import CHEF, rolle

from . import abo as vorgang
from . import fernwartung, module, preise, zahlung
from . import mandant as mandanten
from .models import AboRechnung, Ereignis, Mandant, Modul


def _mandant(request):
    """Plattform-Eintrag der aktiven Firma (Firma 1 = eigener Betrieb)."""
    m = getattr(request, "mandant", None) or mandanten.aktueller()
    if m is None:
        m = Mandant.objects.select_related("grundpaket").filter(nr=1).first()
    if m is None:
        raise Http404("Plattform nicht eingerichtet (manage.py plattform_einrichten)")
    return m


def _wer(request):
    return request.user.get_username()


@rolle(CHEF)
def abo(request):
    m = _mandant(request)
    heute = timezone.localdate()
    if m.eigenbetrieb:
        return render(request, "plattform/abo.html", {"m": m, "eigenbetrieb": True})
    aktiv, frueher = module.bausteine_von(m, heute)
    buchungen = list(m.buchungen.select_related("modul"))
    gebucht = {b.modul_id: b for b in buchungen if b.bis is None or b.bis >= heute}
    angebote = []
    for mod in Modul.objects.filter(kategorie=Modul.ADDON, aktiv=True):
        from .bereitstellung import pruefe_voraussetzung

        b = gebucht.get(mod.pk)
        enthalten = m.grundpaket.kategorie == Modul.KOMPLETT and preise.enthalten_in_komplett(mod)
        angebote.append({"modul": mod, "buchung": b, "enthalten": enthalten,
                         "moeglich": pruefe_voraussetzung(m, mod) and not enthalten,
                         "gekuendigt": b is not None and b.bis is not None,
                         "nur_lesen": any(x in frueher for x in mod.bausteinliste)})
    hervor = request.GET.get("modul") or ""
    baustein = request.GET.get("baustein")
    if baustein and not hervor:
        mod = module.modul_fuer_baustein(baustein, m.grundpaket)
        hervor = mod.schluessel if mod else ""
    rechnung = preise.fuer_mandant(m, heute)
    anbieter = zahlung.anbieter()
    return render(request, "plattform/abo.html", {
        "m": m, "angebote": angebote, "rechnung": rechnung, "hervor": hervor,
        "status": module.mandant_status(m, heute), "anbieter": anbieter,
        "rechnungen": AboRechnung.objects.filter(mandant=m)[:24],
        "support_log": Ereignis.objects.filter(mandant=m, art__startswith="support")[:20],
        "benutzer_frei": module.benutzer_frei(m), "benutzer_erlaubt": module.benutzer_erlaubt(m),
        "jahrespreis": preise.fuer_mandant(m, heute, intervall="jahr"),
        "zweifaktor": _zweifaktor_aktiv(request), "now": timezone.now(), "fernwartung": fernwartung.einstellungen()})


def _zweifaktor_aktiv(request):
    from .models import ZweiFaktor

    return ZweiFaktor.objects.filter(mandant_nr=mandanten.aktuelle_nr(), benutzer_id=request.user.pk, aktiv=True).exists()


@require_POST
@rolle(CHEF)
def addon_buchen(request, schluessel):
    m = _mandant(request)
    mod = get_object_or_404(Modul, schluessel=schluessel, kategorie=Modul.ADDON)
    try:
        vorgang.addon_buchen(m, mod, request.POST.get("menge") or 1, wer=_wer(request))
    except (vorgang.AboFehler, zahlung.ZahlungFehler) as f:
        messages.error(request, str(f))
    else:
        messages.success(request, f"„{mod.name}“ ist ab sofort freigeschaltet.")
    return redirect("plattform:abo")


@require_POST
@rolle(CHEF)
def addon_kuendigen(request, pk):
    m = _mandant(request)
    b = get_object_or_404(m.buchungen, pk=pk, bis__isnull=True)
    try:
        zum = vorgang.addon_kuendigen(m, b, wer=_wer(request))
    except zahlung.ZahlungFehler as f:
        messages.error(request, str(f))
    else:
        messages.success(request, f"„{b.modul.name}“ ist gekündigt zum {zum:%d.%m.%Y}. Danach bleiben die Daten "
                                  "erhalten, sind aber nur noch lesbar. Erneutes Buchen schaltet alles wieder frei.")
    return redirect("plattform:abo")


@require_POST
@rolle(CHEF)
def intervall(request):
    m = _mandant(request)
    wert = request.POST.get("intervall")
    if wert in (Mandant.MONAT, Mandant.JAHR) and m.status in (Mandant.TEST, Mandant.ABGELAUFEN):
        m.intervall = wert
        m.save(update_fields=["intervall"])
        Ereignis.objects.create(mandant=m, wer=_wer(request), art="intervall", text=wert)
    elif wert in (Mandant.MONAT, Mandant.JAHR):
        messages.info(request, "Die Abrechnungsart lässt sich bei laufendem Abo zum Periodenende über den Support ändern.")
    return redirect("plattform:abo")


@require_POST
@rolle(CHEF)
def gutschein(request):
    m = _mandant(request)
    try:
        g = vorgang.gutschein_einloesen(m, request.POST.get("code"), wer=_wer(request))
    except vorgang.AboFehler as f:
        messages.error(request, str(f))
    else:
        messages.success(request, f"Gutschein eingelöst: {g.rabatt_prozent} % Rabatt.")
    return redirect("plattform:abo")


@require_POST
@rolle(CHEF)
def zahlung_starten(request):
    """Zahlungsdaten hinterlegen / jetzt buchen -> Checkout des Anbieters (Karte oder SEPA-Lastschrift)."""
    m = _mandant(request)
    try:
        ziel = zahlung.anbieter().checkout_url(request, m, request.build_absolute_uri(reverse("plattform:abo") + "?bezahlt=1"),
                                               request.build_absolute_uri(reverse("plattform:abo")))
    except zahlung.ZahlungFehler as f:
        messages.error(request, str(f))
        return redirect("plattform:abo")
    return redirect(ziel)


@rolle(CHEF)
def zahlung_simulation(request):
    """Ersatz für den Checkout-Dialog, solange kein Zahlungsanbieter eingerichtet ist (Testmodus)."""
    m = _mandant(request)
    anbieter = zahlung.anbieter()
    if not isinstance(anbieter, zahlung.Simulation):
        raise Http404
    if request.method == "POST":
        art = "Kreditkarte (Simulation)" if request.POST.get("art") == "karte" else "SEPA-Lastschrift (Simulation)"
        anbieter.bestaetigt(m, art)
        Ereignis.objects.create(mandant=m, wer=_wer(request), art="zahlung", text=art)
        messages.success(request, "Vielen Dank! Ihr Abo ist aktiv.")
        return redirect("plattform:abo")
    return render(request, "plattform/zahlung_simulation.html", {"m": m, "rechnung": preise.fuer_mandant(m)})


@require_POST
@rolle(CHEF)
def kuendigen(request):
    m = _mandant(request)
    if request.POST.get("bestaetigt") != "ja":
        messages.error(request, "Bitte die Kündigung bestätigen.")
        return redirect("plattform:abo")
    try:
        zum = vorgang.kuendigen(m, wer=_wer(request))
    except zahlung.ZahlungFehler as f:
        messages.error(request, str(f))
    else:
        messages.success(request, f"Gekündigt zum {zum:%d.%m.%Y}. Danach sind Ihre Daten noch 60 Tage lesbar und "
                                  "exportierbar.")
    return redirect("plattform:abo")


@require_POST
@rolle(CHEF)
def kuendigung_zurueck(request):
    try:
        vorgang.kuendigung_zuruecknehmen(_mandant(request), wer=_wer(request))
    except vorgang.AboFehler as f:
        messages.error(request, str(f))
    return redirect("plattform:abo")


@require_POST
@rolle(CHEF)
def support(request):
    tage = request.POST.get("tage", "0")
    tage = int(tage) if tage in ("0", "1", "7") else 0
    vorgang.support_erlauben(_mandant(request), tage, wer=_wer(request))
    messages.success(request, "Support-Zugang erlaubt." if tage else "Support-Zugang entzogen.")
    return redirect("plattform:abo")


@rolle(CHEF)
def rechnung(request, pk):
    r = get_object_or_404(AboRechnung, pk=pk, mandant=_mandant(request))
    return render(request, "plattform/rechnung.html", {"r": r, "druck_zurueck": reverse("plattform:abo"),
                                                       "anbieter": anbieter_daten()})


def anbieter_daten():
    """Rechnungssteller der Abo-Rechnungen (AUTIVO_ANBIETER_* in daten/einstellungen.env)."""
    import os

    return {"name": os.environ.get("AUTIVO_ANBIETER_NAME", "Autivo – [Firmenname eintragen]"),
            "adresse": os.environ.get("AUTIVO_ANBIETER_ADRESSE", "[Anschrift eintragen]").replace("|", chr(10)),
            "ustid": os.environ.get("AUTIVO_ANBIETER_USTID", "")}


@rolle(CHEF)
def export(request):
    """Alle Daten der Firma als ZIP (CSV je Tabelle, Excel-tauglich)."""
    from .export import export_zip

    m = _mandant(request)
    Ereignis.objects.create(mandant=m, wer=_wer(request), art="export")
    antwort = HttpResponse(export_zip(), content_type="application/zip")
    antwort["Content-Disposition"] = f'attachment; filename="autivo-export-{m.kennung}-{timezone.localdate():%Y-%m-%d}.zip"'
    return antwort


@csrf_exempt
@require_POST
def stripe_webhook(request):
    if not zahlung.signatur_pruefen(request.body, request.headers.get("Stripe-Signature", ""),
                                    settings.STRIPE_WEBHOOK_SECRET):
        return HttpResponseBadRequest("Signatur ungültig")
    try:
        ereignis = json.loads(request.body.decode())
    except ValueError:
        return HttpResponseBadRequest("kein JSON")
    zahlung.webhook_verarbeiten(ereignis)
    return HttpResponse("ok")


def status(request):
    """Statusseite für Überwachung (Uptime-Monitor): prüft beide Datenbanken. Keine internen Daten."""
    from django.db import connections
    from django.http import JsonResponse

    ergebnis = {"status": "ok", "version": settings.AUTIVO_VERSION}
    for alias in ("default", "zentrale"):
        try:
            with connections[alias].cursor() as c:
                c.execute("SELECT 1")
            ergebnis[alias] = "ok"
        except Exception:  # noqa: BLE001 – jede DB-Störung zählt
            ergebnis[alias], ergebnis["status"] = "fehler", "gestoert"
    return JsonResponse(ergebnis, status=200 if ergebnis["status"] == "ok" else 503)
