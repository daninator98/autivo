from django import forms

from .models import Shopeinstellung


class AllgemeinForm(forms.ModelForm):
    class Meta:
        model = Shopeinstellung
        fields = ["titel", "untertitel", "banner_text", "banner_bild", "oeffnungszeiten", "anfahrt", "karte_link",
                  "bestand_anzeige", "lieferantenbestand", "nur_freigegebene", "abholung", "versand", "versandkosten",
                  "versandfrei_ab", "mindestbestellwert", "email_bestellung"]
        widgets = {"banner_text": forms.Textarea(attrs={"rows": 3}), "oeffnungszeiten": forms.Textarea(attrs={"rows": 4}),
                   "anfahrt": forms.Textarea(attrs={"rows": 3})}


class ZahlungForm(forms.ModelForm):
    class Meta:
        model = Shopeinstellung
        fields = ["zahlung_vorkasse", "zahlung_abholung", "zahlung_online", "zahlung_konto", "zahlung_rechnung",
                  "zahlung_lastschrift"]


class RechtForm(forms.ModelForm):
    class Meta:
        model = Shopeinstellung
        fields = ["impressum", "agb", "widerruf", "datenschutz", "versand_text"]
        widgets = {f: forms.Textarea(attrs={"rows": 8}) for f in fields}
