from django.contrib import admin

from .models import Kunde


@admin.register(Kunde)
class KundeAdmin(admin.ModelAdmin):
    list_display = ["kundennummer", "name", "typ", "ort", "aktiv"]
    search_fields = ["kundennummer", "name", "ort"]
    list_filter = ["typ", "aktiv"]
