"""Signierte Links für Kunden (ohne Login): Termin verwalten, persönliche Buchungseinladung.

Die Signatur verhindert, dass jemand durch Hochzählen fremde Termine öffnet. Gültigkeit:
Termin-Links bis der Termin vorbei ist, Einladungen 180 Tage.
"""
from django.conf import settings
from django.core import signing
from django.urls import reverse

SALZ_TERMIN = "autivo.werkstatt.termin"
SALZ_EINLADUNG = "autivo.werkstatt.einladung"
EINLADUNG_TAGE = 180


def termin_token(termin):
    return signing.dumps(termin.pk, salt=SALZ_TERMIN)


def termin_aus_token(token):
    from .models import Termin

    try:
        pk = signing.loads(token, salt=SALZ_TERMIN)
    except signing.BadSignature:
        return None
    return Termin.objects.filter(pk=pk).select_related("kunde", "fahrzeug").first()


def einladung_token(kunde, fahrzeug=None, reifensatz=None):
    return signing.dumps({"k": kunde.pk, "f": getattr(fahrzeug, "pk", None), "r": getattr(reifensatz, "pk", None)},
                         salt=SALZ_EINLADUNG)


def einladung_aus_token(token):
    """-> (kunde, fahrzeug, reifensatz) oder None."""
    from kunden.models import Fahrzeug, Kunde

    from .models import Reifensatz

    try:
        d = signing.loads(token, salt=SALZ_EINLADUNG, max_age=EINLADUNG_TAGE * 86400)
    except (signing.BadSignature, signing.SignatureExpired):
        return None
    kunde = Kunde.objects.filter(pk=d.get("k"), aktiv=True).first()
    if kunde is None:
        return None
    fahrzeug = Fahrzeug.objects.filter(pk=d.get("f"), kunde=kunde).first() if d.get("f") else None
    satz = Reifensatz.objects.filter(pk=d.get("r"), kunde=kunde).first() if d.get("r") else None
    return kunde, fahrzeug, satz


def absolut(pfad):
    """Vollständige Adresse für Kunden. Ab Firma Nr. 2 mit /f/<kennung> davor (wählt die Datenbank der Firma)."""
    from plattform.mandant import oeffentlicher_praefix

    praefix = oeffentlicher_praefix()
    if praefix and not pfad.startswith(praefix + "/"):
        pfad = praefix + pfad
    return settings.OEFFENTLICHE_URL + pfad


def termin_link(termin):
    return absolut(reverse("termin_verwalten", args=[termin_token(termin)]))


def einladung_link(kunde, fahrzeug=None, reifensatz=None):
    return absolut(reverse("termin_buchen") + "?einladung=" + einladung_token(kunde, fahrzeug, reifensatz))


SALZ_FREIGABE = "autivo.werkstatt.zusatzarbeit"


def freigabe_token(zusatzarbeit):
    return signing.dumps(zusatzarbeit.pk, salt=SALZ_FREIGABE)


def zusatzarbeit_aus_token(token, max_tage=14):
    from .models import Zusatzarbeit

    try:
        pk = signing.loads(token, salt=SALZ_FREIGABE, max_age=max_tage * 86400)
    except (signing.BadSignature, signing.SignatureExpired):
        return None
    return Zusatzarbeit.objects.filter(pk=pk).select_related("auftrag__kunde", "auftrag__fahrzeug").first()


def freigabe_link(zusatzarbeit):
    return absolut(reverse("zusatz_freigabe", args=[freigabe_token(zusatzarbeit)]))
