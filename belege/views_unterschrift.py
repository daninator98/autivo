"""Unterschrift an der Theke (siehe belege/unterschrift.py)."""
from django.contrib import messages
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from kern.models import Firma
from kern.rollen import BUERO, STEUERBERATER, THEKE, WERKSTATT, rolle
from kunden.models import Kunde

from . import unterschrift as u
from .models import Beleg, Unterschrift, Unterschriftanfrage


def _zurueck(anfrage):
    if anfrage.beleg_id:
        return reverse("belege:detail", args=[anfrage.beleg_id]) + "?details=1"
    return reverse("kunden:detail", args=[anfrage.kunde_id])


@require_POST
@rolle(THEKE, BUERO)
def anfordern(request, pk):
    beleg = get_object_or_404(Beleg, pk=pk)
    try:
        a = u.anfordern(request.user, beleg=beleg)
    except u.UnterschriftFehler as e:
        messages.error(request, str(e))
        return redirect(reverse("belege:detail", args=[pk]) + "?details=1")
    return redirect("belege:unterschrift_warten", pk=a.pk)


@require_POST
@rolle(THEKE, BUERO, WERKSTATT)
def einwilligung_anfordern(request, pk):
    a = u.anfordern(request.user, kunde=get_object_or_404(Kunde, pk=pk))
    return redirect("belege:unterschrift_warten", pk=a.pk)


@rolle(THEKE, BUERO, WERKSTATT)
def warten(request, pk):
    from artikel.etiketten import qr_svg

    a = get_object_or_404(Unterschriftanfrage.objects.select_related("beleg", "kunde"), pk=pk)
    if request.method == "POST" and u.offen(a):
        a.abgebrochen = True
        a.save(update_fields=["abgebrochen"])
        messages.info(request, "Unterschrift abgebrochen.")
        return redirect(_zurueck(a))
    if not u.offen(a):
        return redirect(_zurueck(a))
    link = u.link(a)
    return render(request, "belege/unterschrift_warten.html", {
        "a": a, "link": link, "qr": qr_svg(link), "hier": u.link(a, absolut=False)})


@rolle(THEKE, BUERO, WERKSTATT)
def status(request, pk):
    a = get_object_or_404(Unterschriftanfrage, pk=pk)
    return JsonResponse({"fertig": a.erledigt_am is not None, "abgebrochen": a.abgebrochen, "weiter": _zurueck(a)})


@rolle(THEKE, BUERO, WERKSTATT)
def tablet(request):
    """Theke-Tablet: wartet, bis an einem PC eine Unterschrift angefordert wird, und öffnet sie dann."""
    if request.GET.get("naechste"):
        a = u.naechste_fuers_tablet()
        return JsonResponse({"url": (u.link(a, absolut=False) + "?tablet=1") if a else ""})
    return render(request, "belege/unterschrift_tablet.html")


@rolle(THEKE, BUERO, WERKSTATT, STEUERBERATER)
def bild(request, pk):
    s = get_object_or_404(Unterschrift, pk=pk)
    return FileResponse(s.bild.open("rb"), content_type="image/png")


def oeffentlich(request, token):
    """Ohne Login: Unterschriftsseite (signierter Link, 30 Minuten gültig, nur solange offen)."""
    from werkstatt import spam

    a = u.aus_token(token)
    if a is None:
        raise Http404("Link ungültig oder abgelaufen")
    tablet = request.GET.get("tablet") == "1"
    zurueck = request.GET.get("tablet") == "0"     # am selben PC: danach zurück zur Warteseite
    fehler, fertig = "", None
    if request.method == "POST" and u.offen(a):
        if spam.zu_viele(request, "unterschrift", 30, 3600):
            fehler = "Zu viele Versuche. Bitte wenden Sie sich an unser Personal."
        else:
            try:
                fertig = u.unterschreiben(a, request.POST.get("unterschrift", ""), request.POST.get("name", ""),
                                          request.POST.getlist("kanal"))
            except u.UnterschriftFehler as e:
                fehler = str(e)
    kunde = a.kunde
    return render(request, "belege/unterschrift_oeffentlich.html", {
        "a": a, "b": a.beleg, "firma": Firma.laden(), "fehler": fehler, "fertig": fertig, "tablet": tablet,
        "zurueck": zurueck,
        "offen": u.offen(a), "kanaele": u.KANAELE, "name_vorschlag": (kunde.name if kunde and kunde.typ == "privat" else ""),
        "positionen": a.beleg.positionen.filter(ist_pfand=False) if a.beleg_id else [],
        "text": u.beleg_text(a.beleg) if a.beleg_id else u.einwilligung_text([k for k, _ in u.KANAELE])})
