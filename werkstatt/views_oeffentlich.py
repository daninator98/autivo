"""Öffentliche Seiten ohne Login: Online-Terminbuchung und „Termin verwalten“ per signiertem Link.

Hier werden nie Daten bestehender Kunden angezeigt (außer über den persönlichen, signierten Link).
"""
from datetime import date, datetime, timedelta

from django import forms
from django.conf import settings
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from kern import push
from kern.models import Firma
from kern.rollen import THEKE, WERKSTATT

from . import links, spam, termine
from .models import Leistung, Termin

KANAL_WAHL = [("email", "E-Mail"), ("whatsapp", "WhatsApp"), ("sms", "SMS")]


class BuchungForm(forms.Form):
    name = forms.CharField(label="Vor- und Nachname", max_length=120)
    email = forms.EmailField(label="E-Mail", required=False)
    mobil = forms.CharField(label="Handynummer", max_length=40, required=False)
    kennzeichen = forms.CharField(label="Kennzeichen", max_length=15)
    hersteller = forms.CharField(label="Marke", max_length=60, required=False, widget=forms.TextInput(attrs={"placeholder": "z. B. VW"}))
    modell = forms.CharField(label="Modell", max_length=80, required=False, widget=forms.TextInput(attrs={"placeholder": "z. B. Golf 7"}))
    anliegen = forms.CharField(label="Was sollen wir machen? (optional)", required=False, max_length=1000,
                               widget=forms.Textarea(attrs={"rows": 3}))
    kontaktkanal = forms.ChoiceField(label="Bestätigung und Erinnerung per", choices=KANAL_WAHL, initial="email",
                                     widget=forms.RadioSelect)
    einwilligung = forms.BooleanField(
        label="Ja, ihr dürft mich über diesen Kanal auch an Reifenwechsel und Termine erinnern. "
              "Abmelden geht jederzeit über den Link in jeder Nachricht.", required=False)

    def clean(self):
        d = super().clean()
        if not d.get("email") and not d.get("mobil"):
            raise forms.ValidationError("Bitte E-Mail oder Handynummer angeben, damit wir den Termin bestätigen können.")
        if d.get("kontaktkanal") == "email" and not d.get("email"):
            self.add_error("email", "Für die Bestätigung per E-Mail bitte die E-Mail-Adresse angeben.")
        if d.get("kontaktkanal") in ("whatsapp", "sms") and not d.get("mobil"):
            self.add_error("mobil", "Für WhatsApp/SMS bitte die Handynummer angeben.")
        return d


def leistungen_aus(werte, nur_online=True):
    ids = [int(w) for w in werte if str(w).isdigit()][:20]
    qs = Leistung.objects.filter(pk__in=ids, aktiv=True)
    if nur_online:
        qs = qs.filter(online_buchbar=True)
    return list(qs)


def tag_aus(text):
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def zeit_aus(text):
    try:
        zeit = datetime.fromisoformat(text or "")
    except ValueError:
        return None
    return zeit if timezone.is_aware(zeit) else timezone.make_aware(zeit)


def _kontext(request, **extra):
    return {"firma": Firma.laden(), "turnstile_key": settings.TURNSTILE_SITE_KEY, **extra}


def buchen(request):
    einladung_token = request.GET.get("einladung") or request.POST.get("einladung") or ""
    einladung = links.einladung_aus_token(einladung_token) if einladung_token else None
    if einladung_token and einladung is None:
        einladung_token = ""  # abgelaufen/ungültig -> normale Buchung
    quelle = request.POST if request.method == "POST" else request.GET
    alle = list(Leistung.objects.filter(aktiv=True, online_buchbar=True))
    gewaehlt = leistungen_aus(quelle.getlist("l"))
    tag = tag_aus(quelle.get("tag"))
    form = BuchungForm(request.POST or None)
    fehler = ""

    if request.method == "POST":
        if spam.zu_viele(request, "buchung", 10, 3600):
            fehler = "Zu viele Versuche. Bitte später erneut versuchen oder anrufen."
        elif spam.honeypot_gefuellt(request) or not spam.turnstile_ok(request):
            fehler = "Die Sicherheitsprüfung ist fehlgeschlagen. Bitte erneut versuchen."
        else:
            beginn = zeit_aus(request.POST.get("zeit"))
            gueltig = einladung is not None or form.is_valid()
            if not gewaehlt:
                fehler = "Bitte mindestens eine Leistung wählen."
            elif beginn is None:
                fehler = "Bitte eine Uhrzeit wählen."
            elif gueltig:
                try:
                    if einladung:
                        kunde, fahrzeug, satz = einladung
                        anliegen = request.POST.get("anliegen", "")[:1000]
                    else:
                        d = form.cleaned_data
                        kunde, fahrzeug, sicher = termine.kunde_fuer_buchung(
                            d["name"], d["email"], d["mobil"], d["kennzeichen"], d["hersteller"], d["modell"])
                        satz, anliegen = None, d["anliegen"]
                        if sicher and d["einwilligung"]:
                            kunde.einwilligung_erteilen(d["kontaktkanal"], "online", hinweis="Online-Terminbuchung")
                        if sicher and (kunde.kontaktkanal == "keiner" or d["einwilligung"]):
                            kunde.kontaktkanal = d["kontaktkanal"]
                            kunde.save(update_fields=["kontaktkanal"])
                    termin = termine.buchen(kunde, gewaehlt, beginn, fahrzeug=fahrzeug, quelle=Termin.ONLINE,
                                            anliegen=anliegen, reifensatz=satz)
                except termine.TerminFehler as e:
                    fehler = str(e)
                else:
                    from . import ereignisse, teile

                    teile.termin_teile_speichern(termin, request.POST.get("teile", "")[:1000])
                    ereignisse.termin_gebucht(termin)
                    push.an_rollen([WERKSTATT, THEKE], "Neue Online-Anfrage" if termin.status == Termin.ANGEFRAGT
                                   else "Neuer Online-Termin",
                                   f"{kunde.name} – {timezone.localtime(termin.beginn):%d.%m. um %H:%M} Uhr",
                                   f"/werkstatt/termine/?tag={timezone.localtime(termin.beginn):%Y-%m-%d}")
                    return redirect(reverse("termin_verwalten", args=[links.termin_token(termin)]) + "?neu=1")

    tage = termine.tage_mit_freien_zeiten(gewaehlt, anzahl=14) if gewaehlt else []
    if gewaehlt and tag is None and tage:
        tag = tage[0][0]
    zeiten = termine.freie_zeiten(tag, gewaehlt, online=True) if gewaehlt and tag else []
    return render(request, "werkstatt/oeffentlich/buchen.html", _kontext(
        request, alle=alle, gewaehlt=gewaehlt, gewaehlt_ids=[l.pk for l in gewaehlt], tage=tage, tag=tag,
        zeiten=[z for z, _ in zeiten], form=form, fehler=fehler, einladung=einladung, einladung_token=einladung_token,
        freitext=any(l.freitext for l in gewaehlt),
        dauer_min=int(termine.dauer(gewaehlt).total_seconds() // 60) if gewaehlt else 0,
        summe_ab=sum((l.preis_ab for l in gewaehlt), 0),
    ))


def verwalten(request, token):
    termin = links.termin_aus_token(token)
    if termin is None or termin.ende < timezone.now() - timedelta(days=60):
        raise Http404("Link ungültig oder abgelaufen")
    darf = termine.kunde_darf_aendern(termin)
    meldung, fehler = "", ""
    if request.method == "POST":
        if spam.zu_viele(request, "verwalten", 30, 3600):
            fehler = "Zu viele Versuche. Bitte später erneut versuchen."
        elif not darf:
            fehler = "Der Termin kann online nicht mehr geändert werden. Bitte ruf uns an."
        else:
            from . import ereignisse

            try:
                if request.POST.get("aktion") == "storno":
                    termine.stornieren(termin)
                    ereignisse.termin_storniert(termin)
                    meldung = "Dein Termin wurde storniert."
                elif request.POST.get("aktion") == "verschieben":
                    beginn = zeit_aus(request.POST.get("zeit"))
                    if beginn is None:
                        raise termine.TerminFehler("Bitte eine neue Uhrzeit wählen.")
                    termine.verschieben(termin, beginn, online=True)
                    ereignisse.termin_verschoben(termin)
                    meldung = "Dein Termin wurde verschoben."
            except termine.TerminFehler as e:
                fehler = str(e)
            termin.refresh_from_db()
            darf = termine.kunde_darf_aendern(termin)
    leistungen = list(termin.leistungen.all())
    tag = tag_aus(request.GET.get("tag"))
    tage = termine.tage_mit_freien_zeiten(leistungen, anzahl=14, ausser=termin) if darf and request.GET.get("verschieben") else []
    if tage and tag is None:
        tag = tage[0][0]
    zeiten = [z for z, _ in termine.freie_zeiten(tag, leistungen, ausser=termin, online=True)] if tage and tag else []
    return render(request, "werkstatt/oeffentlich/verwalten.html", _kontext(
        request, t=termin, leistungen=leistungen, darf=darf, neu=request.GET.get("neu") == "1", meldung=meldung,
        fehler=fehler, tage=tage, tag=tag, zeiten=zeiten, token=token,
        frist=termin.beginn - timedelta(hours=termine.Einstellung.laden().storno_frist_stunden),
    ))
