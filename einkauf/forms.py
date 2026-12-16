from decimal import Decimal

from django import forms

from .models import Lieferant, Reklamation


class LieferantForm(forms.ModelForm):
    class Meta:
        model = Lieferant
        fields = ["name", "typ", "lieferantennummer", "strasse", "plz", "ort", "kundennummer", "ust_id", "iban", "bic", "ansprechpartner", "telefon", "email_bestellung", "webshop_url",
                  "anbindung", "status", "lieferzeit_tage", "mindestbestellwert", "versandkosten", "versandfrei_ab", "prioritaet", "bezugskosten_prozent",
                  "teuerung_prozent", "hauptlieferant_fuer", "preisliste_rabatt_prozent", "aktiv", "notiz"]
        widgets = {"notiz": forms.Textarea(attrs={"rows": 3})}


class PreislisteForm(forms.Form):
    datei = forms.FileField(label="Preisliste (CSV, Excel .xlsx oder Datanorm)",
                            help_text="Spalten werden über das Importprofil des Lieferanten oder automatisch erkannt.")
    neue_artikel_anlegen = forms.BooleanField(
        label="Unbekannte Teile als neue Artikel anlegen", required=False,
        help_text="Sonst werden nur Angebote zu vorhandenen Artikeln zugeordnet; der Rest bleibt in der Teileanfrage suchbar.",
    )
    aufschlag = forms.DecimalField(label="Aufschlag % für neue Artikel", required=False, max_digits=6, decimal_places=2,
                                   help_text="Leer = Standard aus den Firmendaten")



class ReklamationForm(forms.Form):
    art = forms.ChoiceField(label="Art", choices=Reklamation.ARTEN)
    artikel_code = forms.CharField(label="Artikel (Nr., EAN oder Herstellernr.)", required=False,
                                   widget=forms.TextInput(attrs={"data-scan": "zaehlen", "autocomplete": "off"}))
    bezeichnung = forms.CharField(label="Teil (falls kein Artikel)", required=False, max_length=300)
    menge = forms.DecimalField(label="Menge", min_value=Decimal("0.01"), initial=1, max_digits=10, decimal_places=2)
    belegnummer = forms.CharField(label="Kundenbeleg (Rechnung/Bon/Lieferschein-Nr.)", required=False, max_length=30)
    lieferant = forms.ModelChoiceField(label="Lieferant", queryset=Lieferant.objects.filter(aktiv=True), required=False,
                                       help_text="Leer = letzter Lieferant des Artikels")
    beschreibung = forms.CharField(label="Fehlerbeschreibung", widget=forms.Textarea(attrs={"rows": 3}), required=False)
    foto = forms.FileField(label="Foto (optional)", required=False,
                           widget=forms.ClearableFileInput(attrs={"accept": "image/*,.pdf", "capture": "environment"}))

    def clean(self):
        from artikel.models import finde_per_code
        from belege.models import Beleg

        d = super().clean()
        code = (d.get("artikel_code") or "").strip()
        d["artikel"] = finde_per_code(code) if code else None
        if code and d["artikel"] is None:
            self.add_error("artikel_code", "Kein Artikel mit diesem Code gefunden.")
        if not code and not (d.get("bezeichnung") or "").strip():
            self.add_error("bezeichnung", "Bitte Artikel oder Teil angeben.")
        nr = (d.get("belegnummer") or "").strip()
        d["kundenbeleg"] = Beleg.objects.filter(nummer__iexact=nr).first() if nr else None
        if nr and d["kundenbeleg"] is None:
            self.add_error("belegnummer", "Beleg nicht gefunden.")
        return d
