from django.contrib import admin

from .models import Kasse, TseVorgang


@admin.register(Kasse)
class KasseAdmin(admin.ModelAdmin):
    list_display = ["name", "seriennummer", "tse_art", "trainingsmodus", "aktiv"]

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TseVorgang)
class TseVorgangAdmin(admin.ModelAdmin):
    list_display = ["erstellt", "kasse", "transaktionsnummer", "belegart", "status"]
    list_filter = ["kasse", "status", "belegart"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
