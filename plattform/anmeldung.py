"""Anmeldung über alle Firmen: Der Benutzername bestimmt die Firma (zentrales Verzeichnis `Anmeldename`).
Fahrer-Kürzel sind nur innerhalb einer Firma eindeutig – dafür gibt es das Feld „Firmenkennung“ bzw. die zuletzt
benutzte Firma (Cookie)."""
from django.db import DatabaseError
from django.utils import timezone

from . import mandant as mandanten


def firma_waehlen(request):
    """Vor der Passwortprüfung auf die Datenbank der Firma umschalten, zu der der Name gehört."""
    from .models import Anmeldename, Mandant

    name = (request.POST.get("username") or "").strip().lower()
    kennung = (request.POST.get("firma") or "").strip().lower()
    m = None
    try:
        if kennung:
            m = Mandant.objects.select_related("grundpaket").filter(kennung=kennung).first()
        if m is None and name:
            eintrag = Anmeldename.objects.select_related("mandant__grundpaket").filter(name=name).first()
            m = eintrag.mandant if eintrag else None
    except DatabaseError:
        return
    if m is None or not m.db_bereit:
        return
    if m.nr != mandanten.aktuelle_nr():
        mandanten.umschalten(None if m.ist_haupt else m)
        request.mandant = m
    request.firma_cookie = m.nr


def angemeldet(request):
    """Nach erfolgreicher Anmeldung: Firma merken (Cookie) und „letzte Anmeldung“ für den Betreiber festhalten."""
    m = getattr(request, "mandant", None)
    if m is None:
        return
    request.firma_cookie = m.nr
    try:
        type(m).objects.filter(pk=m.pk).update(letzte_anmeldung=timezone.now())
    except DatabaseError:
        pass


def name_vergeben(name, ausser_eigene=True):
    """Ist der Benutzername schon bei einer ANDEREN Firma vergeben? (Benutzernamen sind plattformweit eindeutig.)"""
    from .models import Anmeldename

    try:
        e = Anmeldename.objects.filter(name=(name or "").strip().lower()).first()
    except DatabaseError:
        return False
    return e is not None and (not ausser_eigene or e.mandant.nr != mandanten.aktuelle_nr())
