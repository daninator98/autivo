"""Harte Trennung: Portal-Benutzer kommen ausschließlich an /portal/ heran, egal welche Adresse sie aufrufen."""
from django.contrib.auth import logout
from django.shortcuts import redirect

ERLAUBT = ("/portal/", "/static/", "/abmelden/", "/anmelden/", "/passwort/", "/downloads/", "/sw.js", "/manifest.webmanifest", "/offline/", "/design/", "/touren/fahrer/anmelden/")


def portal_zugang(user):
    if not getattr(user, "is_authenticated", False):
        return None
    try:
        return user.portalzugang
    except Exception:  # RelatedObjectDoesNotExist: interner Benutzer
        return None


class PortalTrennungMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(request, "shop", None) is not None:  # Firmen-Shop: eigene Regeln (shop/)
            return self.get_response(request)
        zugang = portal_zugang(request.user)
        if zugang is not None:
            if not zugang.aktiv or not zugang.kunde.aktiv:
                logout(request)
                return redirect("login")
            request.portal_kunde = zugang.kunde
            if not request.path.startswith(ERLAUBT):
                return redirect("portal:start")
        return self.get_response(request)
