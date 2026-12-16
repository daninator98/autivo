"""App „Mitarbeiter“: eigene Arbeitszeit stempeln (alle mit Zeiterfassung), Heute (Büro/Chef), gefahrene Strecke
(nur Chef – GPS-Daten sind personenbezogen), Paket für den Steuerberater (Büro, Steuerberater)."""
from datetime import date

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from kern.rollen import AZUBI, BUERO, CHEF, LAGER, STEUERBERATER, THEKE, WERKSTATT, hat_rolle, ist_nur_steuerberater, rolle
from touren import auswertung, zeiten
from touren.logik import fahrer_name
from touren.models import Tourfahrt

from . import logik

ALLE = (THEKE, LAGER, BUERO, WERKSTATT, AZUBI, STEUERBERATER)
STEMPELN = (THEKE, LAGER, BUERO, WERKSTATT, AZUBI)


def _tag(request):
    try:
        return date.fromisoformat(request.GET.get("tag", ""))
    except ValueError:
        return timezone.localdate()


@rolle(*ALLE)
def start(request):
    stb = ist_nur_steuerberater(request.user)
    team = hat_rolle(request.user, BUERO) and not stb
    tag = _tag(request) if team else timezone.localdate()
    eigen = None if stb else zeiten.fahrer_von(request.user)
    kontext = {"eigen": eigen, "team": team, "stb": stb, "chef": hat_rolle(request.user, CHEF), "tag": tag,
               "heute": tag == timezone.localdate(), "vortag": tag.fromordinal(tag.toordinal() - 1).isoformat(),
               "folgetag": tag.fromordinal(tag.toordinal() + 1).isoformat(), "monat": f"{tag.year}-{tag.month:02d}"}
    if eigen:
        tage = list(eigen.arbeitstage.filter(datum=timezone.localdate()).prefetch_related("pausen").order_by("beginn"))
        offen = zeiten.offener_tag(eigen)
        kontext["mein"] = {
            "offen": offen, "pause": bool(offen and any(p.ende is None for p in offen.pausen.all())),
            "netto": zeiten.dauer_text(sum((t.netto_sekunden(timezone.now()) or 0) for t in tage)) if tage else "",
            "beginn": timezone.localtime(tage[0].beginn) if tage else None,
        }
    if team:
        kontext["leute"] = logik.anwesenheit(tag)
        kontext["fahrten"] = logik.fahrten_am(tag)
    return render(request, "mitarbeiter/start.html", kontext)


@require_POST
@rolle(*STEMPELN)
def stempeln(request):
    f = zeiten.fahrer_von(request.user)
    if f is None:
        messages.error(request, "Für dich ist noch keine Zeiterfassung eingerichtet – bitte beim Chef melden.")
        return redirect("mitarbeiter:start")
    aktion = request.POST.get("aktion", "")
    try:
        tag = zeiten.stempeln(f, aktion)
    except zeiten.ZeitFehler as e:
        messages.error(request, str(e))
        return redirect("mitarbeiter:start")
    text = {"beginnen": "Arbeit begonnen – guten Start!", "pause": "Pause begonnen.", "pause_ende": "Pause beendet.",
            "beenden": f"Feierabend – heute {zeiten.dauer_text(tag.netto_sekunden())} gearbeitet."}
    messages.success(request, text.get(aktion, "Gespeichert."))
    return redirect("mitarbeiter:start")


@rolle(CHEF)
def strecke(request, pk):
    f = get_object_or_404(Tourfahrt.objects.select_related("fahrzeug", "fahrer"), pk=pk)
    if f.km_start is None:
        raise Http404
    from django.conf import settings

    daten = {**logik.strecke(f), "kacheln": settings.AUTIVO_KARTEN_KACHELN}
    return render(request, "mitarbeiter/strecke.html", {
        "f": f, "daten": daten, "fahrer": fahrer_name(f.fahrer), "quelle": settings.AUTIVO_KARTEN_QUELLE,
        "beginn": timezone.localtime(f.gestartet_am) if f.gestartet_am else None,
        "ende": timezone.localtime(f.beendet_am) if f.beendet_am else None,
        "zurueck": f"{reverse('mitarbeiter:start')}?tag={f.datum.isoformat()}"})


@rolle(BUERO, STEUERBERATER)
def paket(request):
    jahr, monat = auswertung.monat_aus(request.GET.get("monat") or request.POST.get("monat"))
    if request.method == "POST":
        if ist_nur_steuerberater(request.user):
            raise Http404
        try:
            n = auswertung.monat_mail(jahr, monat)
        except Exception as fehler:  # noqa: BLE001 – Mailserver gestört
            messages.error(request, f"E-Mail nicht gesendet: {fehler}")
        else:
            if n:
                messages.success(request, f"Paket mit {n} Dateien an die Steuerberatung gesendet.")
            else:
                messages.error(request, "Keine E-Mail-Adresse der Steuerberatung hinterlegt (Fahrer & Fahrten → Einstellungen) "
                                        "oder keine Daten im Monat.")
        return redirect(f"{reverse('mitarbeiter:monat')}?monat={jahr}-{monat:02d}")
    daten, name, _ = logik.paket(jahr, monat)
    antwort = HttpResponse(daten, content_type="application/zip")
    antwort["Content-Disposition"] = f'attachment; filename="{name}"'
    return antwort


@rolle(BUERO, STEUERBERATER)
def monat(request):
    jahr, monat_nr = auswertung.monat_aus(request.GET.get("monat"))
    m = logik.monatsuebersicht(jahr, monat_nr)
    vor = (jahr, monat_nr - 1) if monat_nr > 1 else (jahr - 1, 12)
    nach = (jahr, monat_nr + 1) if monat_nr < 12 else (jahr + 1, 1)
    from touren.models import Fahrereinstellung

    return render(request, "mitarbeiter/monat.html", {
        "m": m, "monat_param": f"{jahr}-{monat_nr:02d}", "vor": f"{vor[0]}-{vor[1]:02d}", "nach": f"{nach[0]}-{nach[1]:02d}",
        "stb": ist_nur_steuerberater(request.user), "stb_email": Fahrereinstellung.laden().stb_email,
        "tage": logik.tage_mit_zeiten(jahr, monat_nr)})


@rolle(BUERO, STEUERBERATER)
def tagesbericht(request):
    """Stunden aller Mitarbeiter an einem Tag: Druckansicht, PDF (?pdf=1) oder CSV (?format=csv)."""
    from touren.views_fahrten import _csv, _pdf_oder_druck

    tag = _tag(request)
    b = logik.tagesbericht(tag)
    name = f"Tagesbericht_{tag:%Y-%m-%d}"
    if request.GET.get("format") == "csv":
        return _csv(logik.tagesbericht_csv([b]), name)
    return _pdf_oder_druck(request, "mitarbeiter/druck_tag.html", {"b": b}, name)
