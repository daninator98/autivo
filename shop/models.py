"""Autivo Shop – Einstellungen, Bestellungen, Merklisten, Widerrufe/Retouren (Datenbank der jeweiligen Firma).

Domains liegen zentral (plattform.ShopDomain), damit eine Domain nie zwei Firmen gehören kann.
"""
import secrets
from decimal import Decimal

from django.conf import settings
from django.db import models, transaction

NULL = Decimal("0")
PFLICHTSEITEN = [("impressum", "Impressum"), ("agb", "AGB"), ("widerruf", "Widerrufsbelehrung"),
                 ("datenschutz", "Datenschutzerklärung"), ("versand", "Versand & Zahlung")]


class Shopeinstellung(models.Model):
    ZAHL, AMPEL = "zahl", "ampel"

    online = models.BooleanField("Shop online schalten", default=False,
                                 help_text="Erst möglich, wenn alle Pflichtseiten ausgefüllt sind und die Domain verbunden ist.")
    titel = models.CharField("Shop-Name", max_length=100, blank=True, help_text="leer = Firmenname")
    untertitel = models.CharField("Untertitel", max_length=160, blank=True, default="Kfz-Teile online bestellen – abholen oder liefern lassen")
    banner_text = models.TextField("Banner auf der Startseite", blank=True)
    banner_bild = models.FileField("Banner-Bild", upload_to="shop/", blank=True)
    oeffnungszeiten = models.TextField("Öffnungszeiten", blank=True)
    anfahrt = models.TextField("Anfahrt / Adresse", blank=True)
    karte_link = models.URLField("Link zur Karte", blank=True)
    bestand_anzeige = models.CharField("Bestand anzeigen als", max_length=5, choices=[(AMPEL, "nur Ampel"), (ZAHL, "Stückzahl")],
                                       default=AMPEL)
    lieferantenbestand = models.BooleanField("Lieferanten-Bestand berücksichtigen (gelb)", default=True)
    nur_freigegebene = models.BooleanField("Nur Artikel mit „im Shop“ zeigen", default=False,
                                           help_text="Aus: alle aktiven Artikel außer ausgeblendeten")
    abholung = models.BooleanField("Abholung im Laden", default=True)
    versand = models.BooleanField("Versand", default=True)
    versandkosten = models.DecimalField("Versandkosten brutto", max_digits=8, decimal_places=2, default=Decimal("6.90"))
    versandfrei_ab = models.DecimalField("Versandfrei ab (brutto)", max_digits=10, decimal_places=2, null=True, blank=True)
    mindestbestellwert = models.DecimalField("Mindestbestellwert brutto", max_digits=10, decimal_places=2, default=NULL)
    # Zahlungsarten
    zahlung_vorkasse = models.BooleanField("Vorkasse (Überweisung)", default=True)
    zahlung_abholung = models.BooleanField("Bezahlung bei Abholung", default=True)
    zahlung_online = models.CharField("Online-Zahlung", max_length=10, blank=True,
                                      choices=[("", "keine"), ("stripe", "Stripe Connect"), ("mollie", "Mollie Connect")])
    zahlung_konto = models.CharField("Verbundenes Zahlungskonto", max_length=80, blank=True,
                                     help_text="Konto-ID beim Zahlungsanbieter (z. B. acct_…) – Geld geht direkt an Ihre Firma")
    zahlung_rechnung = models.BooleanField("Rechnung (nur freigegebene Kunden)", default=True)
    zahlung_lastschrift = models.BooleanField("Lastschrift (nur Kunden mit SEPA-Mandat)", default=True)
    # Rechtliches (Pflicht vor dem Online-Schalten)
    impressum = models.TextField("Impressum", blank=True)
    agb = models.TextField("AGB", blank=True)
    widerruf = models.TextField("Widerrufsbelehrung", blank=True)
    datenschutz = models.TextField("Datenschutzerklärung", blank=True)
    versand_text = models.TextField("Versand & Zahlung", blank=True)
    # Benachrichtigung
    email_bestellung = models.EmailField("E-Mail für neue Bestellungen", blank=True)

    class Meta:
        verbose_name = "Shop-Einstellung"

    @classmethod
    def laden(cls):
        e = cls.objects.first()
        return e if e is not None else cls.objects.create()

    def pflicht_fehlt(self):
        felder = {"impressum": self.impressum, "agb": self.agb, "widerruf": self.widerruf,
                  "datenschutz": self.datenschutz, "versand": self.versand_text}
        return [name for key, name in PFLICHTSEITEN if not (felder[key] or "").strip()]

    def seite(self, key):
        return {"impressum": self.impressum, "agb": self.agb, "widerruf": self.widerruf, "datenschutz": self.datenschutz,
                "versand": self.versand_text}.get(key, "")


class Shopbestellung(models.Model):
    NEU, BEZAHLT, VERSENDET, ABHOLBEREIT, ERLEDIGT, STORNIERT = "neu", "bezahlt", "versendet", "abholbereit", "erledigt", "storniert"
    STATUS = [(NEU, "eingegangen"), (BEZAHLT, "bezahlt"), (VERSENDET, "versendet"), (ABHOLBEREIT, "abholbereit"),
              (ERLEDIGT, "erledigt"), (STORNIERT, "storniert")]
    VERSAND, ABHOLUNG = "versand", "abholung"
    ZAHLARTEN = [("vorkasse", "Vorkasse (Überweisung)"), ("abholung", "Bezahlung bei Abholung"), ("online", "Online bezahlen"),
                 ("rechnung", "Rechnung"), ("lastschrift", "Lastschrift")]

    nummer = models.CharField(max_length=20, unique=True, editable=False)
    token = models.CharField(max_length=40, unique=True, editable=False)
    beleg = models.ForeignKey("belege.Beleg", null=True, on_delete=models.PROTECT, related_name="shopbestellungen")
    kunde = models.ForeignKey("kunden.Kunde", null=True, on_delete=models.PROTECT, related_name="shopbestellungen")
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    email = models.EmailField()
    telefon = models.CharField(max_length=40, blank=True)
    name = models.CharField(max_length=200)
    anschrift = models.TextField(blank=True)
    lieferart = models.CharField(max_length=10, choices=[(VERSAND, "Versand"), (ABHOLUNG, "Abholung")], default=ABHOLUNG)
    zahlart = models.CharField(max_length=12, choices=ZAHLARTEN)
    status = models.CharField(max_length=12, choices=STATUS, default=NEU)
    summe_brutto = models.DecimalField(max_digits=12, decimal_places=2, default=NULL)
    versandkosten = models.DecimalField(max_digits=8, decimal_places=2, default=NULL)
    gutschein_code = models.CharField(max_length=30, blank=True)
    gutschein_betrag = models.DecimalField(max_digits=10, decimal_places=2, default=NULL)
    kommission = models.CharField("Kommission/Kennzeichen", max_length=100, blank=True)
    hinweis = models.TextField(blank=True)
    zahlung_ref = models.CharField(max_length=120, blank=True)
    bezahlt_am = models.DateTimeField(null=True, blank=True)
    angelegt = models.DateTimeField(auto_now_add=True)
    status_seit = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-angelegt"]
        verbose_name = "Shop-Bestellung"
        verbose_name_plural = "Shop-Bestellungen"

    def __str__(self):
        return self.nummer

    def save(self, *args, **kwargs):
        if not self.token:
            self.token = secrets.token_urlsafe(24)
        if not self.nummer:
            from kern.models import Nummernkreis

            with transaction.atomic():
                self.nummer = Nummernkreis.ziehe("shop", "S")
                super().save(*args, **kwargs)
            return
        super().save(*args, **kwargs)

    @property
    def zu_zahlen(self):
        return max(self.summe_brutto - self.gutschein_betrag, NULL)


class Merkposten(models.Model):
    """Merkzettel / benannte Merklisten eines Shop-Kontos (Geschäftskunden: mehrere Listen)."""

    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="merkposten")
    liste = models.CharField(max_length=60, default="Merkzettel")
    artikel = models.ForeignKey("artikel.Artikel", on_delete=models.CASCADE, related_name="+")
    menge = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("1"))
    angelegt = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["liste", "-angelegt"]
        constraints = [models.UniqueConstraint(fields=["benutzer", "liste", "artikel"], name="merkposten_einmal")]


class Shopanfrage(models.Model):
    """Widerruf (Formular) oder Rücksendung ohne Login – wird im Büro bearbeitet (Rücksendung → Reklamation)."""

    WIDERRUF, RETOURE = "widerruf", "retoure"
    art = models.CharField(max_length=10, choices=[(WIDERRUF, "Widerruf"), (RETOURE, "Rücksendung")])
    bestellnummer = models.CharField(max_length=30, blank=True)
    bestellung = models.ForeignKey(Shopbestellung, null=True, blank=True, on_delete=models.SET_NULL, related_name="anfragen")
    name = models.CharField(max_length=200)
    email = models.EmailField()
    text = models.TextField(blank=True)
    reklamation = models.ForeignKey("einkauf.Reklamation", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    angelegt = models.DateTimeField(auto_now_add=True)
    erledigt = models.BooleanField(default=False)

    class Meta:
        ordering = ["-angelegt"]
