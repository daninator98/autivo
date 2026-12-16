from django.contrib import admin

from .models import Firma, Nummernkreis, Protokoll


@admin.register(Firma)
class FirmaAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not Firma.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Nummernkreis)
class NummernkreisAdmin(admin.ModelAdmin):
    list_display = ["schluessel", "praefix", "naechste_nummer"]

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Protokoll)
class ProtokollAdmin(admin.ModelAdmin):
    list_display = ["zeit", "benutzer", "modell", "objekt_text", "aktion"]
    list_filter = ["modell", "aktion"]
    search_fields = ["objekt_text"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ---------- Benutzer: der letzte Administrator kann sich nicht aussperren ----------
from django import forms as _forms  # noqa: E402
from django.contrib.auth.admin import UserAdmin as _UserAdmin  # noqa: E402
from django.contrib.auth.forms import UserChangeForm as _UserChangeForm  # noqa: E402
from django.contrib.auth.models import User as _User  # noqa: E402
from django.db.models import Q as _Q  # noqa: E402

from .rollen import CHEF as _CHEF  # noqa: E402


def ist_admin(user):
    return user.is_active and (user.is_superuser or user.groups.filter(name=_CHEF).exists())


def andere_admins(user):
    """Aktive Administratoren (Superuser oder Chef) außer diesem Benutzer."""
    return _User.objects.filter(is_active=True).exclude(pk=user.pk).filter(
        _Q(is_superuser=True) | _Q(groups__name=_CHEF)).distinct().count()


class AutivoUserChangeForm(_UserChangeForm):
    def clean(self):
        daten = super().clean()
        u = self.instance
        if u.pk and ist_admin(u) and not andere_admins(u):
            bleibt = daten.get("is_active", u.is_active) and (
                daten.get("is_superuser", u.is_superuser) or any(g.name == _CHEF for g in (daten.get("groups") or [])))
            if not bleibt:
                raise _forms.ValidationError("Das ist der letzte Administrator: Er muss aktiv bleiben und Chef oder Superuser sein – "
                                             "sonst kann niemand mehr Benutzer und Rechte verwalten. Lege zuerst einen zweiten Administrator an.")
        return daten


class AutivoUserAdmin(_UserAdmin):
    form = AutivoUserChangeForm

    def has_delete_permission(self, request, obj=None):
        if obj is not None and ist_admin(obj) and not andere_admins(obj):
            return False
        return super().has_delete_permission(request, obj)

    def delete_queryset(self, request, queryset):
        rest = _User.objects.exclude(pk__in=queryset.values("pk"))
        if not any(ist_admin(u) for u in rest.filter(is_active=True)):
            from django.contrib import messages

            messages.error(request, "Abgebrochen: Danach gäbe es keinen Administrator mehr.")
            return
        super().delete_queryset(request, queryset)


admin.site.unregister(_User)
admin.site.register(_User, AutivoUserAdmin)
