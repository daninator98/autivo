from decimal import Decimal

from django.db import models, transaction

from kern.models import Nummernkreis

# Zahlungsarten für Kunde (Standard) und Beleg (überschreibbar). Leer = automatisch:
# SEPA-Lastschrift, wenn ein aktives Mandat da ist, sonst Rechnung (Überweisung).
BAR, KARTE, RECHNUNG, SAMMEL, LASTSCHRIFT, VORKASSE = "bar", "karte", "rechnung", "sammel", "lastschrift", "vorkasse"
ZAHLUNGSARTEN = [(BAR, "Bar"), (KARTE, "EC-/Kreditkarte"), (RECHNUNG, "Rechnung (Überweisung)"),
                 (SAMMEL, "Sammelrechnung"), (LASTSCHRIFT, "SEPA-Lastschrift"), (VORKASSE, "Vorkasse")]
SOFORT_FAELLIG = {BAR, KARTE, VORKASSE}


class Kundengruppe(models.Model):
    """z. B. Werkstätten, Händler, Privat – Grundrabatt und Rabattregeln je Hersteller/Warengruppe."""
    name = models.CharField("Name", max_length=80, unique=True)
    rabatt_prozent = models.DecimalField("Grundrabatt %", max_digits=5, decimal_places=2, default=Decimal("0"),
                                         help_text="Gilt, wenn keine genauere Regel passt.")
    notiz = models.CharField("Notiz", max_length=200, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Kundengruppe"
        verbose_name_plural = "Kundengruppen"

    def __str__(self):
        return self.name


class Kunde(models.Model):
    PRIVAT, WERKSTATT, FIRMA = "privat", "werkstatt", "firma"
    TYPEN = [(PRIVAT, "Privatkunde"), (WERKSTATT, "Werkstatt"), (FIRMA, "Firma")]

    kundennummer = models.CharField("Kundennummer", max_length=20, unique=True, editable=False)
    typ = models.CharField("Kundentyp", max_length=20, choices=TYPEN, default=PRIVAT)
    shop_rechnung = models.BooleanField("Shop: Kauf auf Rechnung erlaubt", default=False)
    name = models.CharField("Name / Firma", max_length=200)
    zusatz = models.CharField("Ansprechpartner / Zusatz", max_length=200, blank=True)
    strasse = models.CharField("Straße", max_length=200, blank=True)
    plz = models.CharField("PLZ", max_length=10, blank=True)
    ort = models.CharField("Ort", max_length=100, blank=True)
    land = models.CharField("Land", max_length=2, default="DE")
    telefon = models.CharField("Telefon", max_length=50, blank=True)
    mobil = models.CharField("Mobil", max_length=50, blank=True)
    email = models.EmailField("E-Mail", blank=True)
    ust_id = models.CharField("USt-IdNr.", max_length=30, blank=True)
    leitweg_id = models.CharField(
        "Leitweg-ID / Käuferreferenz", max_length=60, blank=True,
        help_text="Für E-Rechnungen. Behörden geben eine Leitweg-ID vor; sonst wird die Kundennummer verwendet.",
    )
    iban = models.CharField("IBAN für Erstattungen", max_length=40, blank=True,
                            help_text="Für Gutschriften/Erstattungen per Überweisung (sonst die IBAN des SEPA-Mandats).")
    erechnung_format = models.CharField(
        "E-Rechnung als", max_length=10, blank=True, choices=[
            ("", "PDF mit eingebetteter E-Rechnung (ZUGFeRD)"),
            ("getrennt", "PDF und XRechnung (XML) als getrennte Dateien"),
            ("xml", "nur XRechnung (XML, ohne PDF)")],
        help_text="Welche Dateien der Kunde beim Versand von Rechnungen und Gutschriften bekommt.",
    )
    kostenstelle = models.CharField(
        "Kostenstelle beim Kunden", max_length=60, blank=True,
        help_text="Steht in der E-Rechnung (Buchungsreferenz des Käufers), wenn der Kunde sie verlangt.",
    )
    erechnung_kaeufer_id = models.CharField(
        "Abweichende Kundennummer (E-Rechnung)", max_length=60, blank=True,
        help_text="Nur wenn der Kunde seine eigene Nummer im Feld „Käuferkennung“ verlangt. Achtung: weicht dann von "
                  "unserer Kundennummer ab – vorher mit dem Steuerberater klären.",
    )
    kundengruppe = models.ForeignKey(
        Kundengruppe, verbose_name="Kundengruppe", null=True, blank=True, on_delete=models.SET_NULL, related_name="kunden",
    )
    rabatt_prozent = models.DecimalField(
        "Rabatt %", max_digits=5, decimal_places=2, default=Decimal("0"),
        help_text="Wird bei neuen Positionen automatisch vorgeschlagen.",
    )
    zahlungsziel_tage = models.PositiveIntegerField(
        "Zahlungsziel (Tage)", null=True, blank=True, help_text="Leer = Standard aus den Firmendaten."
    )
    skonto_prozent = models.DecimalField("Skonto %", max_digits=4, decimal_places=2, default=Decimal("0"),
                                         help_text="z. B. 2 – wird auf Rechnungen mit Frist gedruckt")
    skonto_tage = models.PositiveIntegerField("Skonto-Frist (Tage)", null=True, blank=True)
    kreditlimit = models.DecimalField(
        "Kreditlimit (brutto)", max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Offene Posten + neuer Beleg dürfen das nicht übersteigen (Büro/Chef kann freigeben). Leer = kein Limit.",
    )
    rabatt_ausweisen = models.BooleanField(
        "Rabatt auf Belegen ausweisen", default=True,
        help_text="Aus: Kunde sieht nur den Preis nach Rabatt (ohne Rabatt-Spalte).",
    )
    zahlungsart = models.CharField(
        "Standard-Zahlungsart", max_length=12, choices=ZAHLUNGSARTEN, blank=True,
        help_text="Wird in jedem Beleg vorgeschlagen und kann dort geändert werden. "
                  "Leer = automatisch (Lastschrift bei Mandat, sonst Rechnung).",
    )
    sammelrechnung = models.CharField(
        "Sammelrechnung", max_length=10, blank=True,
        choices=[("", "keine – jede Lieferung einzeln"), ("woche", "wöchentlich"), ("monat", "monatlich")],
        help_text="Lieferscheine sammeln und im Intervall in einer Rechnung abrechnen.",
    )
    notiz = models.TextField("Notiz", blank=True)
    kontaktkanal = models.CharField(
        "Bevorzugter Kontaktkanal", max_length=10, default="keiner",
        choices=[("email", "E-Mail"), ("whatsapp", "WhatsApp"), ("sms", "SMS"), ("keiner", "keiner")],
        help_text="Automatische Nachrichten (Termine, Reifen, Werkstatt) gehen nur mit gültiger Einwilligung raus.",
    )
    aktiv = models.BooleanField("Aktiv", default=True)
    wunschtour = models.ForeignKey("touren.Tour", verbose_name="Liefertour", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="kunden", help_text="Lieferscheine dieses Kunden werden für diese Tour vorgeschlagen.")
    vertreter = models.ForeignKey("Vertreter", verbose_name="Vertreter / Außendienst", null=True, blank=True,
                                  on_delete=models.SET_NULL, related_name="kunden")
    angelegt = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Kunde"
        verbose_name_plural = "Kunden"

    def __str__(self):
        return f"{self.kundennummer} {self.name}"

    def save(self, *args, **kwargs):
        if not self.kundennummer:
            with transaction.atomic():
                self.kundennummer = Nummernkreis.ziehe("kunde", "K")
                super().save(*args, **kwargs)
            return
        super().save(*args, **kwargs)

    @property
    def anschrift(self):
        zeilen = [self.name, self.zusatz, self.strasse, f"{self.plz} {self.ort}".strip()]
        if self.land and self.land != "DE":
            zeilen.append(self.land)
        return "\n".join(z for z in zeilen if z)

    def adresse(self, art):
        """Standard-Liefer- bzw. -Rechnungsadresse (oder None)."""
        return self.adressen.filter(art=art).order_by("-standard", "id").first()

    def einwilligung(self, kanal):
        """Aktuell gültige Einwilligung für den Kanal (oder None)."""
        return self.einwilligungen.filter(kanal=kanal, widerrufen_am__isnull=True).first()

    def darf_kontaktieren(self, kanal):
        return self.einwilligung(kanal) is not None

    def einwilligung_erteilen(self, kanal, quelle, benutzer=None, hinweis=""):
        if self.einwilligung(kanal):
            return self.einwilligung(kanal)
        return Einwilligung.objects.create(kunde=self, kanal=kanal, quelle=quelle, erfasst_von=benutzer, hinweis=hinweis)

    def einwilligung_widerrufen(self, kanal, quelle):
        """Widerruf (DSGVO Art. 7 Abs. 3). Gibt die Anzahl widerrufener Einwilligungen zurück."""
        from django.utils import timezone

        n = self.einwilligungen.filter(kanal=kanal, widerrufen_am__isnull=True).update(
            widerrufen_am=timezone.now(), widerruf_quelle=quelle)
        if self.kontaktkanal == kanal:
            self.kontaktkanal = "keiner"
            self.save(update_fields=["kontaktkanal"])
        return n


class Einwilligung(models.Model):
    """Einwilligung in Nachrichten je Kanal (DSGVO). Widerruf jederzeit; der Nachweis bleibt erhalten."""

    KANAELE = [("email", "E-Mail"), ("whatsapp", "WhatsApp"), ("sms", "SMS")]
    QUELLEN = [("theke", "An der Theke / telefonisch"), ("online", "Online-Terminbuchung"), ("portal", "Werkstattportal"),
               ("link", "Abmeldelink"), ("intern", "Intern"), ("unterschrift", "Mit Unterschrift")]

    kunde = models.ForeignKey(Kunde, on_delete=models.CASCADE, related_name="einwilligungen")
    kanal = models.CharField("Kanal", max_length=10, choices=KANAELE)
    erteilt_am = models.DateTimeField("Erteilt am", auto_now_add=True)
    quelle = models.CharField("Erteilt über", max_length=12, choices=QUELLEN, default="theke")
    hinweis = models.CharField("Hinweis", max_length=200, blank=True)
    erfasst_von = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    widerrufen_am = models.DateTimeField("Widerrufen am", null=True, blank=True)
    widerruf_quelle = models.CharField("Widerrufen über", max_length=12, choices=QUELLEN, blank=True)

    class Meta:
        ordering = ["-erteilt_am"]
        verbose_name = "Einwilligung"
        verbose_name_plural = "Einwilligungen"

    def __str__(self):
        return f"{self.kunde.name}: {self.get_kanal_display()}"


class Fahrzeug(models.Model):
    """Fahrzeug eines Kunden (Grundlage für die Teilesuche ab Etappe 3)."""

    kunde = models.ForeignKey(Kunde, null=True, blank=True, on_delete=models.CASCADE, related_name="fahrzeuge")
    kennzeichen = models.CharField("Kennzeichen", max_length=15, blank=True, db_index=True)
    fin = models.CharField("FIN (Fahrgestellnummer)", max_length=17, blank=True, db_index=True)
    hsn = models.CharField("HSN (Feld 2.1)", max_length=4, blank=True)
    tsn = models.CharField("TSN (Feld 2.2)", max_length=10, blank=True)
    hersteller = models.CharField("Hersteller (D.1)", max_length=80, blank=True)
    modell = models.CharField("Typ / Handelsbezeichnung (D.2/D.3)", max_length=120, blank=True)
    erstzulassung = models.DateField("Erstzulassung (B)", null=True, blank=True)
    leistung_kw = models.PositiveIntegerField("Leistung kW (P.2)", null=True, blank=True)
    hubraum_ccm = models.PositiveIntegerField("Hubraum cm³ (P.1)", null=True, blank=True)
    kraftstoff = models.CharField("Kraftstoff (P.3)", max_length=40, blank=True)
    motorcode = models.CharField("Motorkennbuchstaben", max_length=20, blank=True, help_text="z. B. CLHA – entscheidet oft über das richtige Teil")
    getriebecode = models.CharField("Getriebecode", max_length=20, blank=True, help_text="z. B. PQK (Schaltung) oder NVL (DSG)")
    km_stand = models.PositiveIntegerField("Kilometerstand", null=True, blank=True)
    km_datum = models.DateField("km-Stand vom", null=True, blank=True)
    hu_faellig = models.DateField("HU/AU fällig (TÜV)", null=True, blank=True, help_text="Monat der nächsten Hauptuntersuchung")
    notiz = models.CharField("Notiz", max_length=300, blank=True)
    tecdoc_fahrzeug_id = models.CharField("TecDoc-Fahrzeug-ID", max_length=30, blank=True)
    angelegt = models.DateTimeField(auto_now_add=True)

    def beleg_text(self):
        """'B-AB 123 · VW Golf VII · FIN WVW… · 123.456 km' – wird beim Abschluss in den Beleg geschrieben."""
        teile = [self.kennzeichen, f"{self.hersteller} {self.modell}".strip()]
        if self.fin:
            teile.append(f"FIN {self.fin}")
        if self.km_stand is not None:
            teile.append(f"{self.km_stand:,} km".replace(",", "."))
        return " · ".join(t for t in teile if t)[:300]

    @property
    def hu_ueberfaellig(self):
        """HU gilt bis Ende des eingetragenen Monats."""
        from django.utils import timezone

        if not self.hu_faellig:
            return False
        heute = timezone.localdate()
        return (self.hu_faellig.year, self.hu_faellig.month) < (heute.year, heute.month)

    class Meta:
        ordering = ["kennzeichen", "pk"]
        verbose_name = "Fahrzeug"
        verbose_name_plural = "Fahrzeuge"

    def __str__(self):
        teile = [self.kennzeichen, self.hersteller, self.modell]
        return " ".join(t for t in teile if t) or f"Fahrzeug {self.pk}"


class Adresse(models.Model):
    """Abweichende Liefer- oder Rechnungsadresse eines Kunden (z. B. Filiale, Zentrale, Baustelle)."""
    LIEFER, RECHNUNG = "liefer", "rechnung"
    ARTEN = [(LIEFER, "Lieferadresse"), (RECHNUNG, "Rechnungsadresse")]

    kunde = models.ForeignKey(Kunde, on_delete=models.CASCADE, related_name="adressen")
    art = models.CharField("Art", max_length=10, choices=ARTEN, default=LIEFER)
    name = models.CharField("Name / Firma", max_length=200)
    zusatz = models.CharField("Zusatz / z. Hd.", max_length=200, blank=True)
    strasse = models.CharField("Straße", max_length=200)
    plz = models.CharField("PLZ", max_length=10)
    ort = models.CharField("Ort", max_length=100)
    land = models.CharField("Land", max_length=2, default="DE")
    standard = models.BooleanField("Standard", default=False,
                                   help_text="Rechnungsadresse: wird automatisch verwendet. Lieferadresse: vorgeschlagen.")

    class Meta:
        ordering = ["art", "-standard", "name"]
        verbose_name = "Adresse"
        verbose_name_plural = "Adressen"

    def __str__(self):
        return f"{self.name}, {self.strasse}, {self.plz} {self.ort}"

    @property
    def text(self):
        zeilen = [self.name, self.zusatz, self.strasse, f"{self.plz} {self.ort}".strip()]
        if self.land and self.land != "DE":
            zeilen.append(self.land)
        return "\n".join(z for z in zeilen if z)



class Vertreter(models.Model):
    """Außendienst: betreut Kunden und bekommt Provision auf deren Umsatz oder Rohertrag."""
    UMSATZ, ROHERTRAG = "umsatz", "rohertrag"
    BASEN = [(UMSATZ, "Umsatz netto"), (ROHERTRAG, "Rohertrag")]

    name = models.CharField("Name", max_length=120, unique=True)
    benutzer = models.ForeignKey("auth.User", verbose_name="Benutzerkonto", null=True, blank=True,
                                 on_delete=models.SET_NULL, related_name="+")
    provision_prozent = models.DecimalField("Provision %", max_digits=5, decimal_places=2, default=Decimal("0"))
    basis = models.CharField("Provision auf", max_length=10, choices=BASEN, default=UMSATZ)
    aktiv = models.BooleanField("Aktiv", default=True)
    notiz = models.CharField("Notiz", max_length=200, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Vertreter"
        verbose_name_plural = "Vertreter"

    def __str__(self):
        return self.name


class Bonusstaffel(models.Model):
    """Jahresbonus nach Umsatzstaffel – für eine Kundengruppe oder einen einzelnen Kunden (geht vor)."""
    kundengruppe = models.ForeignKey(Kundengruppe, null=True, blank=True, on_delete=models.CASCADE, related_name="bonusstaffeln")
    kunde = models.ForeignKey(Kunde, null=True, blank=True, on_delete=models.CASCADE, related_name="bonusstaffeln")
    ab_umsatz = models.DecimalField("ab Jahresumsatz netto", max_digits=12, decimal_places=2)
    prozent = models.DecimalField("Bonus %", max_digits=5, decimal_places=2)

    class Meta:
        ordering = ["kundengruppe__name", "kunde__name", "ab_umsatz"]
        verbose_name = "Bonusstaffel"
        verbose_name_plural = "Bonusstaffeln"

    def __str__(self):
        return f"{self.kunde or self.kundengruppe}: ab {self.ab_umsatz} € → {self.prozent} %"
