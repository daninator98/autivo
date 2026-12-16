from decimal import Decimal

from django.conf import settings
from django.core.validators import FileExtensionValidator, RegexValidator
from django.db import models, transaction


class Firma(models.Model):
    """Stammdaten des eigenen Betriebs (genau ein Datensatz)."""

    name = models.CharField("Firmenname", max_length=200, default="Mein Teilehandel")
    strasse = models.CharField("Straße", max_length=200, blank=True)
    plz = models.CharField("PLZ", max_length=10, blank=True)
    ort = models.CharField("Ort", max_length=100, blank=True)
    telefon = models.CharField("Telefon", max_length=50, blank=True)
    email = models.EmailField("E-Mail", blank=True)
    ust_id = models.CharField("USt-IdNr.", max_length=30, blank=True)
    steuernummer = models.CharField("Steuernummer", max_length=30, blank=True)
    bank = models.CharField("Bank", max_length=100, blank=True)
    iban = models.CharField("IBAN", max_length=40, blank=True)
    bic = models.CharField("BIC", max_length=20, blank=True)
    zahlungsziel_tage = models.PositiveIntegerField("Standard-Zahlungsziel (Tage)", default=14)
    kernmarken = models.CharField(
        "Kernmarken", max_length=300, blank=True,
        help_text="Bevorzugte Hersteller, kommagetrennt (z. B. Bosch, ATE, Mann-Filter). Erscheinen in der Suche immer zuerst.",
    )
    sepa_glaeubiger_id = models.CharField(
        "SEPA-Gläubiger-ID", max_length=35, blank=True,
        help_text="Von der Bundesbank (z. B. DE98ZZZ09999999999) – nötig für Lastschriften.",
    )
    datev_beraternummer = models.CharField("DATEV-Beraternummer", max_length=7, blank=True,
                                           help_text="Vom Steuerberater (4–7 Ziffern)")
    datev_mandantennummer = models.CharField("DATEV-Mandantennummer", max_length=5, blank=True,
                                             help_text="Vom Steuerberater (1–5 Ziffern)")
    datev_kontenrahmen = models.CharField("Kontenrahmen", max_length=2, choices=[("03", "SKR 03"), ("04", "SKR 04")],
                                          default="03")
    datev_wj_beginn_monat = models.PositiveSmallIntegerField("Wirtschaftsjahr beginnt im Monat", default=1)
    datev_konten = models.TextField(
        "Abweichende DATEV-Konten", blank=True,
        help_text="Nur wenn der Steuerberater andere Konten will, je Zeile NAME=Kontonummer, z. B. erloes_19=8400. "
                  "Namen: kasse, bank, geldtransit, erloes_19, erloes_7, erloes_0, wareneingang_19, wareneingang_7, "
                  "wareneingang_0, aufwand_sonst, ertrag_sonst, sammeldebitor, gutschein (Verbindlichkeit Mehrzweck-Gutscheine), "
                  "rundung (Rundungsdifferenzen bis 5 Cent)",
    )
    standard_aufschlag_prozent = models.DecimalField(
        "Standard-Aufschlag % (EK → VK)", max_digits=6, decimal_places=2, default=Decimal("40"),
        help_text="Für Artikel, die aus Lieferanten-Angeboten neu angelegt werden.",
    )
    mindestmarge_prozent = models.DecimalField(
        "Mindestmarge % (Warngrenze)", max_digits=5, decimal_places=2, default=Decimal("10"),
        help_text="Liegt die Marge eines Artikels darunter, wird sie rot markiert.",
    )
    ek_methode = models.CharField(
        "EK beim Wareneingang", max_length=12, default="letzter",
        choices=[("letzter", "letzter Einkaufspreis"), ("durchschnitt", "gleitender Durchschnitt (gewichtet)")],
        help_text="Nur wenn beim Wareneingang „EK übernehmen“ gewählt ist.",
    )
    preisrundung = models.TextField(
        "Preisrundung (brutto)", blank=True,
        help_text="Je Zeile „bis brutto: Raster: Abzug“, z. B. 10: 0,50: 0,01 (→ 4,49/4,99) · 100: 1: 0,10 (→ 24,90) · "
                  "100000: 5: 0,10 (→ 129,90). Gilt für VK-Vorschläge und „schöne Preise“. Leer = auf ,90 aufrunden.",
    )
    reichweite_tage = models.PositiveIntegerField(
        "Reichweite Idealbestand (Tage)", default=30,
        help_text="Bestandsplanung: Der Idealbestand soll den Absatz so vieler Tage (plus Lieferzeit) decken.",
    )
    altteilwert_prozent = models.DecimalField(
        "Altteilwert % (Altteilsteuer)", max_digits=5, decimal_places=2, default=Decimal("10"),
        help_text="Bei Austauschteilen gilt dieser Anteil des Verkaufspreises als Wert des zurückgegebenen Altteils "
                  "(Abschn. 10.5 Abs. 3 UStAE). Darauf wird Umsatzsteuer berechnet – mit dem Steuerberater abstimmen.",
    )
    versand_staffel = models.TextField(
        "Versandkosten-Staffel", blank=True,
        help_text="Eine Zeile je Stufe: „bis kg: Preis netto“, z. B. 2: 4,90 · 10: 6,90 · 31,5: 9,90. Leer = keine Versandkosten.",
    )
    versand_frei_ab = models.DecimalField(
        "Versandkostenfrei ab (netto)", max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Warenwert netto, ab dem kein Versand berechnet wird. Leer = nie frei.",
    )
    logo = models.FileField(
        "Logo", upload_to="firma/", blank=True,
        validators=[FileExtensionValidator(["png", "jpg", "jpeg", "webp", "svg"])],
        help_text="Erscheint oben auf Rechnungen, Angeboten, Lieferscheinen und im PDF (PNG/JPG/SVG, am besten quer, max. ~1 MB).",
    )
    druck_farbe = models.CharField(
        "Akzentfarbe Druck", max_length=7, default="#1f2937", validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$")],
        help_text="Farbe für Überschrift und Tabellenkopf der Belege.",
    )
    druck_schlusstext = models.TextField(
        "Schlusstext auf Belegen", blank=True,
        help_text="Steht unter Angeboten, Aufträgen, Rechnungen und Gutschriften, z. B. „Es gelten unsere AGB.“",
    )
    druck_fusszeile = models.TextField(
        "Zusatz in der Fußzeile", blank=True,
        help_text="z. B. Geschäftsführer, Amtsgericht und Handelsregister-Nummer.",
    )
    mail_text = models.TextField(
        "Text für Beleg-E-Mails",
        default="Guten Tag,\n\nim Anhang erhalten Sie {beleg}.\n\nBei Fragen sind wir gerne für Sie da.\n\n"
                "Mit freundlichen Grüßen\n{firma}",
        help_text="Platzhalter: {beleg} (z. B. „unsere Rechnung RE-2026-0001 vom 04.12.2026“), {nummer}, {kunde}, {firma}.",
    )
    rueckgabe_gebuehr_prozent = models.DecimalField(
        "Rückgabegebühr %", max_digits=5, decimal_places=2, null=True, blank=True,
        help_text="Vorschlag in Gutschriften für zurückgenommene Ware (z. B. 10). Leer = keine Gebühr.",
    )
    # --- Barverkauf: keine feste Grenze, nur diese einstellbaren Regeln (Standard: aus) ---
    bar_ausweis_ab = models.DecimalField(
        "Kasse: Ausweis erfassen ab (bar, brutto)", max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Ab diesem Barbetrag fragt die Kasse „Ausweis des Kunden erfasst?“. Leer = aus.",
    )
    bar_ausweis_pflicht = models.BooleanField(
        "Kasse: Ausweis ist Pflicht", default=False,
        help_text="Aus = nur Hinweis. An = ohne „Ausweis erfasst“ kein Barverkauf ab dem Betrag oben.",
    )
    bar_obergrenze = models.DecimalField(
        "Kasse: Obergrenze Barzahlung (brutto)", max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Höchstbetrag je Barverkauf. Leer = keine Grenze (Standard).",
    )
    bar_obergrenze_ab = models.DateField(
        "Kasse: Obergrenze gilt ab", null=True, blank=True,
        help_text="Datum, ab dem die Obergrenze greift. Leer = sofort, sobald eine Obergrenze eingetragen ist.",
    )
    # --- Zugänge ---
    startpasswort_tage = models.PositiveSmallIntegerField(
        "Startpasswort gültig (Tage)", default=7,
        help_text="So lange kann sich ein neuer Benutzer mit seinem Startpasswort anmelden. Danach muss der Admin ein neues erzeugen.",
    )
    bestpreis_automatisch = models.BooleanField(
        "Bestpreis automatisch wählen", default=False,
        help_text="In der Belegerfassung: fehlt eigener Bestand, wird der günstigste lieferbare Lieferant mit seinem EK "
                  "an der Position hinterlegt.")
    bestpreis_nur_bestand = models.BooleanField(
        "Bestpreis-Vergleich: nur Lieferanten mit Bestand", default=False,
        help_text="Angebote ohne Bestand beim Lieferanten im Vergleich ausblenden.")
    anmeldesperre_minuten = models.PositiveSmallIntegerField(
        "Anmeldesperre nach 5 Fehlversuchen (Minuten)", default=15,
        help_text="So lange ist ein Benutzername nach 5 falschen Passwörtern gesperrt.",
    )
    # --- Rechtliches (Links in „Über Autivo“ und auf der Anmeldeseite) ---
    impressum_url = models.URLField("Link zum Impressum", blank=True)
    datenschutz_url = models.URLField("Link zur Datenschutzerklärung", blank=True)
    # --- Startseite & Dashboard ---
    dashboard_rollen = models.CharField(
        "Dashboard sehen dürfen", max_length=200, default="Theke,Büro,Lager,Werkstatt", blank=True,
        help_text="Rollen, die das Dashboard (Umsatz, offene Posten, Entwürfe …) öffnen dürfen. Chef immer.",
    )
    start_badges = models.BooleanField(
        "Zahlen-Hinweise an den Start-Icons", default=True,
        help_text="Kleine Zahl am Icon, z. B. offene Wareneingänge oder Termine heute – nie Beträge oder Namen.",
    )
    # --- Einkauf-Automatik ---
    AUTO_AUS, AUTO_VORBEREITEN, AUTO_SENDEN = "aus", "vorbereiten", "senden"
    auto_bestellung = models.CharField(
        "Automatische Bestellung bei Bestand 0", max_length=12, default=AUTO_VORBEREITEN,
        choices=[(AUTO_AUS, "Aus"), (AUTO_VORBEREITEN, "Nur vorbereiten (Sammelbestellung je Lieferant)"),
                 (AUTO_SENDEN, "Direkt an den Lieferanten senden")],
        help_text="Fällt ein Artikel auf Bestand 0, wird er beim Hauptlieferanten (sonst bestes Angebot) bestellt.",
    )
    wareneingang_auto_bestaetigen = models.BooleanField(
        "Wareneingang: Ziel immer automatisch bestätigen", default=False,
        help_text="Der Ziel-Vorschlag wird nach jedem Scan sofort übernommen – für ganz schnelles Arbeiten.",
    )
    sepa_vorab_tage = models.PositiveSmallIntegerField(
        "SEPA: Vorabankündigung (Tage vor Einzug)", default=1,
        help_text="Wie mit den Kunden vereinbart (ohne Vereinbarung gesetzlich 14 Tage). Die Rechnung enthält die "
                  "Ankündigung; zusätzlich geht beim Lastschriftlauf eine Nachricht an den Kunden.",
    )

    def versand_stufen(self):
        """[(bis_kg, preis_netto), …] aufsteigend; fehlerhafte Zeilen werden übersprungen."""
        stufen = []
        for zeile in self.versand_staffel.replace("·", "\n").splitlines():
            if ":" not in zeile:
                continue
            kg, preis = (t.strip().replace(",", ".") for t in zeile.split(":", 1))
            try:
                stufen.append((Decimal(kg), Decimal(preis)))
            except ArithmeticError:
                continue
        return sorted(stufen)

    class Meta:
        verbose_name = "Firma"
        verbose_name_plural = "Firma"

    def __str__(self):
        return self.name

    @classmethod
    def laden(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def logo_data_uri(self):
        """Logo als data:-URI – funktioniert im Browser-Druck und im PDF, ohne das Logo öffentlich auszuliefern."""
        import base64

        if not self.logo:
            return ""
        art = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
               "svg": "image/svg+xml"}.get(self.logo.name.rsplit(".", 1)[-1].lower())
        if not art:
            return ""
        try:
            with self.logo.open("rb") as f:
                daten = f.read()
        except OSError:
            return ""
        return f"data:{art};base64,{base64.b64encode(daten).decode()}"


class Nummernkreis(models.Model):
    """Lückenlose Belegnummern (GoBD). Nummern werden erst beim Abschluss gezogen."""

    schluessel = models.CharField(max_length=20, unique=True)
    praefix = models.CharField(max_length=10)
    naechste_nummer = models.PositiveIntegerField(default=10001)

    class Meta:
        verbose_name = "Nummernkreis"
        verbose_name_plural = "Nummernkreise"

    def __str__(self):
        return f"{self.schluessel}: nächste {self.praefix}{self.naechste_nummer}"

    @classmethod
    def ziehe(cls, schluessel, praefix):
        """Zieht die nächste Nummer. Muss innerhalb einer Transaktion laufen."""
        if not transaction.get_connection().in_atomic_block:
            raise RuntimeError("Nummern nur innerhalb einer Transaktion ziehen.")
        kreis, _ = cls.objects.select_for_update().get_or_create(
            schluessel=schluessel, defaults={"praefix": praefix}
        )
        nummer = f"{kreis.praefix}{kreis.naechste_nummer}"
        kreis.naechste_nummer += 1
        kreis.save(update_fields=["naechste_nummer"])
        return nummer


class KiAufruf(models.Model):
    """Jeder KI-Aufruf mit Verbrauch – damit die Kosten sichtbar bleiben."""

    zeit = models.DateTimeField(auto_now_add=True, db_index=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    zweck = models.CharField(max_length=60)
    modell = models.CharField(max_length=60)
    eingabe_tokens = models.PositiveIntegerField(default=0)
    ausgabe_tokens = models.PositiveIntegerField(default=0)
    kosten_usd = models.DecimalField(max_digits=10, decimal_places=4, default=Decimal("0"))
    erfolg = models.BooleanField(default=False)
    fehler = models.CharField(max_length=500, blank=True)
    dauer_ms = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-zeit"]
        verbose_name = "KI-Aufruf"
        verbose_name_plural = "KI-Aufrufe"

    def __str__(self):
        return f"{self.zweck} ({self.modell})"


class Protokoll(models.Model):
    """Änderungsprotokoll: wer hat wann was geändert. Einträge sind unveränderbar."""

    zeit = models.DateTimeField(auto_now_add=True, db_index=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    aktion = models.CharField(max_length=20)
    modell = models.CharField(max_length=100, db_index=True)
    objekt_id = models.CharField(max_length=50, db_index=True)
    objekt_text = models.CharField(max_length=300)
    aenderungen = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-zeit", "-id"]
        verbose_name = "Protokolleintrag"
        verbose_name_plural = "Änderungsprotokoll"

    def __str__(self):
        return f"{self.modell} {self.objekt_text} {self.aktion}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Protokolleinträge sind unveränderbar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Protokolleinträge dürfen nicht gelöscht werden.")


class DatevExport(models.Model):
    """Protokoll der DATEV-Exporte, damit kein Zeitraum doppelt an den Steuerberater geht."""

    zeit = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    von = models.DateField()
    bis = models.DateField()
    anzahl = models.PositiveIntegerField()
    dateiname = models.CharField(max_length=120)

    class Meta:
        ordering = ["-zeit"]
        verbose_name = "DATEV-Export"
        verbose_name_plural = "DATEV-Exporte"

    def __str__(self):
        return f"DATEV {self.von:%d.%m.%Y}–{self.bis:%d.%m.%Y}"


class Benutzereinstellung(models.Model):
    """Persönliche Schalter je Benutzer (bleiben über Seitenwechsel und Neuanmeldung erhalten)."""
    benutzer = models.OneToOneField("auth.User", on_delete=models.CASCADE, related_name="einstellung")
    kundenansicht = models.BooleanField("Kundenansicht aktiv", default=False,
                                        help_text="Blendet EK, Rohertrag, Marge und interne Notizen aus.")
    # Startseite: Reihenfolge der App-Icons (Schlüssel aus kern/menue.py); leer = Standard. Abgelöst durch start_layout.
    start_reihenfolge = models.JSONField("Reihenfolge Start-Icons", default=list, blank=True)
    # Startseite des Benutzers: {"groesse": "s|m|l", "elemente": [...]} (kern/startlayout.py). Leer = Vorlage der Rolle
    start_layout = models.JSONField("Startseite", default=dict, blank=True)
    THEMEN = [("system", "Wie das Gerät"), ("hell", "Hell"), ("dunkel", "Dunkel")]
    thema = models.CharField("Hell/Dunkel", max_length=10, choices=THEMEN, default="system")
    # Dashboard: Reihenfolge und ausgeblendete Kacheln (Schlüssel aus kern/dashboard.py)
    dashboard_reihenfolge = models.JSONField("Reihenfolge Dashboard", default=list, blank=True)
    dashboard_aus = models.JSONField("Ausgeblendete Dashboard-Kacheln", default=list, blank=True)

    class Meta:
        verbose_name = "Benutzereinstellung"
        verbose_name_plural = "Benutzereinstellungen"

    def __str__(self):
        return f"Einstellungen {self.benutzer}"

    @classmethod
    def fuer(cls, benutzer):
        obj, _ = cls.objects.get_or_create(benutzer=benutzer)
        return obj


def kundenansicht_aktiv(benutzer):
    """True, wenn der Benutzer die Kundenansicht (Auge) eingeschaltet hat – oder EK/Marge gar nicht sehen darf
    (Sonderrecht „EK/Marge sehen“ seiner Rollen, z. B. Azubi). Je Anfrage am Benutzerobjekt zwischengespeichert."""
    if benutzer is None or not getattr(benutzer, "is_authenticated", False):
        return False
    if not hasattr(benutzer, "_autivo_kundenansicht"):
        benutzer._autivo_kundenansicht = (not darf_ek_sehen(benutzer)) or Benutzereinstellung.objects.filter(
            benutzer=benutzer, kundenansicht=True).exists()
    return benutzer._autivo_kundenansicht


class Rollenvorgabe(models.Model):
    """Je Rolle: Startseiten-Vorlage für neue Benutzer und Sonderrechte (vom Chef in den Einstellungen gepflegt)."""
    rolle = models.CharField("Rolle", max_length=40, unique=True)
    start_layout = models.JSONField("Startseiten-Vorlage", default=dict, blank=True,
                                    help_text="Leer = eingebaute Vorlage der Rolle (kern/startlayout.py).")
    anpassen_erlaubt = models.BooleanField("Darf Startseite anpassen", default=True)
    ek_sehen = models.BooleanField("Darf EK, Rohertrag und Marge sehen", default=True)
    geaendert_am = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Rollenvorgabe"
        verbose_name_plural = "Rollenvorgaben"
        ordering = ["rolle"]

    def __str__(self):
        return self.rolle

    @classmethod
    def fuer(cls, rolle):
        from .rollen import AZUBI

        obj, _ = cls.objects.get_or_create(rolle=rolle, defaults={"anpassen_erlaubt": rolle != AZUBI,
                                                                    "ek_sehen": rolle != AZUBI})
        return obj


def _eigene_rollen(benutzer):
    return list(benutzer.groups.values_list("name", flat=True))


def darf_ek_sehen(benutzer):
    """Sonderrecht: EK/Marge sehen. Chef/Superuser immer; sonst reicht eine Rolle, die es darf."""
    from .rollen import CHEF, hat_rolle

    if not getattr(benutzer, "is_authenticated", False):
        return False
    if benutzer.is_superuser or hat_rolle(benutzer, CHEF):
        return True
    rollen = _eigene_rollen(benutzer)
    if not rollen:
        return True
    vorgaben = {v.rolle: v.ek_sehen for v in Rollenvorgabe.objects.filter(rolle__in=rollen)}
    from .rollen import AZUBI

    return any(vorgaben.get(r, r != AZUBI) for r in rollen)


def darf_startseite_anpassen(benutzer):
    from .rollen import AZUBI, CHEF, hat_rolle, ist_nur_steuerberater

    if benutzer.is_superuser or hat_rolle(benutzer, CHEF):
        return True
    if ist_nur_steuerberater(benutzer):
        return False
    rollen = _eigene_rollen(benutzer)
    if not rollen:
        return True
    vorgaben = {v.rolle: v.anpassen_erlaubt for v in Rollenvorgabe.objects.filter(rolle__in=rollen)}
    return any(vorgaben.get(r, r != AZUBI) for r in rollen)


def _design_datei_pfad(instanz, dateiname):
    return f"design/{dateiname}"


class Design(models.Model):
    """Firmen-Design (genau ein Datensatz, nur Chef). Signal- und Statusfarben der Belegerfassung bleiben fest;
    „Autivo“ bleibt immer sichtbar (Kopfleiste, Fußzeile, Anmeldung, Fenstertitel) – dafür gibt es keinen Schalter."""
    HINTERGRUND = [("farbe", "Farbe"), ("verlauf", "Verlauf"), ("bild", "Eigenes Bild")]
    ICON_FORM = [("abgerundet", "Abgerundet"), ("rund", "Rund"), ("eckig", "Eckig")]
    ICON_STIL = [("farbig", "Farbig"), ("einfarbig", "Einfarbig")]
    SCHRIFTEN = [("system", "Standard (Segoe UI / Roboto)"), ("rund", "Rund & freundlich"), ("schmal", "Schmal & technisch"),
                 ("klassisch", "Klassisch (Serifen)"), ("mono", "Nüchtern (Festbreite)")]

    firmenname = models.CharField("Name in der Oberfläche", max_length=80, blank=True,
                                  help_text="Leer = Firmenname aus den Firmendaten.")
    slogan = models.CharField("Slogan", max_length=120, blank=True)
    begruessung = models.CharField("Begrüßungstext", max_length=160, blank=True,
                                   help_text="Steht auf der Startseite unter „Guten Morgen, …“ und auf der Anmeldeseite.")
    logo_hell = models.FileField("Logo (für helle Flächen)", upload_to=_design_datei_pfad, blank=True)
    logo_dunkel = models.FileField("Logo (für dunkle Flächen)", upload_to=_design_datei_pfad, blank=True)
    hauptfarbe = models.CharField("Hauptfarbe", max_length=7, default="#1f5fae")
    akzentfarbe = models.CharField("Akzentfarbe", max_length=7, default="#f59e0b")
    kopffarbe = models.CharField("Kopfleiste", max_length=7, default="#18212d")
    hintergrund = models.CharField("Startseiten-Hintergrund", max_length=10, choices=HINTERGRUND, default="farbe")
    hintergrund_farbe = models.CharField("Hintergrundfarbe", max_length=7, default="#f5f7fa")
    hintergrund_farbe2 = models.CharField("Zweite Verlaufsfarbe", max_length=7, default="#dbe7f6")
    hintergrund_bild = models.FileField("Hintergrundbild", upload_to=_design_datei_pfad, blank=True)
    abdunkeln = models.PositiveSmallIntegerField("Bild abdunkeln (%)", default=30)
    icon_form = models.CharField("Icon-Form", max_length=12, choices=ICON_FORM, default="abgerundet")
    icon_stil = models.CharField("Icon-Stil", max_length=12, choices=ICON_STIL, default="farbig")
    schrift = models.CharField("Schrift", max_length=12, choices=SCHRIFTEN, default="system")
    auf_belegen = models.BooleanField("Hauptfarbe auch auf Belegen/PDF", default=False,
                                      help_text="Überschrift und Tabellenkopf der Belege in der Hauptfarbe statt „Akzentfarbe Druck“.")
    belege_autivo_hinweis = models.BooleanField("„Erstellt mit Autivo“ auf Belegen", default=True)
    vorher = models.JSONField("Stand vor der letzten Änderung", default=dict, blank=True)
    geaendert_am = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Firmen-Design"
        verbose_name_plural = "Firmen-Design"

    def __str__(self):
        return "Firmen-Design"

    @classmethod
    def laden(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Laufprotokoll(models.Model):
    """Ein Lauf eines Hintergrunddienstes (Zeitplan oder „Jetzt ausführen“). Wird nach 30 Tagen gelöscht."""
    dienst = models.CharField("Dienst", max_length=40, db_index=True)
    start = models.DateTimeField("Start")
    ende = models.DateTimeField("Ende")
    ok = models.BooleanField("Erfolgreich", default=True)
    meldung = models.TextField("Meldung", blank=True)
    ausgeloest_von = models.CharField("Ausgelöst von", max_length=150, blank=True, help_text="leer = Zeitplan")

    class Meta:
        ordering = ["-start"]
        verbose_name = "Dienst-Lauf"
        verbose_name_plural = "Dienst-Läufe"

    def __str__(self):
        return f"{self.dienst} {self.start:%d.%m.%Y %H:%M} {'ok' if self.ok else 'Fehler'}"

    @property
    def dauer_s(self):
        return round((self.ende - self.start).total_seconds(), 1)


class DemoDatensatz(models.Model):
    """Kennzeichen „demo“: merkt sich jeden Datensatz, den `manage.py demo_anlegen` angelegt hat – egal aus welcher
    Tabelle. Darüber legt das Seed-Skript nichts doppelt an und `demo_loeschen` findet alles wieder."""

    schluessel = models.CharField(max_length=80, unique=True)
    content_type = models.ForeignKey("contenttypes.ContentType", on_delete=models.CASCADE)
    objekt_id = models.PositiveBigIntegerField(db_index=True)
    angelegt = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Demo-Datensatz"
        verbose_name_plural = "Demo-Datensätze"
        indexes = [models.Index(fields=["content_type", "objekt_id"])]

    def __str__(self):
        return self.schluessel


class Zugang(models.Model):
    """Anmelde-Status eines Benutzers: Startpasswort und Pflicht zur Änderung.

    Nur Benutzer, die über die Benutzerverwaltung angelegt oder zurückgesetzt wurden, haben einen Eintrag –
    alle anderen gelten als „aktiv“ und werden zu nichts gezwungen. Das Passwort selbst steht nur als Hash am Benutzer.
    """

    OFFEN, ABGELAUFEN, AKTIV = "offen", "abgelaufen", "aktiv"
    STATUS_TEXT = {OFFEN: "Startpasswort offen", ABGELAUFEN: "Startpasswort abgelaufen", AKTIV: "aktiv"}

    benutzer = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="zugang")
    muss_aendern = models.BooleanField("Passwort muss geändert werden", default=False)
    start_gueltig_bis = models.DateTimeField("Startpasswort gültig bis", null=True, blank=True)
    angelegt_am = models.DateTimeField("angelegt am", null=True, blank=True)
    angelegt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="angelegt von")
    erste_anmeldung = models.DateTimeField("erstmals angemeldet", null=True, blank=True)
    geaendert_am = models.DateTimeField("Passwort geändert am", null=True, blank=True)
    zurueckgesetzt_am = models.DateTimeField("zuletzt zurückgesetzt am", null=True, blank=True)
    zurueckgesetzt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="+", verbose_name="zurückgesetzt von")

    class Meta:
        verbose_name = "Zugang"
        verbose_name_plural = "Zugänge"

    def __str__(self):
        return f"{self.benutzer.username}: {self.status_text}"

    @property
    def abgelaufen(self):
        from django.utils import timezone

        return bool(self.muss_aendern and self.start_gueltig_bis and self.start_gueltig_bis < timezone.now())

    @property
    def status(self):
        if not self.muss_aendern:
            return self.AKTIV
        return self.ABGELAUFEN if self.abgelaufen else self.OFFEN

    @property
    def status_text(self):
        return self.STATUS_TEXT[self.status]


class Geraet(models.Model):
    """Angemeldetes Gerät (PC-Programm, Handy-App, installierte Web-App) mit eigenem Anmelde-Schlüssel.

    Der Schlüssel (Token) wird nur als SHA-256-Hash gespeichert, läuft ab und kann jederzeit widerrufen werden
    („auf allen Geräten abmelden“). Er dient der App zum Wiederanmelden per Fingerabdruck/Face ID und für Push –
    die eigentliche Oberfläche läuft weiter über die normale, gesicherte Sitzung.
    """

    PLATTFORMEN = [("web", "Web-App"), ("windows", "Windows"), ("mac", "Mac"), ("android", "Android"), ("ios", "iPhone/iPad")]

    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="geraete")
    name = models.CharField("Gerät", max_length=100)
    plattform = models.CharField("Plattform", max_length=10, choices=PLATTFORMEN, default="web")
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    push_token = models.CharField("Push-Kennung", max_length=500, blank=True)
    app_version = models.CharField("App-Version", max_length=20, blank=True)
    angelegt_am = models.DateTimeField("angemeldet am", auto_now_add=True)
    zuletzt_am = models.DateTimeField("zuletzt benutzt", null=True, blank=True)
    laeuft_ab = models.DateTimeField("gültig bis")
    widerrufen_am = models.DateTimeField("abgemeldet am", null=True, blank=True)

    class Meta:
        ordering = ["-zuletzt_am", "-angelegt_am"]
        verbose_name = "Gerät"
        verbose_name_plural = "Geräte"

    def __str__(self):
        return f"{self.name} ({self.get_plattform_display()}) – {self.benutzer.username}"

    @property
    def aktiv(self):
        from django.utils import timezone

        return self.widerrufen_am is None and self.laeuft_ab > timezone.now()


class UstIdGesperrt(Exception):
    pass


class UstIdPruefung(models.Model):
    """Bestätigungsabfrage einer USt-IdNr. beim BZSt (eVatR) – unveränderbarer Nachweis (§ 18e UStG, § 6a UStDV)."""

    ust_id = models.CharField(max_length=30)
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.PROTECT, related_name="ustid_pruefungen")
    lieferant = models.ForeignKey("einkauf.Lieferant", null=True, blank=True, on_delete=models.PROTECT, related_name="ustid_pruefungen")
    qualifiziert = models.BooleanField(default=False)
    angefragt = models.JSONField("Gesendete Angaben", default=dict)
    status = models.CharField("Statuscode", max_length=20, blank=True)
    gueltig = models.BooleanField(default=False)
    meldung = models.CharField(max_length=300, blank=True)
    ergebnis = models.JSONField("Abgleich Name/Ort/PLZ/Straße", default=dict, blank=True)
    antwort = models.JSONField("Antwort des BZSt", default=dict, blank=True)
    zeitpunkt = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-zeitpunkt"]
        verbose_name = "USt-IdNr.-Prüfung"
        verbose_name_plural = "USt-IdNr.-Prüfungen"

    def save(self, *args, **kwargs):
        if self.pk:
            raise UstIdGesperrt("Eine USt-IdNr.-Prüfung ist ein Nachweis und kann nicht geändert werden.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise UstIdGesperrt("Eine USt-IdNr.-Prüfung ist ein Nachweis und kann nicht gelöscht werden.")
