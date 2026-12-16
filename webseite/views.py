"""Öffentliche Webseite (z. B. autivo.de). Ohne Cookies außer dem technisch nötigen CSRF-Cookie bei Formularen,
ohne Tracking, ohne Fremd-Schriften/-Skripte. Preise kommen live aus den Modulen (plattform.preise)."""
import time

from django import forms
from django.conf import settings
from django.core.mail import send_mail
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from plattform import limit, preise
from plattform.models import Anfrage, Modul

SEITEN = {
    "start": ("Warenwirtschaft, Kasse und Werkstatt für Kfz-Betriebe", "Autivo verbindet Teilehandel, Kasse, Werkstatt "
              "und Touren in einer Software – im Browser, am PC und auf dem Handy."),
    "funktionen": ("Funktionen", "Alle Funktionen von Autivo: Belege, Kasse mit TSE, Lager, Einkauf, Werkstatt, "
                   "Reifeneinlagerung, Touren, KI."),
    "preise": ("Preise", "Transparente Preise: Grundpaket wählen, Add-ons dazubuchen, monatlich oder jährlich."),
    "haendler": ("Für Teilehändler", "Autivo für den Kfz-Teilehandel: schnelle Theke, Kasse mit TSE, Einkauf, Touren."),
    "werkstaetten": ("Für Werkstätten", "Autivo für Kfz-Werkstätten: Aufträge, Termine, Fahrzeuge, Rechnungen."),
    "shop": ("Autivo Shop", "Eigener Online-Shop für Kfz-Teile mit eigener Domain – Bestellungen landen direkt in Autivo."),
    "faq": ("Häufige Fragen", "Antworten zu Testphase, Kündigung, Datenschutz, Hardware und Umzug."),
    "kontakt": ("Kontakt", "Schreiben Sie uns – wir melden uns schnell."),
    "demo": ("Demo anfragen", "Persönliche Vorführung von Autivo online oder vor Ort."),
    "impressum": ("Impressum", "Impressum"),
    "datenschutz": ("Datenschutz", "Datenschutzhinweise"),
    "agb": ("AGB", "Allgemeine Geschäftsbedingungen"),
    "avv": ("Auftragsverarbeitung (AVV)", "Vertrag zur Auftragsverarbeitung"),
    "download": ("Programme herunterladen", "Autivo für Windows-PC, Android und iPhone herunterladen – oder direkt im "
                 "Browser arbeiten."),
    "anmelden": ("Anmelden", "Zugang zu Autivo: Kundenbereich (das Programm), Programme herunterladen, Betreiberbereich."),
}
RECHTLICH = {"impressum", "datenschutz", "agb", "avv"}

FAQ = [
    ("Wie lange kann ich Autivo kostenlos testen?", "30 Tage mit vollem Funktionsumfang des gewählten Pakets – ohne "
     "Zahlungsdaten. Die Testphase endet automatisch, es entsteht kein Abo."),
    ("Was passiert nach der Testphase?", "Wenn Sie nicht buchen, bleiben Ihre Daten noch 60 Tage lesbar und exportierbar. "
     "Sie können jederzeit buchen und nahtlos weiterarbeiten."),
    ("Kann ich monatlich kündigen?", "Ja. Monatliche Abos sind zum Monatsende kündbar, Jahresabos zum Ende der Laufzeit. "
     "Einzelne Add-ons können Sie ebenso kündigen – die Daten bleiben erhalten."),
    ("Ist die Kasse finanzamtkonform?", "Die Kasse arbeitet mit einer cloudbasierten TSE und erzeugt den DSFinV-K-Export. "
     "Fällt die TSE aus, läuft der Verkauf im Notfallbetrieb weiter."),
    ("Brauche ich besondere Hardware?", "Nein. Autivo läuft im Browser, als PC-Programm und als App. Bondrucker, "
     "Barcode-Scanner und Kassenlade werden unterstützt."),
    ("Wo liegen meine Daten?", "Auf Servern in Deutschland. Jede Firma hat eine eigene, getrennte Datenbank. "
     "Tägliche Sicherungen, verschlüsselte Übertragung."),
    ("Kann ich meine Daten mitnehmen?", "Ja, jederzeit als CSV/Excel-Export aller Tabellen – auch nach einer Kündigung."),
    ("Gibt es E-Rechnung und DATEV?", "Ja: XRechnung und ZUGFeRD für Rechnungen, DATEV-Export für den Steuerberater, "
     "SEPA-Lastschriften."),
    ("Gibt es eine Zeiterfassung und ein Fahrtenbuch?", "Ja, als Zusatzmodul „Zeiterfassung & Fahrtenbuch“: Stempeluhr "
     "für alle Mitarbeiter, Stundenzettel und Tagesbericht, digitales Fahrtenbuch mit Kilometerstand, Zweck und GPS-Strecke, "
     "Monatsabschluss und ein Paket für den Steuerberater. Im Komplettpaket ist es enthalten."),
    ("Was kostet ein zusätzlicher Benutzer?", "Siehe Preisrechner – zusätzliche Benutzer und Filialen sind einzeln "
     "buchbar. Im Komplettpaket sind 10 Benutzer enthalten."),
]


def _app_url(pfad):
    basis = settings.AUTIVO_APP_URL
    return (basis + pfad) if basis else pfad


def _kontext(request, seite, **mehr):
    titel, beschreibung = SEITEN[seite]
    return {"seite": seite, "titel": titel, "beschreibung": beschreibung, "rechtlich": seite in RECHTLICH,
            "app_anmelden": _app_url("/anmelden/"), "app_betreiber": _app_url("/betreiber/anmelden/"),
            "app_start": _app_url("/") if settings.AUTIVO_APP_URL else "/", "app_registrieren": _app_url("/registrieren/"),
            "kanonisch": request.build_absolute_uri(), "testbetrieb": settings.AUTIVO_TESTBETRIEB, **mehr}


@require_GET
def start(request):
    return render(request, "webseite/start.html", _kontext(request, "start", pakete=_pakete()))


@require_GET
def seite(request, name):
    if name not in SEITEN or name in ("start", "preise", "kontakt", "demo"):
        raise Http404
    mehr = {"downloads": _downloads(), "version": settings.AUTIVO_VERSION} if name in ("download", "anmelden") else {}
    return render(request, f"webseite/{name}.html", _kontext(request, name, faq=FAQ, pakete=_pakete(), **mehr))


def _downloads():
    """Installer aus daten/downloads (wie „Meine Geräte“ im Programm), Links auf die App-Adresse."""
    from kern.views_app import verfuegbare_downloads

    d = verfuegbare_downloads()
    for eintrag in d.values():
        if eintrag:
            eintrag["url"] = _app_url(eintrag["url"])
    return d


def _pakete():
    return {m.schluessel: m for m in Modul.objects.filter(aktiv=True)}


@require_GET
def preis_seite(request):
    module = list(Modul.objects.filter(aktiv=True))
    return render(request, "webseite/preise.html", _kontext(
        request, "preise", grundpakete=[m for m in module if m.kategorie != "addon"],
        addons=[m for m in module if m.kategorie == "addon"], faq=FAQ[:4]))


@require_GET
def preis_rechnen(request):
    """Preisrechner: gleiche Berechnung wie im Abo (plattform.preise.berechnen)."""
    alle = {m.schluessel: m for m in Modul.objects.filter(aktiv=True)}
    paket = alle.get(request.GET.get("paket", "handel"))
    if paket is None or paket.kategorie == "addon":
        return JsonResponse({"fehler": "Paket unbekannt"}, status=400)
    intervall = "jahr" if request.GET.get("intervall") == "jahr" else "monat"
    addons = {}
    for teil in (request.GET.get("addons") or "").split(",")[:20]:
        schluessel, _, menge = teil.partition(":")
        mod = alle.get(schluessel.strip())
        if mod is not None and mod.kategorie == "addon":
            try:
                addons[mod] = max(0, min(99, int(menge or 1)))
            except ValueError:
                continue
    r = preise.berechnen(paket, addons, intervall)
    monatlich = r["netto"] / 12 if intervall == "jahr" else r["netto"]
    vergleich = preise.berechnen(paket, addons, "monat")["netto"] * 12 if intervall == "jahr" else None
    gewaehlt = ",".join(m.schluessel for m, n in addons.items() if n and not m.mengenbasiert)
    return JsonResponse({
        "positionen": [{**p, "einzel": str(p["einzel"]), "summe": str(p["summe"])} for p in r["positionen"]],
        "netto": str(r["netto"]), "mwst": str(r["mwst"]), "brutto": str(r["brutto"]), "intervall": intervall,
        "netto_je_monat": str(preise.runden(monatlich)),
        "ersparnis_jahr": str(preise.runden(vergleich - r["netto"])) if vergleich is not None else None,
        "registrieren": _app_url("/registrieren/") + f"?paket={paket.schluessel}&addons=" + gewaehlt,
        "kaufen": _app_url("/registrieren/") + f"?kaufen=1&intervall={intervall}&paket={paket.schluessel}&addons=" + gewaehlt})


class AnfrageForm(forms.Form):
    name = forms.CharField(label="Ihr Name", max_length=120)
    firma = forms.CharField(label="Firma", max_length=150, required=False)
    email = forms.EmailField(label="E-Mail")
    telefon = forms.CharField(label="Telefon", max_length=40, required=False)
    text = forms.CharField(label="Nachricht", widget=forms.Textarea(attrs={"rows": 5}), max_length=4000, required=False)
    einwilligung = forms.BooleanField(label="Ich bin einverstanden, dass meine Angaben zur Bearbeitung der Anfrage "
                                            "gespeichert werden (siehe Datenschutz).")
    website = forms.CharField(required=False)  # Honigtopf: bleibt bei Menschen leer
    t = forms.CharField(required=False, widget=forms.HiddenInput)

    def clean(self):
        d = super().clean()
        try:
            dauer = time.time() - int(d.get("t") or 0)
        except ValueError:
            dauer = 0
        if d.get("website") or dauer < 3:
            raise forms.ValidationError("Bitte das Formular noch einmal in Ruhe ausfüllen.")
        return d


def _anfrage(request, art):
    form = AnfrageForm(request.POST or None, initial={"t": str(int(time.time()))})
    gesendet = False
    if request.method == "POST":
        if limit.zu_viele(request, f"anfrage-{art}", 5, 3600):
            form.add_error(None, "Zu viele Anfragen von dieser Adresse. Bitte später erneut versuchen oder anrufen.")
        elif form.is_valid():
            d = form.cleaned_data
            a = Anfrage.objects.create(art=art, name=d["name"], firma=d["firma"], email=d["email"], telefon=d["telefon"],
                                       text=d["text"])
            if settings.AUTIVO_SUPPORT_EMAIL:
                send_mail(f"Autivo-Webseite: {a.get_art_display()} von {a.name}",
                          f"{a.name} ({a.firma})\n{a.email} {a.telefon}\n\n{a.text}", settings.DEFAULT_FROM_EMAIL,
                          [settings.AUTIVO_SUPPORT_EMAIL], fail_silently=True)
            gesendet = True
            form = AnfrageForm(initial={"t": str(int(time.time()))})
    return render(request, f"webseite/{art}.html", _kontext(request, art, form=form, gesendet=gesendet))


def kontakt(request):
    return _anfrage(request, "kontakt")


def demo(request):
    return _anfrage(request, "demo")


@require_GET
def sitemap(request):
    urls = [request.build_absolute_uri(reverse("webseite:start"))]
    urls += [request.build_absolute_uri(reverse("webseite:preise"))]
    urls += [request.build_absolute_uri(reverse(f"webseite:{n}")) for n in ("kontakt", "demo")]
    urls += [request.build_absolute_uri(reverse("webseite:seite", args=[n])) for n in SEITEN
             if n not in ("start", "preise", "kontakt", "demo")]
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    xml += [f"<url><loc>{u}</loc></url>" for u in urls]
    xml.append("</urlset>")
    return HttpResponse("\n".join(xml), content_type="application/xml")


@require_GET
def robots(request):
    sitemap_url = request.build_absolute_uri(reverse("webseite:sitemap"))
    # Auf der Vorschau unter /web/ (App-Adresse) nichts indexieren
    if request.path.startswith("/web/") or settings.AUTIVO_TESTBETRIEB:
        return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")
    return HttpResponse(f"User-agent: *\nAllow: /\nSitemap: {sitemap_url}\n", content_type="text/plain")

