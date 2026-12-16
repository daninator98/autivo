from django.apps import AppConfig, apps


class KernConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "kern"
    verbose_name = "Grundeinstellungen"

    def ready(self):
        from .protokoll import registriere

        registriere(
            apps.get_model("kern", "Firma"),
            apps.get_model("kern", "Design"),
            apps.get_model("kern", "Rollenvorgabe"),
            apps.get_model("artikel", "Artikel"),
            apps.get_model("artikel", "Vergleichsnummer"),
            apps.get_model("lager", "Lagerplatz"),
            apps.get_model("kunden", "Kunde"),
            apps.get_model("kunden", "Fahrzeug"),
            apps.get_model("einkauf", "Eingangsrechnung"),
            apps.get_model("belege", "Beleg"),
            apps.get_model("belege", "Position"),
            apps.get_model("belege", "Zahlung"),
            apps.get_model("auth", "User"),
            apps.get_model("kasse", "Kasse"),
            apps.get_model("einkauf", "Lieferant"),
            apps.get_model("einkauf", "Bestellung"),
            apps.get_model("kunden", "Einwilligung"),
            apps.get_model("werkstatt", "Einstellung"),
            apps.get_model("werkstatt", "Reifensatz"),
            apps.get_model("werkstatt", "Reifenlagerort"),
            apps.get_model("werkstatt", "Leistung"),
            apps.get_model("werkstatt", "Termin"),
            apps.get_model("werkstatt", "Auftrag"),
            apps.get_model("werkstatt", "Vorlage"),
        )
