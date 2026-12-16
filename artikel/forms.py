import re
from decimal import Decimal

from django import forms

from . import kalkulation as k
from .models import Artikel

PREISFELDER = ["ek_netto", "ek_brutto", "vk_netto", "vk_brutto", "steuersatz", "aufschlag", "marge"]
INTERNE_FELDER = ["ek_netto", "ek_brutto", "aufschlag", "marge", "notiz"]


class ZahlFeld(forms.CharField):
    """Zahl mit Komma oder Punkt ('12,50'), ergibt Decimal oder None."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("widget", forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"}))
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        value = super().to_python(value)
        if value in ("", None):
            return None
        zahl = k.d(value)
        if zahl is None or not zahl.is_finite():
            raise forms.ValidationError("Bitte eine Zahl eingeben, z. B. 12,50.")
        return zahl

    def has_changed(self, initial, data):
        try:
            return k.d(initial) != self.to_python(data)
        except forms.ValidationError:
            return True


def _text(wert):
    return "" if wert is None else f"{wert}".replace(".", ",")


OPTIONAL_MIT_STANDARD = {"umweltbeitrag_netto": Decimal("0"), "bestelleinheit": Decimal("1"), "preiseinheit": 1,
                         "idealbestand": Decimal("0"), "saison_faktor": Decimal("1")}


class ArtikelForm(forms.ModelForm):
    """Gespeichert werden nur EK netto, VK netto und MwSt-Satz; Brutto, Aufschlag und Marge sind Eingabehilfen.

    intern=False (Kundenansicht): EK, Aufschlag, Marge und Notiz sind gar nicht im Formular und bleiben unverändert.
    """
    ek_netto = ZahlFeld(label="EK netto")
    ek_brutto = ZahlFeld(label="EK brutto")
    vk_netto = ZahlFeld(label="VK netto")
    vk_brutto = ZahlFeld(label="VK brutto")
    aufschlag = ZahlFeld(label="Aufschlag %")
    marge = ZahlFeld(label="Marge %")
    weitere_eans = forms.CharField(label="Weitere EANs", required=False,
                                   help_text="Weitere Barcodes dieses Artikels (z. B. andere Verpackung), getrennt mit Komma.")

    class Meta:
        model = Artikel
        fields = [
            "artikelnummer", "bezeichnung", "hersteller", "herstellernummer", "ean", "weitere_eans", "warengruppe",
            "einheit", "ek_netto", "vk_netto", "uvp_netto", "steuersatz", "pfand_netto", "umweltbeitrag_netto",
            "austauschteil", "gewicht_kg", "mindestbestand", "idealbestand", "saison_monate", "saison_faktor",
            "bestelleinheit", "auto_bestellmenge", "preiseinheit", "hauptlieferant",
            "standard_lagerplatz", "bild", "verkaufstext", "aktiv", "auslauf", "im_shop", "notiz",
        ]
        labels = {"notiz": "Interne Notiz"}
        widgets = {"notiz": forms.Textarea(attrs={"rows": 3}), "verkaufstext": forms.Textarea(attrs={"rows": 3}),
                   "bild": forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"})}

    def __init__(self, *args, intern=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.intern = intern
        a = self.instance
        if a.pk:
            self.initial["weitere_eans"] = ", ".join(a.zusatzcodes.values_list("code", flat=True))
            z = k.kennzahlen(a.ek_netto, a.vk_netto, a.steuersatz)
            self.initial.update({"ek_netto": _text(z["ek_netto"]), "ek_brutto": _text(z["ek_brutto"]),
                                 "vk_netto": _text(z["vk_netto"]), "vk_brutto": _text(z["vk_brutto"]),
                                 "aufschlag": _text(z["aufschlag"]), "marge": _text(z["marge"])})
        if not intern:
            for name in INTERNE_FELDER:
                self.fields.pop(name, None)
        for name in OPTIONAL_MIT_STANDARD:  # neue Felder: fehlen sie im Formular-POST, gilt der Standard
            if name in self.fields:
                self.fields[name].required = False

    def save(self, commit=True):
        artikel = super().save(commit=commit)
        if commit and "weitere_eans" in self.changed_data:
            from .models import Zusatzcode, zusatzcode_hinzufuegen

            codes = [c.strip().replace(" ", "") for c in re.split(r"[,;|\s]+", self.cleaned_data.get("weitere_eans") or "")]
            codes = [c for c in codes if c]
            Zusatzcode.objects.filter(artikel=artikel).exclude(code__in=codes).delete()
            for c in codes:
                zusatzcode_hinzufuegen(artikel, c)
        return artikel

    def clean_umweltbeitrag_netto(self):
        return self.cleaned_data.get("umweltbeitrag_netto") or OPTIONAL_MIT_STANDARD["umweltbeitrag_netto"]

    def clean_bestelleinheit(self):
        wert = self.cleaned_data.get("bestelleinheit") or OPTIONAL_MIT_STANDARD["bestelleinheit"]
        if wert <= 0:
            raise forms.ValidationError("Die Bestelleinheit muss größer als 0 sein.")
        return wert

    def clean_idealbestand(self):
        return self.cleaned_data.get("idealbestand") or OPTIONAL_MIT_STANDARD["idealbestand"]

    def clean_saison_faktor(self):
        wert = self.cleaned_data.get("saison_faktor") or OPTIONAL_MIT_STANDARD["saison_faktor"]
        if wert <= 0:
            raise forms.ValidationError("Der Saisonfaktor muss größer als 0 sein.")
        return wert

    def clean_saison_monate(self):
        from .models import saison_monate

        text = self.cleaned_data.get("saison_monate", "").strip()
        if text and not saison_monate(text):
            raise forms.ValidationError("Monate als Zahlen 1–12, z. B. 10,11,12,1,2 oder 10-3.")
        return text

    def clean_preiseinheit(self):
        return int(self.cleaned_data.get("preiseinheit") or OPTIONAL_MIT_STANDARD["preiseinheit"])

    def _geaendert(self, name):
        return name in self.fields and name in self.changed_data and self.cleaned_data.get(name) is not None

    def clean(self):
        daten = super().clean()
        satz = daten.get("steuersatz")
        if satz is None:
            return daten
        # EK: netto hat Vorrang, außer nur das Brutto-Feld wurde geändert
        if not self.intern:
            ek = self.instance.ek_netto or Decimal("0")
        elif self._geaendert("ek_brutto") and not self._geaendert("ek_netto"):
            ek = k.netto(daten["ek_brutto"], satz)
        else:
            ek = daten.get("ek_netto")
            if ek is None:
                ek = k.netto(daten["ek_brutto"], satz) if daten.get("ek_brutto") is not None else Decimal("0")
        # VK: das zuletzt geänderte Eingabefeld bestimmt
        vk = None
        try:
            if self._geaendert("vk_netto"):
                vk = daten["vk_netto"]
            elif self._geaendert("vk_brutto"):
                vk = k.netto(daten["vk_brutto"], satz)
            elif self._geaendert("aufschlag"):
                vk = k.vk_aus_aufschlag(ek, daten["aufschlag"])
            elif self._geaendert("marge"):
                vk = k.vk_aus_marge(ek, daten["marge"])
            elif daten.get("vk_netto") is not None:
                vk = daten["vk_netto"]
            elif daten.get("vk_brutto") is not None:
                vk = k.netto(daten["vk_brutto"], satz)
        except ValueError as e:
            self.add_error("marge", str(e))
            return daten
        if vk is None:
            self.add_error("vk_netto", "Bitte einen Verkaufspreis (netto oder brutto) angeben.")
            return daten
        if ek < 0:
            self.add_error("ek_netto" if self.intern else None, "Der EK darf nicht negativ sein.")
        if vk < 0:
            self.add_error("vk_netto", "Der VK darf nicht negativ sein.")
        if self.intern:
            daten["ek_netto"] = k.runden(ek)
        daten["vk_netto"] = k.runden(vk)
        return daten

    def clean_bild(self):
        bild = self.cleaned_data.get("bild")
        if bild and hasattr(bild, "read") and getattr(bild, "size", 0):
            kopf = bild.read(12)
            bild.seek(0)
            if not (kopf[:3] == b"\xff\xd8\xff" or kopf[:8] == b"\x89PNG\r\n\x1a\n" or (kopf[:4] == b"RIFF" and kopf[8:12] == b"WEBP")):
                raise forms.ValidationError("Bitte ein Bild im Format JPG, PNG oder WEBP hochladen.")
            if bild.size > 5 * 1024 * 1024:
                raise forms.ValidationError("Das Bild ist größer als 5 MB.")
        return bild


class ImportForm(forms.Form):
    datei = forms.FileField(
        label="CSV-Datei",
        help_text="Trennzeichen Semikolon, erste Zeile mit Spaltennamen, Zeichensatz UTF-8 oder Windows (Excel).",
    )


class AktionspreisForm(forms.ModelForm):
    class Meta:
        from .models import Aktionspreis

        model = Aktionspreis
        fields = ["preis_netto", "von", "bis", "bezeichnung"]
        widgets = {"von": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "bis": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "preis_netto": forms.NumberInput(attrs={"class": "mittel", "step": "0.01"})}

    def clean(self):
        d = super().clean()
        if d.get("von") and d.get("bis") and d["bis"] < d["von"]:
            self.add_error("bis", "Das Ende liegt vor dem Beginn.")
        return d
