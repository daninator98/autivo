"""Wurzel-URLs, wenn die Anfrage über einen Webseiten-Host kommt (AUTIVO_WEBSEITE_HOSTS)."""
from django.conf import settings
from django.http import Http404, HttpResponseRedirect
from django.urls import include, path


def zur_app(pfad):
    """Direkt eingetippte App-Adressen (z. B. autivode.online/anmelden/) auf die App-Adresse umleiten."""
    def umleiten(request):
        if not settings.AUTIVO_APP_URL:  # ohne App-Adresse würde das auf sich selbst zeigen
            raise Http404
        return HttpResponseRedirect(settings.AUTIVO_APP_URL + pfad)
    return umleiten


urlpatterns = [
    path("registrieren/", zur_app("/registrieren/")),
    path("betreiber/", zur_app("/betreiber/anmelden/")),
    path("app/", zur_app("/")),
    path("", include("webseite.urls")),
]
