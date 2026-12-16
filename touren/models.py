"""Liefertouren: feste Touren (Wochentage, Abfahrt, Fahrer), Fahrten je Tag mit Stopps (Belege) und Zustellnachweis."""
from decimal import Decimal

from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models

WOCHENTAGE = [("0", "Mo"), ("1", "Di"), ("2", "Mi"), ("3", "Do"), ("4", "Fr"), ("5", "Sa"), ("6", "So")]


class Tour(models.Model):
    name = models.CharField("Name", max_length=60, help_text="z. B. „Nord – 10 Uhr“")
    wochentage = models.CharField("Wochentage", max_length=20, default="0,1,2,3,4")
    abfahrt = models.TimeField("Abfahrt", null=True, blank=True)
    fahrer = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="Fahrer", null=True, blank=True,
                               on_delete=models.SET_NULL, related_name="+")
    aktiv = models.BooleanField("Aktiv", default=True)
    notiz = models.CharField("Notiz", max_length=200, blank=True)

    class Meta:
        ordering = ["abfahrt", "name"]
        verbose_name = "Tour"
        verbose_name_plural = "Touren"

    def __str__(self):
        return f"{self.name}{f' ({self.abfahrt:%H:%M})' if self.abfahrt else ''}"

    @property
    def tage(self):
        return [t for t in self.wochentage.split(",") if t]

    @property
    def tage_text(self):
        return ", ".join(n for k, n in WOCHENTAGE if k in self.tage)

    def faehrt_am(self, datum):
        return str(datum.weekday()) in self.tage


class Tourfahrt(models.Model):
    GEPLANT, UNTERWEGS, FERTIG = "geplant", "unterwegs", "fertig"
    STATUS = [(GEPLANT, "geplant"), (UNTERWEGS, "unterwegs"), (FERTIG, "fertig")]

    tour = models.ForeignKey(Tour, on_delete=models.PROTECT, related_name="fahrten", null=True, blank=True,
                             help_text="Leer = einzelne Fahrt (z. B. in der Fahrer-App angelegt)")
    name = models.CharField("Bezeichnung", max_length=80, blank=True)
    datum = models.DateField("Datum")
    fahrer = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="Fahrer", null=True, blank=True,
                               on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, choices=STATUS, default=GEPLANT)
    gestartet_am = models.DateTimeField(null=True, blank=True)
    beendet_am = models.DateTimeField(null=True, blank=True)
    # Fahrtenbuch: Fahrzeug, Tacho (Pflicht bei Start/Ende), berechnete Route
    fahrzeug = models.ForeignKey("touren.Fahrzeug", verbose_name="Fahrzeug", null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="fahrten")
    start_adresse = models.CharField("Start", max_length=200, blank=True, help_text="Leer = Firmenadresse")
    ziel_adresse = models.CharField("Ziel", max_length=200, blank=True, help_text="Leer = zurück zur Firma")
    km_start = models.PositiveIntegerField("Kilometerstand Start", null=True, blank=True)
    km_ende = models.PositiveIntegerField("Kilometerstand Ende", null=True, blank=True)
    km_berechnet = models.DecimalField("Berechnete km", max_digits=8, decimal_places=1, null=True, blank=True)
    fahrzeit_min = models.PositiveIntegerField("Berechnete Fahrzeit (Min.)", null=True, blank=True)
    route_anbieter = models.CharField(max_length=20, blank=True)
    km_hinweis = models.CharField("Hinweis Kilometer", max_length=200, blank=True,
                                  help_text="z. B. große Abweichung zur berechneten Strecke oder Lücke zum letzten Stand")
    geaendert = models.BooleanField("Nachträglich geändert", default=False)
    km_gps = models.DecimalField("km laut GPS-Spur", max_digits=8, decimal_places=1, null=True, blank=True,
                                 help_text="Aus der Aufzeichnung der Navigation (bleibt, auch wenn die Spur gelöscht wird)")

    class Meta:
        ordering = ["-datum", "tour__abfahrt", "pk"]
        unique_together = [("tour", "datum")]
        verbose_name = "Tourfahrt"
        verbose_name_plural = "Tourfahrten"

    def __str__(self):
        return f"{self.titel} am {self.datum:%d.%m.%Y}"

    @property
    def titel(self):
        return self.name or (self.tour.name if self.tour_id else "Fahrt")

    @property
    def km_gefahren(self):
        if self.km_start is not None and self.km_ende is not None:
            return self.km_ende - self.km_start
        return None

    def delete(self, *args, **kwargs):
        from .zeiten import aufbewahrung_pruefen

        if self.km_start is not None:
            aufbewahrung_pruefen(self.datum, "Fahrt")
        return super().delete(*args, **kwargs)


class Stopp(models.Model):
    OFFEN, GELIEFERT, NICHT_ANGETROFFEN, ABGELEHNT = "offen", "geliefert", "nicht_da", "abgelehnt"
    STATUS = [(OFFEN, "offen"), (GELIEFERT, "zugestellt"), (NICHT_ANGETROFFEN, "nicht angetroffen"), (ABGELEHNT, "Annahme verweigert")]

    LIEFERUNG, KUNDE, SONDER = "lieferung", "kunde", "sonder"
    ARTEN = [(LIEFERUNG, "Lieferung (Beleg)"), (KUNDE, "Kunde"), (SONDER, "Sonderfahrt")]
    ZWECKE = ["Tanken", "Großhändler", "Post", "Bank", "Werkstatt (Fahrzeug)", "Sonstiges"]

    fahrt = models.ForeignKey(Tourfahrt, on_delete=models.CASCADE, related_name="stopps")
    art = models.CharField("Art", max_length=10, choices=ARTEN, default=LIEFERUNG)
    beleg = models.ForeignKey("belege.Beleg", on_delete=models.PROTECT, related_name="stopps", null=True, blank=True)
    kunde = models.ForeignKey("kunden.Kunde", on_delete=models.PROTECT, related_name="tourstopps", null=True, blank=True)
    belege = models.ManyToManyField("belege.Beleg", blank=True, related_name="tourstopps_zugeordnet",
                                    verbose_name="Zugeordnete Lieferscheine/Aufträge")
    zweck = models.CharField("Zweck", max_length=100, blank=True)
    adresse_text = models.CharField("Adresse", max_length=200, blank=True)
    angekommen_am = models.DateTimeField("Angekommen um", null=True, blank=True)
    breite = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    laenge = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    reihenfolge = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=10, choices=STATUS, default=OFFEN)
    zeit = models.DateTimeField("Zugestellt um", null=True, blank=True)
    empfaenger = models.CharField("Empfänger", max_length=100, blank=True)
    unterschrift = models.FileField(upload_to="touren/unterschrift/", blank=True)
    foto = models.FileField(upload_to="touren/foto/", blank=True,
                            validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp", "heic", "heif"])])
    notiz = models.CharField("Notiz", max_length=300, blank=True)
    fahrer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["reihenfolge", "pk"]
        unique_together = [("fahrt", "beleg")]
        verbose_name = "Stopp"
        verbose_name_plural = "Stopps"

    def __str__(self):
        return f"{self.reihenfolge}. {self.name}"

    @property
    def name(self):
        if self.beleg_id:
            return self.beleg.kunde.name if self.beleg.kunde_id else str(self.beleg)
        if self.kunde_id:
            return self.kunde.name
        return self.zweck or "Sonderfahrt"

    @property
    def adresse(self):
        """Mehrzeilige Anschrift (erste Zeile = Name)."""
        if self.beleg_id:
            return self.beleg.lieferanschrift or self.beleg.anschrift
        if self.kunde_id:
            return self.kunde.anschrift
        return "\n".join([self.zweck or "Sonderfahrt", self.adresse_text])

    @property
    def routen_adresse(self):
        """Einzeilige Adresse für Routenplaner/Navigation (ohne Namen)."""
        if self.adresse_text:
            return self.adresse_text
        zeilen = [z.strip() for z in self.adresse.splitlines()[1:] if z.strip()]
        return ", ".join(zeilen)

    @property
    def erledigt(self):
        if self.art == self.LIEFERUNG:
            return self.status != self.OFFEN
        return self.angekommen_am is not None


# --- Fahrer, Fahrzeuge, Arbeitszeit (Fahrer-App) ------------------------------------------------------------

class Fahrereinstellung(models.Model):
    """Einstellungen für Fahrer-App und Auswertungen (genau ein Datensatz)."""
    erinnerung_stunden = models.PositiveSmallIntegerField(
        "Erinnerung nach (Stunden)", default=10,
        help_text="Läuft die Arbeitszeit länger, wird der Fahrer erinnert und der Tag zur Prüfung markiert.")
    km_abweichung_prozent = models.PositiveSmallIntegerField(
        "Abweichung markieren ab (%)", default=15, help_text="Tatsächliche gegenüber berechneten Kilometern")
    km_satz_standard = models.DecimalField("Kilometersatz für neue Fahrzeuge (€/km)", max_digits=5, decimal_places=2,
                                           default=Decimal("0.30"))
    standort_beim_abhaken = models.BooleanField(
        "Standort beim Abhaken eines Stopps speichern", default=False,
        help_text="Nur als Nachweis beim Abhaken.")
    navi_spur = models.BooleanField(
        "GPS-Spur während der Navigation aufzeichnen", default=True,
        help_text="Nur zwischen „Tour starten“ und „Fahrt beenden“, in der App sichtbar angezeigt. Ergibt die GPS-km im Fahrtenbuch.")
    gps_aufbewahrung_tage = models.PositiveSmallIntegerField(
        "GPS-Spur löschen nach (Tagen)", default=30, help_text="Die gefahrenen GPS-km bleiben, nur die Einzelpunkte werden gelöscht.")
    aufbewahrung_jahre = models.PositiveSmallIntegerField("Aufbewahrungsfrist (Jahre)", default=10,
                                                          help_text="Vorher wird nichts gelöscht.")
    scan_pflicht = models.BooleanField(
        "Alle Lieferbelege vor der Abfahrt scannen", default=False,
        help_text="Die Fahrt lässt sich erst starten, wenn jeder Lieferschein/Auftrag der Tour gescannt wurde (Vollständigkeit).")
    stb_email = models.EmailField("E-Mail der Steuerberatung", blank=True)
    stb_automatisch = models.BooleanField("Stundenzettel beim Monatsabschluss automatisch senden", default=False)

    class Meta:
        verbose_name = "Fahrer-Einstellungen"
        verbose_name_plural = "Fahrer-Einstellungen"

    def __str__(self):
        return "Fahrer-Einstellungen"

    @classmethod
    def laden(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Fahrer(models.Model):
    MINIJOB, TEILZEIT, VOLLZEIT = "minijob", "teilzeit", "vollzeit"
    BESCHAEFTIGUNG = [(MINIJOB, "Minijob"), (TEILZEIT, "Teilzeit"), (VOLLZEIT, "Vollzeit")]

    benutzer = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="fahrer_profil")
    kuerzel = models.CharField("Kürzel", max_length=6, unique=True, help_text="z. B. WL = Wagner Lothar")
    vorname = models.CharField("Vorname", max_length=60)
    nachname = models.CharField("Nachname", max_length=60)
    beschaeftigung = models.CharField("Beschäftigungsart", max_length=10, choices=BESCHAEFTIGUNG, default=MINIJOB)
    stundenlohn = models.DecimalField("Stundenlohn (€)", max_digits=6, decimal_places=2, default=Decimal("0"))
    stundenlimit = models.DecimalField("Stundenlimit im Monat", max_digits=5, decimal_places=1, null=True, blank=True,
                                       help_text="z. B. Minijob-Grenze geteilt durch Stundenlohn; leer = kein Limit")
    pin_hash = models.CharField(max_length=128, blank=True)
    pin_aendern = models.BooleanField("PIN muss geändert werden", default=True)
    fehlversuche = models.PositiveSmallIntegerField(default=0)
    gesperrt_bis = models.DateTimeField(null=True, blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        ordering = ["kuerzel"]
        verbose_name = "Mitarbeiter (Zeiterfassung)"
        verbose_name_plural = "Mitarbeiter (Zeiterfassung)"

    def __str__(self):
        return f"{self.kuerzel} – {self.nachname} {self.vorname}"

    @property
    def name(self):
        return f"{self.vorname} {self.nachname}"

    @property
    def ist_fahrer(self):
        """Fahrer = Rolle Fahrer + Anmeldung mit Kürzel/PIN. Sonst Mitarbeiter mit eigenem Login (stempelt im Programm)."""
        return self.benutzer.groups.filter(name="Fahrer").exists()


class Fahrzeug(models.Model):
    name = models.CharField("Name", max_length=60, help_text="z. B. Touran")
    kennzeichen = models.CharField("Kennzeichen", max_length=20, unique=True)
    km_stand = models.PositiveIntegerField("Aktueller Kilometerstand", default=0)
    km_satz = models.DecimalField("Kilometersatz (€/km)", max_digits=5, decimal_places=2, default=Decimal("0.30"))
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Fahrzeug"
        verbose_name_plural = "Fahrzeuge"

    def __str__(self):
        return f"{self.name} ({self.kennzeichen})"


class Arbeitstag(models.Model):
    """Eine Arbeitsschicht. Zeiten sind Serverzeit; Änderungen nur über touren.zeiten (mit Protokoll)."""
    LAEUFT, PAUSE, BEENDET, PRUEFEN = "laeuft", "pause", "beendet", "pruefen"
    STATUS = [(LAEUFT, "läuft"), (PAUSE, "Pause"), (BEENDET, "beendet"), (PRUEFEN, "zu prüfen")]

    fahrer = models.ForeignKey(Fahrer, on_delete=models.PROTECT, related_name="arbeitstage")
    datum = models.DateField("Datum", db_index=True)
    beginn = models.DateTimeField("Beginn")
    ende = models.DateTimeField("Ende", null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default=LAEUFT)
    offline = models.BooleanField("Ohne Netz erfasst", default=False)
    erinnert_am = models.DateTimeField(null=True, blank=True)
    geaendert = models.BooleanField("Nachträglich geändert", default=False)

    class Meta:
        ordering = ["-beginn"]
        verbose_name = "Arbeitstag"
        verbose_name_plural = "Arbeitstage"

    def __str__(self):
        return f"{self.fahrer.kuerzel} {self.datum:%d.%m.%Y}"

    @property
    def offen(self):
        return self.status in (self.LAEUFT, self.PAUSE) or (self.status == self.PRUEFEN and self.ende is None)

    def pausen_sekunden(self, bis=None):
        summe = 0
        for p in self.pausen.all():
            ende = p.ende or bis
            if ende:
                summe += max(0, (ende - p.beginn).total_seconds())
        return summe

    def netto_sekunden(self, bis=None):
        ende = self.ende or bis
        if ende is None:
            return None
        return max(0, (ende - self.beginn).total_seconds() - self.pausen_sekunden(ende))

    def delete(self, *args, **kwargs):
        from .zeiten import aufbewahrung_pruefen

        aufbewahrung_pruefen(self.datum, "Arbeitszeit")
        return super().delete(*args, **kwargs)


class Pause(models.Model):
    arbeitstag = models.ForeignKey(Arbeitstag, on_delete=models.CASCADE, related_name="pausen")
    beginn = models.DateTimeField("Beginn")
    ende = models.DateTimeField("Ende", null=True, blank=True)

    class Meta:
        ordering = ["beginn"]
        verbose_name = "Pause"
        verbose_name_plural = "Pausen"


class Zeitkorrektur(models.Model):
    """Protokoll jeder nachträglichen Änderung (alt/neu/wer/wann/Grund). Unveränderbar."""
    objekt = models.CharField(max_length=30)           # arbeitstag, pause, fahrt, monat
    objekt_id = models.PositiveIntegerField(null=True, blank=True)
    datum = models.DateField("Betrifft Tag", null=True, blank=True)
    fahrer = models.ForeignKey(Fahrer, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    feld = models.CharField(max_length=40)
    alt = models.CharField(max_length=200, blank=True)
    neu = models.CharField(max_length=200, blank=True)
    grund = models.CharField("Grund", max_length=300)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    zeit = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-zeit", "-pk"]
        verbose_name = "Zeitkorrektur"
        verbose_name_plural = "Zeitkorrekturen"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Korrektur-Protokoll ist unveränderbar.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Korrektur-Protokoll ist unveränderbar.")


class Monatsabschluss(models.Model):
    jahr = models.PositiveSmallIntegerField()
    monat = models.PositiveSmallIntegerField()
    abgeschlossen_am = models.DateTimeField(auto_now_add=True)
    abgeschlossen_von = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        unique_together = [("jahr", "monat")]
        ordering = ["-jahr", "-monat"]
        verbose_name = "Monatsabschluss (Fahrer)"
        verbose_name_plural = "Monatsabschlüsse (Fahrer)"

    def __str__(self):
        return f"{self.monat:02d}/{self.jahr}"


class Strecke(models.Model):
    """Zwischenspeicher für Entfernungen (spart Abfragen beim Kartenanbieter)."""
    von = models.CharField(max_length=200)
    nach = models.CharField(max_length=200)
    anbieter = models.CharField(max_length=20)
    meter = models.PositiveIntegerField()
    sekunden = models.PositiveIntegerField()
    abgerufen_am = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("von", "nach", "anbieter")]


class Geopunkt(models.Model):
    """Zwischenspeicher: Adresse -> Koordinate (für die Navigation in der Fahrer-App)."""
    adresse = models.CharField(max_length=200, unique=True)
    breite = models.DecimalField(max_digits=9, decimal_places=6)
    laenge = models.DecimalField(max_digits=9, decimal_places=6)
    abgerufen_am = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Geopunkt"
        verbose_name_plural = "Geopunkte"

    def __str__(self):
        return self.adresse


class GpsPunkt(models.Model):
    """Ein Punkt der GPS-Spur einer laufenden Fahrt. Wird nach `Fahrereinstellung.gps_aufbewahrung_tage` gelöscht."""
    fahrt = models.ForeignKey(Tourfahrt, on_delete=models.CASCADE, related_name="gps_punkte")
    zeit = models.DateTimeField()
    breite = models.DecimalField(max_digits=9, decimal_places=6)
    laenge = models.DecimalField(max_digits=9, decimal_places=6)
    genauigkeit = models.PositiveIntegerField("Genauigkeit (m)", null=True, blank=True)

    class Meta:
        ordering = ["zeit", "pk"]
        indexes = [models.Index(fields=["fahrt", "zeit"])]
        verbose_name = "GPS-Punkt"
        verbose_name_plural = "GPS-Punkte"


class Belegscan(models.Model):
    """Beleg vor der Abfahrt gescannt: ist die Ware/der Lieferschein dieser Fahrt im Fahrzeug?"""

    fahrt = models.ForeignKey(Tourfahrt, on_delete=models.CASCADE, related_name="scans")
    beleg = models.ForeignKey("belege.Beleg", on_delete=models.CASCADE, related_name="+")
    gescannt_am = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["gescannt_am"]
        constraints = [models.UniqueConstraint(fields=["fahrt", "beleg"], name="belegscan_einmal")]
