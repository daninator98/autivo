"""Firmen-Design (nur Chef): Editor mit Live-Vorschau, Vorlagen, Rückgängig, Zurücksetzen, Export/Import.
Logos/Hintergrund liefert design_datei aus – öffentlich (Anmeldeseite), nur die drei festen Felder, mit strenger CSP."""
import mimetypes

from django import forms
from django.contrib import messages
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import cache_control

from . import design as dz
from .models import Design, Firma
from .rollen import CHEF, rolle

DATEI_FELDER = ("logo_hell", "logo_dunkel", "hintergrund_bild")


class DesignForm(forms.ModelForm):
    class Meta:
        model = Design
        fields = ["firmenname", "slogan", "begruessung", "hauptfarbe", "akzentfarbe", "kopffarbe", "hintergrund",
                  "hintergrund_farbe", "hintergrund_farbe2", "abdunkeln", "icon_form", "icon_stil", "schrift",
                  "auf_belegen", "belege_autivo_hinweis"]
        widgets = {f: forms.TextInput(attrs={"type": "color"}) for f in dz.FARB_FELDER}
        widgets.update({"abdunkeln": forms.NumberInput(attrs={"type": "range", "min": 0, "max": 80, "step": 5}),
                        "hintergrund": forms.RadioSelect, "icon_form": forms.RadioSelect, "icon_stil": forms.RadioSelect})

    def clean(self):
        daten = super().clean()
        for f in dz.FARB_FELDER:
            w = daten.get(f) or ""
            if not dz.FARBE.match(w):
                self.add_error(f, "Bitte eine Farbe im Format #rrggbb wählen.")
        if (daten.get("abdunkeln") or 0) > 80:
            self.add_error("abdunkeln", "Höchstens 80 %.")
        return daten


def _sichern(d):
    """Stand vor der Änderung für „Rückgängig“ merken (eine Stufe)."""
    d.vorher = dz.werte(d)


@rolle(CHEF)
def design(request):
    d = Design.laden()
    if request.method == "POST":
        aktion = request.POST.get("aktion", "speichern")
        if aktion == "vorlage":
            v = dz.VORLAGEN.get(request.POST.get("vorlage"))
            if v:
                _sichern(d)
                dz.anwenden(d, v)
                d.save()
                messages.success(request, f"Vorlage „{v['titel']}“ übernommen. Mit „Rückgängig“ zurück zum vorherigen Stand.")
            return redirect("design")
        if aktion == "rueckgaengig":
            if d.vorher:
                jetzt = dz.werte(d)
                dz.anwenden(d, d.vorher)
                d.vorher = jetzt
                d.save()
                messages.success(request, "Letzte Änderung rückgängig gemacht.")
            return redirect("design")
        if aktion == "zuruecksetzen":
            _sichern(d)
            dz.anwenden(d, dz.VORLAGEN["autivo"])
            d.firmenname = d.slogan = d.begruessung = ""
            d.auf_belegen, d.belege_autivo_hinweis = False, True
            for f in DATEI_FELDER:
                if getattr(d, f):
                    getattr(d, f).delete(save=False)
            d.save()
            messages.success(request, "Design auf den Autivo-Standard zurückgesetzt (Logos entfernt).")
            return redirect("design")
        if aktion == "export":
            antwort = HttpResponse(dz.export_json(d), content_type="application/json; charset=utf-8")
            antwort["Content-Disposition"] = 'attachment; filename="autivo-design.json"'
            return antwort
        if aktion == "import":
            datei = request.FILES.get("datei")
            try:
                if not datei or datei.size > 100_000:
                    raise ValueError("Bitte eine Autivo-Design-Datei (.json) wählen.")
                _sichern(d)
                dz.import_json(d, datei.read().decode("utf-8", "replace"))
            except ValueError as e:
                messages.error(request, str(e))
            else:
                d.save()
                messages.success(request, "Design importiert (Logos und Bilder werden nicht mit übertragen).")
            return redirect("design")
        if aktion.startswith("entfernen_") and aktion[10:] in DATEI_FELDER:
            f = aktion[10:]
            if getattr(d, f):
                getattr(d, f).delete(save=False)
                d.save()
            return redirect("design")
        # speichern
        vorher = dz.werte(d)
        form = DesignForm(request.POST, instance=d)
        fehler = []
        if form.is_valid():
            for f in DATEI_FELDER:
                if request.FILES.get(f):
                    try:
                        dz.bild_speichern(d, f, request.FILES[f])
                    except ValueError as e:
                        fehler.append(f"{Design._meta.get_field(f).verbose_name}: {e}")
            if not fehler:
                d = form.save(commit=False)
                d.vorher = vorher
                d.save()
                messages.success(request, "Design gespeichert – gilt sofort für alle Geräte.")
                return redirect("design")
        for f in fehler:
            messages.error(request, f)
    else:
        form = DesignForm(instance=d)
    return render(request, "kern/design.html", {
        "form": form, "d": d, "vorlagen": dz.VORLAGEN, "pruefung": dz.pruefung(d), "max_mb": dz.MAX_BYTES // (1024 * 1024),
        "firmenname_standard": Firma.laden().name,
    })


@cache_control(public=True, max_age=3600)
def design_datei(request, feld):
    """Logo/Hintergrund ausliefern (auch ohne Anmeldung, für die Anmeldeseite). SVG läuft mit CSP ohne Skripte."""
    if feld not in DATEI_FELDER:
        raise Http404
    datei = getattr(Design.laden(), feld)
    if not datei:
        raise Http404
    try:
        f = datei.open("rb")
    except FileNotFoundError as e:
        raise Http404 from e
    typ = mimetypes.guess_type(datei.name)[0] or "application/octet-stream"
    if typ not in ("image/png", "image/jpeg", "image/gif", "image/webp", "image/svg+xml"):
        raise Http404
    antwort = FileResponse(f, content_type=typ)
    antwort["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"
    antwort["X-Content-Type-Options"] = "nosniff"
    return antwort
