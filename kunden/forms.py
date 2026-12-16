from decimal import Decimal

from django import forms

from .models import Adresse, Fahrzeug, Kunde, Kundengruppe


class FahrzeugForm(forms.ModelForm):
    class Meta:
        model = Fahrzeug
        fields = ["kennzeichen", "fin", "hsn", "tsn", "hersteller", "modell", "erstzulassung", "leistung_kw",
                  "hubraum_ccm", "kraftstoff", "motorcode", "getriebecode", "km_stand", "km_datum", "hu_faellig", "notiz"]
        widgets = {"erstzulassung": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "km_datum": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "hu_faellig": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def clean(self):
        daten = super().clean()
        if daten.get("km_stand") is not None and not daten.get("km_datum"):
            from django.utils import timezone

            daten["km_datum"] = timezone.localdate()
        for feld in ("motorcode", "getriebecode"):
            daten[feld] = (daten.get(feld) or "").strip().upper()
        return daten


class FotoForm(forms.Form):
    foto = forms.FileField(
        label="Foto oder Scan des Fahrzeugscheins",
        widget=forms.ClearableFileInput(attrs={"accept": "image/*,application/pdf", "capture": "environment"}),
        help_text="Am Handy öffnet sich direkt die Kamera. Das Bild wird nur ausgelesen, nicht gespeichert.",
    )


class KundeForm(forms.ModelForm):
    class Meta:
        model = Kunde
        fields = [
            "typ", "name", "zusatz", "strasse", "plz", "ort", "land", "telefon", "mobil", "email",
            "ust_id", "iban", "leitweg_id", "erechnung_format", "kostenstelle", "erechnung_kaeufer_id", "kundengruppe", "rabatt_prozent", "rabatt_ausweisen", "zahlungsart", "zahlungsziel_tage", "skonto_prozent", "skonto_tage",
            "kreditlimit", "sammelrechnung", "shop_rechnung", "vertreter", "wunschtour", "aktiv", "notiz",
        ]
        widgets = {"notiz": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["skonto_prozent"].required = False  # leer = kein Skonto

    def clean_skonto_prozent(self):
        return self.cleaned_data.get("skonto_prozent") or Decimal("0")

    def clean(self):
        daten = super().clean()
        if daten.get("skonto_prozent") and daten.get("skonto_tage") is None:
            self.add_error("skonto_tage", "Bitte die Skonto-Frist in Tagen angeben.")
        return daten


class AdresseForm(forms.ModelForm):
    class Meta:
        model = Adresse
        fields = ["art", "name", "zusatz", "strasse", "plz", "ort", "land", "standard"]


class KundengruppeForm(forms.ModelForm):
    class Meta:
        model = Kundengruppe
        fields = ["name", "rabatt_prozent", "notiz"]


class RabattregelForm(forms.ModelForm):
    class Meta:
        from artikel.models import Rabattregel

        model = Rabattregel
        fields = ["hersteller", "warengruppe", "art", "wert"]
        widgets = {
            "hersteller": forms.TextInput(attrs={"list": "liste-hersteller", "placeholder": "alle"}),
            "warengruppe": forms.TextInput(attrs={"list": "liste-warengruppen", "placeholder": "alle"}),
            "wert": forms.NumberInput(attrs={"class": "klein", "step": "0.01"}),
        }


class FestpreisForm(forms.ModelForm):
    artikel_code = forms.CharField(label="Artikel", max_length=100,
                                   widget=forms.TextInput(attrs={"placeholder": "Art.-Nr., EAN oder Herstellernr."}))

    class Meta:
        from artikel.models import Festpreis

        model = Festpreis
        fields = ["preis_netto", "gueltig_bis"]
        widgets = {"preis_netto": forms.NumberInput(attrs={"class": "mittel", "step": "0.01"}),
                   "gueltig_bis": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["artikel_code"] = self.instance.artikel.artikelnummer

    def clean_artikel_code(self):
        from artikel.models import finde_per_code

        a = finde_per_code(self.cleaned_data["artikel_code"])
        if a is None:
            raise forms.ValidationError("Artikel nicht eindeutig gefunden.")
        self.instance.artikel = a
        return self.cleaned_data["artikel_code"]


def regel_formset(**kw):
    from artikel.models import Rabattregel

    return forms.modelformset_factory(Rabattregel, form=RabattregelForm, extra=2, can_delete=True)(**kw)


def festpreis_formset(**kw):
    from artikel.models import Festpreis

    return forms.modelformset_factory(Festpreis, form=FestpreisForm, extra=2, can_delete=True)(**kw)
