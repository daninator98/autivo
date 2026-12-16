"""Kistenkommissionierung: nummerierte Mehrwegkisten für Kundenaufträge, Touren und Werkstattaufträge."""
from django.conf import settings
from django.db import models


class Kiste(models.Model):
    FREI, BELEGT, TOUR, KUNDE, ZURUECK = "frei", "belegt", "tour", "kunde", "zurueck"
    STATUS = [(FREI, "frei"), (BELEGT, "in Benutzung"), (TOUR, "auf Tour"), (KUNDE, "beim Kunden"), (ZURUECK, "zurück")]
    FARBEN = [("", "–"), ("rot", "Rot"), ("blau", "Blau"), ("gruen", "Grün"), ("gelb", "Gelb"), ("grau", "Grau"),
              ("schwarz", "Schwarz")]

    nummer = models.CharField("Kistennummer", max_length=20, unique=True)
    farbe = models.CharField("Farbe", max_length=10, choices=FARBEN, blank=True)
    bereich = models.CharField("Bereich", max_length=60, blank=True, help_text="z. B. Tour Nord, Werkstatt")
    status = models.CharField("Status", max_length=10, choices=STATUS, default=FREI)
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.SET_NULL, related_name="kisten",
                              help_text="Bei welchem Kunden die Kiste gerade steht")
    aktiv = models.BooleanField(default=True)
    notiz = models.CharField(max_length=200, blank=True)
    status_seit = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nummer"]
        verbose_name = "Kiste"
        verbose_name_plural = "Kisten"

    def __str__(self):
        return self.nummer

    @property
    def belegung(self):
        return self.belegungen.filter(beendet_am__isnull=True).select_related("beleg__kunde", "werkstattauftrag__kunde").first()


class Kistenbelegung(models.Model):
    """Eine Kiste gehört gerade zu einem Vorgang: Kundenbeleg (Auftrag/Lieferschein) oder Werkstattauftrag."""

    kiste = models.ForeignKey(Kiste, on_delete=models.PROTECT, related_name="belegungen")
    beleg = models.ForeignKey("belege.Beleg", null=True, blank=True, on_delete=models.PROTECT, related_name="kistenbelegungen")
    werkstattauftrag = models.ForeignKey("werkstatt.Auftrag", null=True, blank=True, on_delete=models.PROTECT,
                                         related_name="kistenbelegungen")
    nr = models.PositiveSmallIntegerField("Kiste Nr. im Vorgang", default=1)
    angelegt = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    beendet_am = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["nr", "pk"]
        constraints = [models.UniqueConstraint(fields=["kiste"], condition=models.Q(beendet_am__isnull=True),
                                               name="kiste_nur_einmal_belegt")]

    def __str__(self):
        return f"{self.kiste} → {self.vorgang_text}"

    @property
    def vorgang_text(self):
        if self.beleg_id:
            b = self.beleg
            return f"{b.get_typ_display()} {b.nummer or '(Entwurf)'}" + (f" ({b.kunde.name})" if b.kunde_id else "")
        if self.werkstattauftrag_id:
            a = self.werkstattauftrag
            return f"Werkstatt {a.nummer} ({a.kunde.name})"
        return "–"


class Kisteninhalt(models.Model):
    belegung = models.ForeignKey(Kistenbelegung, on_delete=models.CASCADE, related_name="inhalt")
    artikel = models.ForeignKey("artikel.Artikel", on_delete=models.PROTECT, related_name="+")
    menge = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    geaendert = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["belegung", "artikel"], name="kisteninhalt_einmal")]


class Kistenereignis(models.Model):
    """Verlauf: wer hat die Kiste wann wohin bewegt (Nachvollziehbarkeit, Leergut-Übersicht)."""

    ANGELEGT, BELEGT, GEPACKT, TOUR, ABGEGEBEN, ZURUECK, FREI = ("angelegt", "belegt", "gepackt", "tour", "abgegeben",
                                                                  "zurueck", "frei")
    ARTEN = [(ANGELEGT, "angelegt"), (BELEGT, "Vorgang zugeordnet"), (GEPACKT, "gepackt"), (TOUR, "auf Tour geladen"),
             (ABGEGEBEN, "beim Kunden abgegeben"), (ZURUECK, "leer zurück"), (FREI, "freigegeben")]

    kiste = models.ForeignKey(Kiste, on_delete=models.CASCADE, related_name="ereignisse")
    art = models.CharField(max_length=10, choices=ARTEN)
    zeit = models.DateTimeField(auto_now_add=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    kunde = models.ForeignKey("kunden.Kunde", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    fahrt = models.ForeignKey("touren.Tourfahrt", null=True, blank=True, on_delete=models.SET_NULL, related_name="kistenereignisse")
    text = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-zeit", "-pk"]
