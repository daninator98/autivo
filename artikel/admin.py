from django.contrib import admin

from .models import Artikel


@admin.register(Artikel)
class ArtikelAdmin(admin.ModelAdmin):
    list_display = ["artikelnummer", "bezeichnung", "hersteller", "vk_netto", "aktiv"]
    search_fields = ["artikelnummer", "bezeichnung", "hersteller", "herstellernummer", "ean"]
    list_filter = ["aktiv", "warengruppe"]
