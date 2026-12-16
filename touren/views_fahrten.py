"""App „Fahrer & Fahrten“: Stundenzettel, Fahrtenbuch, Korrekturen, Fahrer/Fahrzeuge, Monatsabschluss.

Lesen: Büro und Steuerberater (Chef sowieso). Ändern (Korrekturen, Fahrer, Fahrzeuge, Abschluss, Entsperren): nur Chef.
"""
from datetime import datetime

from django import forms
from django.contrib import messages
from django.contrib.auth.models import User
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters

from kern.rollen import BUERO, CHEF, STEUERBERATER, hat_rolle, rolle

from . import auswertung, zeiten
from .models import Arbeitstag, Fahrer, Fahrereinstellung, Fahrzeug, Monatsabschluss, Zeitkorrektur

LESEN = (BUERO, STEUERBERATER)


def _monat(request):
    return auswertung.monat_aus(request.GET.get("monat") or request.POST.get("monat"))


def _monat_param(jahr, monat):
    return f"{jahr}-{monat:02d}"


def _zurueck(jahr, monat, ziel="touren:fahrten"):
    from django.urls import reverse

    return redirect(f"{reverse(ziel)}?monat={_monat_param(jahr, monat)}")


@rolle(*LESEN)
def uebersicht(request):
    jahr, monat = _monat(request)
    fahrer = []
    for f in Fahrer.objects.all():
        z = auswertung.stundenzettel(f, jahr, monat)
        fahrer.append({"f": f, "tage": len(z["zeilen"]), "stunden": z["stunden"], "brutto": z["brutto"],
                       "ueber_limit": z["ueber_limit"], "pruefen": sum(1 for r in z["zeilen"] if r["pruefen"])})
    fahrzeuge = []
    for fz in Fahrzeug.objects.all():
        fb = auswertung.fahrtenbuch(fz, jahr, monat)
        fahrzeuge.append({"fz": fz, "fahrten": len(fb["zeilen"]), "km": fb["km_summe"], "geld": fb["km_geld"],
                          "hinweise": sum(1 for r in fb["zeilen"] if r["f"].km_hinweis)})
    vor = (jahr, monat - 1) if monat > 1 else (jahr - 1, 12)
    nach = (jahr, monat + 1) if monat < 12 else (jahr + 1, 1)
    return render(request, "touren/fahrten.html", {
        "jahr": jahr, "monat": monat, "monat_text": auswertung.monat_text(jahr, monat), "monat_param": _monat_param(jahr, monat),
        "vor": _monat_param(*vor), "nach": _monat_param(*nach), "fahrer": fahrer, "fahrzeuge": fahrzeuge,
        "abschluss": Monatsabschluss.objects.filter(jahr=jahr, monat=monat).first(),
        "offen": zeiten.offene_tage(jahr, monat).select_related("fahrer"), "chef": hat_rolle(request.user, CHEF),
        "korrekturen": Zeitkorrektur.objects.filter(datum__year=jahr, datum__month=monat).select_related("benutzer", "fahrer")[:50],
        "einstellung": Fahrereinstellung.laden(),
    })


def _pdf_oder_druck(request, vorlage, kontext, dateiname):
    """PDF (Server mit WeasyPrint) oder Druckansicht – „Drucken / als PDF speichern“ geht immer im Browser."""
    from django.template.loader import render_to_string

    from kern import pdf
    from kern.models import Firma

    # Druckansicht öffnet im selben Fenster (Apps/PC-Programm öffnen keine neuen Fenster): Zurück + PDF in der Leiste
    params = request.GET.copy()
    params.pop("druck", None)
    params.pop("pdf", None)
    zurueck = f"{request.path}?{params.urlencode()}"
    params["pdf"] = "1"
    kontext = {**kontext, "firma": Firma.laden(), "jetzt": timezone.now(), "druck_zurueck": zurueck,
               "druck_pdf": f"{request.path}?{params.urlencode()}" if pdf.verfuegbar() else ""}
    if request.GET.get("pdf") and pdf.verfuegbar():
        antwort = HttpResponse(pdf.html_zu_pdf(render_to_string(vorlage, {**kontext, "als_pdf": True}, request)),
                               content_type="application/pdf")
        antwort["Content-Disposition"] = f'attachment; filename="{dateiname}.pdf"'
        return antwort
    return render(request, vorlage, kontext)


@rolle(*LESEN)
def stundenzettel(request, pk):
    f = get_object_or_404(Fahrer, pk=pk)
    jahr, monat = _monat(request)
    z = auswertung.stundenzettel(f, jahr, monat)
    name = f"Stundenzettel_{f.kuerzel}_{jahr}-{monat:02d}"
    if request.GET.get("format") == "csv":
        return _csv(auswertung.stundenzettel_csv(z), name)
    if request.GET.get("druck") or request.GET.get("pdf"):
        return _pdf_oder_druck(request, "touren/druck_stundenzettel.html", {"z": z}, name)
    return render(request, "touren/stundenzettel.html", {"z": z, "monat_param": _monat_param(jahr, monat),
                                                         "chef": hat_rolle(request.user, CHEF)})


@rolle(*LESEN)
def fahrtenbuch(request, pk):
    fz = get_object_or_404(Fahrzeug, pk=pk)
    jahr, monat = _monat(request)
    fb = auswertung.fahrtenbuch(fz, jahr, monat)
    name = f"Fahrtenbuch_{fz.kennzeichen.replace(' ', '')}_{jahr}-{monat:02d}"
    if request.GET.get("format") == "csv":
        return _csv(auswertung.fahrtenbuch_csv(fb), name)
    if request.GET.get("druck") or request.GET.get("pdf"):
        return _pdf_oder_druck(request, "touren/druck_fahrtenbuch.html", {"fb": fb}, name)
    return render(request, "touren/fahrtenbuch.html", {"fb": fb, "monat_param": _monat_param(jahr, monat)})


def _csv(text, name):
    antwort = HttpResponse(text, content_type="text/csv; charset=utf-8")
    antwort["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    return antwort


# --- Korrekturen (nur Chef) ----------------------------------------------------------------------------------

def _zeit(text):
    if not text:
        return None
    try:
        return timezone.make_aware(datetime.fromisoformat(text))
    except ValueError:
        raise zeiten.ZeitFehler(f"Ungültige Zeitangabe: {text}")


def _eingabe(dt):
    return timezone.localtime(dt).strftime("%Y-%m-%dT%H:%M") if dt else ""


@rolle(CHEF)
def arbeitstag(request, pk):
    tag = get_object_or_404(Arbeitstag.objects.select_related("fahrer"), pk=pk)
    if request.method == "POST":
        try:
            pausen = []
            for p in tag.pausen.all():
                pausen.append((p.pk, _zeit(request.POST.get(f"p{p.pk}_beginn")), _zeit(request.POST.get(f"p{p.pk}_ende")),
                               request.POST.get(f"p{p.pk}_loeschen") == "1"))
            if request.POST.get("neu_beginn"):
                pausen.append((None, _zeit(request.POST.get("neu_beginn")), _zeit(request.POST.get("neu_ende")), False))
            zeiten.korrigieren(tag, request.user, request.POST.get("grund", ""), _zeit(request.POST.get("beginn")),
                               _zeit(request.POST.get("ende")), pausen)
        except zeiten.ZeitFehler as e:
            messages.error(request, str(e))
            return redirect("touren:fahrten_arbeitstag", pk=tag.pk)
        messages.success(request, "Geändert und protokolliert.")
        return _zurueck(tag.datum.year, tag.datum.month, "touren:fahrten")
    pausen = [{"p": p, "beginn": _eingabe(p.beginn), "ende": _eingabe(p.ende)} for p in tag.pausen.all()]
    return render(request, "touren/arbeitstag.html", {
        "tag": tag, "beginn": _eingabe(tag.beginn), "ende": _eingabe(tag.ende), "pausen": pausen,
        "protokoll": Zeitkorrektur.objects.filter(objekt__in=["arbeitstag", "pause"], fahrer=tag.fahrer, datum=tag.datum)
        .select_related("benutzer"), "gesperrt": zeiten.monat_gesperrt(tag.datum)})


@rolle(CHEF)
def nachtragen(request):
    fahrer = Fahrer.objects.filter(aktiv=True)
    if request.method == "POST":
        f = get_object_or_404(Fahrer, pk=request.POST.get("fahrer"))
        try:
            pause = []
            if request.POST.get("pause_beginn"):
                pause = [(_zeit(request.POST.get("pause_beginn")), _zeit(request.POST.get("pause_ende")))]
            tag = zeiten.nachtragen(f, request.user, request.POST.get("grund", ""), _zeit(request.POST.get("beginn")),
                                    _zeit(request.POST.get("ende")), pause)
        except zeiten.ZeitFehler as e:
            messages.error(request, str(e))
            return redirect("touren:fahrten_nachtragen")
        messages.success(request, "Arbeitstag nachgetragen und protokolliert.")
        return _zurueck(tag.datum.year, tag.datum.month)
    return render(request, "touren/nachtragen.html", {"fahrer": fahrer})


@rolle(CHEF)
def monat(request):
    jahr, monat_nr = _monat(request)
    if request.method == "POST":
        try:
            if request.POST.get("aktion") == "abschliessen":
                zeiten.monat_abschliessen(jahr, monat_nr, request.user)
                messages.success(request, f"{auswertung.monat_text(jahr, monat_nr)} abgeschlossen – die Daten sind gesperrt.")
                e = Fahrereinstellung.laden()
                if e.stb_automatisch and e.stb_email:
                    try:
                        n = auswertung.monat_mail(jahr, monat_nr)
                        messages.success(request, f"{n} Datei(en) an {e.stb_email} gesendet.")
                    except Exception as fehler:  # noqa: BLE001 – Mailserver gestört: Abschluss bleibt gültig
                        messages.warning(request, f"E-Mail an die Steuerberatung nicht gesendet: {fehler}")
            elif request.POST.get("aktion") == "entsperren":
                zeiten.monat_entsperren(jahr, monat_nr, request.user, request.POST.get("grund", ""))
                messages.success(request, "Monat entsperrt – Änderung protokolliert.")
        except zeiten.ZeitFehler as e:
            messages.error(request, str(e))
    return _zurueck(jahr, monat_nr)


# --- Fahrer, Fahrzeuge, Einstellungen (nur Chef) ------------------------------------------------------------

class FahrerForm(forms.ModelForm):
    FAHRER, MITARBEITER = "fahrer", "mitarbeiter"
    art = forms.ChoiceField(label="Art", initial=FAHRER, required=False, widget=forms.RadioSelect, choices=[
        (FAHRER, "Fahrer – Handy-App, Anmeldung mit Kürzel + PIN"),
        (MITARBEITER, "Mitarbeiter mit eigenem Login (Theke, Lager, Werkstatt …) – stempelt in der App „Mitarbeiter“")])
    pin = forms.CharField(
        label="PIN (4–6 Ziffern)", required=False, max_length=6, strip=True,
        help_text="Leer lassen = Autivo erzeugt eine zufällige Start-PIN. Keine Folgen wie 1111 oder 1234.",
        widget=forms.TextInput(attrs={"inputmode": "numeric", "pattern": "[0-9]*", "autocomplete": "off"}))
    pin_aendern = forms.BooleanField(label="Fahrer muss die PIN bei der ersten Anmeldung selbst ändern", required=False)
    benutzer = forms.ModelChoiceField(
        label="Vorhandener Benutzer", required=False, queryset=User.objects.none(),
        help_text="Fahrer: leer = eigener Zugang nur mit Kürzel + PIN (empfohlen). Mitarbeiter: Pflicht – sein normaler Login.")

    class Meta:
        model = Fahrer
        fields = ["kuerzel", "vorname", "nachname", "beschaeftigung", "stundenlohn", "stundenlimit", "aktiv"]
        help_texts = {"kuerzel": "Damit meldet sich der Fahrer an, z. B. WL (2–6 Buchstaben/Ziffern)."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kuerzel"].help_text = "Kurzzeichen für Listen; Fahrer melden sich damit an, z. B. WL (2–6 Buchstaben/Ziffern)."
        if self.instance.pk:
            self.fields["kuerzel"].disabled = True
            self.fields["pin"].label = "Neue PIN (leer = bleibt wie sie ist)"
            self.fields["pin"].help_text = "4–6 Ziffern, keine Folgen wie 1111 oder 1234."
            del self.fields["benutzer"], self.fields["art"]
            if not self.instance.ist_fahrer:
                del self.fields["pin"], self.fields["pin_aendern"]
        else:
            self.fields["benutzer"].queryset = (User.objects.filter(is_active=True, is_superuser=False, fahrer_profil__isnull=True,
                                                                    portalzugang__isnull=True).order_by("username"))
            self.fields["benutzer"].label_from_instance = lambda u: f"{u.username} ({u.get_full_name() or 'ohne Namen'})"

    def clean_kuerzel(self):
        if self.instance.pk:
            return self.instance.kuerzel
        try:
            return zeiten.kuerzel_pruefen(self.cleaned_data["kuerzel"])
        except zeiten.ZeitFehler as e:
            raise forms.ValidationError(str(e))

    def clean(self):
        d = super().clean()
        d["art"] = d.get("art") or self.FAHRER
        if d["art"] == self.MITARBEITER and not d.get("benutzer"):
            self.add_error("benutzer", "Bitte den Benutzer wählen, mit dem sich der Mitarbeiter anmeldet.")
        return d

    def clean_pin(self):
        pin = self.cleaned_data.get("pin", "")
        if pin:
            try:
                zeiten.pin_vorgabe_pruefen(pin)
            except zeiten.ZeitFehler as e:
                raise forms.ValidationError(str(e))
        return pin


class FahrzeugForm(forms.ModelForm):
    class Meta:
        model = Fahrzeug
        fields = ["name", "kennzeichen", "km_stand", "km_satz", "aktiv"]


class EinstellungForm(forms.ModelForm):
    class Meta:
        model = Fahrereinstellung
        fields = ["erinnerung_stunden", "km_abweichung_prozent", "km_satz_standard", "standort_beim_abhaken", "navi_spur", "scan_pflicht", "gps_aufbewahrung_tage",
                  "aufbewahrung_jahre", "stb_email", "stb_automatisch"]

    def clean_aufbewahrung_jahre(self):
        jahre = self.cleaned_data["aufbewahrung_jahre"]
        if jahre < 6:
            raise forms.ValidationError("Mindestens 6 Jahre (Lohnunterlagen); empfohlen sind 10.")
        return jahre


@rolle(CHEF)
def stammdaten(request):
    return render(request, "touren/fahrer_stammdaten.html", {
        "fahrer": Fahrer.objects.select_related("benutzer").prefetch_related("benutzer__groups"), "fahrzeuge": Fahrzeug.objects.all(),
        "pin": request.session.pop("fahrer_start_pin", None)})


@sensitive_post_parameters("pin")
@rolle(CHEF)
def fahrer_bearbeiten(request, pk=None):
    obj = get_object_or_404(Fahrer, pk=pk) if pk else None
    if request.method == "POST" and request.POST.get("aktion") == "pin" and obj:
        pin = zeiten.pin_zuruecksetzen(obj)
        request.session["fahrer_start_pin"] = {"kuerzel": obj.kuerzel, "pin": pin}
        return redirect("touren:fahrer_stammdaten")
    initial = {}
    vorhanden = request.GET.get("benutzer", "")
    if not obj and vorhanden.isdigit():
        u = User.objects.filter(pk=vorhanden).first()
        if u:
            initial = {"benutzer": u.pk, "vorname": u.first_name, "nachname": u.last_name,
                       "art": FahrerForm.MITARBEITER if request.GET.get("art") == "mitarbeiter" else FahrerForm.FAHRER}
    form = FahrerForm(request.POST or None, instance=obj, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        if obj:
            form.save()
            obj.benutzer.first_name, obj.benutzer.last_name, obj.benutzer.is_active = obj.vorname, obj.nachname, obj.aktiv
            obj.benutzer.save(update_fields=["first_name", "last_name", "is_active"])
            if d.get("pin"):
                zeiten.pin_zuruecksetzen(obj, d["pin"], d["pin_aendern"])
                messages.success(request, f"Fahrer gespeichert, neue PIN für {obj.kuerzel} gesetzt.")
            else:
                messages.success(request, "Gespeichert.")
        elif d.get("art") == FahrerForm.MITARBEITER:
            try:
                f = zeiten.mitarbeiter_anlegen(d["benutzer"], d["kuerzel"], d["vorname"], d["nachname"],
                                               beschaeftigung=d["beschaeftigung"], stundenlohn=d["stundenlohn"],
                                               stundenlimit=d["stundenlimit"], aktiv=d["aktiv"])
            except zeiten.ZeitFehler as e:
                form.add_error(None, str(e))
                return render(request, "formular.html", {"form": form, "titel": "Neue Zeiterfassung"})
            messages.success(request, f"Zeiterfassung für {f.name} ({f.kuerzel}) eingerichtet – stempelt in der App „Mitarbeiter“.")
        else:
            try:
                f, pin = zeiten.fahrer_anlegen(d["kuerzel"], d["vorname"], d["nachname"], pin=d["pin"] or None,
                                               pin_aendern=d["pin_aendern"] if d["pin"] else True, benutzer=d.get("benutzer"),
                                               beschaeftigung=d["beschaeftigung"], stundenlohn=d["stundenlohn"],
                                               stundenlimit=d["stundenlimit"], aktiv=d["aktiv"])
            except zeiten.ZeitFehler as e:
                form.add_error(None, str(e))
                return render(request, "formular.html", {"form": form, "titel": "Neuer Fahrer"})
            if d["pin"]:
                messages.success(request, f"Fahrer {f.kuerzel} angelegt. Anmeldung mit Kürzel {f.kuerzel} und der vergebenen PIN.")
            else:
                request.session["fahrer_start_pin"] = {"kuerzel": f.kuerzel, "pin": pin}
        return redirect("touren:fahrer_stammdaten")
    return render(request, "formular.html", {
        "form": form, "titel": f"{obj.kuerzel} – {obj.name}" if obj else "Neuer Mitarbeiter / Fahrer",
        "untertitel": "Fahrer melden sich mit Kürzel + PIN an, alle anderen mit ihrem normalen Login."})


@rolle(CHEF)
def fahrzeug_bearbeiten(request, pk=None):
    obj = get_object_or_404(Fahrzeug, pk=pk) if pk else None
    form = FahrzeugForm(request.POST or None, instance=obj,
                        initial=None if obj else {"km_satz": Fahrereinstellung.laden().km_satz_standard})
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Fahrzeug gespeichert.")
        return redirect("touren:fahrer_stammdaten")
    return render(request, "formular.html", {"form": form, "titel": f"Fahrzeug {obj}" if obj else "Neues Fahrzeug"})


@rolle(CHEF)
def einstellungen(request):
    form = EinstellungForm(request.POST or None, instance=Fahrereinstellung.laden())
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Einstellungen gespeichert.")
        return redirect("touren:fahrten")
    return render(request, "formular.html", {"form": form, "titel": "Fahrer & Fahrten – Einstellungen"})

