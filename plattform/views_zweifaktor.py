"""Optionale Zwei-Faktor-Anmeldung für Benutzer einer Firma (empfohlen für Firmen-Admins)."""
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache

from . import limit, totp
from . import mandant as mandanten
from .models import ZweiFaktor

SITZUNG = "autivo_2fa_offen"


def eintrag(benutzer, nur_aktiv=True):
    q = ZweiFaktor.objects.filter(mandant_nr=mandanten.aktuelle_nr(), benutzer_id=benutzer.pk)
    return (q.filter(aktiv=True) if nur_aktiv else q).first()


def anmeldung_anhalten(request, benutzer, weiter):
    """Von der Anmeldeseite: Passwort stimmt, aber 2FA ist aktiv -> erst Code abfragen (noch NICHT angemeldet)."""
    request.session[SITZUNG] = {"id": benutzer.pk, "backend": getattr(benutzer, "backend", ""), "weiter": weiter,
                                "seit": timezone.now().timestamp()}
    return redirect("plattform:zweifaktor")


@never_cache
def code_eingeben(request):
    offen = request.session.get(SITZUNG)
    if not offen or timezone.now().timestamp() - offen.get("seit", 0) > 300:
        request.session.pop(SITZUNG, None)
        messages.error(request, "Bitte erneut anmelden.")
        return redirect("login")
    benutzer = get_user_model().objects.filter(pk=offen["id"], is_active=True).first()
    z = eintrag(benutzer) if benutzer else None
    fehler = ""
    if request.method == "POST":
        if limit.zu_viele(request, "2fa", 8, 900, schluessel=f"{mandanten.aktuelle_nr()}:{offen['id']}"):
            fehler = "Zu viele falsche Codes. Bitte in 15 Minuten erneut versuchen."
        elif z and totp.pruefen(z.geheim, request.POST.get("code")):
            request.session.pop(SITZUNG, None)
            benutzer.backend = offen.get("backend") or "django.contrib.auth.backends.ModelBackend"
            login(request, benutzer, backend=benutzer.backend)
            from .anmeldung import angemeldet

            angemeldet(request)
            weiter = offen.get("weiter") or "/"
            if not url_has_allowed_host_and_scheme(weiter, {request.get_host()}, request.is_secure()):
                weiter = "/"
            return redirect(weiter)
        else:
            fehler = "Der Code stimmt nicht."
    return render(request, "plattform/zweifaktor_code.html", {"fehler": fehler})


@never_cache
@login_required
def einrichten(request):
    z = eintrag(request.user, nur_aktiv=False)
    if request.method == "POST" and request.POST.get("aktion") == "aus":
        if z and z.aktiv and totp.pruefen(z.geheim, request.POST.get("code")):
            z.delete()
            messages.success(request, "Zwei-Faktor-Anmeldung ausgeschaltet.")
            return redirect("plattform:zweifaktor_einrichten")
        messages.error(request, "Zum Ausschalten bitte einen gültigen Code eingeben.")
    if z is None:
        z = ZweiFaktor.objects.create(mandant_nr=mandanten.aktuelle_nr(), benutzer_id=request.user.pk,
                                      geheim=totp.neues_geheimnis())
    if request.method == "POST" and request.POST.get("aktion") == "an" and not z.aktiv:
        if totp.pruefen(z.geheim, request.POST.get("code")):
            z.aktiv, z.seit = True, timezone.now()
            z.save()
            messages.success(request, "Zwei-Faktor-Anmeldung ist aktiv. Ab jetzt fragt Autivo nach dem Passwort einen Code ab.")
            return redirect("plattform:zweifaktor_einrichten")
        messages.error(request, "Der Code stimmt nicht – bitte die Uhrzeit am Handy prüfen und erneut versuchen.")
    return render(request, "plattform/zweifaktor_einrichten.html", {
        "z": z, "qr": None if z.aktiv else totp.qr_svg(z.geheim, request.user.get_username()),
        "geheim": None if z.aktiv else z.geheim})

