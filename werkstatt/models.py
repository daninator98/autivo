"""Werkstatt-Modul: Reifenlager, Termine, Werkstattaufträge und Benachrichtigungen.

Kunden, Fahrzeuge, Artikel und Belege kommen aus den vorhandenen Autivo-Apps. Eingelagerte Reifen gehören
dem Kunden – sie sind deshalb kein Lagerbestand (eigene Tabellen, keine Lagerbewegungen).
"""
import re
from datetime import time
from decimal import Decimal

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q

from kern.models import Nummernkreis

NULL = Decimal("0")


# --- Einstellungen --------------------------------------------------------------------------------

class Einstellung(models.Model):
    """Einstellungen für Werkstatt, Termine und Benachrichtigungen (genau ein Datensatz)."""

    BUNDESLAENDER = [("BW", "Baden-Württemberg"), ("BY", "Bayern"), ("BE", "Berlin"), ("BB", "Brandenburg"),
                     ("HB", "Bremen"), ("HH", "Hamburg"), ("HE", "Hessen"), ("MV", "Mecklenburg-Vorpommern"),
                     ("NI", "Niedersachsen"), ("NW", "Nordrhein-Westfalen"), ("RP", "Rheinland-Pfalz"),
                     ("SL", "Saarland"), ("SN", "Sachsen"), ("ST", "Sachsen-Anhalt"), ("SH", "Schleswig-Holstein"),
                     ("TH", "Thüringen")]

    bundesland = models.CharField("Bundesland (Feiertage)", max_length=2, choices=BUNDESLAENDER, default="NW")
    raster_min = models.PositiveSmallIntegerField("Termin-Raster (Minuten)", default=15)
    mitarbeiter_parallel = models.PositiveSmallIntegerField(
        "Mitarbeiter gleichzeitig", default=2,
        help_text="Wie viele Termine gleichzeitig bearbeitet werden können (zusätzlich zu den Hebebühnen).")
    vorlauf_stunden = models.PositiveSmallIntegerField("Online frühestens in … Stunden buchbar", default=2)
    horizont_tage = models.PositiveSmallIntegerField("Online buchbar für die nächsten … Tage", default=60)
    storno_frist_stunden = models.PositiveSmallIntegerField("Stornieren/Verschieben bis … Stunden vorher", default=24)
    sofort_fest = models.BooleanField("Online-Buchungen sind sofort fest", default=True,
                                      help_text="Aus = jede Online-Buchung muss im Büro bestätigt werden.")
    winter_ab = models.CharField("Saison-Erinnerung Winterreifen ab (TT.MM.)", max_length=6, default="01.10.")
    sommer_ab = models.CharField("Saison-Erinnerung Sommerreifen ab (TT.MM.)", max_length=6, default="15.03.")
    profil_min_sommer = models.DecimalField("Hinweis Profil Sommer unter (mm)", max_digits=3, decimal_places=1,
                                            default=Decimal("3.0"))
    profil_min_winter = models.DecimalField("Hinweis Profil Winter unter (mm)", max_digits=3, decimal_places=1,
                                            default=Decimal("4.0"))
    lagergebuehr = models.DecimalField("Standard-Lagergebühr je Saison (brutto)", max_digits=8, decimal_places=2,
                                       default=Decimal("25.00"))
    stundensatz_netto = models.DecimalField("Stundensatz Arbeitslohn (netto)", max_digits=8, decimal_places=2,
                                            default=Decimal("75.00"))

    class Meta:
        verbose_name = "Werkstatt-Einstellungen"
        verbose_name_plural = "Werkstatt-Einstellungen"

    def __str__(self):
        return "Werkstatt-Einstellungen"

    @classmethod
    def laden(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


# --- Reifenlager ----------------------------------------------------------------------------------

class Reifenlagerort(models.Model):
    """Ein Platz im Reifenlager: Halle → Regal → Ebene → Platz, Code z. B. „A-03-2-4“."""

    halle = models.CharField("Halle", max_length=5)
    regal = models.PositiveSmallIntegerField("Regal")
    ebene = models.PositiveSmallIntegerField("Ebene")
    platz = models.PositiveSmallIntegerField("Platz")
    aktiv = models.BooleanField("Aktiv", default=True, help_text="Inaktive Plätze werden nicht mehr vorgeschlagen.")

    class Meta:
        ordering = ["halle", "regal", "ebene", "platz"]
        constraints = [models.UniqueConstraint(fields=["halle", "regal", "ebene", "platz"], name="reifenlagerort_eindeutig")]
        verbose_name = "Reifenlagerplatz"
        verbose_name_plural = "Reifenlagerplätze"

    def __str__(self):
        return self.code

    @property
    def code(self):
        return f"{self.halle}-{self.regal:02d}-{self.ebene}-{self.platz}"

    def save(self, *args, **kwargs):
        self.halle = (self.halle or "").strip().upper()
        super().save(*args, **kwargs)

    @classmethod
    def aus_code(cls, code):
        """„A-03-2-4“ (auch „a 3 2 4“) -> Lagerort oder None."""
        m = re.fullmatch(r"\s*([A-Za-z0-9]{1,5})[-\s./]+(\d+)[-\s./]+(\d+)[-\s./]+(\d+)\s*", code or "")
        if not m:
            return None
        return cls.objects.filter(halle=m[1].upper(), regal=int(m[2]), ebene=int(m[3]), platz=int(m[4])).first()

    @classmethod
    def freie(cls):
        belegt = Reifensatz.objects.filter(status__in=Reifensatz.IM_LAGER, lagerort__isnull=False).values("lagerort")
        return cls.objects.filter(aktiv=True).exclude(pk__in=belegt)

    @classmethod
    def vorschlag(cls):
        return cls.freie().first()


class Reifensatz(models.Model):
    SOMMER, WINTER, GANZJAHR = "sommer", "winter", "ganzjahr"
    SAISONS = [(SOMMER, "Sommer"), (WINTER, "Winter"), (GANZJAHR, "Ganzjahr")]
    EINGELAGERT, ABHOLBEREIT, AUSGELAGERT, ENTSORGT = "eingelagert", "abholbereit", "ausgelagert", "entsorgt"
    STATUS = [(EINGELAGERT, "eingelagert"), (ABHOLBEREIT, "zur Abholung bereit"), (AUSGELAGERT, "ausgelagert"),
              (ENTSORGT, "entsorgt")]
    IM_LAGER = [EINGELAGERT, ABHOLBEREIT]

    kunde = models.ForeignKey("kunden.Kunde", on_delete=models.PROTECT, related_name="reifensaetze")
    fahrzeug = models.ForeignKey("kunden.Fahrzeug", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="reifensaetze")
    saison = models.CharField("Saison", max_length=10, choices=SAISONS, default=SOMMER)
    hersteller = models.CharField("Reifenhersteller", max_length=60, blank=True)
    modell = models.CharField("Reifenmodell", max_length=80, blank=True)
    breite = models.PositiveSmallIntegerField("Breite (mm)", null=True, blank=True)
    querschnitt = models.PositiveSmallIntegerField("Querschnitt (%)", null=True, blank=True)
    zoll = models.DecimalField("Zoll", max_digits=3, decimal_places=1, null=True, blank=True)
    lastindex = models.CharField("Lastindex", max_length=7, blank=True, help_text="z. B. 91 oder 103/101")
    speedindex = models.CharField("Geschwindigkeitsindex", max_length=2, blank=True, help_text="z. B. V")
    anzahl = models.PositiveSmallIntegerField("Anzahl Reifen", default=4)
    dot = models.CharField("DOT (WWJJ)", max_length=4, blank=True, help_text="Herstellungswoche + Jahr, z. B. 2321")
    profil_vl = models.DecimalField("Profil VL (mm)", max_digits=3, decimal_places=1, null=True, blank=True)
    profil_vr = models.DecimalField("Profil VR (mm)", max_digits=3, decimal_places=1, null=True, blank=True)
    profil_hl = models.DecimalField("Profil HL (mm)", max_digits=3, decimal_places=1, null=True, blank=True)
    profil_hr = models.DecimalField("Profil HR (mm)", max_digits=3, decimal_places=1, null=True, blank=True)
    mit_felgen = models.BooleanField("Mit Felgen", default=False)
    felgenart = models.CharField("Felgenart", max_length=5, blank=True, choices=[("stahl", "Stahl"), ("alu", "Alu")])
    rdks = models.BooleanField("RDKS-Sensoren", default=False)
    zustand = models.TextField("Zustand / Notizen", blank=True)
    lagerort = models.ForeignKey(Reifenlagerort, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="reifensaetze")
    status = models.CharField("Status", max_length=12, choices=STATUS, default=EINGELAGERT)
    eingelagert_am = models.DateField("Eingelagert am", null=True, blank=True)
    lagergebuehr = models.DecimalField("Lagergebühr (brutto)", max_digits=8, decimal_places=2, default=NULL)
    angelegt = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-angelegt"]
        constraints = [
            # Ein Lagerplatz darf nie doppelt belegt sein (gilt auch bei gleichzeitigen Buchungen)
            models.UniqueConstraint(fields=["lagerort"], condition=Q(status__in=["eingelagert", "abholbereit"]),
                                    name="reifenlagerort_einfach_belegt"),
        ]
        verbose_name = "Reifensatz"
        verbose_name_plural = "Reifensätze"

    def __str__(self):
        teile = [self.get_saison_display() + "reifen", self.dimension, self.kennzeichen]
        return " · ".join(t for t in teile if t)

    @property
    def kennzeichen(self):
        return self.fahrzeug.kennzeichen if self.fahrzeug_id else ""

    @property
    def dimension(self):
        if not (self.breite and self.querschnitt and self.zoll):
            return ""
        zoll = f"{self.zoll:.1f}".rstrip("0").rstrip(".")
        return f"{self.breite}/{self.querschnitt} R{zoll} {self.lastindex}{self.speedindex}".strip()

    @property
    def dot_jahr(self):
        return 2000 + int(self.dot[2:]) if re.fullmatch(r"\d{4}", self.dot or "") else None

    @property
    def profile(self):
        return [p for p in (self.profil_vl, self.profil_vr, self.profil_hl, self.profil_hr) if p is not None]

    @property
    def profil_min(self):
        return min(self.profile) if self.profile else None

    @property
    def im_lager(self):
        return self.status in self.IM_LAGER

    def profil_zu_gering(self, einstellung=None):
        e = einstellung or Einstellung.laden()
        grenze = e.profil_min_winter if self.saison == self.WINTER else e.profil_min_sommer
        return self.profil_min is not None and self.profil_min < grenze


DIMENSION_MUSTER = re.compile(r"(\d{3})\s*/\s*(\d{2})\s*Z?R?F?\s*(\d{2}(?:[.,]\d)?)\s*(\d{2,3}(?:/\d{2,3})?)?\s*([A-Z])?", re.I)


def lies_dimension(text):
    """„205/55 R16 91V“ -> dict(breite, querschnitt, zoll, lastindex, speedindex) oder {}."""
    m = DIMENSION_MUSTER.search(text or "")
    if not m:
        return {}
    return {"breite": int(m[1]), "querschnitt": int(m[2]), "zoll": Decimal(m[3].replace(",", ".")),
            "lastindex": m[4] or "", "speedindex": (m[5] or "").upper()}


class ReifenFoto(models.Model):
    satz = models.ForeignKey(Reifensatz, on_delete=models.CASCADE, related_name="fotos")
    bild = models.FileField("Foto", upload_to="reifenfotos/")
    hochgeladen = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["hochgeladen"]
        verbose_name = "Reifenfoto"
        verbose_name_plural = "Reifenfotos"


class ReifenHistorie(models.Model):
    """Was wann mit einem Reifensatz passiert ist. Einträge werden nie geändert oder gelöscht."""

    EINGELAGERT, AUSGELAGERT, UMGELAGERT, ABHOLBEREIT, ENTSORGT, PROFIL, ANGELEGT = (
        "ein", "aus", "um", "abholbereit", "entsorgt", "profil", "angelegt")
    AKTIONEN = [(ANGELEGT, "angelegt"), (EINGELAGERT, "eingelagert"), (AUSGELAGERT, "ausgelagert"),
                (UMGELAGERT, "umgelagert"), (ABHOLBEREIT, "zur Abholung bereitgestellt"), (ENTSORGT, "entsorgt"),
                (PROFIL, "Profil gemessen")]

    satz = models.ForeignKey(Reifensatz, on_delete=models.CASCADE, related_name="historie")
    zeit = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    aktion = models.CharField(max_length=12, choices=AKTIONEN)
    lagerort = models.CharField("Lagerplatz", max_length=20, blank=True)
    profil_vl = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    profil_vr = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    profil_hl = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    profil_hr = models.DecimalField(max_digits=3, decimal_places=1, null=True, blank=True)
    notiz = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-zeit", "-id"]
        verbose_name = "Reifen-Historie"
        verbose_name_plural = "Reifen-Historie"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Einträge der Reifen-Historie sind unveränderbar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Einträge der Reifen-Historie dürfen nicht gelöscht werden.")

    @property
    def profile(self):
        return [p for p in (self.profil_vl, self.profil_vr, self.profil_hl, self.profil_hr) if p is not None]


# --- Termine --------------------------------------------------------------------------------------

class Arbeitsplatz(models.Model):
    HEBEBUEHNE, MONTAGE = "hebebuehne", "montage"
    ARTEN = [(HEBEBUEHNE, "Hebebühne"), (MONTAGE, "Montage-/Reifenplatz")]

    name = models.CharField("Name", max_length=60, unique=True)
    art = models.CharField("Art", max_length=12, choices=ARTEN, default=HEBEBUEHNE)
    reihenfolge = models.PositiveSmallIntegerField("Reihenfolge", default=1)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        ordering = ["reihenfolge", "name"]
        verbose_name = "Arbeitsplatz"
        verbose_name_plural = "Arbeitsplätze"

    def __str__(self):
        return self.name


class Leistung(models.Model):
    name = models.CharField("Leistung", max_length=100)
    beschreibung = models.CharField("Kurzbeschreibung", max_length=300, blank=True)
    dauer_min = models.PositiveSmallIntegerField("Dauer (Minuten)", default=30)
    preis_ab = models.DecimalField("Preis ab (brutto)", max_digits=8, decimal_places=2, default=NULL)
    arbeitsplatz_art = models.CharField(
        "Benötigter Arbeitsplatz", max_length=12, choices=Arbeitsplatz.ARTEN, default=Arbeitsplatz.HEBEBUEHNE,
        help_text="Montage-Leistungen können auch auf einer Hebebühne gemacht werden, nicht umgekehrt.")
    reifenwechsel = models.BooleanField("Ist Reifenwechsel", default=False,
                                        help_text="Holt den eingelagerten Satz aus dem Lager (Aufgabe am Vortag).")
    mit_einlagerung = models.BooleanField("Mit Einlagerung", default=False,
                                          help_text="Der abmontierte Satz wird eingelagert (Lagergebühr).")
    online_buchbar = models.BooleanField("Online buchbar", default=True)
    freitext = models.BooleanField("Kunde beschreibt das Anliegen", default=False)
    reihenfolge = models.PositiveSmallIntegerField("Reihenfolge", default=10)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        ordering = ["reihenfolge", "name"]
        verbose_name = "Leistung"
        verbose_name_plural = "Leistungen"

    def __str__(self):
        return self.name


class LeistungsTeil(models.Model):
    """Teile, die eine Leistung standardmäßig braucht (z. B. Ölwechsel -> Öl + Filter)."""

    leistung = models.ForeignKey(Leistung, on_delete=models.CASCADE, related_name="teile")
    artikel = models.ForeignKey("artikel.Artikel", on_delete=models.PROTECT, related_name="+")
    menge = models.DecimalField("Menge", max_digits=8, decimal_places=2, default=Decimal("1"))

    class Meta:
        verbose_name = "Teil der Leistung"
        verbose_name_plural = "Teile der Leistung"

    def __str__(self):
        return f"{self.menge} × {self.artikel}"


class Oeffnungszeit(models.Model):
    TAGE = [(0, "Montag"), (1, "Dienstag"), (2, "Mittwoch"), (3, "Donnerstag"), (4, "Freitag"), (5, "Samstag"),
            (6, "Sonntag")]
    wochentag = models.PositiveSmallIntegerField("Wochentag", choices=TAGE)
    von = models.TimeField("von", default=time(8, 0))
    bis = models.TimeField("bis", default=time(17, 0))

    class Meta:
        ordering = ["wochentag", "von"]
        verbose_name = "Öffnungszeit"
        verbose_name_plural = "Öffnungszeiten"

    def __str__(self):
        return f"{self.get_wochentag_display()} {self.von:%H:%M}–{self.bis:%H:%M}"


class Sperrzeit(models.Model):
    """Urlaub, Betriebsferien oder eine defekte Hebebühne. Ohne Arbeitsplatz = ganze Werkstatt."""

    von = models.DateTimeField("von")
    bis = models.DateTimeField("bis")
    arbeitsplatz = models.ForeignKey(Arbeitsplatz, null=True, blank=True, on_delete=models.CASCADE,
                                     help_text="Leer = ganze Werkstatt")
    grund = models.CharField("Grund", max_length=100, blank=True)

    class Meta:
        ordering = ["von"]
        verbose_name = "Sperrzeit"
        verbose_name_plural = "Sperrzeiten"

    def __str__(self):
        return f"{self.von:%d.%m.%Y %H:%M}–{self.bis:%d.%m.%Y %H:%M} {self.grund}"


class Termin(models.Model):
    ANGEFRAGT, GEBUCHT, STORNIERT, ERLEDIGT, NICHT_ERSCHIENEN = (
        "angefragt", "gebucht", "storniert", "erledigt", "nicht_erschienen")
    STATUS = [(ANGEFRAGT, "angefragt"), (GEBUCHT, "gebucht"), (STORNIERT, "storniert"), (ERLEDIGT, "erledigt"),
              (NICHT_ERSCHIENEN, "nicht erschienen")]
    BELEGEND = [ANGEFRAGT, GEBUCHT]  # diese Termine blockieren den Arbeitsplatz
    ONLINE, INTERN = "online", "intern"

    kunde = models.ForeignKey("kunden.Kunde", on_delete=models.PROTECT, related_name="termine")
    fahrzeug = models.ForeignKey("kunden.Fahrzeug", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="termine")
    arbeitsplatz = models.ForeignKey(Arbeitsplatz, on_delete=models.PROTECT, related_name="termine")
    beginn = models.DateTimeField("Beginn", db_index=True)
    ende = models.DateTimeField("Ende")
    leistungen = models.ManyToManyField(Leistung, related_name="termine", blank=True)
    anliegen = models.TextField("Anliegen / Freitext", blank=True)
    status = models.CharField("Status", max_length=20, choices=STATUS, default=GEBUCHT)
    quelle = models.CharField("Herkunft", max_length=10, choices=[(ONLINE, "Online"), (INTERN, "Intern")], default=INTERN)
    reifensatz = models.ForeignKey(Reifensatz, null=True, blank=True, on_delete=models.SET_NULL, related_name="termine",
                                   help_text="Eingelagerter Satz, der montiert werden soll")
    erstellt_am = models.DateTimeField(auto_now_add=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")

    class Meta:
        ordering = ["beginn"]
        indexes = [models.Index(fields=["arbeitsplatz", "beginn"])]
        verbose_name = "Termin"
        verbose_name_plural = "Termine"

    def __str__(self):
        return f"{self.beginn:%d.%m.%Y %H:%M} {self.kunde.name}"

    @property
    def dauer_min(self):
        return int((self.ende - self.beginn).total_seconds() // 60)


# --- Werkstattaufträge ----------------------------------------------------------------------------

class Auftrag(models.Model):
    GEPLANT, ANGENOMMEN, IN_ARBEIT, WARTET_TEILE, FERTIG, ABGEHOLT, STORNIERT = (
        "geplant", "angenommen", "in_arbeit", "wartet_teile", "fertig", "abgeholt", "storniert")
    STATUS = [(GEPLANT, "geplant"), (ANGENOMMEN, "angenommen"), (IN_ARBEIT, "in Arbeit"),
              (WARTET_TEILE, "wartet auf Teile"), (FERTIG, "fertig"), (ABGEHOLT, "abgeholt"), (STORNIERT, "storniert")]
    OFFEN = [GEPLANT, ANGENOMMEN, IN_ARBEIT, WARTET_TEILE, FERTIG]

    nummer = models.CharField("Auftragsnummer", max_length=20, unique=True, editable=False)
    termin = models.OneToOneField(Termin, null=True, blank=True, on_delete=models.SET_NULL, related_name="auftrag")
    kunde = models.ForeignKey("kunden.Kunde", on_delete=models.PROTECT, related_name="werkstattauftraege")
    fahrzeug = models.ForeignKey("kunden.Fahrzeug", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="werkstattauftraege")
    status = models.CharField("Status", max_length=15, choices=STATUS, default=GEPLANT)
    mechaniker = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    km_stand = models.PositiveIntegerField("km-Stand", null=True, blank=True)
    notiz = models.TextField("Notiz", blank=True)
    beleg = models.ForeignKey("belege.Beleg", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="werkstattauftraege", help_text="Auftrag/Rechnung im Belegwesen")
    angelegt = models.DateTimeField(auto_now_add=True)
    status_seit = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-angelegt"]
        verbose_name = "Werkstattauftrag"
        verbose_name_plural = "Werkstattaufträge"

    def __str__(self):
        return f"{self.nummer} {self.kunde.name}"

    def save(self, *args, **kwargs):
        if not self.nummer:
            with transaction.atomic():
                self.nummer = Nummernkreis.ziehe("werkstatt", "W")
                super().save(*args, **kwargs)
            return
        super().save(*args, **kwargs)


class AuftragsPosition(models.Model):
    LOHN, TEIL, EINLAGERUNG, SONSTIGES = "lohn", "teil", "einlagerung", "sonstiges"
    ARTEN = [(LOHN, "Arbeitslohn"), (TEIL, "Teil"), (EINLAGERUNG, "Einlagerung"), (SONSTIGES, "Sonstiges")]

    auftrag = models.ForeignKey(Auftrag, on_delete=models.CASCADE, related_name="positionen")
    art = models.CharField("Art", max_length=12, choices=ARTEN, default=TEIL)
    artikel = models.ForeignKey("artikel.Artikel", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    leistung = models.ForeignKey(Leistung, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    bezeichnung = models.CharField("Bezeichnung", max_length=300)
    menge = models.DecimalField("Menge", max_digits=8, decimal_places=2, default=Decimal("1"))
    einheit = models.CharField("Einheit", max_length=10, default="Stk")
    einzelpreis_netto = models.DecimalField("Einzelpreis netto", max_digits=10, decimal_places=2, default=NULL)
    steuersatz = models.DecimalField("Steuersatz", max_digits=4, decimal_places=2, default=Decimal("19.00"))
    ek_netto = models.DecimalField("EK netto", max_digits=10, decimal_places=2, null=True, blank=True,
                                   help_text="Einkaufspreis je Einheit; 0 bei Arbeitslohn, leer = unbekannt.")
    RESERVIERT, BESTELLT, GELIEFERT, VERBAUT, FEHLT = "reserviert", "bestellt", "geliefert", "verbaut", "fehlt"
    TEILESTATUS = [("", "–"), (RESERVIERT, "reserviert"), (BESTELLT, "bestellt"), (GELIEFERT, "geliefert"),
                   (VERBAUT, "verbaut"), (FEHLT, "nicht bestellbar")]
    teilestatus = models.CharField("Teilestatus", max_length=10, choices=TEILESTATUS, blank=True)
    liefertermin = models.DateField("Voraussichtlich geliefert", null=True, blank=True)

    class Meta:
        ordering = ["pk"]
        verbose_name = "Auftragsposition"
        verbose_name_plural = "Auftragspositionen"

    def __str__(self):
        return f"{self.menge} × {self.bezeichnung}"

    @property
    def gesamt_netto(self):
        from belege.models import runden

        return runden(self.menge * self.einzelpreis_netto)

    @property
    def gesamt_brutto(self):
        from artikel.kalkulation import brutto

        return brutto(self.gesamt_netto, self.steuersatz)

    @property
    def rohertrag(self):
        from belege.models import runden

        return None if self.ek_netto is None else self.gesamt_netto - runden(self.menge * self.ek_netto)

    @property
    def einzel_brutto(self):
        from artikel.kalkulation import brutto

        return brutto(self.einzelpreis_netto, self.steuersatz)


class TerminTeil(models.Model):
    """Teil, das schon bei der Terminbuchung angegeben wurde (intern oder online)."""

    termin = models.ForeignKey(Termin, on_delete=models.CASCADE, related_name="teile")
    artikel = models.ForeignKey("artikel.Artikel", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    text = models.CharField("Eingabe", max_length=200)
    menge = models.DecimalField("Menge", max_digits=8, decimal_places=2, default=Decimal("1"))

    class Meta:
        ordering = ["pk"]
        verbose_name = "Teil zum Termin"
        verbose_name_plural = "Teile zum Termin"

    def __str__(self):
        return f"{self.menge} × {self.artikel or self.text}"


class Zusatzarbeit(models.Model):
    """Zusätzliche Arbeit, die der Kunde per Link freigeben muss."""

    OFFEN, FREIGEGEBEN, ABGELEHNT = "offen", "freigegeben", "abgelehnt"
    auftrag = models.ForeignKey(Auftrag, on_delete=models.CASCADE, related_name="zusatzarbeiten")
    text = models.TextField("Was soll zusätzlich gemacht werden?")
    betrag_brutto = models.DecimalField("Preis (brutto)", max_digits=10, decimal_places=2)
    status = models.CharField(max_length=12, default=OFFEN,
                              choices=[(OFFEN, "wartet auf Kunde"), (FREIGEGEBEN, "freigegeben"), (ABGELEHNT, "abgelehnt")])
    angefragt_am = models.DateTimeField(auto_now_add=True)
    entschieden_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-angefragt_am"]
        verbose_name = "Zusatzarbeit"
        verbose_name_plural = "Zusatzarbeiten"


class Reservierung(models.Model):
    """Für einen Auftrag zurückgelegte Teile. Bestand bleibt unverändert, bis die Rechnung gebucht ist."""

    artikel = models.ForeignKey("artikel.Artikel", on_delete=models.CASCADE, related_name="reservierungen")
    auftrag = models.ForeignKey(Auftrag, on_delete=models.CASCADE, related_name="reservierungen")
    menge = models.DecimalField("Menge", max_digits=8, decimal_places=2)
    angelegt = models.DateTimeField(auto_now_add=True)
    aufgeloest_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Reservierung"
        verbose_name_plural = "Reservierungen"


def reserviert(artikel):
    """Offene Reservierungen. Ist die Rechnung des Auftrags abgeschlossen, ist der Bestand schon gebucht."""
    return (Reservierung.objects.filter(artikel=artikel, aufgeloest_am__isnull=True)
            .exclude(auftrag__beleg__status="abgeschlossen")
            .aggregate(s=models.Sum("menge"))["s"] or NULL)


def verfuegbar(artikel):
    """Lagerbestand minus offene Reservierungen."""
    return artikel.bestand - reserviert(artikel)


class Aufgabe(models.Model):
    text = models.CharField("Aufgabe", max_length=300)
    faellig_am = models.DateField("Fällig am", db_index=True)
    termin = models.ForeignKey(Termin, null=True, blank=True, on_delete=models.CASCADE, related_name="aufgaben")
    reifensatz = models.ForeignKey(Reifensatz, null=True, blank=True, on_delete=models.CASCADE, related_name="aufgaben")
    art = models.CharField(max_length=20, blank=True, help_text="z. B. reifen_holen")
    erledigt_am = models.DateTimeField(null=True, blank=True)
    erledigt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")

    class Meta:
        ordering = ["faellig_am", "pk"]
        verbose_name = "Aufgabe"
        verbose_name_plural = "Aufgaben"

    def __str__(self):
        return self.text


# --- Benachrichtigungen ---------------------------------------------------------------------------

AUSLOESER = [
    ("saison_winter", "Saison-Erinnerung Winterreifen"),
    ("saison_sommer", "Saison-Erinnerung Sommerreifen"),
    ("termin_bestaetigt", "Terminbestätigung"),
    ("termin_erinnerung", "Terminerinnerung (24 h vorher)"),
    ("termin_storniert", "Termin storniert"),
    ("termin_verschoben", "Termin verschoben"),
    ("auftrag_in_arbeit", "Werkstatt: Fahrzeug in Arbeit"),
    ("auftrag_fertig", "Werkstatt: Fahrzeug fertig zur Abholung"),
    ("profil_gering", "Hinweis geringe Profiltiefe"),
    ("zusatzarbeit", "Freigabe Zusatzarbeit"),
    ("ware_da", "Bestellte Ware ist da (Abholregal)"),
    ("sepa_vorab", "SEPA-Vorabankündigung"),
]
KANAELE = [("email", "E-Mail"), ("whatsapp", "WhatsApp"), ("sms", "SMS")]


class Vorlage(models.Model):
    """Text je Auslöser. Platzhalter: {name} {kennzeichen} {termin} {link} {firma} {telefon} {details}"""

    ausloeser = models.CharField("Auslöser", max_length=30, choices=AUSLOESER, unique=True)
    aktiv = models.BooleanField("Aktiv", default=True)
    betreff = models.CharField("Betreff (E-Mail)", max_length=200)
    text = models.TextField("Text", help_text="Platzhalter: {name} {kennzeichen} {termin} {link} {firma} {telefon} {details}")
    whatsapp_vorlage = models.CharField("Name der WhatsApp-Vorlage bei Meta", max_length=100, blank=True,
                                        help_text="Von Meta freigegebene Vorlage. Leer = kein WhatsApp-Versand, dann E-Mail.")
    whatsapp_sprache = models.CharField("Sprache der WhatsApp-Vorlage", max_length=10, default="de")

    class Meta:
        ordering = ["ausloeser"]
        verbose_name = "Nachrichtenvorlage"
        verbose_name_plural = "Nachrichtenvorlagen"

    def __str__(self):
        return self.get_ausloeser_display()


class Nachricht(models.Model):
    """Warteschlange und Versandprotokoll zugleich. Versand nur im Hintergrund (manage.py nachrichten_senden)."""

    WARTEND, GESENDET, ZUGESTELLT, GELESEN, FEHLER, UEBERSPRUNGEN = (
        "wartend", "gesendet", "zugestellt", "gelesen", "fehler", "uebersprungen")
    STATUS = [(WARTEND, "wartet auf Versand"), (GESENDET, "gesendet"), (ZUGESTELLT, "zugestellt"),
              (GELESEN, "gelesen"), (FEHLER, "Fehler"), (UEBERSPRUNGEN, "übersprungen")]

    kunde = models.ForeignKey("kunden.Kunde", on_delete=models.CASCADE, related_name="nachrichten")
    ausloeser = models.CharField("Auslöser", max_length=30, choices=AUSLOESER)
    kanal = models.CharField("Kanal", max_length=10, choices=KANAELE)
    empfaenger = models.CharField("Empfänger", max_length=200)
    betreff = models.CharField("Betreff", max_length=200, blank=True)
    text = models.TextField("Text")
    parameter = models.JSONField("Platzhalter-Werte", default=dict, blank=True)
    status = models.CharField("Status", max_length=15, choices=STATUS, default=WARTEND, db_index=True)
    versuche = models.PositiveSmallIntegerField(default=0)
    fehler = models.TextField("Fehler", blank=True)
    extern_id = models.CharField("Nachrichten-ID beim Anbieter", max_length=120, blank=True, db_index=True)
    schluessel = models.CharField(max_length=120, null=True, blank=True, unique=True,
                                  help_text="Verhindert doppelten Versand derselben Erinnerung")
    termin = models.ForeignKey(Termin, null=True, blank=True, on_delete=models.SET_NULL, related_name="nachrichten")
    auftrag = models.ForeignKey(Auftrag, null=True, blank=True, on_delete=models.SET_NULL, related_name="nachrichten")
    reifensatz = models.ForeignKey(Reifensatz, null=True, blank=True, on_delete=models.SET_NULL, related_name="nachrichten")
    erstellt = models.DateTimeField(auto_now_add=True, db_index=True)
    senden_ab = models.DateTimeField(null=True, blank=True)
    gesendet_am = models.DateTimeField(null=True, blank=True)
    status_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-erstellt"]
        verbose_name = "Nachricht"
        verbose_name_plural = "Nachrichten"

    def __str__(self):
        return f"{self.get_ausloeser_display()} an {self.kunde.name} ({self.get_kanal_display()})"
