"""Werkstatt-Tagesübersicht fürs Dashboard (Kachel „Heute in der Werkstatt“): Termine, Aufträge, Aufgaben, Nachrichten, Tagesumsatz."""
from datetime import time, timedelta

from django.db.models import Count
from django.utils import timezone

from .models import Aufgabe, Auftrag, Nachricht, Termin
from .termine import lokal

OFFEN = [Auftrag.GEPLANT, Auftrag.ANGENOMMEN, Auftrag.IN_ARBEIT, Auftrag.WARTET_TEILE, Auftrag.FERTIG]


def heute(tag=None):
    tag = tag or timezone.localdate()
    von, bis = lokal(tag, time(0)), lokal(tag + timedelta(days=1), time(0))
    termine = list(Termin.objects.filter(beginn__gte=von, beginn__lt=bis, status__in=Termin.BELEGEND + [Termin.ERLEDIGT])
                   .select_related("kunde", "fahrzeug", "arbeitsplatz").prefetch_related("leistungen").order_by("beginn"))
    jetzt = timezone.now()
    je_status = dict(Auftrag.objects.filter(status__in=OFFEN).values_list("status").annotate(n=Count("pk")))
    return {
        "tag": tag,
        "termine": termine,
        "termine_offen": sum(1 for t in termine if t.status in Termin.BELEGEND and t.ende > jetzt),
        "anfragen": Termin.objects.filter(status=Termin.ANGEFRAGT, beginn__gte=jetzt).count(),
        "auftraege": [(s, n, je_status.get(s, 0)) for s, n in Auftrag.STATUS if s in OFFEN],
        "abholbereit": list(Auftrag.objects.filter(status=Auftrag.FERTIG).select_related("kunde", "fahrzeug")[:6]),
        "wartet_teile": list(Auftrag.objects.filter(status=Auftrag.WARTET_TEILE).select_related("kunde", "fahrzeug")[:6]),
        "aufgaben": list(Aufgabe.objects.filter(erledigt_am__isnull=True, faellig_am__lte=tag).select_related("termin__kunde")[:8]),
        "nachrichten_wartend": Nachricht.objects.filter(status=Nachricht.WARTEND, senden_ab__isnull=True).count()
        + Nachricht.objects.filter(status=Nachricht.WARTEND, senden_ab__lte=jetzt).count(),
        "nachrichten_fehler": Nachricht.objects.filter(status=Nachricht.FEHLER).count(),
    }


def umsatz_heute(tag=None):
    """Umsatz netto und Rohertrag des Tages aus Rechnungen und Kassenbons (Gutschriften mindern)."""
    from belege import auswertung

    tag = tag or timezone.localdate()
    zeilen = auswertung.auswerten(tag, tag)
    return auswertung.summe(zeilen)
