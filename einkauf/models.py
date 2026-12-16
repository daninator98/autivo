import re
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum

NULL = Decimal("0")


class Lieferant(models.Model):
    """Lieferanten-Register: jeder Großhändler mit der besten Anbindungsart, die er anbietet."""

    # Anbindungsarten, von der besten zur einfachsten (siehe Gesamtkonzept)
    TECCOM, API, WEBSHOP, EMAIL, MANUELL = "teccom", "api", "webshop", "email", "manuell"
    ANBINDUNGEN = [
        (TECCOM, "TecCom (TecAlliance)"),
        (API, "Eigene Händler-API"),
        (WEBSHOP, "Webshop (Bestellung dort, hier erfassen)"),
        (EMAIL, "E-Mail mit Bestellliste (CSV + Text)"),
        (MANUELL, "Telefon / Fax / Ausdruck"),
    ]
    NICHT_ANGEFRAGT, ANGEFRAGT, TESTZUGANG, LIVE = "nicht_angefragt", "angefragt", "testzugang", "live"
    STATUS = [(NICHT_ANGEFRAGT, "Nicht angefragt"), (ANGEFRAGT, "Angefragt"), (TESTZUGANG, "Testzugang"), (LIVE, "Live")]
    GROSSHAENDLER, KOOPERATION, HERSTELLER, SONSTIGE = "grosshaendler", "kooperation", "hersteller", "sonstige"
    TYPEN = [(GROSSHAENDLER, "Großhändler"), (KOOPERATION, "Kooperation"), (HERSTELLER, "Hersteller"), (SONSTIGE, "Sonstige")]

    name = models.CharField("Name", max_length=200, unique=True)
    typ = models.CharField("Typ", max_length=20, choices=TYPEN, default=GROSSHAENDLER)
    lieferantennummer = models.CharField("Lieferanten-Nr.", max_length=20, blank=True,
                                         help_text="Eigene Nummer für diesen Lieferanten (z. B. für die Buchhaltung)")
    strasse = models.CharField("Straße", max_length=200, blank=True)
    plz = models.CharField("PLZ", max_length=10, blank=True)
    ort = models.CharField("Ort", max_length=100, blank=True)
    kundennummer = models.CharField("Unsere Kundennummer dort", max_length=50, blank=True)
    ust_id = models.CharField("USt-IdNr. des Lieferanten", max_length=30, blank=True,
                              help_text="Damit werden Eingangsrechnungen automatisch zugeordnet.")
    iban = models.CharField("IBAN", max_length=40, blank=True, help_text="Für Überweisungen (sonst IBAN aus der E-Rechnung)")
    bic = models.CharField("BIC", max_length=11, blank=True)
    ansprechpartner = models.CharField("Ansprechpartner", max_length=200, blank=True)
    telefon = models.CharField("Telefon", max_length=50, blank=True)
    email_bestellung = models.EmailField("E-Mail für Bestellungen", blank=True)
    webshop_url = models.URLField("Webshop", blank=True)
    anbindung = models.CharField("Anbindungsart", max_length=20, choices=ANBINDUNGEN, default=EMAIL)
    status = models.CharField("Status Schnittstelle", max_length=20, choices=STATUS, default=NICHT_ANGEFRAGT)
    lieferzeit_tage = models.PositiveIntegerField("Übliche Lieferzeit (Tage)", default=1,
                                                  help_text="0 = gleicher Tag (Tourenlieferung)")
    mindestbestellwert = models.DecimalField("Mindestbestellwert netto", max_digits=10, decimal_places=2, default=NULL)
    versandkosten = models.DecimalField("Versandkosten netto je Bestellung", max_digits=8, decimal_places=2, default=NULL)
    versandfrei_ab = models.DecimalField("Versandfrei ab (netto)", max_digits=10, decimal_places=2, null=True, blank=True)
    prioritaet = models.PositiveSmallIntegerField("Priorität", default=5, help_text="1 = Hauptlieferant, bei gleichem Preis bevorzugt")
    bezugskosten_prozent = models.DecimalField("Bezugskosten % (Fracht/Zoll)", max_digits=5, decimal_places=2, default=NULL,
                                               help_text="Wird auf den EK geschlagen, wenn der EK von diesem Lieferanten übernommen wird.")
    teuerung_prozent = models.DecimalField("Teuerungszuschlag % auf VK", max_digits=5, decimal_places=2, default=NULL,
                                           help_text="Zusätzlicher Aufschlag im VK-Vorschlag für Ware dieses Lieferanten.")
    hauptlieferant_fuer = models.CharField(
        "Hauptlieferant für Marken", max_length=300, blank=True,
        help_text="Kommagetrennt, z. B. „Bosch, ATE“ – bei diesen Marken wird der Lieferant im Bestellvorschlag bevorzugt.")
    preisliste_rabatt_prozent = models.DecimalField(
        "Rabatt % auf Preislisten", max_digits=5, decimal_places=2, default=NULL,
        help_text="Für Listenpreis-Dateien (z. B. Datanorm): EK = Listenpreis − Rabatt. 0 = Preise sind schon Netto-EK.")
    importprofil = models.JSONField("Importprofil", default=dict, blank=True, editable=False)
    notiz = models.TextField("Notiz", blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        ordering = ["prioritaet", "name"]
        verbose_name = "Lieferant"
        verbose_name_plural = "Lieferanten"

    def __str__(self):
        return self.name

    @property
    def marken(self):
        from artikel.marken import marke_normal, schluessel

        return {schluessel(marke_normal(m)) for m in self.hauptlieferant_fuer.split(",") if m.strip()}


class Lieferantenartikel(models.Model):
    """Ein Angebot eines Lieferanten (aus Preisliste oder Schnittstelle)."""

    lieferant = models.ForeignKey(Lieferant, on_delete=models.CASCADE, related_name="artikel")
    artikel = models.ForeignKey("artikel.Artikel", null=True, blank=True, on_delete=models.SET_NULL, related_name="bezugsquellen")
    lieferanten_artnr = models.CharField("Artikelnr. des Lieferanten", max_length=60)
    bezeichnung = models.CharField("Bezeichnung", max_length=300)
    hersteller = models.CharField("Hersteller", max_length=100, blank=True)
    herstellernummer = models.CharField("Herstellernummer", max_length=100, blank=True)
    hnr_norm = models.CharField(max_length=100, blank=True, db_index=True, editable=False)
    ean = models.CharField("EAN", max_length=20, blank=True, db_index=True)
    ek_netto = models.DecimalField("EK netto", max_digits=10, decimal_places=2)
    verfuegbar = models.DecimalField("Verfügbar", max_digits=10, decimal_places=2, null=True, blank=True,
                                     help_text="Leer = unbekannt")
    lieferzeit_tage = models.PositiveIntegerField("Lieferzeit (Tage)", null=True, blank=True)
    gueltig_bis = models.DateField("Preis gültig bis", null=True, blank=True)
    bild_url = models.URLField("Bild-Link", max_length=500, blank=True)
    vergleichsnummern = models.CharField("OE-/Vergleichsnummern", max_length=1000, blank=True,
                                         help_text="aus der Preisliste, z. B. 'VW 1K0615301AA, ATE 24.0125-0123'")
    vergleich_norm = models.CharField(max_length=1000, blank=True, editable=False)
    stand = models.DateTimeField("Stand", auto_now=True)

    class Meta:
        unique_together = [("lieferant", "lieferanten_artnr")]
        ordering = ["ek_netto"]
        verbose_name = "Lieferantenartikel"
        verbose_name_plural = "Lieferantenartikel"

    def __str__(self):
        return f"{self.lieferant}: {self.lieferanten_artnr} {self.bezeichnung}"

    def save(self, *args, **kwargs):
        from artikel.marken import marke_normal

        self.hersteller = marke_normal(self.hersteller)[:100]
        self.hnr_norm = re.sub(r"[^0-9A-Z]", "", (self.herstellernummer or "").upper())
        from artikel.models import nummer_norm, nummern_aus_text

        normen = [nummer_norm(n) for _, n in nummern_aus_text(self.vergleichsnummern)]
        # |A|B| – so findet „enthält |A|“ genau eine ganze Nummer
        self.vergleich_norm = ("|" + "|".join(n for n in normen if n) + "|")[:1000] if any(normen) else ""
        super().save(*args, **kwargs)

    @property
    def tage(self):
        return self.lieferzeit_tage if self.lieferzeit_tage is not None else self.lieferant.lieferzeit_tage


class Bestellung(models.Model):
    ENTWURF, BESTELLT, TEILGELIEFERT, GELIEFERT, STORNIERT = "entwurf", "bestellt", "teilgeliefert", "geliefert", "storniert"
    STATUS = [(ENTWURF, "Entwurf"), (BESTELLT, "Bestellt"), (TEILGELIEFERT, "Teilweise geliefert"),
              (GELIEFERT, "Geliefert"), (STORNIERT, "Storniert")]

    lieferant = models.ForeignKey(Lieferant, on_delete=models.PROTECT, related_name="bestellungen")
    nummer = models.CharField("Bestellnummer", max_length=30, blank=True, db_index=True)
    status = models.CharField("Status", max_length=20, choices=STATUS, default=ENTWURF)
    bemerkung = models.TextField("Bemerkung an den Lieferanten", blank=True)
    versandweg = models.CharField("Versandweg", max_length=20, blank=True)
    erstellt_am = models.DateTimeField(auto_now_add=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    bestellt_am = models.DateTimeField(null=True, blank=True)
    bestellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    strecke = models.BooleanField("Streckengeschäft", default=False,
                                  help_text="Lieferant liefert direkt an den Kunden; die Ware kommt nicht ins eigene Lager.")
    lieferanschrift = models.TextField("Lieferanschrift (Strecke)", blank=True)

    class Meta:
        ordering = ["-erstellt_am"]
        verbose_name = "Bestellung"
        verbose_name_plural = "Bestellungen"

    def __str__(self):
        return f"Bestellung {self.nummer or '(Entwurf)'} bei {self.lieferant}"

    @property
    def summe_netto(self):
        return sum((p.gesamt_netto for p in self.positionen.all()), NULL)

    @property
    def ist_entwurf(self):
        return self.status == self.ENTWURF

    def status_aktualisieren(self):
        if self.status in (self.ENTWURF, self.STORNIERT):
            return
        pos = list(self.positionen.all())
        if pos and all(p.geliefert >= p.menge for p in pos):
            self.status = self.GELIEFERT
        elif any(p.geliefert > 0 for p in pos):
            self.status = self.TEILGELIEFERT
        else:
            self.status = self.BESTELLT
        self.save(update_fields=["status"])


class Bestellposition(models.Model):
    bestellung = models.ForeignKey(Bestellung, on_delete=models.CASCADE, related_name="positionen")
    artikel = models.ForeignKey("artikel.Artikel", null=True, blank=True, on_delete=models.PROTECT, related_name="bestellpositionen")
    lieferanten_artnr = models.CharField("Lief.-Art.-Nr.", max_length=60, blank=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=300)
    menge = models.DecimalField("Menge", max_digits=10, decimal_places=2)
    ek_netto = models.DecimalField("EK netto", max_digits=10, decimal_places=2, default=NULL)
    geliefert = models.DecimalField("Geliefert", max_digits=10, decimal_places=2, default=NULL)
    kundenbeleg = models.ForeignKey("belege.Beleg", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="bestellpositionen", help_text="Für diesen Kundenauftrag bestellt")
    werkstattauftrag = models.ForeignKey("werkstatt.Auftrag", null=True, blank=True, on_delete=models.SET_NULL,
                                         related_name="bestellpositionen", help_text="Für diesen Werkstattauftrag bestellt")

    class Meta:
        ordering = ["id"]
        verbose_name = "Bestellposition"
        verbose_name_plural = "Bestellpositionen"

    def __str__(self):
        return f"{self.menge} × {self.bezeichnung}"

    @property
    def gesamt_netto(self):
        return (self.menge * self.ek_netto).quantize(Decimal("0.01"))

    @property
    def offen(self):
        return max(self.menge - self.geliefert, NULL)


def bestellt_offen(artikel):
    """Bereits bestellte, noch nicht gelieferte Menge eines Artikels."""
    werte = Bestellposition.objects.filter(
        artikel=artikel, bestellung__status__in=[Bestellung.ENTWURF, Bestellung.BESTELLT, Bestellung.TEILGELIEFERT],
        bestellung__strecke=False,  # Strecke geht direkt zum Kunden, nicht ins Lager
    ).aggregate(m=Sum("menge"), g=Sum("geliefert"))
    return (werte["m"] or NULL) - (werte["g"] or NULL)


class Wareneingang(models.Model):
    bestellung = models.ForeignKey(Bestellung, on_delete=models.PROTECT, related_name="wareneingaenge")
    zeit = models.DateTimeField(auto_now_add=True)
    lieferschein_nr = models.CharField("Lieferschein-Nr. des Lieferanten", max_length=60, blank=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-zeit"]
        verbose_name = "Wareneingang"
        verbose_name_plural = "Wareneingänge"

    def __str__(self):
        return f"Wareneingang {self.zeit:%d.%m.%Y} zu {self.bestellung}"

    @property
    def wert(self):
        return sum((p.wert for p in self.positionen.all()), NULL)


class WareneingangPosition(models.Model):
    """Was bei einem Wareneingang angekommen ist (Grundlage der Wareneingangsliste)."""
    wareneingang = models.ForeignKey(Wareneingang, on_delete=models.CASCADE, related_name="positionen")
    bestellposition = models.ForeignKey(Bestellposition, on_delete=models.PROTECT, related_name="eingaenge")
    artikel = models.ForeignKey("artikel.Artikel", null=True, on_delete=models.PROTECT, related_name="+")
    menge = models.DecimalField(max_digits=10, decimal_places=2)
    ek_netto = models.DecimalField(max_digits=10, decimal_places=2, default=NULL)

    class Meta:
        ordering = ["pk"]

    @property
    def wert(self):
        return (self.menge * self.ek_netto).quantize(Decimal("0.01"))


class Eingangsrechnung(models.Model):
    """Rechnung eines Lieferanten. Die Originaldatei wird unverändert aufbewahrt (GoBD)."""

    XRECHNUNG, ZUGFERD, KI, MANUELL = "xrechnung", "zugferd", "ki", "manuell"
    QUELLEN = [(XRECHNUNG, "E-Rechnung XRechnung"), (ZUGFERD, "E-Rechnung ZUGFeRD/Factur-X"),
               (KI, "PDF/Foto, von KI ausgelesen"), (MANUELL, "Manuell erfasst")]
    OFFEN, GEPRUEFT, BEZAHLT = "offen", "geprueft", "bezahlt"
    STATUS = [(OFFEN, "Zu prüfen"), (GEPRUEFT, "Geprüft, zur Zahlung frei"), (BEZAHLT, "Bezahlt")]

    lieferant = models.ForeignKey(Lieferant, null=True, blank=True, on_delete=models.PROTECT, related_name="rechnungen")
    lieferant_name = models.CharField("Lieferant laut Rechnung", max_length=200, blank=True)
    lieferant_ust_id = models.CharField(max_length=30, blank=True)
    rechnungsnummer = models.CharField("Rechnungsnummer", max_length=60, blank=True)
    datum = models.DateField("Rechnungsdatum", null=True, blank=True)
    faellig_am = models.DateField("Fällig am", null=True, blank=True)
    bestellnummer = models.CharField("Bestellnummer laut Rechnung", max_length=60, blank=True)
    netto = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    steuer = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    brutto = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    iban = models.CharField(max_length=40, blank=True)
    gutschrift = models.BooleanField(default=False)
    positionen = models.JSONField(default=list, blank=True)
    quelle = models.CharField(max_length=20, choices=QUELLEN)
    format = models.CharField(max_length=60, blank=True)
    datei = models.FileField(upload_to="eingangsrechnungen/%Y/%m/")
    dateiname = models.CharField(max_length=200, blank=True)
    bestellung = models.ForeignKey(Bestellung, null=True, blank=True, on_delete=models.SET_NULL, related_name="rechnungen")
    hinweise = models.JSONField("Prüfhinweise", default=list, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default=OFFEN)
    erfasst_am = models.DateTimeField(auto_now_add=True)
    erfasst_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    geprueft_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-erfasst_am"]
        verbose_name = "Eingangsrechnung"
        verbose_name_plural = "Eingangsrechnungen"

    def __str__(self):
        return f"Rechnung {self.rechnungsnummer or '?'} von {self.lieferant or self.lieferant_name or '?'}"


class Benachrichtigung(models.Model):
    """Ware für einen Kundenauftrag ist eingetroffen -> Kunde informieren."""

    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.CASCADE)
    beleg = models.ForeignKey("belege.Beleg", on_delete=models.CASCADE)
    text = models.CharField(max_length=500)
    erstellt = models.DateTimeField(auto_now_add=True)
    erledigt_am = models.DateTimeField(null=True, blank=True)
    erledigt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-erstellt"]
        verbose_name = "Kundenbenachrichtigung"
        verbose_name_plural = "Kundenbenachrichtigungen"

    def __str__(self):
        return self.text

    def save(self, *args, **kwargs):
        neu = self._state.adding
        super().save(*args, **kwargs)
        if neu:  # „Teil eingetroffen“ als Push an die Theke (nur wenn Push eingerichtet ist)
            from kern import push
            from kern.rollen import THEKE

            push.an_rollen([THEKE], "Ware für Kunden eingetroffen", self.text, "/einkauf/benachrichtigungen/")


class Ablage(models.Model):
    """Geparkter Bestellvorschlag – wird später (z. B. am Monatsende oder ab Mindestbestellwert) bestellt."""
    name = models.CharField("Name", max_length=100)
    erstellt_am = models.DateTimeField(auto_now_add=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-erstellt_am"]
        verbose_name = "Bestellablage"
        verbose_name_plural = "Bestellablagen"

    def __str__(self):
        return self.name


class AblagePosition(models.Model):
    ablage = models.ForeignKey(Ablage, on_delete=models.CASCADE, related_name="positionen")
    artikel = models.ForeignKey("artikel.Artikel", on_delete=models.CASCADE, related_name="+")
    menge = models.DecimalField("Menge", max_digits=10, decimal_places=2)
    angebot = models.ForeignKey(Lieferantenartikel, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["pk"]


def geparkt():
    """{artikel_id: geparkte Menge} über alle Ablagen."""
    return {z["artikel_id"]: z["m"] for z in AblagePosition.objects.values("artikel_id").annotate(m=Sum("menge"))}



# --- Reklamationen und Lieferanten-Retouren (E3d) ---------------------------------------------

class Reklamation(models.Model):
    """Reklamation eines Kunden (oder eigene Feststellung) – mit Zeitleiste, Fotos und Weg zum Lieferanten."""
    DEFEKT, FALSCH, TRANSPORT, GARANTIE, SONSTIGES = "defekt", "falsch", "transport", "garantie", "sonstiges"
    ARTEN = [(DEFEKT, "Defekt"), (FALSCH, "Falsch geliefert"), (TRANSPORT, "Transportschaden"), (GARANTIE, "Garantie/Gewährleistung"),
             (SONSTIGES, "Sonstiges")]
    OFFEN, BEIM_LIEFERANTEN, ERSETZT, GUTGESCHRIEBEN, ABGELEHNT, ERLEDIGT = (
        "offen", "lieferant", "ersetzt", "gutgeschrieben", "abgelehnt", "erledigt")
    STATUS = [(OFFEN, "Offen"), (BEIM_LIEFERANTEN, "Beim Lieferanten"), (ERSETZT, "Ersetzt"),
              (GUTGESCHRIEBEN, "Gutgeschrieben"), (ABGELEHNT, "Abgelehnt"), (ERLEDIGT, "Erledigt")]
    OFFENE = (OFFEN, BEIM_LIEFERANTEN)

    nummer = models.CharField("Nummer", max_length=20, blank=True, db_index=True)
    art = models.CharField("Art", max_length=20, choices=ARTEN, default=DEFEKT)
    status = models.CharField("Status", max_length=20, choices=STATUS, default=OFFEN)
    artikel = models.ForeignKey("artikel.Artikel", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    bezeichnung = models.CharField("Teil", max_length=300)
    menge = models.DecimalField("Menge", max_digits=10, decimal_places=2, default=Decimal("1"))
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    kundenbeleg = models.ForeignKey("belege.Beleg", null=True, blank=True, on_delete=models.SET_NULL, related_name="reklamationen")
    lieferant = models.ForeignKey(Lieferant, null=True, blank=True, on_delete=models.SET_NULL, related_name="reklamationen")
    beschreibung = models.TextField("Fehlerbeschreibung", blank=True)
    kunden_gutschrift = models.ForeignKey("belege.Beleg", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField(auto_now_add=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    erledigt_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-erstellt_am"]
        verbose_name = "Reklamation"
        verbose_name_plural = "Reklamationen"

    def __str__(self):
        return f"Reklamation {self.nummer}"

    @property
    def ist_offen(self):
        return self.status in self.OFFENE


class ReklamationEreignis(models.Model):
    """Zeitleiste einer Reklamation – wird nur ergänzt, nie geändert."""
    reklamation = models.ForeignKey(Reklamation, on_delete=models.CASCADE, related_name="ereignisse")
    zeit = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    text = models.TextField()
    status = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["zeit", "pk"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Einträge der Zeitleiste sind unveränderbar.")
        super().save(*args, **kwargs)


class ReklamationFoto(models.Model):
    reklamation = models.ForeignKey(Reklamation, on_delete=models.CASCADE, related_name="fotos")
    datei = models.FileField(upload_to="reklamationen/%Y/%m/")
    hochgeladen_am = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]


class Retoure(models.Model):
    """Rücksendung an einen Lieferanten. Nummer (RT…) und Lagerabgang beim Versenden."""
    ENTWURF, VERSENDET, GUTGESCHRIEBEN, ABGELEHNT = "entwurf", "versendet", "gutgeschrieben", "abgelehnt"
    STATUS = [(ENTWURF, "Entwurf"), (VERSENDET, "Versendet"), (GUTGESCHRIEBEN, "Gutgeschrieben"), (ABGELEHNT, "Abgelehnt")]

    lieferant = models.ForeignKey(Lieferant, on_delete=models.PROTECT, related_name="retouren")
    nummer = models.CharField("Nummer", max_length=20, blank=True, db_index=True)
    status = models.CharField("Status", max_length=20, choices=STATUS, default=ENTWURF)
    grund = models.TextField("Grund / Hinweis an den Lieferanten", blank=True)
    lager_gebucht = models.BooleanField(default=False)
    erstellt_am = models.DateTimeField(auto_now_add=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    versendet_am = models.DateTimeField(null=True, blank=True)
    erledigt_am = models.DateTimeField(null=True, blank=True)
    gutschrift_betrag = models.DecimalField("Gutschrift netto", max_digits=10, decimal_places=2, null=True, blank=True)
    notiz = models.TextField("Notiz", blank=True)

    class Meta:
        ordering = ["-erstellt_am"]
        verbose_name = "Lieferanten-Retoure"
        verbose_name_plural = "Lieferanten-Retouren"

    def __str__(self):
        return f"Retoure {self.nummer or '(Entwurf)'} an {self.lieferant}"

    @property
    def summe_netto(self):
        return sum((p.gesamt_netto for p in self.positionen.all()), NULL)


class RetourePosition(models.Model):
    retoure = models.ForeignKey(Retoure, on_delete=models.CASCADE, related_name="positionen")
    artikel = models.ForeignKey("artikel.Artikel", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    lieferanten_artnr = models.CharField("Lief.-Art.-Nr.", max_length=60, blank=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=300)
    menge = models.DecimalField("Menge", max_digits=10, decimal_places=2)
    ek_netto = models.DecimalField("EK netto", max_digits=10, decimal_places=2, default=NULL)
    reklamation = models.ForeignKey(Reklamation, null=True, blank=True, on_delete=models.SET_NULL, related_name="retourepositionen")

    class Meta:
        ordering = ["pk"]

    @property
    def gesamt_netto(self):
        return (self.menge * self.ek_netto).quantize(Decimal("0.01"))


class AutoBestellung(models.Model):
    """Protokoll der automatischen Nachbestellung bei Bestand 0 – zugleich die Liste „Lieferant fehlt“."""

    VORBEREITET, BESTELLT, LIEFERANT_FEHLT, FEHLER, ERLEDIGT = "vorbereitet", "bestellt", "lieferant_fehlt", "fehler", "erledigt"
    STATUS = [(VORBEREITET, "In Sammelbestellung gelegt"), (BESTELLT, "An Lieferanten gesendet"),
              (LIEFERANT_FEHLT, "Lieferant fehlt"), (FEHLER, "Versand fehlgeschlagen"), (ERLEDIGT, "Erledigt")]

    artikel = models.ForeignKey("artikel.Artikel", on_delete=models.CASCADE, related_name="+")
    zeit = models.DateTimeField(auto_now_add=True, db_index=True)
    menge = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS)
    bestellposition = models.ForeignKey(Bestellposition, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    anlass = models.CharField(max_length=200, blank=True)
    meldung = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-zeit"]
        verbose_name = "Automatische Bestellung"
        verbose_name_plural = "Automatische Bestellungen"

    def __str__(self):
        return f"{self.artikel} – {self.get_status_display()}"


class Annahme(models.Model):
    """Wareneingang nach der Zwei-Knopf-Methode: Lieferschein erfassen, Artikel scannen, Ziel bestätigen, abschließen."""

    OFFEN, ABGESCHLOSSEN = "offen", "abgeschlossen"
    lieferant = models.ForeignKey(Lieferant, null=True, blank=True, on_delete=models.PROTECT, related_name="annahmen")
    lieferschein_nr = models.CharField("Lieferschein-Nr.", max_length=60, blank=True)
    lieferschein_datum = models.DateField("Lieferscheindatum", null=True, blank=True)
    foto = models.FileField("Foto des Lieferscheins", upload_to="lieferscheine/%Y/%m/", blank=True)
    soll = models.JSONField("Positionen laut Lieferschein", default=list, blank=True)
    status = models.CharField(max_length=15, default=OFFEN, choices=[(OFFEN, "In Arbeit"), (ABGESCHLOSSEN, "Abgeschlossen")])
    erstellt = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    abgeschlossen_am = models.DateTimeField(null=True, blank=True)
    ergebnis = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-erstellt"]
        verbose_name = "Wareneingang (Zwei-Knopf)"
        verbose_name_plural = "Wareneingänge (Zwei-Knopf)"

    def __str__(self):
        return f"Wareneingang {self.lieferant or 'ohne Lieferant'} LS {self.lieferschein_nr or '–'}"


class AnnahmeZeile(models.Model):
    KUNDE, WERKSTATT, LADEN, LAGER = "kunde", "werkstatt", "laden", "lager"
    ZIELE = [(KUNDE, "Kunde"), (WERKSTATT, "Werkstatt"), (LADEN, "Laden"), (LAGER, "Lager")]

    annahme = models.ForeignKey(Annahme, on_delete=models.CASCADE, related_name="zeilen")
    artikel = models.ForeignKey("artikel.Artikel", on_delete=models.PROTECT, related_name="+")
    eingabe = models.CharField(max_length=60, blank=True)
    menge = models.DecimalField(max_digits=10, decimal_places=2)
    ziel = models.CharField(max_length=10, choices=ZIELE)
    vorschlag = models.CharField(max_length=10, choices=ZIELE, blank=True)
    kundenbeleg = models.ForeignKey("belege.Beleg", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    werkstattauftrag = models.ForeignKey("werkstatt.Auftrag", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    lagerplatz = models.ForeignKey("lager.Lagerplatz", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    bestaetigt = models.BooleanField(default=False)
    zeit = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]


class Codezuordnung(models.Model):
    """Unbekannter Barcode/EAN, der beim Wareneingang einem Artikel zugeordnet wurde."""

    code = models.CharField(max_length=60, unique=True)
    artikel = models.ForeignKey("artikel.Artikel", on_delete=models.CASCADE, related_name="codezuordnungen")
    angelegt = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.code} → {self.artikel}"


class ZielVorliebe(models.Model):
    """Wie oft ein Artikel im Wareneingang von Hand auf Laden bzw. Lager gestellt wurde (Autivo lernt daraus)."""

    artikel = models.OneToOneField("artikel.Artikel", on_delete=models.CASCADE, related_name="zielvorliebe")
    laden = models.PositiveIntegerField(default=0)
    lager = models.PositiveIntegerField(default=0)


class Lieferantenzugang(models.Model):
    """Zugangsdaten zum Online-Shop/API eines Lieferanten – je Firma, Passwort/Schlüssel verschlüsselt (kern.tresor)."""

    lieferant = models.OneToOneField(Lieferant, on_delete=models.CASCADE, related_name="zugang")
    adapter = models.CharField("Schnittstelle", max_length=30, blank=True,
                               help_text="Welche Online-Abfrage genutzt wird (siehe einkauf/preisabfrage.py)")
    url = models.URLField("Adresse der Schnittstelle", blank=True)
    benutzer = models.CharField("Benutzer/Kundennummer", max_length=100, blank=True)
    geheim = models.TextField(blank=True, editable=False, help_text="verschlüsselt")
    aktiv = models.BooleanField("Online-Abfrage aktiv", default=False)
    geaendert = models.DateTimeField(auto_now=True)
    letzter_fehler = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "Lieferanten-Zugang"

    def geheim_setzen(self, wert):
        from kern.tresor import verschluesseln

        self.geheim = verschluesseln(wert, f"lieferant{self.lieferant_id}") if wert else ""

    def geheim_lesen(self):
        from kern.tresor import entschluesseln

        return entschluesseln(self.geheim, f"lieferant{self.lieferant_id}")

    @property
    def hat_geheim(self):
        return bool(self.geheim)


class Lieferantenvorrang(models.Model):
    """Bevorzugter Lieferant je Hersteller und/oder Kunde (für „bester“ im Bestpreis-Vergleich)."""

    lieferant = models.ForeignKey(Lieferant, on_delete=models.CASCADE, related_name="vorraenge")
    hersteller = models.CharField("Hersteller/Marke", max_length=100, blank=True, help_text="leer = alle")
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.CASCADE, related_name="+",
                              help_text="leer = alle Kunden")
    rang = models.PositiveSmallIntegerField("Rang", default=1, help_text="1 = zuerst")

    class Meta:
        ordering = ["rang", "pk"]
        verbose_name = "Lieferanten-Vorrang"
