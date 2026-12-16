from django import forms

from kunden.models import Fahrzeug

from .models import Reifenlagerort, Reifensatz, lies_dimension


def pruefe_bild(bild, max_mb=8):
    """Nur echte JPG/PNG/WEBP-Bilder (Magic Bytes, nicht nur die Dateiendung)."""
    kopf = bild.read(12)
    bild.seek(0)
    if not (kopf[:3] == b"\xff\xd8\xff" or kopf[:8] == b"\x89PNG\r\n\x1a\n" or (kopf[:4] == b"RIFF" and kopf[8:12] == b"WEBP")):
        raise forms.ValidationError(f"„{bild.name}“ ist kein Bild im Format JPG, PNG oder WEBP.")
    if bild.size > max_mb * 1024 * 1024:
        raise forms.ValidationError(f"„{bild.name}“ ist größer als {max_mb} MB.")
    return bild


class MehrereDateien(forms.ClearableFileInput):
    allow_multiple_selected = True


class FotoFeld(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MehrereDateien(attrs={"accept": "image/*", "capture": "environment", "multiple": True}))
        kwargs.setdefault("required", False)
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        dateien = data if isinstance(data, (list, tuple)) else ([data] if data else [])
        return [pruefe_bild(super(FotoFeld, self).clean(d, initial)) for d in dateien]


def _dezimal(label):
    return forms.DecimalField(label=label, required=False, max_digits=3, decimal_places=1, min_value=0, max_value=20,
                              widget=forms.NumberInput(attrs={"step": "0.1", "inputmode": "decimal"}))


class ReifensatzForm(forms.ModelForm):
    dimension = forms.CharField(label="Dimension", required=False, help_text="z. B. 205/55 R16 91V – füllt die Felder unten aus",
                                widget=forms.TextInput(attrs={"placeholder": "205/55 R16 91V"}))
    fotos = FotoFeld(label="Fotos", help_text="Mehrere möglich. Am Handy öffnet sich die Kamera.")

    class Meta:
        model = Reifensatz
        fields = ["fahrzeug", "saison", "hersteller", "modell", "dimension", "breite", "querschnitt", "zoll", "lastindex",
                  "speedindex", "anzahl", "dot", "profil_vl", "profil_vr", "profil_hl", "profil_hr", "mit_felgen",
                  "felgenart", "rdks", "lagergebuehr", "zustand", "fotos"]
        widgets = {"zustand": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, kunde=None, **kwargs):
        super().__init__(*args, **kwargs)
        kunde = kunde or (self.instance.kunde if self.instance.pk else None)
        self.fields["fahrzeug"].queryset = Fahrzeug.objects.filter(kunde=kunde) if kunde else Fahrzeug.objects.none()
        self.fields["fahrzeug"].empty_label = "– ohne Fahrzeug –"
        for f in ["profil_vl", "profil_vr", "profil_hl", "profil_hr"]:
            self.fields[f].widget.attrs.update({"step": "0.1", "inputmode": "decimal", "min": "0", "max": "20"})
        self.fields["lagergebuehr"].help_text = "Leer oder 0 = Standard aus den Einstellungen"
        self.fields["lagergebuehr"].required = False
        if self.instance.pk:
            self.fields["dimension"].initial = self.instance.dimension

    def clean_dot(self):
        dot = (self.cleaned_data.get("dot") or "").strip()
        if dot and not (dot.isdigit() and len(dot) == 4 and 1 <= int(dot[:2]) <= 53):
            raise forms.ValidationError("DOT bitte als vier Ziffern WWJJ, z. B. 2321 = Woche 23 / 2021.")
        return dot

    def clean_lagergebuehr(self):
        from decimal import Decimal

        return self.cleaned_data.get("lagergebuehr") or Decimal("0")

    def clean(self):
        daten = super().clean()
        gelesen = lies_dimension(daten.get("dimension"))
        if daten.get("dimension") and not gelesen:
            self.add_error("dimension", "Nicht erkannt – bitte z. B. „205/55 R16 91V“ oder die Felder einzeln ausfüllen.")
        for feld, wert in gelesen.items():
            if not daten.get(feld):
                daten[feld] = wert
                setattr(self.instance, feld, wert)
        if daten.get("felgenart") and not daten.get("mit_felgen"):
            daten["mit_felgen"] = True
            self.instance.mit_felgen = True
        return daten


class LagerortWahlForm(forms.Form):
    lagerort = forms.ModelChoiceField(label="Lagerplatz", queryset=Reifenlagerort.objects.none())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lagerort"].queryset = Reifenlagerort.freie()
        vorschlag = Reifenlagerort.vorschlag()
        if vorschlag:
            self.fields["lagerort"].initial = vorschlag.pk
            self.fields["lagerort"].help_text = f"Vorschlag: {vorschlag} (erster freier Platz)"
        else:
            self.fields["lagerort"].help_text = "Kein freier Platz – bitte zuerst Lagerplätze anlegen."


class ProfilForm(forms.Form):
    profil_vl = _dezimal("VL (mm)")
    profil_vr = _dezimal("VR (mm)")
    profil_hl = _dezimal("HL (mm)")
    profil_hr = _dezimal("HR (mm)")
    notiz = forms.CharField(label="Notiz", required=False, max_length=300)


class LagerorteAnlegenForm(forms.Form):
    halle = forms.CharField(label="Halle", max_length=5, initial="A")
    regal_von = forms.IntegerField(label="Regal von", min_value=1, max_value=99, initial=1)
    regal_bis = forms.IntegerField(label="Regal bis", min_value=1, max_value=99, initial=5)
    ebenen = forms.IntegerField(label="Ebenen je Regal", min_value=1, max_value=9, initial=3)
    plaetze = forms.IntegerField(label="Plätze je Ebene", min_value=1, max_value=20, initial=4)

    def clean(self):
        d = super().clean()
        if d.get("regal_von") and d.get("regal_bis"):
            if d["regal_bis"] < d["regal_von"]:
                raise forms.ValidationError("„Regal bis“ muss größer oder gleich „Regal von“ sein.")
            if (d["regal_bis"] - d["regal_von"] + 1) * d.get("ebenen", 1) * d.get("plaetze", 1) > 2000:
                raise forms.ValidationError("Bitte höchstens 2000 Plätze auf einmal anlegen.")
        return d
