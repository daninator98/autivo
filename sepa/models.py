import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


def _mod97(zeichen):
    zahl = "".join(str(int(c, 36)) for c in zeichen)
    return int(zahl) % 97


def pruefe_iban(iban):
    iban = re.sub(r"\s", "", (iban or "").upper())
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", iban) or _mod97(iban[4:] + iban[:4]) != 1:
        raise ValidationError("Die IBAN ist ungültig (Prüfziffer stimmt nicht).")
    if iban.startswith("DE") and len(iban) != 22:
        raise ValidationError("Eine deutsche IBAN hat 22 Zeichen.")
    return iban


def pruefe_glaeubiger_id(ci):
    """Gläubiger-ID: Land(2) Prüfziffer(2) Geschäftsbereich(3) nationale Kennung; Prüfung ohne Geschäftsbereich."""
    ci = re.sub(r"\s", "", (ci or "").upper())
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{3}[A-Z0-9]{1,28}", ci) or _mod97(ci[7:] + ci[:4]) != 1:
        raise ValidationError("Die Gläubiger-Identifikationsnummer ist ungültig.")
    return ci


class SepaMandat(models.Model):
    """SEPA-Basislastschriftmandat (CORE) eines Kunden."""

    kunde = models.ForeignKey("kunden.Kunde", on_delete=models.PROTECT, related_name="sepa_mandate")
    referenz = models.CharField("Mandatsreferenz", max_length=35, unique=True, editable=False)
    kontoinhaber = models.CharField("Kontoinhaber", max_length=70)
    iban = models.CharField("IBAN", max_length=34, validators=[pruefe_iban])
    bic = models.CharField("BIC", max_length=11, blank=True, help_text="Bei deutschen Konten nicht nötig")
    CORE, B2B = "CORE", "B2B"
    art = models.CharField("Lastschriftart", max_length=4, default=CORE,
                           choices=[(CORE, "Basislastschrift (CORE)"), (B2B, "Firmenlastschrift (B2B)")],
                           help_text="B2B nur mit Firmenkunden; der Kunde muss das Mandat zusätzlich seiner Bank melden.")
    schon_genutzt = models.BooleanField("Mandat wurde schon genutzt", default=False,
                                        help_text="An, wenn mit diesem Mandat schon früher eingezogen wurde (dann Folgelastschrift).")
    unterschrieben_am = models.DateField("Unterschrieben am")
    aktiv = models.BooleanField("Aktiv", default=True)
    widerrufen_am = models.DateField("Widerrufen am", null=True, blank=True)
    angelegt = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-angelegt"]
        verbose_name = "SEPA-Mandat"
        verbose_name_plural = "SEPA-Mandate"

    def __str__(self):
        return f"{self.referenz} ({self.kunde.name})"

    def save(self, *args, **kwargs):
        self.iban = re.sub(r"\s", "", self.iban.upper())
        self.bic = self.bic.strip().upper()
        if not self.referenz:
            nr = SepaMandat.objects.filter(kunde=self.kunde).count() + 1
            self.referenz = f"M-{self.kunde.kundennummer}-{nr}"
        super().save(*args, **kwargs)

    @property
    def sequenz(self):
        """FRST für die erste Lastschrift eines Mandats, danach RCUR. Zurückgegebene Lastschriften zählen nicht."""
        if self.schon_genutzt or not self.pk:
            return "RCUR" if self.schon_genutzt else "FRST"
        genutzt = self.lastschriftposten_set.exclude(ergebnis="rueck").exists()
        return "RCUR" if genutzt else "FRST"

    @property
    def iban_kurz(self):
        return f"{self.iban[:4]} **** {self.iban[-4:]}"


def aktives_mandat(kunde):
    if kunde is None:
        return None
    return kunde.sepa_mandate.filter(aktiv=True).order_by("-unterschrieben_am").first()


class Lastschriftlauf(models.Model):
    ERSTELLT, EINGEZOGEN = "erstellt", "eingezogen"
    STATUS = [(ERSTELLT, "Datei erstellt – bei der Bank einreichen"), (EINGEZOGEN, "Eingezogen und gebucht")]

    nachricht_id = models.CharField(max_length=35, unique=True)
    faellig = models.DateField("Einzugsdatum")
    anzahl = models.PositiveIntegerField()
    summe = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS, default=ERSTELLT)
    zusammengefasst = models.BooleanField("Rechnungen je Kunde zu einem Einzug zusammengefasst", default=False)
    xml = models.TextField()
    erstellt = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-erstellt"]
        verbose_name = "Lastschriftlauf"
        verbose_name_plural = "Lastschriftläufe"

    def __str__(self):
        return f"Lastschriftlauf {self.nachricht_id}"


class LastschriftPosten(models.Model):
    OFFEN, EINGEZOGEN, RUECKLASTSCHRIFT = "offen", "eingezogen", "rueck"
    ERGEBNISSE = [(OFFEN, "Offen"), (EINGEZOGEN, "Eingezogen"), (RUECKLASTSCHRIFT, "Rücklastschrift")]

    lauf = models.ForeignKey(Lastschriftlauf, on_delete=models.PROTECT, related_name="posten")
    rechnung = models.ForeignKey("belege.Beleg", on_delete=models.PROTECT, related_name="lastschriften")
    mandat = models.ForeignKey(SepaMandat, on_delete=models.PROTECT)
    betrag = models.DecimalField(max_digits=12, decimal_places=2)
    end_to_end_id = models.CharField(max_length=35)
    ergebnis = models.CharField(max_length=10, choices=ERGEBNISSE, default=OFFEN)
    sequenz = models.CharField(max_length=4, default="RCUR")

    class Meta:
        verbose_name = "Lastschrift"
        verbose_name_plural = "Lastschriften"

    def __str__(self):
        return f"{self.betrag} € – {self.rechnung}"


class Ueberweisungslauf(models.Model):
    """Sammelüberweisung (pain.001): Lieferantenrechnungen und Erstattungen an Kunden."""

    ERSTELLT, GEBUCHT = "erstellt", "gebucht"
    STATUS = [(ERSTELLT, "Datei erstellt – bei der Bank einreichen"), (GEBUCHT, "Ausgeführt und gebucht")]

    nachricht_id = models.CharField(max_length=35, unique=True)
    ausfuehrung = models.DateField("Ausführungsdatum")
    anzahl = models.PositiveIntegerField()
    summe = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS, default=ERSTELLT)
    xml = models.TextField()
    erstellt = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    gebucht_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-erstellt"]
        verbose_name = "Überweisungslauf"
        verbose_name_plural = "Überweisungsläufe"

    def __str__(self):
        return f"Überweisungen {self.nachricht_id}"


class Ueberweisung(models.Model):
    """Eine Überweisung im Lauf: an einen Lieferanten (Rechnungen minus Gutschriften) oder Erstattung an einen Kunden."""

    lauf = models.ForeignKey(Ueberweisungslauf, on_delete=models.PROTECT, related_name="posten")
    empfaenger = models.CharField(max_length=70)
    iban = models.CharField(max_length=34)
    bic = models.CharField(max_length=11, blank=True)
    betrag = models.DecimalField(max_digits=12, decimal_places=2)
    zweck = models.CharField(max_length=140)
    end_to_end_id = models.CharField(max_length=35)
    lieferant = models.ForeignKey("einkauf.Lieferant", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    eingangsrechnungen = models.ManyToManyField("einkauf.Eingangsrechnung", blank=True, related_name="ueberweisungen")
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    kundenrechnung = models.ForeignKey("belege.Beleg", null=True, blank=True, on_delete=models.PROTECT, related_name="erstattungen")

    def __str__(self):
        return f"{self.betrag} € an {self.empfaenger}"
