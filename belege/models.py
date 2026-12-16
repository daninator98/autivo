from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum

from kunden.models import ZAHLUNGSARTEN

CENT = Decimal("0.01")


def runden(wert):
    return Decimal(wert).quantize(CENT, rounding=ROUND_HALF_UP)


class BelegGesperrt(Exception):
    """Ein abgeschlossener Beleg darf nicht mehr verändert werden (GoBD)."""


class Beleg(models.Model):
    ANGEBOT, AUFTRAG, LIEFERSCHEIN, RECHNUNG, GUTSCHRIFT, KASSENBON = "AN", "AU", "LS", "RE", "GU", "BO"
    TYPEN = [
        (ANGEBOT, "Angebot"),
        (AUFTRAG, "Auftrag"),
        (LIEFERSCHEIN, "Lieferschein"),
        (RECHNUNG, "Rechnung"),
        (GUTSCHRIFT, "Gutschrift"),
        (KASSENBON, "Kassenbon"),
    ]
    # Welche Belegarten aus welcher entstehen dürfen (Belegkette)
    NACHFOLGER = {
        ANGEBOT: [AUFTRAG],
        AUFTRAG: [LIEFERSCHEIN, RECHNUNG],
        LIEFERSCHEIN: [RECHNUNG],
        RECHNUNG: [GUTSCHRIFT],
        GUTSCHRIFT: [],
        KASSENBON: [],  # Storno läuft über die Kasse
    }
    ENTWURF, ABGESCHLOSSEN = "entwurf", "abgeschlossen"
    STATUS = [(ENTWURF, "Entwurf"), (ABGESCHLOSSEN, "Abgeschlossen")]

    typ = models.CharField("Belegart", max_length=2, choices=TYPEN)
    nummer = models.CharField("Belegnummer", max_length=30, blank=True, db_index=True)
    status = models.CharField("Status", max_length=20, choices=STATUS, default=ENTWURF)
    kunde = models.ForeignKey(
        "kunden.Kunde", verbose_name="Kunde", null=True, blank=True, on_delete=models.PROTECT, related_name="belege"
    )
    anschrift = models.TextField("Anschrift", blank=True, help_text="Wird beim Abschluss vom Kunden übernommen.")
    vorgaenger = models.ForeignKey(
        "self", verbose_name="Vorgänger", null=True, blank=True, on_delete=models.PROTECT, related_name="nachfolger"
    )
    datum = models.DateField("Belegdatum", null=True, blank=True)
    leistungsdatum = models.DateField("Liefer-/Leistungsdatum", null=True, blank=True)
    faellig_am = models.DateField("Fällig am", null=True, blank=True)
    bemerkung = models.TextField("Bemerkung", blank=True)
    kommissionier_hinweis = models.CharField(
        "Hinweis zur Kistenkommissionierung", max_length=200, blank=True,
        help_text="z. B. „Bremsscheiben separat“ – steht beim Packen, auf Packschein, Lieferschein und Rechnung.")
    besteller = models.CharField("Besteller", max_length=100, blank=True, help_text="Wer beim Kunden bestellt hat")
    bestellnummer = models.CharField("Bestellnr. des Kunden", max_length=60, blank=True,
                                     help_text="Bestell- oder Auftragsnummer des Kunden (steht auf dem Beleg)")
    gedruckt_am = models.DateTimeField("Zuletzt gedruckt", null=True, blank=True, editable=False)
    INTERN, PORTAL, SHOP = "intern", "portal", "shop"
    quelle = models.CharField("Herkunft", max_length=10, choices=[(INTERN, "Intern"), (PORTAL, "Kundenportal"), (SHOP, "Shop")],
                              default=INTERN)
    fahrzeug = models.ForeignKey(
        "kunden.Fahrzeug", verbose_name="Fahrzeug", null=True, blank=True, on_delete=models.PROTECT, related_name="belege"
    )
    laufkunde = models.CharField("Laufkunde (Name/Telefon)", max_length=200, blank=True,
                                 help_text="Nur ohne Kundenkonto, z. B. für Abholung: „Herr Meier, 0171 …“")
    skonto_prozent = models.DecimalField("Skonto %", max_digits=4, decimal_places=2, default=Decimal("0"))
    skonto_bis = models.DateField("Skonto bis", null=True, blank=True)
    rabatt_ausweisen = models.BooleanField("Rabatt ausweisen", default=True)
    ist_anzahlung = models.BooleanField("Anzahlungsrechnung", default=False)
    fahrzeug_text = models.CharField("Fahrzeug (Stand Abschluss)", max_length=300, blank=True)
    lieferadresse = models.ForeignKey(
        "kunden.Adresse", verbose_name="Lieferadresse", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        limit_choices_to={"art": "liefer"},
    )
    lieferanschrift = models.TextField("Lieferanschrift (Stand Abschluss)", blank=True)
    zahlungsart = models.CharField(
        "Zahlungsart", max_length=12, blank=True,
        choices=[("", "wie beim Kunden hinterlegt")] + ZAHLUNGSARTEN,
        help_text="Leer = Standard des Kunden. Wird beim Abschluss festgeschrieben.",
    )
    ware_zurueck = models.BooleanField(
        "Ware kommt zurück ins Lager", default=True, help_text="Nur bei Gutschriften: Bestand wieder einbuchen."
    )
    summe_netto = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    summe_steuer = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    summe_brutto = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    erstellt_von = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    erstellt_am = models.DateTimeField(auto_now_add=True)
    abgeschlossen_von = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    abgeschlossen_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-erstellt_am", "-id"]
        verbose_name = "Beleg"
        verbose_name_plural = "Belege"

    def __str__(self):
        return f"{self.get_typ_display()} {self.nummer or '(Entwurf)'}"

    # --- Schutz abgeschlossener Belege -------------------------------------------------
    def save(self, *args, **kwargs):
        if self.pk and not getattr(self, "_abschluss_laeuft", False):
            alt = Beleg.objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if alt == self.ABGESCHLOSSEN:
                raise BelegGesperrt(f"{self} ist abgeschlossen und kann nicht geändert werden.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status == self.ABGESCHLOSSEN:
            raise BelegGesperrt("Abgeschlossene Belege dürfen nicht gelöscht werden. Bitte Gutschrift erstellen.")
        super().delete(*args, **kwargs)

    @property
    def zahlungsart_wirksam(self):
        """Gewählte Zahlungsart, sonst die des Kunden, sonst automatisch (Lastschrift bei Mandat, sonst Rechnung)."""
        from kunden.models import LASTSCHRIFT, RECHNUNG

        if self.zahlungsart:
            return self.zahlungsart
        if self.kunde_id and self.kunde.zahlungsart:
            return self.kunde.zahlungsart
        if self.kunde_id:
            from sepa.models import aktives_mandat

            if aktives_mandat(self.kunde):
                return LASTSCHRIFT
        return RECHNUNG

    @property
    def skonto_betrag(self):
        return runden(self.summe_brutto * self.skonto_prozent / 100) if self.skonto_prozent else Decimal("0")

    @property
    def skonto_zahlbetrag(self):
        return self.summe_brutto - self.skonto_betrag

    @property
    def zeige_rabatt(self):
        """Rabatt-Spalte im Druck: beim Abschluss festgeschrieben, im Entwurf nach Kundeneinstellung."""
        if self.status == self.ABGESCHLOSSEN:
            return self.rabatt_ausweisen
        return not self.kunde_id or self.kunde.rabatt_ausweisen

    @property
    def lieferanschrift_anzeige(self):
        if self.status == self.ABGESCHLOSSEN:
            return self.lieferanschrift
        return self.lieferadresse.text if self.lieferadresse_id else ""

    @property
    def anschrift_entwurf(self):
        """Anschrift, die beim Abschluss festgeschrieben würde (für Vorschau/Druck des Entwurfs)."""
        from kunden.models import Adresse

        if not self.kunde_id:
            return self.laufkunde or "Barverkauf"
        re_adr = self.kunde.adresse(Adresse.RECHNUNG) if self.typ in (self.RECHNUNG, self.GUTSCHRIFT) else None
        return re_adr.text if re_adr else self.kunde.anschrift

    @property
    def fahrzeug_anzeige(self):
        """Fahrzeugzeile für Anzeige/Druck: beim abgeschlossenen Beleg der Stand vom Abschluss."""
        if self.status == self.ABGESCHLOSSEN:
            return self.fahrzeug_text
        return self.fahrzeug.beleg_text() if self.fahrzeug_id else ""

    @property
    def lastschrift_ohne_mandat(self):
        if self.zahlungsart_wirksam != "lastschrift" or not self.kunde_id:
            return self.zahlungsart_wirksam == "lastschrift"
        from sepa.models import aktives_mandat

        return aktives_mandat(self.kunde) is None

    @property
    def zahlungsart_text(self):
        from kunden.models import ZAHLUNGSARTEN

        return dict(ZAHLUNGSARTEN).get(self.zahlungsart_wirksam, "")

    @property
    def ist_entwurf(self):
        return self.status == self.ENTWURF

    # --- Summen ------------------------------------------------------------------------
    def berechne_summen(self):
        """Netto je Steuersatz summieren, Steuer pro Satz runden (übliches Verfahren)."""
        je_satz = defaultdict(Decimal)
        for pos in self.positionen.all():
            je_satz[pos.steuersatz] += pos.gesamt_netto
        saetze = []
        netto = steuer = Decimal("0")
        for satz in sorted(je_satz, reverse=True):
            n = runden(je_satz[satz])
            s = runden(n * satz / 100)
            saetze.append({"satz": satz, "netto": n, "steuer": s})
            netto += n
            steuer += s
        return {"saetze": saetze, "netto": netto, "steuer": steuer, "brutto": netto + steuer}

    @property
    def summen(self):
        return self.berechne_summen()

    @property
    def rohertrag(self):
        """{'betrag', 'marge', 'ohne_ek'}: Rohertrag über alle Positionen mit bekanntem EK (intern, nie drucken)."""
        from artikel.kalkulation import marge

        betrag, umsatz, ohne_ek = Decimal("0"), Decimal("0"), 0
        for p in self.positionen.all():
            if p.ist_pfand:
                continue  # durchlaufender Posten
            if p.rohertrag is None:
                ohne_ek += 1
                continue
            betrag += p.rohertrag
            umsatz += p.gesamt_netto
        return {"betrag": betrag, "marge": marge(umsatz - betrag, umsatz), "ohne_ek": ohne_ek}

    # --- Offene Posten -----------------------------------------------------------------
    @property
    def bezahlt(self):
        return self.zahlungen.aggregate(s=Sum("betrag"))["s"] or Decimal("0")

    @property
    def gutgeschrieben(self):
        return (
            self.nachfolger.filter(typ=self.GUTSCHRIFT, status=self.ABGESCHLOSSEN).aggregate(s=Sum("summe_brutto"))["s"]
            or Decimal("0")
        )

    @property
    def offen(self):
        if self.typ != self.RECHNUNG or self.status != self.ABGESCHLOSSEN:
            return Decimal("0")
        return self.summe_brutto - self.bezahlt - self.gutgeschrieben

    def erlaubte_nachfolger(self):
        if self.status != self.ABGESCHLOSSEN:
            return []
        return [(t, dict(self.TYPEN)[t]) for t in self.NACHFOLGER[self.typ]]

    def kette(self):
        """Alle Vorgänger bis zum Ursprung (ältester zuerst)."""
        glieder, b = [], self.vorgaenger
        while b is not None:
            glieder.insert(0, b)
            b = b.vorgaenger
        return glieder


class Position(models.Model):
    VERKAUF, RESERVIERT, RUECKSTAND = "", "reserviert", "rueckstand"
    STATUS = [(VERKAUF, "Verkauf"), (RESERVIERT, "Reserviert"), (RUECKSTAND, "Rückstand")]

    beleg = models.ForeignKey(Beleg, on_delete=models.CASCADE, related_name="positionen")
    pos = models.PositiveIntegerField("Pos.", default=1)
    artikel = models.ForeignKey("artikel.Artikel", null=True, blank=True, on_delete=models.PROTECT)
    artikelnummer = models.CharField("Artikelnr.", max_length=50, blank=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=300)
    menge = models.DecimalField("Menge", max_digits=10, decimal_places=2, default=Decimal("1"))
    einheit = models.CharField("Einheit", max_length=10, default="Stk")
    einzelpreis_netto = models.DecimalField("Einzelpreis netto", max_digits=10, decimal_places=2, default=Decimal("0"))
    rabatt_prozent = models.DecimalField("Rabatt %", max_digits=5, decimal_places=2, default=Decimal("0"))
    steuersatz = models.DecimalField("Steuersatz", max_digits=4, decimal_places=2, default=Decimal("19.00"))
    ist_pfand = models.BooleanField("Zusatzposition (Pfand, Umweltbeitrag, Altteilsteuer)", default=False)
    PFAND, UMWELT, ALTTEIL, ALTTEIL_RUECK = "pfand", "umwelt", "altteil", "altteil_rueck"
    GS_KAUF, GS_EINL = "gs_kauf", "gs_einl"  # Mehrzweck-Gutschein: Verkauf / Einlösung (0 %, nicht steuerbar)
    GUTSCHEIN_ARTEN = (GS_KAUF, GS_EINL)
    zusatz = models.CharField("Art der Zusatzposition", max_length=14, blank=True, choices=[
        (PFAND, "Altteilpfand"), (UMWELT, "Umweltbeitrag"), (ALTTEIL, "Altteilwert (Altteilsteuer)"),
        (ALTTEIL_RUECK, "Rückgabe Altteil"), (GS_KAUF, "Gutschein-Verkauf"), (GS_EINL, "Gutschein-Einlösung")])
    langtext = models.TextField("Langtext", blank=True, help_text="Verkaufstext/Set-Inhalt unter der Bezeichnung.")
    preisquelle = models.CharField("Preisquelle", max_length=120, blank=True,
                                   help_text="Woher Preis/Rabatt kamen (Festpreis, Aktion, Gruppenregel …) – nur intern.")
    kommission = models.CharField("Kommission", max_length=100, blank=True,
                                  help_text="Für wen/welches Fahrzeug, z. B. „Golf Meier, Bühne 2“")
    lieferant = models.ForeignKey(
        "einkauf.Lieferant", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        help_text="Bezugsquelle laut Bestpreis-Vergleich (nur intern).")
    ek_netto = models.DecimalField(
        "EK netto (beim Verkauf)", max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Einkaufspreis je Einheit zum Zeitpunkt des Hinzufügens. Leer = unbekannt (Positionen von vor der Kalkulation).",
    )
    bezug = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.CASCADE, related_name="pfandpositionen",
        help_text="Bei Pfandpositionen: die zugehörige Artikelposition.",
    )
    status = models.CharField("Status", max_length=12, choices=STATUS, default=VERKAUF, blank=True,
                              help_text="Nur im Auftrag: Reserviert = Ware zurückgelegt, Rückstand = wird nachgeliefert.")
    quelle = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="folgepositionen",
        help_text="Aus welcher Position des Vorgängerbelegs diese entstanden ist (Rückstand, Sammelrechnung).",
    )

    class Meta:
        ordering = ["pos", "id"]
        verbose_name = "Position"
        verbose_name_plural = "Positionen"

    def __str__(self):
        return f"{self.pos}. {self.bezeichnung}"

    @property
    def gesamt_netto(self):
        return runden(self.menge * self.einzelpreis_netto * (1 - self.rabatt_prozent / 100))

    @property
    def preis_nach_rabatt(self):
        return runden(self.einzelpreis_netto * (1 - self.rabatt_prozent / 100))

    @property
    def ek_gesamt(self):
        return None if self.ek_netto is None else runden(self.menge * self.ek_netto)

    @property
    def rohertrag(self):
        """VK netto (nach Rabatt) − EK netto; None, wenn der EK unbekannt ist."""
        return None if self.ek_netto is None else self.gesamt_netto - self.ek_gesamt

    def _pruefe(self):
        status = Beleg.objects.filter(pk=self.beleg_id).values_list("status", flat=True).first()
        if status == Beleg.ABGESCHLOSSEN:
            raise BelegGesperrt("Positionen abgeschlossener Belege sind unveränderbar.")

    def save(self, *args, **kwargs):
        self._pruefe()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self._pruefe()
        super().delete(*args, **kwargs)


class Zahlung(models.Model):
    BAR, UEBERWEISUNG, KARTE, VERRECHNUNG, LASTSCHRIFT = "bar", "ueberweisung", "karte", "verrechnung", "lastschrift"
    ARTEN = [(BAR, "Bar"), (UEBERWEISUNG, "Überweisung"), (KARTE, "Karte"), (VERRECHNUNG, "Verrechnung"),
             (LASTSCHRIFT, "SEPA-Lastschrift")]

    rechnung = models.ForeignKey(Beleg, on_delete=models.PROTECT, related_name="zahlungen")
    datum = models.DateField("Datum")
    betrag = models.DecimalField("Betrag", max_digits=12, decimal_places=2)
    art = models.CharField("Zahlungsart", max_length=20, choices=ARTEN, default=UEBERWEISUNG)
    notiz = models.CharField("Notiz", max_length=200, blank=True)
    erfasst_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    erfasst_am = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-datum", "-id"]
        verbose_name = "Zahlung"
        verbose_name_plural = "Zahlungen"

    def __str__(self):
        return f"{self.betrag} € auf {self.rechnung}"


class Mahnung(models.Model):
    rechnung = models.ForeignKey(Beleg, on_delete=models.PROTECT, related_name="mahnungen")
    stufe = models.PositiveSmallIntegerField("Mahnstufe")
    datum = models.DateField("Datum")
    offener_betrag = models.DecimalField(max_digits=12, decimal_places=2)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-datum", "-stufe"]
        verbose_name = "Mahnung"
        verbose_name_plural = "Mahnungen"

    def __str__(self):
        return f"{self.stufe}. Mahnung zu {self.rechnung}"

    @property
    def titel(self):
        return "Zahlungserinnerung" if self.stufe == 1 else f"{self.stufe - 1}. Mahnung"


class Textbaustein(models.Model):
    """Wiederkehrende Texte (Garantie, Lieferbedingungen, Altteilrückgabe …) zum Einfügen in die Beleg-Bemerkung."""
    titel = models.CharField("Titel", max_length=80)
    text = models.TextField("Text")
    belegtypen = models.CharField("Nur für Belegtypen", max_length=30, blank=True,
                                  help_text="Leer = überall. Sonst Kürzel mit Leerzeichen, z. B. „AN RE“.")
    sortierung = models.PositiveIntegerField("Sortierung", default=0)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        ordering = ["sortierung", "titel"]
        verbose_name = "Textbaustein"
        verbose_name_plural = "Textbausteine"

    def __str__(self):
        return self.titel

    def passt_zu(self, typ):
        return not self.belegtypen.strip() or typ in self.belegtypen.upper().split()

    @classmethod
    def fuer(cls, typ):
        return [t for t in cls.objects.filter(aktiv=True) if t.passt_zu(typ)]


def offene_positionen(status):
    """Positionen im Auftrag mit diesem Status, die noch in keinen Folgebeleg übernommen wurden."""
    return Position.objects.filter(status=status, beleg__typ=Beleg.AUFTRAG, folgepositionen__isnull=True)


def reserviert(artikel):
    """Reservierte Menge eines Artikels (Entwürfe und abgeschlossene Aufträge, noch nicht geliefert)."""
    from django.db.models import Sum

    return offene_positionen(Position.RESERVIERT).filter(artikel=artikel).aggregate(s=Sum("menge"))["s"] or Decimal("0")


class NeinVerkauf(models.Model):
    """Nicht zustande gekommener Verkauf – für Sortiment und Preise („Was fragen Kunden, was wir nicht verkaufen?“)."""
    ZU_TEUER, NICHT_DA, LIEFERZEIT, FALSCHES_TEIL, SONSTIGES = "zu_teuer", "nicht_vorraetig", "lieferzeit", "falsches_teil", "sonstiges"
    GRUENDE = [(ZU_TEUER, "Zu teuer"), (NICHT_DA, "Nicht vorrätig"), (LIEFERZEIT, "Lieferzeit zu lang"),
               (FALSCHES_TEIL, "Falsches Teil / passt nicht"), (SONSTIGES, "Sonstiges")]

    zeitpunkt = models.DateTimeField(auto_now_add=True)
    grund = models.CharField("Grund", max_length=20, choices=GRUENDE)
    artikel = models.ForeignKey("artikel.Artikel", null=True, blank=True, on_delete=models.SET_NULL, related_name="nein_verkaeufe")
    artikelnummer = models.CharField("Artikelnr.", max_length=50, blank=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=300)
    menge = models.DecimalField("Menge", max_digits=10, decimal_places=2, default=Decimal("1"))
    preis_netto = models.DecimalField("Angebotener Preis netto", max_digits=10, decimal_places=2, default=Decimal("0"))
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    beleg = models.ForeignKey(Beleg, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-zeitpunkt"]
        verbose_name = "Nein-Verkauf"
        verbose_name_plural = "Nein-Verkäufe"

    def __str__(self):
        return f"{self.bezeichnung} ({self.get_grund_display()})"


class BelegVersand(models.Model):
    """Ein Beleg wurde per E-Mail verschickt (oder es wurde versucht)."""
    beleg = models.ForeignKey(Beleg, on_delete=models.CASCADE, related_name="versand")
    zeit = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    an = models.CharField("An", max_length=254)
    betreff = models.CharField("Betreff", max_length=200)
    anhaenge = models.CharField("Anhänge", max_length=200, blank=True)
    ok = models.BooleanField(default=True)
    meldung = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-zeit"]
        verbose_name = "Beleg-Versand"
        verbose_name_plural = "Beleg-Versand"

    def __str__(self):
        return f"{self.beleg} an {self.an}"


class Unterschriftanfrage(models.Model):
    """Bitte um eine Unterschrift: am Theke-Tablet (wartet auf Anfragen) oder per QR-Code am Handy des Kunden."""

    BELEG, EINWILLIGUNG = "beleg", "einwilligung"
    ARTEN = [(BELEG, "Beleg bestätigen"), (EINWILLIGUNG, "Einwilligung Datenschutz/Werbung")]

    art = models.CharField(max_length=15, choices=ARTEN)
    beleg = models.ForeignKey(Beleg, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField(auto_now_add=True)
    erledigt_am = models.DateTimeField(null=True, blank=True)
    abgebrochen = models.BooleanField(default=False)

    class Meta:
        ordering = ["-erstellt_am"]


class UnterschriftGesperrt(Exception):
    pass


class Unterschrift(models.Model):
    """Geleistete Unterschrift mit dem Wortlaut, der unterschrieben wurde. Unveränderbar (Nachweis)."""

    art = models.CharField("Art", max_length=15, choices=Unterschriftanfrage.ARTEN)
    beleg = models.ForeignKey(Beleg, null=True, blank=True, on_delete=models.PROTECT, related_name="unterschriften")
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.PROTECT, related_name="unterschriften")
    name = models.CharField("Name des Unterzeichners", max_length=100)
    text = models.TextField("Unterschrieben für")
    bild = models.FileField(upload_to="unterschriften/%Y/")
    erstellt_am = models.DateTimeField("Unterschrieben am", auto_now_add=True)
    angefordert_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+")

    class Meta:
        ordering = ["-erstellt_am"]
        verbose_name = "Unterschrift"
        verbose_name_plural = "Unterschriften"

    def __str__(self):
        return f"Unterschrift {self.name} ({self.erstellt_am:%d.%m.%Y})"

    def save(self, *args, **kwargs):
        if self.pk:
            raise UnterschriftGesperrt("Unterschriften können nicht geändert werden.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise UnterschriftGesperrt("Unterschriften können nicht gelöscht werden.")

    def daten_url(self):
        """PNG als data:-URL (für Druck/PDF, ohne öffentlichen Dateilink)."""
        import base64

        with self.bild.open("rb") as f:
            return "data:image/png;base64," + base64.b64encode(f.read()).decode()


class Sendung(models.Model):
    """Sendungsnummer eines Paketdienstes zu einem Beleg (kommt meist erst nach dem Abschluss) – mit Verfolgungs-Link."""

    DIENSTE = [("dhl", "DHL"), ("dpd", "DPD"), ("gls", "GLS"), ("ups", "UPS"), ("hermes", "Hermes"), ("sonst", "Sonstiger")]
    LINKS = {
        "dhl": "https://www.dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?piececode={}",
        "dpd": "https://tracking.dpd.de/status/de_DE/parcel/{}",
        "gls": "https://gls-group.com/DE/de/paketverfolgung?match={}",
        "ups": "https://www.ups.com/track?tracknum={}",
        "hermes": "https://www.myhermes.de/empfangen/sendungsverfolgung/sendungsinformation#{}",
    }

    beleg = models.ForeignKey(Beleg, on_delete=models.CASCADE, related_name="sendungen")
    dienst = models.CharField("Paketdienst", max_length=10, choices=DIENSTE, default="dhl")
    nummer = models.CharField("Sendungsnummer", max_length=60)
    erstellt_am = models.DateTimeField(auto_now_add=True)
    erstellt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["erstellt_am"]
        verbose_name = "Sendung"
        verbose_name_plural = "Sendungen"

    def __str__(self):
        return f"{self.get_dienst_display()} {self.nummer}"

    @property
    def link(self):
        from urllib.parse import quote

        vorlage = self.LINKS.get(self.dienst)
        return vorlage.format(quote(self.nummer)) if vorlage else ""
