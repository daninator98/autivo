"""Benachrichtigungen: Übersicht/Protokoll, Vorlagen bearbeiten, Kontaktkanal + Einwilligung je Kunde, Abmeldelink."""
from django import forms
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from kern.models import Firma
from kern.rollen import BUERO, THEKE, WERKSTATT, rolle
from kunden.models import Kunde

from . import nachrichten, spam
from .models import Nachricht, Vorlage


class VorlageForm(forms.ModelForm):
    class Meta:
        model = Vorlage
        fields = ["aktiv", "betreff", "text", "whatsapp_vorlage", "whatsapp_sprache"]
        widgets = {"text": forms.Textarea(attrs={"rows": 9})}


@rolle(THEKE, BUERO, WERKSTATT)
def uebersicht(request):
    nachrichten.vorlagen_anlegen()
    status = request.GET.get("status", "")
    qs = Nachricht.objects.select_related("kunde", "termin", "auftrag").order_by("-erstellt")
    if status:
        qs = qs.filter(status=status)
    return render(request, "werkstatt/nachrichten.html", {
        "liste": qs[:200], "status": status, "status_wahl": Nachricht.STATUS,
        "wartend": Nachricht.objects.filter(status=Nachricht.WARTEND).count(),
        "fehler": Nachricht.objects.filter(status=Nachricht.FEHLER).count(),
        "vorlagen": Vorlage.objects.all(), "whatsapp_bereit": nachrichten.whatsapp_bereit(),
        "smtp": _smtp_eingerichtet(),
    })


def _smtp_eingerichtet():
    from django.conf import settings

    return settings.EMAIL_BACKEND.endswith("smtp.EmailBackend")


@rolle(BUERO)
@require_POST
def jetzt_senden(request):
    gesendet, uebersprungen, fehler = nachrichten.faellige_senden()
    messages.success(request, f"Gesendet: {gesendet} · übersprungen: {uebersprungen} · Fehler/später erneut: {fehler}")
    return redirect("werkstatt:nachrichten")


@rolle(BUERO)
@require_POST
def erneut(request, pk):
    n = get_object_or_404(Nachricht, pk=pk, status=Nachricht.FEHLER)
    n.status, n.versuche, n.senden_ab = Nachricht.WARTEND, 0, None
    n.save(update_fields=["status", "versuche", "senden_ab"])
    messages.success(request, "Nachricht wird erneut versucht.")
    return redirect("werkstatt:nachrichten")


@rolle(THEKE, BUERO, WERKSTATT)
def detail(request, pk):
    n = get_object_or_404(Nachricht.objects.select_related("kunde"), pk=pk)
    return render(request, "werkstatt/nachricht.html", {"n": n})


@rolle(BUERO)
def vorlage(request, pk):
    v = get_object_or_404(Vorlage, pk=pk)
    form = VorlageForm(request.POST or None, instance=v)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Vorlage „{v}“ gespeichert.")
        return redirect("werkstatt:nachrichten")
    return render(request, "formular.html", {
        "form": form, "titel": f"Vorlage: {v}", "zurueck": "/werkstatt/nachrichten/",
        "hinweis": "Platzhalter: {name} {kennzeichen} {termin} {link} {firma} {telefon} {details}. "
                   "Der Abmeldelink wird automatisch angehängt. WhatsApp nur mit einer bei Meta freigegebenen Vorlage "
                   "(Parameter {{1}} Name, {{2}} Termin/Kennzeichen, {{3}} Details, {{4}} Link).",
    })


@rolle(THEKE, BUERO, WERKSTATT)
@require_POST
def kunde_kontakt(request, pk):
    """Kontaktkanal setzen und Einwilligung je Kanal erfassen/widerrufen (Theke, telefonisch)."""
    kunde = get_object_or_404(Kunde, pk=pk)
    aktion = request.POST.get("aktion")
    kanal = request.POST.get("kanal", "")
    if aktion == "kanal" and kanal in ("email", "whatsapp", "sms", "keiner"):
        if kanal == "email" and not kunde.email:
            messages.error(request, "Für E-Mail bitte zuerst die E-Mail-Adresse beim Kunden eintragen.")
        elif kanal in ("whatsapp", "sms") and not kunde.mobil:
            messages.error(request, "Für WhatsApp/SMS bitte zuerst die Handynummer beim Kunden eintragen.")
        else:
            kunde.kontaktkanal = kanal
            kunde.save(update_fields=["kontaktkanal"])
            messages.success(request, f"Kontaktkanal: {kunde.get_kontaktkanal_display()}.")
    elif aktion == "einwilligen" and kanal in ("email", "whatsapp", "sms"):
        kunde.einwilligung_erteilen(kanal, "theke", benutzer=request.user,
                                    hinweis=request.POST.get("hinweis", "")[:200] or "an der Theke / telefonisch")
        messages.success(request, "Einwilligung gespeichert (mit Datum und Mitarbeiter).")
    elif aktion == "widerrufen" and kanal in ("email", "whatsapp", "sms"):
        kunde.einwilligung_widerrufen(kanal, "theke")
        messages.success(request, "Einwilligung widerrufen.")
    return redirect("kunden:detail", pk=kunde.pk)


# --- öffentlich: Abmelden per Link -----------------------------------------------------------------

def abmelden(request, token):
    kunde = nachrichten.kunde_aus_abmelde_token(token)
    if kunde is None:
        raise Http404("Link ungültig")
    erledigt, fehler = False, ""
    if request.method == "POST":
        if spam.zu_viele(request, "abmelden", 20, 3600):
            fehler = "Zu viele Versuche. Bitte später erneut versuchen."
        else:
            nachrichten.abmelden(kunde)
            erledigt = True
    return render(request, "werkstatt/oeffentlich/abmelden.html",
                  {"firma": Firma.laden(), "erledigt": erledigt, "fehler": fehler, "name": kunde.name})
