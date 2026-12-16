from decimal import Decimal

from django import forms

from .logik import SCHEINE_MUENZEN
from .models import Kasse, Kassenbewegung


class KasseForm(forms.ModelForm):
    class Meta:
        model = Kasse
        fields = ["name", "seriennummer", "standort", "tse_art", "fiskaly_tss_id", "fiskaly_client_id",
                  "tse_zertifikat_id", "anschaffung", "trainingsmodus", "aktiv", "bon_breite", "bon_fusstext"]
        widgets = {"anschaffung": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "bon_fusstext": forms.Textarea(attrs={"rows": 3})}


class GeldtransitForm(forms.Form):
    art = forms.ChoiceField(label="Art", choices=Kassenbewegung.ARTEN)
    betrag = forms.DecimalField(label="Betrag €", max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    grund = forms.CharField(label="Grund", max_length=200,
                            widget=forms.TextInput(attrs={"placeholder": "z. B. Wechselgeld, Bankeinzahlung, Porto"}))


class ZaehlForm(forms.Form):
    """Zählprotokoll: Anzahl je Schein/Münze -> Summe = Bar-Ist."""

    bemerkung = forms.CharField(label="Bemerkung (z. B. Grund einer Differenz)", max_length=300, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for wert in SCHEINE_MUENZEN:
            d = Decimal(wert)
            label = f"{d:g} €" if d >= 1 else f"{int(d * 100)} ct"
            self.fields[f"n_{wert}"] = forms.IntegerField(label=label, min_value=0, required=False,
                                                          widget=forms.NumberInput(attrs={"class": "klein zaehl", "data-wert": wert}))

    def protokoll_und_summe(self):
        protokoll, summe = {}, Decimal("0")
        for wert in SCHEINE_MUENZEN:
            anzahl = self.cleaned_data.get(f"n_{wert}") or 0
            if anzahl:
                protokoll[wert] = anzahl
                summe += Decimal(wert) * anzahl
        return protokoll, summe

    def stueckelung(self):
        return [self[f"n_{wert}"] for wert in SCHEINE_MUENZEN]
