"""Anmeldung mit Schutz gegen Passwort-Raten.

Nach 5 Fehlversuchen wird der Benutzername gesperrt (Dauer: `Firma.anmeldesperre_minuten`, Standard 15),
nach 20 Fehlversuchen auch die IP-Adresse (Schutz gegen das Durchprobieren vieler Namen).
Ein abgelaufenes Startpasswort (siehe `kern/passwort.py`) wird abgewiesen.
"""
from django import forms
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.forms import AuthenticationForm
from django.core.cache import cache
from django.utils import timezone

MAX_NAME, MAX_IP, SPERRE_SEKUNDEN = 5, 20, 15 * 60  # SPERRE_SEKUNDEN: Vorgabe, falls keine Firma gepflegt


def sperre_minuten():
    from .models import Firma

    return Firma.laden().anmeldesperre_minuten or SPERRE_SEKUNDEN // 60


def _ip(request):
    # Nur REMOTE_ADDR: X-Forwarded-For könnte ein Angreifer selbst setzen. Hinter dem Tunnel trägt der
    # Webserver (waitress mit trusted-proxy, siehe teilen.bat) hier bereits die echte Adresse ein.
    return (request.META.get("REMOTE_ADDR", "?") if request is not None else "?")[:64]


def _schluessel(art, wert):
    return f"anmeldung-fehler:{art}:{wert.lower()[:150]}"


class SichereAnmeldung(AuthenticationForm):
    username = forms.CharField(label="Benutzername oder Fahrer-Kürzel", max_length=150,
                               widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username",
                                                             "autocapitalize": "none", "spellcheck": "false"}))
    password = forms.CharField(label="Passwort oder PIN", strip=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    firma = forms.CharField(label="Firmenkennung", required=False, max_length=40,
                            help_text="Nur nötig, wenn sich Fahrer zum ersten Mal auf einem Gerät anmelden.",
                            widget=forms.TextInput(attrs={"autocapitalize": "none", "spellcheck": "false"}))

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Benutzername oder Passwort ist falsch.",
        "inactive": "Dieser Zugang ist gesperrt.",
        "gesperrt": "Zu viele Fehlversuche. Bitte in {minuten} Minuten erneut versuchen.",
        "abgelaufen": "Das Startpasswort ist abgelaufen. Bitte beim Administrator ein neues anfordern.",
    }

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        from .passwort import zugang_von

        zugang = zugang_von(user)
        if zugang is not None and zugang.abgelaufen:
            raise forms.ValidationError(self.error_messages["abgelaufen"], code="abgelaufen")

    def clean(self):
        name = (self.data.get("username") or "").strip()
        schluessel = [_schluessel("name", name), _schluessel("ip", _ip(self.request))]
        minuten = sperre_minuten()
        if cache.get(schluessel[0], 0) >= MAX_NAME or cache.get(schluessel[1], 0) >= MAX_IP:
            raise forms.ValidationError(self.error_messages["gesperrt"].format(minuten=minuten), code="gesperrt")
        try:
            ergebnis = super().clean()
        except forms.ValidationError:
            for s in schluessel:
                cache.set(s, cache.get(s, 0) + 1, minuten * 60)
            raise
        cache.delete(schluessel[0])
        return ergebnis


class AnmeldeAnsicht(auth_views.LoginView):
    form_class = SichereAnmeldung
    redirect_authenticated_user = True

    def dispatch(self, request, *args, **kwargs):
        # Wer noch ein Startpasswort hat, wird nicht weitergeleitet (sonst landet er sofort wieder auf „Passwort festlegen“),
        # sondern sieht das Anmeldeformular – so lässt sich der Benutzer wechseln. login() ersetzt dabei die alte Sitzung.
        from .passwort import zugang_von

        zugang = zugang_von(request.user)
        if zugang is not None and zugang.muss_aendern:
            self.redirect_authenticated_user = False
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        # Mehrere Firmen: vor der Passwortprüfung auf die Datenbank der Firma des Benutzers umschalten
        from plattform.anmeldung import firma_waehlen

        firma_waehlen(request)
        return super().post(request, *args, **kwargs)

    def get_success_url(self):
        """Fahrer ohne bestimmtes Ziel landen direkt in der Fahrer-App (dort ggf. erst eigene PIN festlegen)."""
        url = super().get_success_url()
        if not self.get_redirect_url() and hasattr(self.request.user, "fahrer_profil"):
            from django.urls import reverse

            return reverse("touren:fahrer")
        return url

    def form_valid(self, form):
        from plattform.views_zweifaktor import anmeldung_anhalten, eintrag

        if eintrag(form.get_user()) is not None:  # Zwei-Faktor aktiv: erst den Code abfragen
            return anmeldung_anhalten(self.request, form.get_user(), self.get_success_url())
        antwort = super().form_valid(form)
        from plattform.anmeldung import angemeldet

        angemeldet(self.request)
        from .passwort import protokolliere, zugang_von

        zugang = zugang_von(form.get_user())
        if zugang is not None and zugang.erste_anmeldung is None:
            zugang.erste_anmeldung = timezone.now()
            zugang.save(update_fields=["erste_anmeldung"])
            protokolliere(zugang.benutzer, "erste Anmeldung", von=zugang.benutzer)
        return antwort


class AbmeldeAnsicht(auth_views.LogoutView):
    def post(self, request, *args, **kwargs):
        antwort = super().post(request, *args, **kwargs)
        messages.success(request, "Sie wurden abgemeldet.")
        return antwort
