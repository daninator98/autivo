
from django.conf import settings
from django.db import models


class Flyer(models.Model):
    """Angebotsflyer: Aktionsartikel mit Bild, Artikelnummer und Preis als druckfertiges A4-Blatt."""

    ROT, BLAU, GRUEN, SCHWARZ = "rot", "blau", "gruen", "schwarz"
    FARBEN = [(ROT, "Rot (Aktion)"), (BLAU, "Blau"), (GRUEN, "Grün"), (SCHWARZ, "Schwarz/Gelb (Werkstatt)")]

    titel = models.CharField("Überschrift", max_length=80, default="Unsere Angebote")
    untertitel = models.CharField("Unterzeile", max_length=160, blank=True)
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True)
    farbe = models.CharField("Farbschema", max_length=10, choices=FARBEN, default=ROT)
    spalten = models.PositiveSmallIntegerField("Artikel je Zeile", choices=[(2, "2 (groß)"), (3, "3"), (4, "4 (kompakt)")], default=3)
    fusszeile = models.CharField("Fußzeile", max_length=200, blank=True,
                                 default="Alle Preise inkl. MwSt. · Solange Vorrat reicht · Altteilpfand zzgl.")
    erstellt = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-erstellt"]
        verbose_name = "Angebotsflyer"
        verbose_name_plural = "Angebotsflyer"

    def __str__(self):
        return self.titel


class FlyerPosten(models.Model):
    flyer = models.ForeignKey(Flyer, on_delete=models.CASCADE, related_name="posten")
    pos = models.PositiveIntegerField(default=1)
    artikel = models.ForeignKey("artikel.Artikel", null=True, blank=True, on_delete=models.SET_NULL)
    artikelnummer = models.CharField("Art.-Nr.", max_length=60, blank=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=120)
    hersteller = models.CharField("Hersteller", max_length=80, blank=True)
    werbetext = models.CharField("Werbetext", max_length=160, blank=True)
    preis_brutto = models.DecimalField("Aktionspreis brutto", max_digits=10, decimal_places=2)
    statt_brutto = models.DecimalField("Statt-Preis brutto", max_digits=10, decimal_places=2, null=True, blank=True,
                                       help_text="Wird durchgestrichen gezeigt (nur wenn höher)")
    bild_url = models.URLField("Bild-Link", max_length=500, blank=True)

    class Meta:
        ordering = ["pos", "id"]

    def __str__(self):
        return self.bezeichnung

    @property
    def bild(self):
        """Eigenes Artikelbild, sonst Bild des Lieferanten (Preisliste), später TecDoc."""
        if self.artikel_id and self.artikel and self.artikel.bild:
            return f"/dateien/{self.artikel.bild.name}"
        return self.bild_url

    @property
    def ersparnis_prozent(self):
        if self.statt_brutto and self.statt_brutto > self.preis_brutto:
            return int(((self.statt_brutto - self.preis_brutto) / self.statt_brutto * 100).to_integral_value())
        return None
