from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum

NULL = Decimal("0")


class Kasse(models.Model):
    """Ein Kassenplatz (elektronisches Aufzeichnungssystem) mit seiner TSE."""

    SIMULATION, FISKALY = "simulation", "fiskaly"
    TSE_ARTEN = [(SIMULATION, "Simulation (nur Test, nicht für den Echtbetrieb!)"), (FISKALY, "fiskaly Cloud-TSE")]

    name = models.CharField("Name", max_length=50, default="Kasse 1")
    seriennummer = models.CharField(
        "Seriennummer der Kasse", max_length=60, unique=True,
        help_text="Eindeutige Kennung dieses Kassenplatzes (auch für ELSTER-Meldung und DSFinV-K).",
    )
    standort = models.CharField("Standort", max_length=200, blank=True)
    tse_art = models.CharField("TSE", max_length=20, choices=TSE_ARTEN, default=SIMULATION)
    fiskaly_tss_id = models.CharField("fiskaly TSS-ID", max_length=64, blank=True)
    fiskaly_client_id = models.CharField("fiskaly Client-ID", max_length=64, blank=True)
    tse_seriennummer = models.CharField("TSE-Seriennummer", max_length=200, blank=True,
                                        help_text="Wird bei der ersten Signatur automatisch eingetragen.")
    tse_zertifikat_id = models.CharField("BSI-Zertifizierungs-ID der TSE", max_length=50, blank=True)
    trainingsmodus = models.BooleanField("Trainingsmodus", default=False,
                                         help_text="Buchungen werden als Training gekennzeichnet und zählen nicht zum Umsatz.")
    anschaffung = models.DateField("Anschaffung / Inbetriebnahme", null=True, blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)
    bon_breite = models.PositiveSmallIntegerField("Bonbreite", choices=[(80, "80 mm"), (58, "58 mm")], default=80,
                                                  help_text="Papierbreite des Bondruckers.")
    bon_fusstext = models.TextField(
        "Text unten auf dem Bon", blank=True,
        default="Vielen Dank für Ihren Einkauf!\nAltteile gegen Pfanderstattung bitte mit Bon zurückgeben.")
    # Zähler nur für die Simulations-TSE
    sim_transaktion = models.PositiveIntegerField(default=0, editable=False)
    sim_signatur = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        verbose_name = "Kasse"
        verbose_name_plural = "Kassen"

    def __str__(self):
        return self.name

    @property
    def ist_simulation(self):
        return self.tse_art == self.SIMULATION

    def anfangsbestand(self):
        letzter = self.abschluesse.order_by("-nummer").first()
        return letzter.bar_ist if letzter else NULL


class TseVorgang(models.Model):
    """Eine TSE-Transaktion mit allen Daten, die auf den Bon und in den DSFinV-K-Export gehören."""

    AKTIV, BEENDET, ABGEBROCHEN, AUSFALL = "aktiv", "beendet", "abgebrochen", "ausfall"
    STATUS = [(AKTIV, "Aktiv"), (BEENDET, "Beendet"), (ABGEBROCHEN, "Abgebrochen"), (AUSFALL, "TSE-Ausfall")]

    kasse = models.ForeignKey(Kasse, on_delete=models.PROTECT, related_name="tse_vorgaenge")
    tx_id = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=20, choices=STATUS, default=AKTIV)
    vorgangsart = models.CharField("Vorgangstyp", max_length=40, default="Kassenbeleg-V1")
    belegart = models.CharField("Belegart TSE", max_length=30, default="RECEIPT")
    prozessdaten = models.TextField(blank=True)
    transaktionsnummer = models.PositiveIntegerField(null=True, blank=True)
    signaturzaehler = models.PositiveIntegerField(null=True, blank=True)
    start = models.DateTimeField(null=True, blank=True)
    ende = models.DateTimeField(null=True, blank=True)
    signatur = models.TextField(blank=True)
    signatur_algorithmus = models.CharField(max_length=60, blank=True)
    zeitformat = models.CharField(max_length=30, blank=True)
    tse_seriennummer = models.CharField(max_length=200, blank=True)
    public_key = models.TextField(blank=True)
    qr_daten = models.TextField(blank=True)
    fehler = models.TextField("Fehlermeldung", blank=True)
    erstellt = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "TSE-Vorgang"
        verbose_name_plural = "TSE-Vorgänge"
        ordering = ["-erstellt"]

    def __str__(self):
        return f"TSE {self.transaktionsnummer or self.tx_id[:8]} ({self.get_status_display()})"


class Kassenvorgang(models.Model):
    """Verknüpft einen Kassenbon (Beleg Typ BO) mit Kasse, Zahlung, TSE und Tagesabschluss."""

    BAR, KARTE = "bar", "karte"
    ZAHLARTEN = [(BAR, "Bar"), (KARTE, "Karte")]

    beleg = models.OneToOneField("belege.Beleg", on_delete=models.PROTECT, related_name="kassenvorgang")
    kasse = models.ForeignKey(Kasse, on_delete=models.PROTECT, related_name="vorgaenge")
    tse = models.OneToOneField(TseVorgang, null=True, blank=True, on_delete=models.PROTECT, related_name="kassenvorgang")
    zahlart = models.CharField(max_length=10, choices=ZAHLARTEN, blank=True)
    gegeben = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    rueckgeld = models.DecimalField(max_digits=10, decimal_places=2, default=NULL)
    training = models.BooleanField(default=False)
    storno_von = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="storniert_durch")
    abschluss = models.ForeignKey("Tagesabschluss", null=True, blank=True, on_delete=models.PROTECT, related_name="vorgaenge")
    kassierer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    ausweis_erfasst = models.BooleanField("Ausweis des Kunden erfasst", default=False)
    ausweis_notiz = models.CharField("Ausweis (Art, Nummer, Name)", max_length=200, blank=True)

    class Meta:
        verbose_name = "Kassenvorgang"
        verbose_name_plural = "Kassenvorgänge"

    def __str__(self):
        return str(self.beleg)


class Kassenbewegung(models.Model):
    """Geldtransit: Einlagen und Entnahmen (ebenfalls TSE-signiert)."""

    EINLAGE, ENTNAHME = "einlage", "entnahme"
    ARTEN = [(EINLAGE, "Einlage"), (ENTNAHME, "Entnahme")]

    kasse = models.ForeignKey(Kasse, on_delete=models.PROTECT, related_name="bewegungen")
    zeit = models.DateTimeField(auto_now_add=True)
    art = models.CharField(max_length=10, choices=ARTEN)
    betrag = models.DecimalField(max_digits=10, decimal_places=2, help_text="Immer positiv")
    grund = models.CharField(max_length=200)
    tse = models.OneToOneField(TseVorgang, null=True, blank=True, on_delete=models.PROTECT)
    abschluss = models.ForeignKey("Tagesabschluss", null=True, blank=True, on_delete=models.PROTECT, related_name="bewegungen")
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-zeit"]
        verbose_name = "Kassenbewegung"
        verbose_name_plural = "Kassenbewegungen"

    def __str__(self):
        return f"{self.get_art_display()} {self.betrag} €"

    @property
    def wirkung(self):
        return self.betrag if self.art == self.EINLAGE else -self.betrag

    def save(self, *args, **kwargs):
        if self.pk and self.abschluss_id and Kassenbewegung.objects.filter(pk=self.pk, abschluss__isnull=False).exists():
            raise ValueError("Bewegungen eines abgeschlossenen Tages sind unveränderbar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Kassenbewegungen dürfen nicht gelöscht werden.")


class Tagesabschluss(models.Model):
    """Z-Bon / Kassenabschluss. Unveränderbar nach dem Anlegen."""

    kasse = models.ForeignKey(Kasse, on_delete=models.PROTECT, related_name="abschluesse")
    nummer = models.PositiveIntegerField("Z-Nummer")
    beginn = models.DateTimeField(null=True, blank=True)
    ende = models.DateTimeField()
    anfangsbestand = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    umsatz_brutto = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    umsatz_bar = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    umsatz_karte = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    einlagen = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    entnahmen = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    bar_soll = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    bar_ist = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    differenz = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    anzahl_bons = models.PositiveIntegerField(default=0)
    anzahl_stornos = models.PositiveIntegerField(default=0)
    gutschein_verkauf = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    gutschein_einloesung = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    je_steuersatz = models.JSONField(default=list)
    zaehlprotokoll = models.JSONField(default=dict, blank=True)
    bemerkung = models.CharField(max_length=300, blank=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-ende"]
        unique_together = [("kasse", "nummer")]
        verbose_name = "Tagesabschluss"
        verbose_name_plural = "Tagesabschlüsse"

    def __str__(self):
        return f"Z-Bon {self.nummer} ({self.kasse})"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Tagesabschlüsse sind unveränderbar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Tagesabschlüsse dürfen nicht gelöscht werden.")


class Gutschein(models.Model):
    """Mehrzweck-Gutschein (§ 3 Abs. 13–15 UStG): beim Verkauf keine Umsatzsteuer, die fällt erst bei der Einlösung
    auf die gekaufte Ware an. Der Restwert ergibt sich aus den (unveränderbaren) Buchungen."""

    code = models.CharField("Code", max_length=20, unique=True)
    wert = models.DecimalField("Ausgabewert", max_digits=10, decimal_places=2)
    ausgestellt_am = models.DateTimeField("Ausgestellt", auto_now_add=True)
    gueltig_bis = models.DateField("Gültig bis")
    gesperrt = models.BooleanField("Gesperrt", default=False, help_text="z. B. bei Verlust oder Storno – nicht mehr einlösbar.")
    notiz = models.CharField("Notiz", max_length=200, blank=True)
    verkauf = models.ForeignKey(Kassenvorgang, null=True, blank=True, on_delete=models.PROTECT, related_name="verkaufte_gutscheine")

    class Meta:
        ordering = ["-ausgestellt_am"]
        verbose_name = "Gutschein"
        verbose_name_plural = "Gutscheine"

    def __str__(self):
        return self.code

    @property
    def restwert(self):
        return self.buchungen.aggregate(s=Sum("betrag"))["s"] or NULL

    @property
    def abgelaufen(self):
        from django.utils import timezone

        return self.gueltig_bis < timezone.localdate()

    @property
    def status(self):
        if self.gesperrt:
            return "gesperrt"
        if self.abgelaufen:
            return "abgelaufen"
        return "eingelöst" if self.restwert <= 0 else "gültig"


class GutscheinBuchung(models.Model):
    """Verkauf (+), Einlösung (−) oder Storno eines Gutscheins. Unveränderbar."""

    VERKAUF, EINLOESUNG, STORNO = "verkauf", "einloesung", "storno"
    ARTEN = [(VERKAUF, "Verkauf"), (EINLOESUNG, "Einlösung"), (STORNO, "Storno")]

    gutschein = models.ForeignKey(Gutschein, on_delete=models.PROTECT, related_name="buchungen")
    zeit = models.DateTimeField(auto_now_add=True)
    art = models.CharField(max_length=12, choices=ARTEN)
    betrag = models.DecimalField(max_digits=10, decimal_places=2, help_text="+ erhöht, − mindert den Restwert")
    kassenvorgang = models.ForeignKey(Kassenvorgang, null=True, blank=True, on_delete=models.PROTECT, related_name="gutscheinbuchungen")
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["zeit", "pk"]
        verbose_name = "Gutschein-Buchung"
        verbose_name_plural = "Gutschein-Buchungen"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Gutschein-Buchungen sind unveränderbar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Gutschein-Buchungen dürfen nicht gelöscht werden.")
