from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum

# Regelsteuersatz (§ 12 Abs. 1 UStG) – einzige Stelle im Code; Vorgabe für freie Positionen, Lohn, Anzahlungen
REGELSTEUERSATZ = Decimal("19.00")
STEUERSAETZE = [(REGELSTEUERSATZ, "19 %"), (Decimal("7.00"), "7 %"), (Decimal("0.00"), "0 %")]


class Artikel(models.Model):
    artikelnummer = models.CharField("Artikelnummer", max_length=50, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=200)
    hersteller = models.CharField("Hersteller", max_length=100, blank=True)
    herstellernummer = models.CharField("Herstellernummer", max_length=100, blank=True, db_index=True)
    ean = models.CharField("EAN", max_length=20, blank=True, db_index=True)
    warengruppe = models.CharField("Warengruppe", max_length=100, blank=True)
    einheit = models.CharField("Einheit", max_length=10, default="Stk")
    ek_netto = models.DecimalField("EK netto", max_digits=10, decimal_places=2, default=Decimal("0"))
    vk_netto = models.DecimalField("VK netto", max_digits=10, decimal_places=2, default=Decimal("0"))
    uvp_netto = models.DecimalField("Listenpreis/UVP netto", max_digits=10, decimal_places=2, null=True, blank=True,
                                    help_text="Unverbindliche Preisempfehlung des Herstellers – Basis für Rabatte auf Listenpreis.")
    steuersatz = models.DecimalField(
        "Steuersatz", max_digits=4, decimal_places=2, choices=STEUERSAETZE, default=Decimal("19.00")
    )
    pfand_netto = models.DecimalField(
        "Altteilpfand netto", max_digits=10, decimal_places=2, default=Decimal("0"),
        help_text="Wird beim Verkauf automatisch als eigene Position berechnet.",
    )
    umweltbeitrag_netto = models.DecimalField(
        "Umwelt-/Entsorgungsbeitrag netto", max_digits=10, decimal_places=2, default=Decimal("0"),
        help_text="Z. B. Altöl- oder Batterie-Entsorgung je Einheit. Wird beim Verkauf als eigene Position berechnet.",
    )
    austauschteil = models.BooleanField(
        "Austauschteil (Altteilsteuer)", default=False,
        help_text="Beim Verkauf wird die Umsatzsteuer auf den Altteilwert (Firmendaten) automatisch berechnet.",
    )
    verkaufstext = models.TextField(
        "Verkaufstext", blank=True,
        help_text="Erscheint im Beleg unter der Bezeichnung (Angebot, Rechnung, Druck) – z. B. Lieferumfang, Vorteile.",
    )
    bestelleinheit = models.DecimalField(
        "Bestelleinheit (VPE)", max_digits=10, decimal_places=2, default=Decimal("1"),
        help_text="Lieferant liefert nur in Vielfachen davon – Bestellvorschläge werden aufgerundet.",
    )
    preiseinheit = models.PositiveIntegerField(
        "Preiseinheit", default=1, choices=[(1, "je 1"), (10, "je 10"), (100, "je 100"), (1000, "je 1000")],
        help_text="Für Kleinteile: Preisangabe auf Etikett und Artikelseite je 10/100/1000 Einheiten. Gerechnet wird je Einheit.",
    )
    auto_bestellmenge = models.DecimalField(
        "Standard-Bestellmenge (Bestand 0)", max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Fällt der Bestand auf 0, wird diese Menge automatisch bestellt. Leer = 1 (auf VPE gerundet).",
    )
    mindestbestand = models.DecimalField("Mindestbestand", max_digits=10, decimal_places=2, default=Decimal("0"),
                                         help_text="Meldebestand: Darunter erscheint der Artikel im Bestellvorschlag.")
    idealbestand = models.DecimalField("Idealbestand", max_digits=10, decimal_places=2, default=Decimal("0"),
                                       help_text="Bis zu dieser Menge wird nachbestellt. 0 = nur bis zum Mindestbestand.")
    saison_monate = models.CharField("Saisonmonate", max_length=40, blank=True,
                                     help_text="z. B. 10,11,12,1,2 für Winterartikel – leer = keine Saison")
    saison_faktor = models.DecimalField("Saisonfaktor", max_digits=4, decimal_places=2, default=Decimal("1"),
                                        help_text="In den Saisonmonaten gelten Mindest- und Idealbestand × Faktor, z. B. 2,0.")
    suchindex = models.TextField(blank=True, editable=False)
    gewicht_kg = models.DecimalField("Gewicht (kg)", max_digits=8, decimal_places=3, null=True, blank=True,
                                     help_text="Für die Versandkosten-Berechnung.")
    hauptlieferant = models.ForeignKey(
        "einkauf.Lieferant", verbose_name="Hauptlieferant", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="hauptartikel", help_text="Wird im Bestellvorschlag bevorzugt, solange er liefern kann.",
    )
    standard_lagerplatz = models.ForeignKey(
        "lager.Lagerplatz", verbose_name="Standard-Lagerplatz", null=True, blank=True, on_delete=models.SET_NULL
    )
    tecdoc_artikel_id = models.CharField("TecDoc-Artikel-ID", max_length=50, blank=True)
    bild = models.FileField("Produktbild", upload_to="artikelbilder/", blank=True,
                            help_text="JPG/PNG/WEBP, z. B. vom Hersteller. Wird im Angebotsflyer verwendet.")
    aktiv = models.BooleanField("Aktiv", default=True)
    im_shop = models.BooleanField("Im Shop sichtbar", default=True,
                                  help_text="Autivo Shop: Artikel online anzeigen (nur mit gebuchtem Shop).")
    auslauf = models.BooleanField(
        "Auslaufartikel", default=False,
        help_text="Wird nicht mehr nachbestellt (weder Vorschlag noch Automatik). Der Restbestand wird verkauft; "
                  "bei Bestand 0 wird der Artikel automatisch inaktiv.")
    notiz = models.TextField("Notiz", blank=True)
    angelegt = models.DateTimeField(auto_now_add=True)
    geaendert = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["artikelnummer"]
        verbose_name = "Artikel"
        verbose_name_plural = "Artikel"

    def __str__(self):
        return f"{self.artikelnummer} {self.bezeichnung}"

    @property
    def vk_brutto(self):
        from .kalkulation import brutto

        return brutto(self.vk_netto, self.steuersatz)  # kaufmännisch gerundet wie an der Kasse

    @property
    def bestand(self):
        """Lagerbestand; bei Sets (Stückliste) die Anzahl, die sich aus den Bestandteilen zusammenstellen lässt."""
        teile = self.set_teile
        if teile:
            return min((t.bestandteil.bestand // t.menge) if t.menge > 0 else Decimal("0") for t in teile)
        summe = self.lagerbewegungen.aggregate(s=Sum("menge"))["s"]
        return summe or Decimal("0")

    @property
    def set_teile(self):
        """Bestandteile, wenn der Artikel ein Set ist (sonst leere Liste). Einmal je Objekt geladen."""
        if not self.pk:
            return []
        if not hasattr(self, "_set_teile"):
            self._set_teile = list(self.bestandteile.select_related("bestandteil"))
        return self._set_teile

    @property
    def set_ek(self):
        return sum((t.menge * t.bestandteil.ek_netto for t in self.set_teile), Decimal("0"))

    @property
    def preis_je_einheit(self):
        """VK brutto je Preiseinheit (z. B. je 100 Stk) oder None bei Preiseinheit 1."""
        if self.preiseinheit and self.preiseinheit > 1:
            return (self.vk_brutto * self.preiseinheit).quantize(Decimal("0.01"))
        return None

    def bestaende(self, datum=None):
        """(Mindestbestand, Idealbestand) – in den Saisonmonaten × Saisonfaktor."""
        from decimal import ROUND_CEILING

        from django.utils import timezone

        mindest, ideal = self.mindestbestand, max(self.idealbestand, self.mindestbestand)
        monat = (datum or timezone.localdate()).month
        if self.saison_faktor and self.saison_faktor != 1 and monat in saison_monate(self.saison_monate):
            f = self.saison_faktor
            mindest = (mindest * f).to_integral_value(rounding=ROUND_CEILING)
            ideal = (ideal * f).to_integral_value(rounding=ROUND_CEILING)
        return mindest, ideal

    def bestellmenge(self, bedarf):
        """Bedarf auf ein Vielfaches der Bestelleinheit aufrunden."""
        from decimal import ROUND_CEILING

        vpe = self.bestelleinheit or Decimal("1")
        if vpe <= 0 or bedarf <= 0:
            return bedarf
        return (Decimal(bedarf) / vpe).to_integral_value(rounding=ROUND_CEILING) * vpe

    def suchindex_bauen(self):
        """Suchindex: Wörter klein und ohne Umlaute plus Nummern ohne Trennzeichen („0 986 494 104“ = „0986494104“)."""
        teile = [self.artikelnummer, self.bezeichnung, self.hersteller, self.herstellernummer, self.ean, self.warengruppe]
        nummern = {nummer_norm(n) for n in (self.artikelnummer, self.herstellernummer, self.ean) if n}
        return " ".join([such_falten(" ".join(t for t in teile if t))] + sorted(n.lower() for n in nummern if n))

    def save(self, *args, **kwargs):
        """Preisänderungen landen automatisch in der Preis-Historie (Quelle über _preisquelle setzbar)."""
        from .marken import marke_normal

        self.hersteller = marke_normal(self.hersteller)[:100]
        self.suchindex = self.suchindex_bauen()
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"suchindex"}
        alt = None
        if self.pk:
            alt = Artikel.objects.filter(pk=self.pk).values("ek_netto", "vk_netto").first()
        super().save(*args, **kwargs)
        if alt and (alt["ek_netto"] != self.ek_netto or alt["vk_netto"] != self.vk_netto):
            from django.utils import timezone

            geplant = getattr(self, "_preis_geplant", None)
            if geplant is not None:
                geplant.ek_alt, geplant.vk_alt, geplant.angewendet_am = alt["ek_netto"], alt["vk_netto"], timezone.localdate()
                geplant.save()
            else:
                Preisaenderung.objects.create(
                    artikel=self, ek_alt=alt["ek_netto"], ek_neu=self.ek_netto, vk_alt=alt["vk_netto"], vk_neu=self.vk_netto,
                    quelle=getattr(self, "_preisquelle", "hand"), gueltig_ab=timezone.localdate(),
                    angewendet_am=timezone.localdate(), benutzer=getattr(self, "_preisbenutzer", None),
                    notiz=getattr(self, "_preisnotiz", "")[:200])

    @property
    def versandgewicht(self):
        return self.gewicht_kg or Decimal("0")

    @property
    def reserviert(self):
        """In Aufträgen zurückgelegt, noch nicht geliefert."""
        from belege.models import reserviert

        return reserviert(self)

    @property
    def frei(self):
        """Bestand minus Reservierungen – das kann die Theke noch verkaufen."""
        return self.bestand - self.reserviert

    @property
    def ek_brutto(self):
        from .kalkulation import brutto

        return brutto(self.ek_netto, self.steuersatz)

    @property
    def rohertrag(self):
        return self.vk_netto - self.ek_netto

    @property
    def marge_prozent(self):
        from .kalkulation import marge

        return marge(self.ek_netto, self.vk_netto)

    @property
    def aufschlag_prozent(self):
        from .kalkulation import aufschlag

        return aufschlag(self.ek_netto, self.vk_netto)

    def preiswarnung(self, grenze=None):
        from .kalkulation import warnung

        return warnung(self.ek_netto, self.vk_netto, grenze)



def saison_monate(text):
    """'10,11,12,1-3' -> {10, 11, 12, 1, 2, 3}"""
    monate = set()
    for teil in (text or "").replace(";", ",").replace(" ", "").split(","):
        if "-" in teil:
            von, _, bis = teil.partition("-")
            if von.isdigit() and bis.isdigit():
                von, bis = int(von), int(bis)
                monate.update(range(von, bis + 1) if von <= bis else [*range(von, 13), *range(1, bis + 1)])
        elif teil.isdigit():
            monate.add(int(teil))
    return {m for m in monate if 1 <= m <= 12}


def such_falten(text):
    """Für den Suchindex: klein, Umlaute ausgeschrieben, Mehrfach-Leerzeichen weg."""
    text = (text or "").lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(a, b)
    return " ".join(text.split())


def nummer_norm(nummer):
    """Teilenummern vergleichbar machen: '1K0 615-301.AA' -> '1K0615301AA' (nur A–Z und 0–9)."""
    import re

    return re.sub(r"[^0-9A-Z]", "", (nummer or "").upper().replace("Ä", "AE").replace("Ö", "OE").replace("Ü", "UE"))


class Vergleichsnummer(models.Model):
    """Weitere Nummer, unter der ein Artikel gefunden wird: OE-Nummer des Fahrzeugherstellers oder Nummer eines
    anderen Teileherstellers (Alternative). Quelle: von Hand, aus Preisliste, aus Fotosuche (bestätigt), TecDoc."""

    OE, HERSTELLER = "oe", "hersteller"
    ARTEN = [(OE, "OE-Nummer (Fahrzeughersteller)"), (HERSTELLER, "Nummer anderer Teilehersteller")]
    HAND, PREISLISTE, FOTO, TECDOC, IMPORT, INTERNET = "hand", "preisliste", "foto", "tecdoc", "import", "internet"
    QUELLEN = [(HAND, "von Hand"), (PREISLISTE, "Preisliste"), (FOTO, "Fotosuche (bestätigt)"), (TECDOC, "TecDoc"),
               (IMPORT, "Artikel-Import"), (INTERNET, "Internet-Recherche (bestätigt)")]

    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="vergleichsnummern")
    art = models.CharField("Art", max_length=12, choices=ARTEN, default=OE)
    marke = models.CharField("Marke", max_length=60, blank=True, help_text="z. B. VW, BMW, ATE, Bosch")
    nummer = models.CharField("Nummer", max_length=60)
    nummer_norm = models.CharField(max_length=60, db_index=True, editable=False)
    quelle = models.CharField("Quelle", max_length=12, choices=QUELLEN, default=HAND)
    angelegt = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["art", "marke", "nummer"]
        unique_together = [("artikel", "nummer_norm")]
        verbose_name = "Vergleichsnummer"
        verbose_name_plural = "Vergleichsnummern"

    def __str__(self):
        return f"{self.marke} {self.nummer}".strip()

    def save(self, *args, **kwargs):
        self.nummer = self.nummer.strip()[:60]
        self.marke = self.marke.strip()[:60]
        self.nummer_norm = nummer_norm(self.nummer)[:60]
        super().save(*args, **kwargs)


def vergleichsnummer_hinzufuegen(artikel, nummer, marke="", art=Vergleichsnummer.OE, quelle=Vergleichsnummer.HAND):
    """Legt die Nummer an, wenn sie für den Artikel noch fehlt. -> (Vergleichsnummer|None, neu: bool)"""
    n = nummer_norm(nummer)
    if len(n) < 4:
        return None, False
    vorhanden = artikel.vergleichsnummern.filter(nummer_norm=n).first()
    if vorhanden:
        return vorhanden, False
    return Vergleichsnummer.objects.create(artikel=artikel, nummer=nummer, marke=marke, art=art, quelle=quelle), True


def nummern_aus_text(text):
    """'VW 1K0615301AA, 1K0 615 301 M | ATE 24.0125-0123' -> [(marke, nummer), …]. Trenner: Komma, |, Zeilenumbruch.
    Steht vor der Nummer ein Wort ohne Ziffern, gilt es als Marke."""
    import re

    ergebnis = []
    for teil in re.split(r"[,|;\n]+", text or ""):
        teil = teil.strip()
        if not teil:
            continue
        marke, _, rest = teil.partition(" ")
        if rest and not re.search(r"\d", marke):
            ergebnis.append((marke, rest.strip()))
        else:
            ergebnis.append(("", teil))
    return ergebnis


def vergleich_q(wort, feld="pk"):
    """Q-Filter: Artikel, die eine Vergleichsnummer enthalten, die zum Suchwort passt (Unterabfrage, keine Dubletten).
    Nur für nummernartige Wörter (mind. 4 Zeichen, mit Ziffer) – sonst ein leerer Filter."""
    import re

    from django.db.models import Q

    n = nummer_norm(wort)
    if len(n) < 4 or not re.search(r"\d", n):
        return Q(pk__in=[])
    return Q(**{f"{feld}__in": Vergleichsnummer.objects.filter(nummer_norm__contains=n).values("artikel_id")})


def finde_per_code(code):
    """Artikel zu einem gescannten/eingetippten Code: Artikelnummer, EAN oder Herstellernummer (genau). -> Artikel|None"""
    from django.db.models import Q

    code = (code or "").strip()
    if not code:
        return None
    treffer = list(Artikel.objects.filter(aktiv=True).filter(
        Q(artikelnummer__iexact=code) | Q(ean=code) | Q(herstellernummer__iexact=code)
        | Q(pk__in=Zusatzcode.objects.filter(code=code).values("artikel"))).distinct()[:2])
    return treffer[0] if len(treffer) == 1 else None


class Rabattregel(models.Model):
    """Rabatt/Aufschlag für einen Kunden oder eine Kundengruppe, wahlweise nur für Hersteller und/oder Warengruppe."""
    RABATT_VK, RABATT_UVP, AUFSCHLAG_EK = "rabatt_vk", "rabatt_uvp", "aufschlag_ek"
    ARTEN = [(RABATT_VK, "Rabatt % auf VK"), (RABATT_UVP, "Rabatt % auf Listenpreis (UVP)"),
             (AUFSCHLAG_EK, "Aufschlag % auf EK")]

    kundengruppe = models.ForeignKey("kunden.Kundengruppe", null=True, blank=True, on_delete=models.CASCADE,
                                     related_name="regeln", verbose_name="Kundengruppe")
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.CASCADE, related_name="regeln",
                              verbose_name="Kunde")
    hersteller = models.CharField("Hersteller", max_length=100, blank=True, help_text="Leer = alle")
    warengruppe = models.CharField("Warengruppe", max_length=100, blank=True, help_text="Leer = alle")
    art = models.CharField("Art", max_length=12, choices=ARTEN, default=RABATT_VK)
    wert = models.DecimalField("Prozent", max_digits=6, decimal_places=2)

    class Meta:
        ordering = ["hersteller", "warengruppe"]
        verbose_name = "Rabattregel"
        verbose_name_plural = "Rabattregeln"
        constraints = [models.CheckConstraint(
            condition=(models.Q(kunde__isnull=False, kundengruppe__isnull=True)
                       | models.Q(kunde__isnull=True, kundengruppe__isnull=False)),
            name="rabattregel_kunde_oder_gruppe")]

    def __str__(self):
        ziel = " · ".join(t for t in (self.hersteller, self.warengruppe) if t) or "alle Artikel"
        return f"{ziel}: {self.get_art_display()} {self.wert:g}"


class Festpreis(models.Model):
    """Vereinbarter Nettopreis für einen Artikel bei einem Kunden oder einer Kundengruppe."""
    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="festpreise")
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.CASCADE, related_name="festpreise")
    kundengruppe = models.ForeignKey("kunden.Kundengruppe", null=True, blank=True, on_delete=models.CASCADE,
                                     related_name="festpreise")
    preis_netto = models.DecimalField("Festpreis netto", max_digits=10, decimal_places=2)
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True, help_text="Leer = unbefristet")

    class Meta:
        ordering = ["artikel__artikelnummer"]
        verbose_name = "Festpreis"
        verbose_name_plural = "Festpreise"
        constraints = [models.CheckConstraint(
            condition=(models.Q(kunde__isnull=False, kundengruppe__isnull=True)
                       | models.Q(kunde__isnull=True, kundengruppe__isnull=False)),
            name="festpreis_kunde_oder_gruppe")]

    def __str__(self):
        return f"{self.artikel.artikelnummer}: {self.preis_netto} €"


class Aktionspreis(models.Model):
    """Zeitlich begrenzter Sonderpreis für alle Kunden (auch an der Kasse)."""
    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="aktionspreise")
    preis_netto = models.DecimalField("Aktionspreis netto", max_digits=10, decimal_places=2)
    von = models.DateField("Gültig von")
    bis = models.DateField("Gültig bis", null=True, blank=True, help_text="Leer = bis auf Weiteres")
    bezeichnung = models.CharField("Aktion", max_length=80, blank=True, help_text="z. B. „Winter-Check“ (intern)")

    class Meta:
        ordering = ["-von"]
        verbose_name = "Aktionspreis"
        verbose_name_plural = "Aktionspreise"

    def __str__(self):
        return f"{self.artikel.artikelnummer}: {self.preis_netto} € ab {self.von:%d.%m.%Y}"

    @property
    def aktiv(self):
        from django.utils import timezone

        heute = timezone.localdate()
        return self.von <= heute and (self.bis is None or self.bis >= heute)


class Kalkulationsstufe(models.Model):
    """Staffelkalkulation: Aufschlag nach EK-Betrag (billige Teile höher) oder nach EK-Rabatt auf den Listenpreis."""
    EK_BETRAG, EK_RABATT = "ek_betrag", "ek_rabatt"
    ARTEN = [(EK_BETRAG, "nach EK-Betrag (bis … € EK netto)"), (EK_RABATT, "nach EK-Rabatt (bis … % unter Listenpreis)")]

    art = models.CharField("Art", max_length=10, choices=ARTEN, default=EK_BETRAG)
    bis_wert = models.DecimalField("bis", max_digits=10, decimal_places=2, help_text="€ bzw. %")
    aufschlag_prozent = models.DecimalField("Aufschlag %", max_digits=6, decimal_places=2)
    warengruppe = models.CharField("Warengruppe", max_length=100, blank=True, help_text="Leer = alle Warengruppen")

    class Meta:
        ordering = ["warengruppe", "art", "bis_wert"]
        verbose_name = "Kalkulationsstufe"
        verbose_name_plural = "Kalkulationsstufen"

    def __str__(self):
        einheit = "€ EK" if self.art == self.EK_BETRAG else "% Rabatt"
        return f"{self.warengruppe or 'alle'}: bis {self.bis_wert:g} {einheit} → +{self.aufschlag_prozent:g} %"


class Preisaenderung(models.Model):
    """Preis-Historie (angewendet) und geplante Preisänderungen (Stichtag in der Zukunft)."""
    QUELLEN = [("hand", "von Hand"), ("wareneingang", "Wareneingang"), ("preisliste", "Preisliste"), ("ki", "KI-Vorschlag"),
               ("kalkulation", "Kalkulation"), ("margenschutz", "Margenschutz"), ("geplant", "geplant"), ("import", "Import")]

    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="preisaenderungen")
    ek_alt = models.DecimalField(max_digits=10, decimal_places=2, null=True)
    ek_neu = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    vk_alt = models.DecimalField(max_digits=10, decimal_places=2, null=True)
    vk_neu = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    quelle = models.CharField(max_length=15, choices=QUELLEN, default="hand")
    gueltig_ab = models.DateField("Gültig ab")
    angewendet_am = models.DateField(null=True, blank=True)
    erstellt_am = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    notiz = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-gueltig_ab", "-pk"]
        verbose_name = "Preisänderung"
        verbose_name_plural = "Preisänderungen"

    def __str__(self):
        return f"{self.artikel.artikelnummer} ab {self.gueltig_ab:%d.%m.%Y}"

    @property
    def geplant(self):
        return self.angewendet_am is None


class Marktpreis(models.Model):
    """Ergebnis eines KI-Preischecks im Internet – nur Information, nie automatisch übernommen."""
    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="marktpreise")
    anbieter = models.CharField(max_length=120)
    preis_brutto = models.DecimalField(max_digits=10, decimal_places=2)
    url = models.URLField(max_length=500, blank=True)
    hinweis = models.CharField(max_length=200, blank=True)
    gefunden_am = models.DateTimeField(auto_now_add=True)
    ki_aufruf = models.ForeignKey("kern.KiAufruf", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-gefunden_am", "preis_brutto"]
        verbose_name = "Marktpreis"
        verbose_name_plural = "Marktpreise"


class Setbestandteil(models.Model):
    """Stückliste: Ein Set (z. B. „Bremsen-Set vorn“) besteht aus Bestandteilen. Verkauft wird das Set zum Set-Preis,
    vom Lager abgebucht werden die Bestandteile; der Set-Bestand ergibt sich daraus."""
    set = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="bestandteile")
    bestandteil = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="in_sets")
    menge = models.DecimalField("Menge", max_digits=10, decimal_places=2, default=Decimal("1"))

    class Meta:
        ordering = ["pk"]
        verbose_name = "Set-Bestandteil"
        verbose_name_plural = "Set-Bestandteile"
        constraints = [models.UniqueConstraint(fields=["set", "bestandteil"], name="set_bestandteil_einmal"),
                       models.CheckConstraint(condition=~models.Q(set=models.F("bestandteil")), name="set_nicht_sich_selbst")]

    def __str__(self):
        return f"{self.menge.normalize():f}× {self.bestandteil.artikelnummer}"


class Artikelbezug(models.Model):
    """Querverweise: Ersatzartikel (Nachfolger/Alternative) und Zubehör („Dazu passt“)."""
    ERSATZ, ZUBEHOER = "ersatz", "zubehoer"
    ARTEN = [(ERSATZ, "Ersatzartikel"), (ZUBEHOER, "Zubehör – dazu passt")]

    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="bezuege")
    ziel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="bezogen_von")
    art = models.CharField("Art", max_length=10, choices=ARTEN, default=ZUBEHOER)
    hinweis = models.CharField("Hinweis", max_length=120, blank=True, help_text="z. B. „Schrauben immer mit tauschen“")

    class Meta:
        ordering = ["art", "pk"]
        verbose_name = "Artikelbezug"
        verbose_name_plural = "Artikelbezüge"
        constraints = [models.UniqueConstraint(fields=["artikel", "ziel", "art"], name="bezug_einmal"),
                       models.CheckConstraint(condition=~models.Q(artikel=models.F("ziel")), name="bezug_nicht_sich_selbst")]

    def __str__(self):
        return f"{self.artikel.artikelnummer} → {self.ziel.artikelnummer} ({self.get_art_display()})"


class Markensynonym(models.Model):
    """Schreibweise eines Herstellers -> einheitliche Marke (z. B. „Robert Bosch GmbH“ -> „Bosch“)."""
    synonym = models.CharField("Schreibweise", max_length=100)
    schluessel = models.CharField(max_length=100, unique=True, editable=False)
    marke = models.CharField("Marke", max_length=100)

    class Meta:
        ordering = ["marke", "synonym"]
        verbose_name = "Markensynonym"
        verbose_name_plural = "Markensynonyme"

    def __str__(self):
        return f"{self.synonym} → {self.marke}"

    def save(self, *args, **kwargs):
        from .marken import neu_laden, schluessel

        self.synonym, self.marke = self.synonym.strip()[:100], self.marke.strip()[:100]
        self.schluessel = schluessel(self.synonym)[:100]
        super().save(*args, **kwargs)
        neu_laden()

    def delete(self, *args, **kwargs):
        from .marken import neu_laden

        ergebnis = super().delete(*args, **kwargs)
        neu_laden()
        return ergebnis


class Zusatzcode(models.Model):
    """Weitere EAN/Barcodes eines Artikels (z. B. andere Verpackung, alter Code). Scannen findet den Artikel genauso."""

    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name="zusatzcodes")
    code = models.CharField("EAN/Code", max_length=40, db_index=True)
    angelegt = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code"]
        verbose_name = "weitere EAN"
        verbose_name_plural = "weitere EANs"
        constraints = [models.UniqueConstraint(fields=["artikel", "code"], name="zusatzcode_einmal")]

    def __str__(self):
        return self.code


def zusatzcode_hinzufuegen(artikel, code):
    """Weitere EAN anlegen, wenn sie weder die Haupt-EAN noch schon vorhanden ist. -> True, wenn neu."""
    code = (code or "").strip().replace(" ", "")
    if not code or code == artikel.ean:
        return False
    return Zusatzcode.objects.get_or_create(artikel=artikel, code=code)[1]
