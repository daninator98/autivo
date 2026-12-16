"""Zwei Middlewares:

MandantMiddleware (ganz vorn, vor Sitzung und Anmeldung): bestimmt die Firma der Anfrage und schaltet die
Datenbank um. Quelle in dieser Reihenfolge: öffentlicher Link /f/<kennung>/…, Geräte-Token m<Nr>.… (nur /api/app/),
signiertes Cookie `autivo_firma`. Ohne Angabe: Firma Nr. 1. Die Sitzung liegt in der Datenbank der Firma – ein
Sitzungs-Cookie einer anderen Firma ist dort schlicht unbekannt.

ModulMiddleware (nach der Anmeldung): Seiten nicht gebuchter Module sind gesperrt (Hinweis + „Jetzt dazubuchen“),
gekündigte oder abgelaufene nur lesbar (GET). Das gilt für Seiten und API gleichermaßen.
"""
import re

from django.conf import settings
from django.core import signing
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import get_script_prefix, set_script_prefix, set_urlconf

from kern.rollen import CHEF

from . import mandant as mandanten
from . import module

COOKIE = "autivo_firma"
SUPPORT_PRAEFIX = "support.m"  # Benutzername des Support-Zugangs in einer Firma: support.m<Nr>
SALZ = "autivo.firma"
OEFFENTLICH = re.compile(r"^/f/(?P<kennung>[a-z0-9-]{2,40})(?P<rest>/.*)$")
# Diese Pfade bleiben bei gesperrten/abgelaufenen Firmen erreichbar
IMMER_FREI = ("/anmelden/", "/abmelden/", "/passwort/", "/static/", "/einstellungen/abo", "/einrichtung/",
              "/registrieren/", "/zahlung/stripe/",
              "/manifest.webmanifest", "/sw.js", "/offline/", "/api/app/konfig.json", "/design/", "/status/",
              "/zweifaktor/")


def cookie_wert(nr):
    return signing.dumps(int(nr), salt=SALZ)


def cookie_lesen(wert):
    try:
        return int(signing.loads(wert, salt=SALZ, max_age=400 * 86400))
    except (signing.BadSignature, ValueError, TypeError):
        return None


def mandant_laden(**filter_):
    from django.db import DatabaseError

    from .models import Mandant

    try:
        return Mandant.objects.select_related("grundpaket").filter(**filter_).first()
    except DatabaseError:  # Plattform-Datenbank (noch) nicht eingerichtet: alles wie bisher
        return None


def webseiten_host(request):
    hosts = getattr(settings, "AUTIVO_WEBSEITE_HOSTS", [])
    return bool(hosts) and request.get_host().split(":")[0].lower() in hosts


class MandantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.mandant = None  # plattform.models.Mandant der Anfrage (None = Firma 1 ohne Plattform-Eintrag)
        request.firma_cookie = None
        request.shop = None  # shop.hosts.ShopHost, wenn die Anfrage an einen Firmen-Shop geht
        praefix_vorher = get_script_prefix()
        try:
            if webseiten_host(request):
                request.urlconf = "webseite.urls_host"
                set_urlconf("webseite.urls_host")
                return self.get_response(request)
            from shop import hosts as shop_hosts

            sh = shop_hosts.erkennen(shop_hosts.host_von(request))
            if sh is not None:
                return self._shop(request, sh)
            if request.path.startswith(("/betreiber/", "/web/", "/static/")):
                return self.get_response(request)
            m = self._bestimmen(request)
            if m is not None and not m.ist_haupt:
                if not m.db_bereit:
                    return render(request, "plattform/hinweis.html", {
                        "titel": "Wird eingerichtet", "text": "Diese Firma wird gerade eingerichtet. Bitte in einer "
                        "Minute erneut versuchen."}, status=503)
                mandanten.umschalten(m)
            request.mandant = m
            antwort = self.get_response(request)
            if request.firma_cookie is not None:
                antwort.set_cookie(COOKIE, cookie_wert(request.firma_cookie), max_age=400 * 86400, httponly=True,
                                   samesite="Lax", secure=request.is_secure())
            return antwort
        finally:
            mandanten.zuruecksetzen()
            set_script_prefix(praefix_vorher)

    def _shop(self, request, sh):
        """Anfrage an einen Firmen-Shop: Datenbank der Firma, eigene URLs (shop/urls_host.py), keine Firmen-Cookies."""
        from django.http import HttpResponsePermanentRedirect

        if sh.art == "umleiten":
            return HttpResponsePermanentRedirect(f"https://{sh.ziel}{request.get_full_path()}")
        m = sh.mandant
        if not m.ist_haupt:
            if not m.db_bereit:
                from shop.middleware import neutrale_seite

                return neutrale_seite(503)
            mandanten.umschalten(m)
        request.mandant, request.shop = m, sh
        request.urlconf = "shop.urls_host"
        set_urlconf("shop.urls_host")
        return self.get_response(request)

    def _bestimmen(self, request):
        treffer = OEFFENTLICH.match(request.path_info)
        if treffer:
            m = mandant_laden(kennung=treffer["kennung"])
            if m is not None:
                # /f/<kennung>/termin/ -> /termin/ in der Datenbank der Firma; erzeugte Links behalten das Präfix
                request.path_info = treffer["rest"]
                request.oeffentlich_praefix = f"/f/{m.kennung}"
                set_script_prefix(f"/f/{m.kennung}/")
                return m
        if request.path.startswith("/api/app/"):
            kopf = request.META.get("HTTP_AUTHORIZATION", "")
            t = re.match(r"^Bearer m(\d+)\.", kopf)
            if t:
                return mandant_laden(nr=int(t.group(1)))
        nr = cookie_lesen(request.COOKIES.get(COOKIE, ""))
        if nr:
            return mandant_laden(nr=nr) or mandant_laden(nr=1)
        return mandant_laden(nr=1)


class ModulMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(request, "shop", None) is not None:  # Shop prüft sein Modul selbst (shop/views_laden.py)
            return self.get_response(request)
        m = getattr(request, "mandant", None)
        if m is None or m.eigenbetrieb or request.path_info.startswith(IMMER_FREI) or getattr(request, "urlconf", None):
            return self.get_response(request)
        status = module.mandant_status(m)
        if status == module.GESPERRT:
            return render(request, "plattform/hinweis.html", {
                "titel": "Zugang gesperrt", "text": "Der Zugang dieser Firma ist gesperrt. Bitte wenden Sie sich an "
                "den Autivo-Support."}, status=403)
        baustein = module.baustein_zum_pfad(request.path_info)
        zugriff = module.zugriff(baustein, m)
        if not request.user.is_authenticated:
            # Ohne Anmeldung: geschützte Seiten leiten selbst zur Anmeldung um; öffentliche Seiten (Online-Termin)
            # einer Firma ohne dieses Modul gibt es schlicht nicht.
            if zugriff == module.GESPERRT and baustein == "online_termine":
                return render(request, "plattform/hinweis.html", {
                    "titel": "Nicht verfügbar", "text": "Die Online-Terminbuchung ist für diesen Betrieb nicht "
                    "freigeschaltet. Bitte vereinbaren Sie Ihren Termin telefonisch."}, status=404)
            return self.get_response(request)
        if request.user.get_username().startswith(SUPPORT_PRAEFIX):
            from django.contrib.auth import logout
            from django.utils import timezone

            if not m.support_erlaubt_bis or m.support_erlaubt_bis < timezone.now():
                logout(request)  # Freigabe des Kunden abgelaufen oder entzogen
                return render(request, "plattform/hinweis.html", {"titel": "Support-Zugang beendet", "text":
                              "Die Freigabe für den Support-Zugang ist abgelaufen."}, status=403)
        if (request.path_info == "/" and not m.einrichtung_fertig and request.method == "GET"
                and request.user.groups.filter(name=CHEF).exists()):
            from django.shortcuts import redirect

            return redirect("plattform:einrichtung")
        if zugriff == module.GESPERRT:
            if request.path_info.startswith("/api/") or request.headers.get("Accept", "").startswith("application/json"):
                return JsonResponse({"fehler": "Modul nicht gebucht", "baustein": baustein}, status=403)
            mod = module.modul_fuer_baustein(baustein, m.grundpaket)
            return render(request, "plattform/nicht_gebucht.html", {
                "baustein": module.BAUSTEIN_NAMEN.get(baustein, baustein), "modul": mod}, status=403)
        if zugriff == module.LESEND and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.path_info.startswith("/api/") or request.headers.get("Accept", "").startswith("application/json"):
                return JsonResponse({"fehler": "Nur lesen", "baustein": baustein}, status=403)
            if status == module.LESEND:
                text = ("Die Testphase ist abgelaufen bzw. das Abo beendet – Ihre Daten sind nur noch lesbar. "
                        "Unter Einstellungen → Abo & Module können Sie Autivo buchen.")
            else:
                text = ("Dieses Modul ist gekündigt – die Daten bleiben erhalten, sind aber nur noch lesbar. "
                        "Unter Einstellungen → Abo & Module können Sie es wieder dazubuchen.")
            return render(request, "plattform/hinweis.html", {"titel": "Nur lesen", "text": text,
                                                               "abo_link": True}, status=403)
        request.nur_lesen = zugriff == module.LESEND
        return self.get_response(request)
