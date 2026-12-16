from django.contrib import admin

from .models import Bestellung, Lieferant, Lieferantenartikel


@admin.register(Lieferant)
class LieferantAdmin(admin.ModelAdmin):
    list_display = ["name", "typ", "anbindung", "status", "aktiv"]
    list_filter = ["typ", "anbindung", "status", "aktiv"]


@admin.register(Lieferantenartikel)
class LieferantenartikelAdmin(admin.ModelAdmin):
    list_display = ["lieferant", "lieferanten_artnr", "bezeichnung", "ek_netto", "verfuegbar", "artikel"]
    list_filter = ["lieferant"]
    search_fields = ["lieferanten_artnr", "bezeichnung", "herstellernummer", "ean"]


@admin.register(Bestellung)
class BestellungAdmin(admin.ModelAdmin):
    list_display = ["nummer", "lieferant", "status", "bestellt_am"]
    list_filter = ["status", "lieferant"]
