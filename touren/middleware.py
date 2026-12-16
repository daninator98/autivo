"""Reine Fahrer (nur Rolle „Fahrer“) erreichen nur die Fahrer-App – alles andere leitet dorthin um."""
from django.shortcuts import redirect

from kern.rollen import ist_nur_fahrer

ERLAUBT = ("/touren/fahrer/", "/static/", "/abmelden/", "/anmelden/", "/sw.js", "/manifest.webmanifest", "/offline/",
           "/design/", "/api/app/", "/thema/", "/ueber/")


class FahrerTrennungMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(request, "shop", None) is not None:  # Firmen-Shop: eigene Regeln (shop/)
            return self.get_response(request)
        if not request.path.startswith(ERLAUBT) and ist_nur_fahrer(getattr(request, "user", None)):
            return redirect("touren:fahrer")
        return self.get_response(request)
