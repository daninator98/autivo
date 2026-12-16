"""Benutzerverwaltung (Chef) und „Eigenes Passwort festlegen“ (jeder angemeldete Benutzer).

Das Startpasswort wird nur in der direkten Antwort auf das Anlegen/Zurücksetzen angezeigt (kein Redirect, keine
Session, kein Cache) – danach ist es nirgends mehr zu sehen.
"""
from django import forms
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from .geraete import abmelden_ueberall, widerrufen
from .models import Firma, Geraet, Protokoll, Zugang
from .passwort import protokolliere, smtp_eingerichtet, startpasswort_setzen, zugang_von
from .rollen import ALLE_ROLLEN, CHEF, rolle

# --- Formulare ------------------------------------------------------------------------------------------------------


class BenutzerNeuForm(forms.Form):
    username = forms.RegexField(
        label="Benutzername", max_length=150, regex=r"^[\w.@+-]+$",
        error_messages={"invalid": "Nur Buchstaben, Ziffern und . @ + - _ (keine Leerzeichen)."},
        help_text="z. B. vorname.nachname – damit meldet sich die Person an.",
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "none", "spellcheck": "false"}))
    first_name = forms.CharField(label="Vorname", max_length=150, required=False)
    last_name = forms.CharField(label="Nachname", max_length=150, required=False)
    email = forms.EmailField(label="E-Mail", required=False, help_text="Für den Versand der Zugangsdaten (optional).")
    rollen = forms.MultipleChoiceField(label="Rollen", choices=[(r, r) for r in ALLE_ROLLEN],
                                       widget=forms.CheckboxSelectMultiple, required=False)
    startpasswort = forms.CharField(
        label="Startpasswort (optional)", required=False, strip=False,
        help_text="Leer lassen = Autivo erzeugt ein sicheres Passwort (empfohlen).",
        widget=forms.TextInput(attrs={"autocomplete": "new-password", "spellcheck": "false"}))
    mail_senden = forms.BooleanField(label="Zugangsdaten per E-Mail an den Benutzer senden", required=False)
    wie = forms.ModelChoiceField(
        label="Rechte übernehmen von", required=False, queryset=User.objects.filter(is_active=True).order_by("username"),
        help_text="Optional: Rollen, Startseite und Dashboard wie bei diesem Benutzer (angekreuzte Rollen kommen dazu).")

    def clean_username(self):
        name = self.cleaned_data["username"].strip()
        from plattform.anmeldung import name_vergeben

        if User.objects.filter(username__iexact=name).exists() or name_vergeben(name):
            raise ValidationError("Diesen Benutzernamen gibt es schon.")
        return name

    def clean(self):
        d = super().clean()
        if d.get("startpasswort"):
            probe = User(username=d.get("username", ""), first_name=d.get("first_name", ""),
                         last_name=d.get("last_name", ""), email=d.get("email", ""))
            try:
                validate_password(d["startpasswort"], probe)
            except ValidationError as e:
                self.add_error("startpasswort", e)
        if d.get("mail_senden") and not d.get("email"):
            self.add_error("email", "Für den Versand bitte eine E-Mail-Adresse angeben.")
        return d


class EinstellungenForm(forms.ModelForm):
    dashboard_rollen = forms.MultipleChoiceField(
        label="Dashboard sehen dürfen", required=False, widget=forms.CheckboxSelectMultiple,
        help_text="Das Dashboard zeigt Umsatz, offene Posten, Entwürfe und Kundennamen. Chef sieht es immer, Steuerberater nie.")

    class Meta:
        model = Firma
        fields = ["startpasswort_tage", "anmeldesperre_minuten", "dashboard_rollen", "start_badges"]

    def __init__(self, *args, **kwargs):
        from .dashboard import WAEHLBARE_ROLLEN

        super().__init__(*args, **kwargs)
        self.fields["dashboard_rollen"].choices = [(r, r) for r in WAEHLBARE_ROLLEN]
        self.initial["dashboard_rollen"] = [r for r in (self.instance.dashboard_rollen or "").split(",") if r]

    def clean_dashboard_rollen(self):
        return ",".join(self.cleaned_data["dashboard_rollen"])

    def clean_startpasswort_tage(self):
        tage = self.cleaned_data["startpasswort_tage"]
        if not 1 <= tage <= 90:
            raise ValidationError("Bitte 1 bis 90 Tage.")
        return tage

    def clean_anmeldesperre_minuten(self):
        minuten = self.cleaned_data["anmeldesperre_minuten"]
        if not 1 <= minuten <= 1440:
            raise ValidationError("Bitte 1 bis 1440 Minuten.")
        return minuten


class PasswortFestlegenForm(forms.Form):
    aktuelles = forms.CharField(label="Aktuelles Passwort", strip=False,
                                widget=forms.PasswordInput(attrs={"autocomplete": "current-password", "autofocus": True}))
    neu1 = forms.CharField(label="Neues Passwort", strip=False,
                           widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    neu2 = forms.CharField(label="Neues Passwort wiederholen", strip=False,
                           widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def __init__(self, user, *args, start=False, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        if start:
            self.fields["aktuelles"].label = "Startpasswort"

    def clean_aktuelles(self):
        wert = self.cleaned_data["aktuelles"]
        if not self.user.check_password(wert):
            raise ValidationError("Das aktuelle Passwort stimmt nicht.")
        return wert

    def clean(self):
        d = super().clean()
        neu1, neu2 = d.get("neu1"), d.get("neu2")
        if neu1 and neu2 and neu1 != neu2:
            self.add_error("neu2", "Die beiden neuen Passwörter stimmen nicht überein.")
        elif neu1:
            if d.get("aktuelles") and neu1 == d["aktuelles"]:
                self.add_error("neu1", "Das neue Passwort muss sich vom bisherigen unterscheiden.")
            else:
                try:
                    validate_password(neu1, self.user)
                except ValidationError as e:
                    self.add_error("neu1", e)
        return d


# --- Hilfen -----------------------------------------------------------------------------------------------------------


def _anmelde_url(request):
    return request.build_absolute_uri(reverse("login"))


def _mail(request, user, betreff, text):
    """Sendet nur über einen echten Mailserver; der Inhalt wird nirgends gespeichert. Gibt einen Hinweis zurück."""
    if not user.email:
        return "Keine E-Mail-Adresse hinterlegt – nichts gesendet."
    if not smtp_eingerichtet():
        return "Kein Mailserver (SMTP) eingerichtet – E-Mail nicht gesendet. Zugangsdaten bitte persönlich übergeben."
    try:
        send_mail(betreff, text, None, [user.email])
    except Exception:  # noqa: BLE001 – Fehlertext könnte Inhalt enthalten, daher nicht ausgeben
        return f"E-Mail an {user.email} konnte nicht gesendet werden. Zugangsdaten bitte persönlich übergeben."
    return ""


def _zugangsdaten_senden(request, user, passwort, gueltig_bis):
    firma = Firma.laden()
    text = (f"Hallo {user.first_name or user.username},\n\n"
            f"für Sie wurde ein Zugang zu Autivo ({firma.name}) eingerichtet.\n\n"
            f"Adresse:      {_anmelde_url(request)}\n"
            f"Benutzername: {user.username}\n"
            f"Startpasswort: {passwort}\n\n"
            f"Das Startpasswort gilt bis {timezone.localtime(gueltig_bis):%d.%m.%Y %H:%M} Uhr. Bei der ersten Anmeldung "
            f"legen Sie ein eigenes Passwort fest – vorher ist in Autivo nichts anderes möglich.\n\n"
            f"Viele Grüße\n{firma.name}")
    return _mail(request, user, "Ihr Zugang zu Autivo", text)


def _startpasswort_seite(request, user, passwort, zugang, hinweis="", gesendet=False, neu=False):
    antwort = render(request, "kern/benutzer_startpasswort.html", {
        "u": user, "passwort": passwort, "zugang": zugang, "hinweis": hinweis, "gesendet": gesendet, "neu": neu,
        "anmelde_url": _anmelde_url(request),
    })
    antwort["Cache-Control"] = "no-store"
    return antwort


# --- Benutzerverwaltung (Chef) ----------------------------------------------------------------------------------------


@rolle(CHEF)
def liste(request):
    benutzer = list(User.objects.order_by("-is_active", "username").prefetch_related("groups"))
    zugaenge = {z.benutzer_id: z for z in Zugang.objects.all()}
    for u in benutzer:
        u.z = zugaenge.get(u.pk)
        u.status = u.z.status if u.z else Zugang.AKTIV
        u.status_text = Zugang.STATUS_TEXT[u.status]
        u.rollen = ", ".join(g.name for g in u.groups.all())
        u.ist_portal = hasattr(u, "portalzugang")
    return render(request, "kern/benutzer_liste.html", {
        "benutzer": benutzer, "einstellungen": EinstellungenForm(instance=Firma.laden()),
        "smtp": smtp_eingerichtet(),
    })


@require_POST
@rolle(CHEF)
def einstellungen(request):
    form = EinstellungenForm(request.POST, instance=Firma.laden())
    if form.is_valid():
        form.save()
        messages.success(request, "Einstellungen gespeichert.")
    else:
        for fehler in form.errors.values():
            messages.error(request, " ".join(fehler))
    return redirect("benutzer_liste")


@never_cache
@sensitive_post_parameters("startpasswort")
@rolle(CHEF)
def neu(request):
    from plattform.module import benutzer_frei

    frei = benutzer_frei()
    if frei is not None and frei <= 0:
        messages.error(request, "Die Anzahl der Benutzer in Ihrem Paket ist erreicht. Unter Einstellungen → Abo & "
                                "Module können Sie weitere Benutzer dazubuchen.")
        return redirect("benutzer_liste")
    form = BenutzerNeuForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            user = User.objects.create_user(d["username"], email=d["email"], first_name=d["first_name"],
                                            last_name=d["last_name"])
            user.groups.set(Group.objects.filter(name__in=d["rollen"]))
            if d.get("wie"):
                rechte_uebernehmen(user, d["wie"], request.user, rollen_dazu=d["rollen"])
            passwort = startpasswort_setzen(user, request.user, d.get("startpasswort") or None, neu=True)
        zugang = user.zugang
        hinweis = _zugangsdaten_senden(request, user, passwort, zugang.start_gueltig_bis) if d["mail_senden"] else ""
        return _startpasswort_seite(request, user, passwort, zugang, hinweis, gesendet=d["mail_senden"] and not hinweis,
                                    neu=True)
    return render(request, "kern/benutzer_neu.html", {"form": form, "smtp": smtp_eingerichtet(),
                                                       "tage": Firma.laden().startpasswort_tage})


@rolle(CHEF)
def detail(request, pk):
    user = get_object_or_404(User, pk=pk)
    zugang = Zugang.objects.filter(benutzer=user).first()
    return render(request, "kern/benutzer_detail.html", {
        "u": user, "zugang": zugang, "status_text": zugang.status_text if zugang else Zugang.STATUS_TEXT[Zugang.AKTIV],
        "rollen": ", ".join(user.groups.values_list("name", flat=True)) or "–",
        "verlauf": Protokoll.objects.filter(modell="Zugang", objekt_id=str(user.pk)).select_related("benutzer")[:50],
        "smtp": smtp_eingerichtet(), "darf_zuruecksetzen": _darf_zuruecksetzen(request.user, user),
        "geraete": Geraet.objects.filter(benutzer=user)[:30],
        "alle_rollen": ALLE_ROLLEN, "eigene_rollen": set(user.groups.values_list("name", flat=True)),
        "andere": User.objects.filter(is_active=True).exclude(pk=user.pk).order_by("username"),
    })


@never_cache
@require_POST
@rolle(CHEF)
def geraete_abmelden(request, pk):
    """Chef: Benutzer auf allen Geräten und in allen Browsern abmelden (z. B. Handy verloren)."""
    user = get_object_or_404(User, pk=pk)
    if not _darf_zuruecksetzen(request.user, user):
        messages.error(request, "Das geht hier nicht – dich selbst meldest du unter „Meine Geräte“ ab.")
        return redirect("benutzer_detail", pk=pk)
    n_g, n_s = abmelden_ueberall(user, von=request.user)
    messages.success(request, f"{user.username} ist auf allen Geräten abgemeldet ({n_g} Geräte, {n_s} Sitzungen).")
    return redirect("benutzer_detail", pk=pk)


def rechte_uebernehmen(ziel, vorlage, von, rollen_dazu=()):
    """Rollen, Startseite und Dashboard-Einstellungen von `vorlage` auf `ziel` kopieren (Administrator-Status nie)."""
    from .models import Benutzereinstellung

    namen = set(vorlage.groups.values_list("name", flat=True)) | set(rollen_dazu)
    ziel.groups.set(Group.objects.filter(name__in=namen))
    quelle = Benutzereinstellung.objects.filter(benutzer=vorlage).first()
    if quelle:
        e = Benutzereinstellung.fuer(ziel)
        for feld in ("start_layout", "start_reihenfolge", "dashboard_reihenfolge", "dashboard_aus"):
            setattr(e, feld, getattr(quelle, feld))
        e.save()
    protokolliere(ziel, "rechte_kopiert", von, vorlage=vorlage.username, rollen=", ".join(sorted(namen)) or "–")


def rollen_setzen(ziel, rollen, von):
    alt = sorted(ziel.groups.values_list("name", flat=True))
    ziel.groups.set(Group.objects.filter(name__in=rollen))
    neu = sorted(ziel.groups.values_list("name", flat=True))
    if alt != neu:
        protokolliere(ziel, "rollen_geaendert", von, vorher=", ".join(alt) or "–", nachher=", ".join(neu) or "–")


@never_cache
@require_POST
@rolle(CHEF)
def rechte(request, pk):
    """Rollen eines Benutzers ändern oder alles von einem anderen Benutzer übernehmen."""
    user = get_object_or_404(User, pk=pk)
    if not _darf_zuruecksetzen(request.user, user):
        messages.error(request, "Die eigenen Rollen und die eines Administrators kann hier niemand ändern.")
        return redirect("benutzer_detail", pk=pk)
    with transaction.atomic():
        if request.POST.get("wie", "").isdigit():
            vorlage = get_object_or_404(User, pk=int(request.POST["wie"]))
            rechte_uebernehmen(user, vorlage, request.user)
            messages.success(request, f"Rollen, Startseite und Dashboard von {vorlage.username} übernommen.")
        else:
            rollen_setzen(user, [r for r in request.POST.getlist("rollen") if r in ALLE_ROLLEN], request.user)
            messages.success(request, "Rollen gespeichert.")
    return redirect("benutzer_detail", pk=pk)


def _darf_zuruecksetzen(admin, user):
    if user.pk == admin.pk:
        return False  # eigenes Passwort über „Passwort ändern“
    if user.is_superuser and not admin.is_superuser:
        return False  # Administratoren setzt nur ein Administrator zurück
    return True


@never_cache
@require_POST
@rolle(CHEF)
def zuruecksetzen(request, pk):
    user = get_object_or_404(User, pk=pk)
    if not _darf_zuruecksetzen(request.user, user):
        messages.error(request, "Dieses Passwort kannst du hier nicht zurücksetzen."
                       if user.pk != request.user.pk else "Dein eigenes Passwort änderst du unter „Passwort ändern“.")
        return redirect("benutzer_detail", pk=pk)
    with transaction.atomic():
        passwort = startpasswort_setzen(user, request.user)
    zugang = user.zugang
    mail = request.POST.get("mail_senden") == "1"
    hinweis = _zugangsdaten_senden(request, user, passwort, zugang.start_gueltig_bis) if mail else ""
    return _startpasswort_seite(request, user, passwort, zugang, hinweis, gesendet=mail and not hinweis)


# --- Eigenes Passwort festlegen (jeder angemeldete Benutzer) ----------------------------------------------------------


@never_cache
@sensitive_post_parameters("aktuelles", "neu1", "neu2")
@login_required
def passwort_festlegen(request):
    zugang = zugang_von(request.user)
    start = bool(zugang and zugang.muss_aendern)
    if start and zugang.abgelaufen:
        from django.contrib.auth import logout

        logout(request)
        messages.error(request, "Das Startpasswort ist abgelaufen. Bitte beim Administrator ein neues anfordern.")
        return redirect("login")
    form = PasswortFestlegenForm(request.user, request.POST or None, start=start)
    if request.method == "POST" and form.is_valid():
        user = request.user
        with transaction.atomic():
            user.set_password(form.cleaned_data["neu1"])
            user.save()
            if zugang is not None:
                zugang.muss_aendern, zugang.start_gueltig_bis, zugang.geaendert_am = False, None, timezone.now()
                zugang.save(update_fields=["muss_aendern", "start_gueltig_bis", "geaendert_am"])
            protokolliere(user, "Passwort geändert", von=user)
            # Neues Passwort: Geräte-Anmeldungen anderer Geräte enden (diese Sitzung und ihr Gerät bleiben)
            for g in Geraet.objects.filter(benutzer=user, widerrufen_am__isnull=True).exclude(pk=request.session.get("geraet") or 0):
                widerrufen(g, von=user)
        update_session_auth_hash(request, user)  # diese Sitzung bleibt, alle anderen sind damit abgemeldet
        _mail(request, user, "Ihr Autivo-Passwort wurde geändert",
              f"Hallo {user.first_name or user.username},\n\nIhr Passwort für Autivo wurde am "
              f"{timezone.localtime():%d.%m.%Y um %H:%M} Uhr geändert.\n\nWaren Sie das nicht? Bitte sofort beim "
              f"Administrator melden.")
        messages.success(request, "Passwort erfolgreich geändert.")
        return redirect("portal:start" if hasattr(user, "portalzugang") else "start")
    return render(request, "registration/passwort_festlegen.html", {"form": form, "start": start})
