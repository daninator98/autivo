"""Selbst-Registrierung: Formular -> Bestätigungs-Mail -> Firma mit eigener Datenbank + Admin-Zugang, 30 Tage Test.
Danach Einrichtungsassistent. Ohne Anmeldung erreichbar (Liste in kern/test_anmeldung.py:OEFFENTLICH)."""
import hashlib
import secrets
import time

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.mail import send_mail
from django.db import DatabaseError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from kern.rollen import CHEF, rolle

from . import limit
from . import mandant as mandanten
from .bereitstellung import BereitstellungFehler, anlegen
from .models import Anmeldename, Ereignis, Modul, Registrierung


def _euro(wert):
    return f"{wert:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class RegistrierungForm(forms.Form):
    firma = forms.CharField(label="Firmenname", max_length=150)
    ansprechpartner = forms.CharField(label="Ihr Name", max_length=120)
    email = forms.EmailField(label="E-Mail (wird Ihr Benutzername)")
    telefon = forms.CharField(label="Telefon", max_length=40, required=False)
    paket = forms.ChoiceField(label="Paket", widget=forms.RadioSelect)
    addons = forms.MultipleChoiceField(label="Add-ons (in der Testphase kostenlos)", required=False,
                                       widget=forms.CheckboxSelectMultiple)
    gutschein = forms.CharField(label="Gutscheincode", max_length=40, required=False)
    agb = forms.BooleanField(label="Ich akzeptiere die AGB und den Auftragsverarbeitungsvertrag (AVV) und habe die "
                                   "Datenschutzhinweise gelesen.")
    website = forms.CharField(required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}))
    t = forms.CharField(required=False, widget=forms.HiddenInput)
    kaufen = forms.BooleanField(required=False, widget=forms.HiddenInput)
    intervall = forms.ChoiceField(choices=[("monat", "monatlich"), ("jahr", "jährlich")], required=False,
                                  widget=forms.HiddenInput)

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["paket"].choices = [(m.schluessel, f"{m.name} – {_euro(m.preis_monat)} / Monat")
                                        for m in Modul.objects.filter(kategorie__in=["grundpaket", "komplett"], aktiv=True)]
        self.fields["addons"].choices = [(m.schluessel, f"{m.name} (+{_euro(m.preis_monat)})")
                                         for m in Modul.objects.filter(kategorie="addon", aktiv=True, mengenbasiert=False)]
        if not self.is_bound:
            self.fields["t"].initial = str(int(time.time()))

    def clean_email(self):
        mail = self.cleaned_data["email"].strip().lower()
        if Anmeldename.objects.filter(name=mail).exists():
            raise forms.ValidationError("Für diese E-Mail-Adresse gibt es bereits einen Zugang.")
        return mail

    def clean(self):
        d = super().clean()
        # Spam-Schutz: verstecktes Feld muss leer bleiben, Ausfüllen dauert mindestens 3 Sekunden
        try:
            dauer = time.time() - int(d.get("t") or 0)
        except ValueError:
            dauer = 0
        if d.get("website") or dauer < 3:
            raise forms.ValidationError("Bitte das Formular noch einmal in Ruhe ausfüllen.")
        return d


@never_cache
def registrieren(request):
    vorwahl = request.GET.get("paket", "handel")
    form = RegistrierungForm(request.POST or None, initial={
        "paket": vorwahl, "addons": [a for a in request.GET.get("addons", "").split(",") if a],
        "kaufen": request.GET.get("kaufen") == "1", "intervall": "jahr" if request.GET.get("intervall") == "jahr" else "monat"})
    kaufen = (request.POST.get("kaufen") if request.method == "POST" else request.GET.get("kaufen")) in ("1", "True", "on")
    if request.method == "POST":
        if limit.zu_viele(request, "registrierung", 5, 3600):
            messages.error(request, "Zu viele Registrierungen von dieser Adresse. Bitte später erneut versuchen.")
        elif form.is_valid():
            d = form.cleaned_data
            token = secrets.token_urlsafe(32)
            reg = Registrierung.objects.create(
                firma=d["firma"], ansprechpartner=d["ansprechpartner"], email=d["email"], telefon=d["telefon"],
                grundpaket=Modul.objects.get(schluessel=d["paket"]), addons=",".join(d["addons"]),
                gutschein_code=d["gutschein"], token_hash=_hash(token), kaufen=bool(d.get("kaufen")),
                intervall=d.get("intervall") or "monat")
            link = request.build_absolute_uri(reverse("plattform:bestaetigen", args=[token]))
            send_mail("Autivo: Bitte E-Mail-Adresse bestätigen",
                      f"Hallo {reg.ansprechpartner},\n\nvielen Dank für Ihre Registrierung bei Autivo. Bitte bestätigen "
                      f"Sie Ihre E-Mail-Adresse – danach wird Ihr Zugang sofort eingerichtet:\n\n{link}\n\n"
                      "Der Link ist 3 Tage gültig. Falls Sie sich nicht registriert haben, ignorieren Sie diese Mail.",
                      settings.DEFAULT_FROM_EMAIL, [reg.email], fail_silently=True)
            from kern.passwort import smtp_eingerichtet

            return render(request, "plattform/registrieren_mail.html", {
                "email": reg.email, "testlink": link if (settings.DEBUG or settings.AUTIVO_TESTBETRIEB) and not smtp_eingerichtet() else ""})
    return render(request, "plattform/registrieren.html", {"form": form, "kaufen": kaufen})


@never_cache
def bestaetigen(request, token):
    """GET zeigt nur einen Knopf (Link-Vorschauen in Mailprogrammen lösen so nichts aus), POST legt die Firma an."""
    reg = Registrierung.objects.filter(token_hash=_hash(token)).select_related("grundpaket", "mandant").first()
    if reg is None or (reg.bestaetigt is None and reg.abgelaufen):
        return render(request, "plattform/hinweis.html", {"titel": "Link ungültig", "text": "Dieser Bestätigungslink "
                      "ist ungültig oder abgelaufen. Bitte registrieren Sie sich erneut."}, status=404)
    if reg.bestaetigt is not None:
        return render(request, "plattform/hinweis.html", {"titel": "Bereits bestätigt", "text": "Ihr Zugang ist schon "
                      "eingerichtet. Melden Sie sich mit Ihrer E-Mail-Adresse an."})
    if request.method != "POST":
        return render(request, "plattform/bestaetigen.html", {"reg": reg})
    if limit.zu_viele(request, "bestaetigen", 10, 3600):
        return render(request, "plattform/hinweis.html", {"titel": "Bitte warten", "text": "Zu viele Versuche."}, status=429)
    try:
        m, benutzer, passwort = anlegen(reg.firma, ansprechpartner=reg.ansprechpartner, email=reg.email,
                                        telefon=reg.telefon, grundpaket=reg.grundpaket,
                                        addons=[a for a in reg.addons.split(",") if a], gutschein=reg.gutschein_code or None,
                                        wer=f"Registrierung {reg.email}")
    except (BereitstellungFehler, DatabaseError) as f:
        return render(request, "plattform/hinweis.html", {"titel": "Einrichtung nicht möglich", "text": str(f)}, status=400)
    from django.utils import timezone

    reg.bestaetigt, reg.mandant = timezone.now(), m
    if reg.intervall == "jahr":
        m.intervall = "jahr"
        m.save(update_fields=["intervall"])
    reg.save(update_fields=["bestaetigt", "mandant"])
    request.firma_cookie = m.nr  # Anmeldeseite zeigt gleich die neue Firma
    antwort = render(request, "plattform/willkommen.html", {"m": m, "benutzer": benutzer, "passwort": passwort})
    antwort["Cache-Control"] = "no-store"
    return antwort


EINRICHTUNG = [
    ("firma", "Firmendaten prüfen", "Anschrift, Steuernummer, Bankverbindung für Belege", "firma"),
    ("design", "Logo und Farben", "Ihr Logo auf Belegen und in der Oberfläche", "design"),
    ("benutzer", "Mitarbeiter anlegen", "Zugänge für Ihr Team mit passenden Rollen", "benutzer_liste"),
    ("artikel", "Artikel importieren", "Artikel aus CSV übernehmen oder einzeln anlegen", "artikel:import"),
    ("kunden", "Ersten Kunden anlegen", "oder später direkt beim Verkauf", "kunden:liste"),
    ("abo", "Paket prüfen", "Add-ons dazubuchen, Zahlungsdaten hinterlegen", "plattform:abo"),
]


@rolle(CHEF)
def einrichtung(request):
    m = getattr(request, "mandant", None) or mandanten.aktueller()
    # Über „Jetzt kaufen“ registriert und noch nicht bezahlt -> nach der Einrichtung direkt zur Bezahlung
    kaufen = m is not None and m.status == m.TEST and Registrierung.objects.filter(mandant=m, kaufen=True).exists()
    if request.method == "POST" and m is not None:
        m.einrichtung_fertig = True
        m.save(update_fields=["einrichtung_fertig"])
        Ereignis.objects.create(mandant=m, wer=request.user.get_username(), art="einrichtung_fertig")
        if kaufen:
            messages.success(request, "Die Einrichtung ist abgeschlossen. Schließen Sie jetzt Ihre Buchung ab.")
            return redirect("plattform:abo")
        messages.success(request, "Willkommen bei Autivo! Die Einrichtung ist abgeschlossen.")
        return redirect("start")
    from django.urls import NoReverseMatch

    schritte = []
    for schluessel, titel, text, url in EINRICHTUNG:
        try:
            schritte.append({"titel": titel, "text": text, "url": reverse(url), "schluessel": schluessel})
        except NoReverseMatch:
            continue
    return render(request, "plattform/einrichtung.html", {"m": m, "schritte": schritte, "kaufen": kaufen})
