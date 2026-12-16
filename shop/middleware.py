"""ShopHostMiddleware (ganz vorn):

* `/_shop/tls-freigabe?domain=…` – Abfrage des Webservers (Caddy On-Demand-TLS, nur von localhost): 200 nur für
  Shop-Domains, deren DNS nachweislich auf uns zeigt, und für Vorschau-Adressen. Sonst 404 – so stellt der Server
  nie Zertifikate für fremde Domains aus.
* Bei AUTIVO_SHOPS=1 (ALLOWED_HOSTS = *): prüft den Host selbst. Erlaubt sind die App-Hosts, Webseiten-Hosts,
  Vorschau-Adressen und eingetragene Shop-Domains; alles andere bekommt eine neutrale Fehlerseite (keine Firmendaten).
"""
from django.conf import settings
from django.http import HttpResponse, HttpResponseNotFound
from django.http.request import validate_host
from django.template.loader import render_to_string

from . import hosts

LOKAL = {"127.0.0.1", "::1"}


def neutrale_seite(status=404):
    return HttpResponse(render_to_string("shop/laden/neutral.html"), status=status,
                        headers={"X-Robots-Tag": "noindex, nofollow"})


class ShopHostMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/_shop/tls-freigabe":
            return self._tls(request)
        if settings.AUTIVO_SHOPS:
            host = hosts.host_von(request)
            if not (validate_host(host, settings.AUTIVO_APP_HOSTS) or host in settings.AUTIVO_WEBSEITE_HOSTS
                    or hosts.erkennen(host)):
                return neutrale_seite()
        return self.get_response(request)

    def _tls(self, request):
        if request.META.get("REMOTE_ADDR") not in LOKAL:
            return HttpResponseNotFound()
        domain = (request.GET.get("domain") or "").strip().lower().rstrip(".")
        treffer = hosts.erkennen(domain)
        if treffer is None:
            return HttpResponseNotFound()
        if treffer.art == "vorschau" or (treffer.art == "umleiten") or (treffer.domain and treffer.domain.tls_erlaubt):
            if treffer.art == "umleiten":
                from plattform.models import ShopDomain

                sd = ShopDomain.objects.filter(domain=domain).first()
                if sd is None or not sd.tls_erlaubt:
                    return HttpResponseNotFound()
            return HttpResponse("ok")
        return HttpResponseNotFound()
