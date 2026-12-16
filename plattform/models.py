"""Plattform-Daten (eigene Datenbank „zentrale“, siehe `plattform/router.py`): Firmen (Mandanten), Module, Buchungen,
Registrierungen, Abo-Rechnungen, Betreiber-Zugänge. Die Geschäftsdaten jeder Firma liegen NICHT hier, sondern in ihrer
eigenen Datenbank (`plattform/mandant.py`)."""
from datetime import timedelta
from decimal import Decimal

from django.db import models, transaction
from django.utils import timezone

TESTTAGE = 30
AUFBEWAHRUNG_TAGE = 60  # so lange bleiben Daten nach Ablauf/Kündigung erhalten


def _liste(text):
    return [t.strip() for t in (text or "").replace(";", ",").split(",") if t.strip()]


class Modul(models.Model):
    GRUNDPAKET, ADDON, KOMPLETT = "grundpaket", "addon", "komplett"
    KATEGORIEN = [(GRUNDPAKET, "Grundpaket"), (ADDON, "Add-on"), (KOMPLETT, "Komplettpaket")]

    schluessel = models.SlugField("Schlüssel", unique=True)
    name = models.CharField(max_length=80)
    kurz = models.CharField("Kurzbeschreibung", max_length=200, blank=True)
    beschreibung = models.TextField(blank=True)
    kategorie = models.CharField(max_length=12, choices=KATEGORIEN)
    preis_monat = models.DecimalField("Preis je Monat (netto)", max_digits=8, decimal_places=2, default=Decimal("0"))
    preis_jahr = models.DecimalField("Preis je Jahr (netto)", max_digits=9, decimal_places=2, default=Decimal("0"))
    bausteine = models.CharField(max_length=300, blank=True, help_text="Freigeschaltete Bausteine, mit Komma getrennt")
    abhaengig_von = models.CharField("Setzt voraus", max_length=200, blank=True,
                                     help_text="Modul-Schlüssel, mit Komma getrennt – eines davon muss gebucht sein")
    mengenbasiert = models.BooleanField("Anzahl wählbar", default=False, help_text="z. B. zusätzliche Benutzer")
    inklusive_benutzer = models.PositiveSmallIntegerField("Benutzer inklusive", default=0)
    hervorheben = models.BooleanField(default=False)
    sortierung = models.PositiveSmallIntegerField(default=100)
    aktiv = models.BooleanField(default=True, help_text="Inaktive Module sind nicht mehr buchbar")
    stripe_produkt = models.CharField(max_length=60, blank=True, editable=False)

    class Meta:
        ordering = ["sortierung", "name"]
        verbose_name_plural = "Module"

    def __str__(self):
        return self.name

    @property
    def bausteinliste(self):
        return _liste(self.bausteine)

    @property
    def voraussetzungen(self):
        return _liste(self.abhaengig_von)


class Gutschein(models.Model):
    code = models.CharField(max_length=40, unique=True)
    beschreibung = models.CharField(max_length=200, blank=True)
    rabatt_prozent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("10"))
    gueltig_bis = models.DateField(null=True, blank=True)
    max_einloesungen = models.PositiveIntegerField(default=0, help_text="0 = unbegrenzt")
    eingeloest = models.PositiveIntegerField(default=0)
    aktiv = models.BooleanField(default=True)

    def __str__(self):
        return self.code

    def gueltig(self, heute=None):
        heute = heute or timezone.localdate()
        return (self.aktiv and (self.gueltig_bis is None or self.gueltig_bis >= heute)
                and (not self.max_einloesungen or self.eingeloest < self.max_einloesungen))


class Mandant(models.Model):
    TEST, AKTIV, GEKUENDIGT, ABGELAUFEN, GESPERRT = "test", "aktiv", "gekuendigt", "abgelaufen", "gesperrt"
    STATUS = [(TEST, "Testphase"), (AKTIV, "aktiv"), (GEKUENDIGT, "gekündigt"), (ABGELAUFEN, "abgelaufen (nur lesen)"),
              (GESPERRT, "gesperrt")]
    MONAT, JAHR = "monat", "jahr"

    nr = models.PositiveIntegerField("Firma Nr.", unique=True)
    name = models.CharField("Firmenname", max_length=150)
    kennung = models.SlugField("Kennung", max_length=40, unique=True, help_text="für Anmeldung und öffentliche Links")
    ansprechpartner = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    telefon = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default=TEST)
    eigenbetrieb = models.BooleanField("Eigener Betrieb", default=False, help_text="läuft immer mit allen Modulen")
    grundpaket = models.ForeignKey(Modul, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    intervall = models.CharField(max_length=5, choices=[(MONAT, "monatlich"), (JAHR, "jährlich")], default=MONAT)
    test_bis = models.DateField(null=True, blank=True)
    periode_bis = models.DateField("Bezahlt bis", null=True, blank=True, help_text="Ende des laufenden Abrechnungszeitraums")
    gekuendigt_zum = models.DateField(null=True, blank=True)
    abgelaufen_seit = models.DateField(null=True, blank=True)
    gutschein = models.ForeignKey(Gutschein, null=True, blank=True, on_delete=models.SET_NULL)
    rabatt_prozent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    zahlungsart = models.CharField(max_length=60, blank=True)
    anbieter_kunde = models.CharField(max_length=80, blank=True)
    anbieter_abo = models.CharField(max_length=80, blank=True)
    db_bereit = models.BooleanField(default=False)
    einrichtung_fertig = models.BooleanField(default=False)
    support_erlaubt_bis = models.DateTimeField(null=True, blank=True)
    erinnert_7 = models.BooleanField(default=False)
    erinnert_1 = models.BooleanField(default=False)
    letzte_anmeldung = models.DateTimeField(null=True, blank=True)
    angelegt = models.DateTimeField(auto_now_add=True)
    notiz = models.TextField(blank=True)

    class Meta:
        ordering = ["nr"]
        verbose_name_plural = "Mandanten"

    def __str__(self):
        return f"{self.nr} {self.name}"

    @property
    def ist_haupt(self):
        """Firma Nr. 1 nutzt die bisherige Datenbank (`default`)."""
        return self.nr == 1

    @property
    def loeschen_ab(self):
        return self.abgelaufen_seit + timedelta(days=AUFBEWAHRUNG_TAGE) if self.abgelaufen_seit else None

    @property
    def test_resttage(self):
        if self.status != self.TEST or not self.test_bis:
            return None
        return (self.test_bis - timezone.localdate()).days


class Buchung(models.Model):
    """Gebuchtes Add-on (das Grundpaket steht am Mandanten). bis gesetzt = gekündigt zum; danach nur noch lesen."""
    mandant = models.ForeignKey(Mandant, on_delete=models.CASCADE, related_name="buchungen")
    modul = models.ForeignKey(Modul, on_delete=models.PROTECT)
    menge = models.PositiveSmallIntegerField(default=1)
    seit = models.DateField(default=timezone.localdate)
    bis = models.DateField(null=True, blank=True)
    anbieter_id = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["modul__sortierung"]

    def aktiv_am(self, tag):
        return self.seit <= tag and (self.bis is None or self.bis >= tag)


class Anmeldename(models.Model):
    """Verzeichnis: welcher Benutzername gehört zu welcher Firma (Benutzernamen sind plattformweit eindeutig)."""
    name = models.CharField(max_length=150, unique=True)
    mandant = models.ForeignKey(Mandant, on_delete=models.CASCADE, related_name="anmeldenamen")


class Registrierung(models.Model):
    firma = models.CharField("Firmenname", max_length=150)
    ansprechpartner = models.CharField(max_length=120)
    email = models.EmailField("E-Mail")
    telefon = models.CharField(max_length=40, blank=True)
    grundpaket = models.ForeignKey(Modul, on_delete=models.PROTECT, related_name="+")
    addons = models.CharField(max_length=300, blank=True)
    gutschein_code = models.CharField(max_length=40, blank=True)
    token_hash = models.CharField(max_length=64, unique=True)
    angelegt = models.DateTimeField(auto_now_add=True)
    bestaetigt = models.DateTimeField(null=True, blank=True)
    mandant = models.ForeignKey(Mandant, null=True, blank=True, on_delete=models.SET_NULL)
    kaufen = models.BooleanField("Direkt kaufen", default=False)  # nach der Einrichtung gleich zur Bezahlung
    intervall = models.CharField(max_length=5, default="monat")

    @property
    def abgelaufen(self):
        return self.angelegt < timezone.now() - timedelta(days=3)


class AboRechnung(models.Model):
    nummer = models.CharField(max_length=20, unique=True)
    mandant = models.ForeignKey(Mandant, on_delete=models.PROTECT, related_name="rechnungen")
    datum = models.DateField(default=timezone.localdate)
    von = models.DateField()
    bis = models.DateField()
    positionen = models.JSONField(default=list)
    netto = models.DecimalField(max_digits=10, decimal_places=2)
    mwst = models.DecimalField(max_digits=10, decimal_places=2)
    brutto = models.DecimalField(max_digits=10, decimal_places=2)
    bezahlt = models.BooleanField(default=False)
    anbieter_id = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["-datum", "-nummer"]

    def save(self, *args, **kwargs):
        if self.pk and not kwargs.get("update_fields"):
            raise ValueError("Abo-Rechnungen sind unveränderbar (nur „bezahlt“ darf gesetzt werden).")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Abo-Rechnungen dürfen nicht gelöscht werden.")


class Zaehler(models.Model):
    name = models.CharField(max_length=30, unique=True)
    wert = models.PositiveIntegerField(default=0)

    @classmethod
    def ziehe(cls, name):
        with transaction.atomic(using="zentrale"):
            z, _ = cls.objects.select_for_update().get_or_create(name=name)
            z.wert += 1
            z.save()
            return z.wert


class Ereignis(models.Model):
    """Plattform-Protokoll (Buchungen, Statuswechsel, Support-Zugriffe). Unveränderbar."""
    zeit = models.DateTimeField(auto_now_add=True)
    mandant = models.ForeignKey(Mandant, null=True, blank=True, on_delete=models.SET_NULL, related_name="ereignisse")
    wer = models.CharField(max_length=150)
    art = models.CharField(max_length=40)
    text = models.TextField(blank=True)

    class Meta:
        ordering = ["-zeit"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Protokolleinträge sind unveränderbar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Protokolleinträge sind unveränderbar.")


class Betreiber(models.Model):
    benutzername = models.CharField(max_length=80, unique=True)
    passwort = models.CharField(max_length=200)
    totp_geheim = models.CharField(max_length=64, blank=True)
    totp_aktiv = models.BooleanField(default=False)
    aktiv = models.BooleanField(default=True)
    letzte_anmeldung = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.benutzername


class BetreiberSitzung(models.Model):
    betreiber = models.ForeignKey(Betreiber, on_delete=models.CASCADE)
    schluessel_hash = models.CharField(max_length=64, unique=True)
    laeuft_ab = models.DateTimeField()
    zweiter_faktor = models.BooleanField(default=False)
    angelegt = models.DateTimeField(auto_now_add=True)


class Anfrage(models.Model):
    """Kontakt- und Demo-Anfragen von der Webseite."""
    art = models.CharField(max_length=10, choices=[("kontakt", "Kontakt"), ("demo", "Demo")])
    name = models.CharField(max_length=120)
    firma = models.CharField(max_length=150, blank=True)
    email = models.EmailField()
    telefon = models.CharField(max_length=40, blank=True)
    text = models.TextField(blank=True)
    angelegt = models.DateTimeField(auto_now_add=True)
    erledigt = models.BooleanField(default=False)

    class Meta:
        ordering = ["-angelegt"]


class ZweiFaktor(models.Model):
    """Zwei-Faktor-Anmeldung (TOTP) für Benutzer einer Firma – liegt zentral, weil Benutzer je Firma getrennt sind."""
    mandant_nr = models.PositiveIntegerField()
    benutzer_id = models.PositiveIntegerField()
    geheim = models.CharField(max_length=64)
    aktiv = models.BooleanField(default=False)
    seit = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("mandant_nr", "benutzer_id")]


class ShopDomain(models.Model):
    """Eigene Domain eines Firmen-Shops. Eine Domain gehört genau einer Firma (zentral, eindeutig)."""

    OFFEN, DNS, ZERTIFIKAT, VERBUNDEN = "offen", "dns", "zertifikat", "verbunden"
    STATUS = [(OFFEN, "nicht verbunden"), (DNS, "DNS gefunden"), (ZERTIFIKAT, "Zertifikat wird erstellt"),
              (VERBUNDEN, "verbunden")]

    mandant = models.ForeignKey(Mandant, on_delete=models.CASCADE, related_name="shop_domains")
    domain = models.CharField(max_length=253, unique=True)
    haupt = models.BooleanField("Hauptdomain", default=False, help_text="Weitere Domains leiten hierher um")
    status = models.CharField(max_length=12, choices=STATUS, default=OFFEN)
    geprueft_am = models.DateTimeField(null=True, blank=True)
    verbunden_seit = models.DateTimeField(null=True, blank=True)
    meldung = models.CharField(max_length=300, blank=True)
    angelegt = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-haupt", "domain"]

    def __str__(self):
        return self.domain

    @property
    def tls_erlaubt(self):
        """Zertifikat nur für Domains, deren DNS nachweislich auf uns zeigt."""
        return self.status in (self.DNS, self.ZERTIFIKAT, self.VERBUNDEN)


class Fehlermeldung(models.Model):
    """Programmfehler (HTTP 500) aller Firmen – gleiche Fehler werden zusammengefasst. Für den Entwickler-Bereich.
    Gespeichert werden nur Pfad (ohne Abfrage-Teil), Fehlerart und Traceback – keine Formulardaten."""
    schluessel = models.CharField(max_length=64, unique=True)
    erstes_mal = models.DateTimeField(auto_now_add=True)
    zuletzt = models.DateTimeField()
    anzahl = models.PositiveIntegerField(default=1)
    mandant_nr = models.PositiveIntegerField(null=True, blank=True)
    pfad = models.CharField(max_length=300, blank=True)
    methode = models.CharField(max_length=10, blank=True)
    art = models.CharField(max_length=200)
    text = models.TextField(blank=True)
    erledigt = models.BooleanField(default=False)

    class Meta:
        ordering = ["erledigt", "-zuletzt"]


class Systemhinweis(models.Model):
    """Hinweis an alle Firmen (z. B. geplante Wartung) – erscheint oben in Autivo, solange er gilt."""
    INFO, WARNUNG = "info", "warnung"
    text = models.CharField("Text", max_length=300)
    art = models.CharField("Art", max_length=10, choices=[(INFO, "Info"), (WARNUNG, "Wichtig")], default=INFO)
    von = models.DateTimeField("Anzeigen ab")
    bis = models.DateTimeField("Anzeigen bis")
    angelegt_von = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["-von"]

    def __str__(self):
        return self.text
