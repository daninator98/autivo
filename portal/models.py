from django.conf import settings
from django.db import models


class PortalZugang(models.Model):
    """Login einer Werkstatt für das Kundenportal. Ein Portal-Benutzer sieht nur seine eigenen Daten."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="portalzugang")
    kunde = models.ForeignKey("kunden.Kunde", on_delete=models.CASCADE, related_name="portalzugaenge")
    aktiv = models.BooleanField("Aktiv", default=True)
    angelegt = models.DateTimeField(auto_now_add=True)
    angelegt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    letzte_bestellung = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Portalzugang"
        verbose_name_plural = "Portalzugänge"

    def __str__(self):
        return f"{self.user.username} → {self.kunde}"
