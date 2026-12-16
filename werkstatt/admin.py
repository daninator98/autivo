from django.contrib import admin

from .models import Arbeitsplatz, Einstellung, Leistung, LeistungsTeil, Oeffnungszeit, Reifenlagerort, Sperrzeit, Vorlage


@admin.register(Einstellung)
class EinstellungAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not Einstellung.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


class LeistungsTeilInline(admin.TabularInline):
    model = LeistungsTeil
    autocomplete_fields = ["artikel"]
    extra = 1


@admin.register(Leistung)
class LeistungAdmin(admin.ModelAdmin):
    list_display = ["name", "dauer_min", "preis_ab", "arbeitsplatz_art", "reifenwechsel", "online_buchbar", "aktiv"]
    list_editable = ["online_buchbar", "aktiv"]
    inlines = [LeistungsTeilInline]


@admin.register(Arbeitsplatz)
class ArbeitsplatzAdmin(admin.ModelAdmin):
    list_display = ["name", "art", "reihenfolge", "aktiv"]


admin.site.register(Oeffnungszeit)
admin.site.register(Sperrzeit)


@admin.register(Reifenlagerort)
class ReifenlagerortAdmin(admin.ModelAdmin):
    list_display = ["code", "halle", "regal", "ebene", "platz", "aktiv"]
    list_filter = ["halle", "aktiv"]


@admin.register(Vorlage)
class VorlageAdmin(admin.ModelAdmin):
    list_display = ["ausloeser", "aktiv", "betreff", "whatsapp_vorlage"]
