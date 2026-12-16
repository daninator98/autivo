from decimal import Decimal

from django import forms

from artikel.models import Artikel

from .models import Lagerbewegung, Lagerplatz


class ArtikelFeld(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.artikelnummer} – {obj.bezeichnung}"


class BuchungForm(forms.Form):
    ARTEN = [
        (Lagerbewegung.ZUGANG, "Wareneingang (+)"),
        (Lagerbewegung.ABGANG, "Abgang (−), z. B. Bruch, Eigenverbrauch"),
        (Lagerbewegung.KORREKTUR, "Korrektur (+/−)"),
    ]
    artikel = ArtikelFeld(queryset=Artikel.objects.filter(aktiv=True), label="Artikel")
    lagerplatz = forms.ModelChoiceField(queryset=Lagerplatz.objects.all(), label="Lagerplatz", required=False,
                                        help_text="Leer = Standard-Lagerplatz des Artikels")
    art = forms.ChoiceField(choices=ARTEN, label="Art")
    menge = forms.DecimalField(label="Menge", max_digits=10, decimal_places=2,
                               help_text="Bei Korrektur mit Vorzeichen, z. B. -2")
    text = forms.CharField(label="Text / Grund", max_length=200, required=False)

    def clean(self):
        daten = super().clean()
        menge, art = daten.get("menge"), daten.get("art")
        if menge is None or art is None:
            return daten
        if menge == 0:
            raise forms.ValidationError("Die Menge darf nicht 0 sein.")
        if art == Lagerbewegung.ZUGANG:
            daten["menge"] = abs(menge)
        elif art == Lagerbewegung.ABGANG:
            daten["menge"] = -abs(menge)
        return daten


class InventurForm(forms.Form):
    artikel = ArtikelFeld(queryset=Artikel.objects.filter(aktiv=True), label="Artikel")
    lagerplatz = forms.ModelChoiceField(queryset=Lagerplatz.objects.all(), label="Lagerplatz")
    gezaehlt = forms.DecimalField(label="Gezählte Menge", max_digits=10, decimal_places=2, min_value=Decimal("0"))
    text = forms.CharField(label="Bemerkung", max_length=200, required=False, initial="Inventurzählung")


class LagerplatzForm(forms.ModelForm):
    class Meta:
        model = Lagerplatz
        fields = ["bezeichnung", "beschreibung"]
