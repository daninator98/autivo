"""Hält das zentrale Verzeichnis Benutzername → Firma aktuell, egal wo ein Benutzer angelegt oder umbenannt wird."""
from django.contrib.auth.models import User
from django.db import DatabaseError
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from . import mandant as mandanten


def _mandant():
    from .models import Mandant

    return Mandant.objects.filter(nr=mandanten.aktuelle_nr()).first()


@receiver(post_save, sender=User)
def benutzer_gespeichert(sender, instance, raw=False, **kwargs):
    if raw:
        return
    from .models import Anmeldename

    try:
        m = _mandant()
        if m is None:
            return
        name = instance.username.lower()
        if not Anmeldename.objects.filter(name=name).exists():
            Anmeldename.objects.create(name=name, mandant=m)
    except DatabaseError:
        pass


@receiver(post_delete, sender=User)
def benutzer_geloescht(sender, instance, **kwargs):
    from .models import Anmeldename

    try:
        Anmeldename.objects.filter(name=instance.username.lower(), mandant__nr=mandanten.aktuelle_nr()).delete()
    except DatabaseError:
        pass
