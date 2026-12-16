"""Was nach Termin- und Auftragsereignissen passiert (eine Stelle für alle Seiten).

Werkstattauftrag anlegen/stornieren und Kunden benachrichtigen (Nachrichten gehen über die Warteschlange,
versendet wird im Hintergrund mit `manage.py nachrichten_senden`).
"""
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from .models import Auftrag, Termin


def _nachricht(kunde, ausloeser, **kw):
    from . import nachrichten

    return nachrichten.einreihen(kunde, ausloeser, **kw)


def _erinnerung_vormerken(termin):
    """24 h vorher erinnern – nur wenn der Termin dann noch mehr als 24 h entfernt ist."""
    from . import links

    zeitpunkt = termin.beginn - timedelta(hours=24)
    if zeitpunkt > timezone.now() + timedelta(minutes=30):
        _nachricht(termin.kunde, "termin_erinnerung", termin=termin, link=links.termin_link(termin),
                   senden_ab=zeitpunkt, schluessel=f"erinnerung-{termin.pk}-{termin.beginn:%Y%m%d%H%M}")


def _leistungen_text(termin):
    namen = [l.name for l in termin.leistungen.all()]
    return ("Leistungen: " + ", ".join(namen)) if namen else ""


def termin_gebucht(termin):
    """Gebuchter (bzw. bestätigter) Termin -> Werkstattauftrag + Bestätigung + Erinnerung.
    Anfragen bekommen erst nach Bestätigung einen Auftrag."""
    if termin.status == Termin.GEBUCHT:
        from . import links
        from .auftraege import aus_termin

        aus_termin(termin)
        _nachricht(termin.kunde, "termin_bestaetigt", termin=termin, link=links.termin_link(termin),
                   details=_leistungen_text(termin), schluessel=f"bestaetigt-{termin.pk}-{termin.beginn:%Y%m%d%H%M}")
        _erinnerung_vormerken(termin)


def termin_verschoben(termin):
    # der Auftrag liest Datum und Hebebühne aus dem Termin; alte Erinnerung verfällt beim Versand von selbst
    from . import links

    if termin.status == Termin.GEBUCHT:
        _nachricht(termin.kunde, "termin_verschoben", termin=termin, link=links.termin_link(termin),
                   schluessel=f"verschoben-{termin.pk}-{termin.beginn:%Y%m%d%H%M}")
        _erinnerung_vormerken(termin)


def termin_storniert(termin):
    from . import links

    _auftrag_beenden(termin)
    _nachricht(termin.kunde, "termin_storniert", termin=termin, link=links.absolut(reverse("termin_buchen")),
               schluessel=f"storniert-{termin.pk}")


def termin_nicht_erschienen(termin):
    _auftrag_beenden(termin)


def _auftrag_beenden(termin):
    """Noch nicht begonnene Aufträge werden mit dem Termin storniert."""
    auftrag = Auftrag.objects.filter(termin=termin).first()
    if auftrag and auftrag.status in (Auftrag.GEPLANT, Auftrag.ANGENOMMEN):
        from .auftraege import status_setzen

        status_setzen(auftrag, Auftrag.STORNIERT)


def auftrag_status(auftrag, alter_status):
    """Kunde erfährt „in Arbeit“ (einmal je Auftrag) und „fertig zur Abholung“."""
    if auftrag.status == Auftrag.IN_ARBEIT and alter_status in (Auftrag.GEPLANT, Auftrag.ANGENOMMEN):
        _nachricht(auftrag.kunde, "auftrag_in_arbeit", termin=auftrag.termin, auftrag=auftrag,
                   schluessel=f"in-arbeit-{auftrag.pk}")
    elif auftrag.status == Auftrag.FERTIG:
        from .auftraege import summen

        betrag = summen(auftrag)["brutto"]
        from kern.templatetags.autivo import euro

        details = f"Betrag: {euro(betrag)} (inkl. MwSt.)" if betrag else ""
        _nachricht(auftrag.kunde, "auftrag_fertig", termin=auftrag.termin, auftrag=auftrag, details=details,
                   schluessel=f"fertig-{auftrag.pk}")


def zusatzarbeit_angefragt(zusatzarbeit):
    from kern.templatetags.autivo import euro

    from . import links

    a = zusatzarbeit.auftrag
    _nachricht(a.kunde, "zusatzarbeit", termin=a.termin, auftrag=a, link=links.freigabe_link(zusatzarbeit),
               details=f"{zusatzarbeit.text}\nPreis: {euro(zusatzarbeit.betrag_brutto)} (inkl. MwSt.)",
               schluessel=f"zusatz-{zusatzarbeit.pk}")


def zusatzarbeit_entschieden(zusatzarbeit):
    pass  # Das Team sieht die Antwort auf der Tafel und im Auftrag
