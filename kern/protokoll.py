"""Hängt das Änderungsprotokoll an beliebige Modelle."""
from decimal import Decimal

from django.db.models.signals import post_delete, post_save, pre_save

from .middleware import aktueller_benutzer

# Nie protokollieren: Passwort-Hashes und reine Technikfelder
AUSGENOMMEN = {"password", "last_login", "geaendert"}


def _werte(obj):
    werte = {}
    for feld in obj._meta.concrete_fields:
        if feld.name in AUSGENOMMEN:
            continue
        wert = getattr(obj, feld.attname)
        if isinstance(wert, Decimal):
            wert = str(wert)
        elif hasattr(wert, "isoformat"):
            wert = wert.isoformat()
        elif wert is not None and not isinstance(wert, (str, int, float, bool, list, dict)):
            wert = str(wert)  # z. B. Dateifelder
        werte[str(feld.verbose_name)] = wert
    return werte


def _schreibe(obj, aktion, aenderungen):
    from .models import Protokoll

    Protokoll.objects.create(
        benutzer=aktueller_benutzer(),
        aktion=aktion,
        modell=str(obj._meta.verbose_name),
        objekt_id=str(obj.pk),
        objekt_text=str(obj)[:300],
        aenderungen=aenderungen,
    )


def _vorher(sender, instance, **kwargs):
    instance._protokoll_vorher = None
    if instance.pk:
        alt = sender.objects.filter(pk=instance.pk).first()
        if alt is not None:
            instance._protokoll_vorher = _werte(alt)


def _nachher(sender, instance, created, **kwargs):
    vorher = getattr(instance, "_protokoll_vorher", None)
    if created or vorher is None:
        _schreibe(instance, "angelegt", {})
        return
    neu = _werte(instance)
    diff = {k: [vorher.get(k), v] for k, v in neu.items() if vorher.get(k) != v}
    if diff:
        _schreibe(instance, "geändert", diff)


def _geloescht(sender, instance, **kwargs):
    _schreibe(instance, "gelöscht", {})


def registriere(*modelle):
    for modell in modelle:
        uid = f"protokoll-{modell._meta.label}"
        pre_save.connect(_vorher, sender=modell, dispatch_uid=uid + "-pre")
        post_save.connect(_nachher, sender=modell, dispatch_uid=uid + "-post")
        post_delete.connect(_geloescht, sender=modell, dispatch_uid=uid + "-del")
