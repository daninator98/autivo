from decimal import Decimal

from django.conf import settings
from django.db import models, transaction

from kern.middleware import aktueller_benutzer


class Lagerplatz(models.Model):
    bezeichnung = models.CharField("Lagerplatz", max_length=30, unique=True, help_text="z. B. A-01-03")
    beschreibung = models.CharField("Beschreibung", max_length=200, blank=True)

    class Meta:
        ordering = ["bezeichnung"]
        verbose_name = "Lagerplatz"
        verbose_name_plural = "Lagerplätze"

    def __str__(self):
        return self.bezeichnung

    @classmethod
    def standard(cls):
        obj, _ = cls.objects.get_or_create(bezeichnung="HAUPT", defaults={"beschreibung": "Hauptlager"})
        return obj


class Lagerbewegung(models.Model):
    """Jede Bestandsänderung ist eine Buchung. Buchungen werden nie geändert oder gelöscht."""

    ZUGANG, ABGANG, KORREKTUR, INVENTUR, VERKAUF, RETOURE, UMLAGERUNG = (
        "zugang", "abgang", "korrektur", "inventur", "verkauf", "retoure", "umlagerung",
    )
    ARTEN = [
        (ZUGANG, "Wareneingang"),
        (ABGANG, "Abgang"),
        (KORREKTUR, "Korrektur"),
        (INVENTUR, "Inventur"),
        (VERKAUF, "Verkauf"),
        (RETOURE, "Retoure"),
        (UMLAGERUNG, "Umlagerung"),
    ]

    zeit = models.DateTimeField("Zeit", auto_now_add=True, db_index=True)
    artikel = models.ForeignKey("artikel.Artikel", on_delete=models.PROTECT, related_name="lagerbewegungen")
    lagerplatz = models.ForeignKey(Lagerplatz, on_delete=models.PROTECT, related_name="bewegungen")
    menge = models.DecimalField("Menge", max_digits=10, decimal_places=2, help_text="positiv = Zugang, negativ = Abgang")
    art = models.CharField("Art", max_length=20, choices=ARTEN)
    text = models.CharField("Text", max_length=200, blank=True)
    beleg = models.ForeignKey("belege.Beleg", null=True, blank=True, on_delete=models.PROTECT, related_name="lagerbewegungen")
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-zeit", "-id"]
        verbose_name = "Lagerbewegung"
        verbose_name_plural = "Lagerbewegungen"

    def __str__(self):
        return f"{self.get_art_display()} {self.menge} × {self.artikel.artikelnummer} ({self.lagerplatz})"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Lagerbuchungen sind unveränderbar. Bitte eine Korrekturbuchung erfassen.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Lagerbuchungen dürfen nicht gelöscht werden.")


def bestand(artikel, lagerplatz=None):
    qs = Lagerbewegung.objects.filter(artikel=artikel)
    if lagerplatz is not None:
        qs = qs.filter(lagerplatz=lagerplatz)
    return qs.aggregate(s=models.Sum("menge"))["s"] or Decimal("0")


def buchen(artikel, menge, art, text="", lagerplatz=None, beleg=None):
    """Bucht eine Bestandsänderung. menge > 0 = Zugang, menge < 0 = Abgang."""
    lagerplatz = lagerplatz or artikel.standard_lagerplatz or Lagerplatz.standard()
    bewegung = Lagerbewegung.objects.create(
        artikel=artikel,
        lagerplatz=lagerplatz,
        menge=Decimal(menge),
        art=art,
        text=text[:200],
        beleg=beleg,
        benutzer=aktueller_benutzer(),
    )
    if bewegung.menge < 0:
        from einkauf.automatik import nach_buchung  # Bestand 0 -> automatisch nachbestellen

        nach_buchung(bewegung)
    return bewegung


@transaction.atomic
def inventur(artikel, lagerplatz, gezaehlt, text="Inventurzählung"):
    """Setzt den Bestand auf die gezählte Menge, indem die Differenz gebucht wird."""
    differenz = Decimal(gezaehlt) - bestand(artikel, lagerplatz)
    if differenz == 0:
        return None
    return buchen(artikel, differenz, Lagerbewegung.INVENTUR, text, lagerplatz)
