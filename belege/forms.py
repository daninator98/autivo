from django import forms
from django.utils import timezone

from kunden.models import ZAHLUNGSARTEN, Fahrzeug, Kunde

from .models import Beleg, Textbaustein, Zahlung


class KundeFeld(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        ort = f", {obj.ort}" if obj.ort else ""
        return f"{obj.kundennummer} – {obj.name}{ort}"


class KopfForm(forms.ModelForm):
    kunde = KundeFeld(queryset=Kunde.objects.filter(aktiv=True), required=False, label="Kunde",
                      empty_label="– Barverkauf / ohne Kunde –")

    class Meta:
        model = Beleg
        fields = ["kunde", "fahrzeug", "lieferadresse", "laufkunde", "zahlungsart", "leistungsdatum", "besteller", "bestellnummer",
                  "bemerkung", "kommissionier_hinweis", "ware_zurueck"]
        widgets = {
            "leistungsdatum": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "bemerkung": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fahrzeug"].queryset = Fahrzeug.objects.all()
        self.fields["fahrzeug"].required = False
        k = self.instance.kunde if self.instance.kunde_id else None
        if self.instance.typ in (Beleg.AUFTRAG, Beleg.LIEFERSCHEIN, Beleg.RECHNUNG) and k and k.adressen.filter(art="liefer").exists():
            self.fields["lieferadresse"].queryset = k.adressen.filter(art="liefer")
            self.fields["lieferadresse"].empty_label = "– Kundenanschrift –"
        else:
            del self.fields["lieferadresse"]
        if self.instance.typ != Beleg.GUTSCHRIFT:
            del self.fields["ware_zurueck"]
        if self.instance.typ in (Beleg.LIEFERSCHEIN, Beleg.GUTSCHRIFT, Beleg.KASSENBON):
            del self.fields["zahlungsart"]  # Kasse fragt Bar/Karte selbst ab; Lieferschein/Gutschrift ohne Zahlungsart
        else:
            k = self.instance.kunde if self.instance.kunde_id else None
            standard = (k.get_zahlungsart_display() if k and k.zahlungsart else "automatisch") if k else "Rechnung"
            self.fields["zahlungsart"].choices = [("", f"Standard ({standard})")] + ZAHLUNGSARTEN

    def clean(self):
        daten = super().clean()
        fz, kunde = daten.get("fahrzeug"), daten.get("kunde")
        if fz and (kunde is None or fz.kunde_id != kunde.pk):
            daten["fahrzeug"] = None  # Kunde gewechselt: Fahrzeug des alten Kunden fällt weg
        la = daten.get("lieferadresse")
        if la and (kunde is None or la.kunde_id != kunde.pk):
            daten["lieferadresse"] = None
        return daten

    def fahrzeuge(self):
        """Fahrzeuge des (gewählten) Kunden für die Auswahl-Chips."""
        kunde = self.cleaned_data.get("kunde") if self.is_bound and hasattr(self, "cleaned_data") else self.instance.kunde
        return list(kunde.fahrzeuge.all()) if kunde else []

    def fahrzeug_gewaehlt(self):
        wert = self["fahrzeug"].value()
        return str(wert) if wert else ""


class ZahlungForm(forms.ModelForm):
    class Meta:
        model = Zahlung
        fields = ["datum", "betrag", "art", "notiz"]
        widgets = {"datum": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, rechnung=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.rechnung = rechnung
        if not self.is_bound:
            self.initial.setdefault("datum", timezone.localdate())
            if rechnung is not None:
                self.initial.setdefault("betrag", rechnung.offen)

    def clean_betrag(self):
        betrag = self.cleaned_data["betrag"]
        if betrag <= 0:
            raise forms.ValidationError("Der Betrag muss größer als 0 sein.")
        if self.rechnung is not None and betrag > self.rechnung.offen:
            raise forms.ValidationError(f"Mehr als der offene Betrag ({self.rechnung.offen} €).")
        return betrag


class TextbausteinForm(forms.ModelForm):
    class Meta:
        model = Textbaustein
        fields = ["titel", "text", "belegtypen", "sortierung", "aktiv"]
        widgets = {"text": forms.Textarea(attrs={"rows": 6})}

    def clean_belegtypen(self):
        typen = self.cleaned_data["belegtypen"].upper().replace(",", " ").split()
        erlaubt = {t for t, _ in Beleg.TYPEN}
        falsch = [t for t in typen if t not in erlaubt]
        if falsch:
            raise forms.ValidationError(f"Unbekannte Kürzel: {', '.join(falsch)} (erlaubt: {', '.join(sorted(erlaubt))}).")
        return " ".join(typen)
