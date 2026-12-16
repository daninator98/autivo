"""Fehlerprotokoll für den Entwickler-Bereich: jeder HTTP-500-Fehler (Logger „django.request“) landet zusammengefasst
in plattform.Fehlermeldung. Nie Formulardaten oder Abfrage-Parameter speichern (können Kundendaten enthalten)."""
import hashlib
import logging
import traceback

from django.utils import timezone


class FehlerHandler(logging.Handler):
    def emit(self, record):
        try:
            if not record.exc_info or record.levelno < logging.ERROR:
                return
            request = getattr(record, "request", None)
            erfassen(record.exc_info, request)
        except Exception:  # noqa: BLE001 – das Protokoll darf nie selbst einen Fehler auslösen
            pass


def _mandant_nr(request):
    m = getattr(request, "mandant", None)
    return m.nr if m is not None else (1 if request is not None else None)


def erfassen(exc_info, request=None):
    from .models import Fehlermeldung

    typ, wert, tb = exc_info
    art = f"{typ.__module__}.{typ.__name__}" if typ else "Fehler"
    stapel = traceback.extract_tb(tb) if tb else []
    ort = next((f"{s.filename}:{s.lineno}" for s in reversed(stapel) if "site-packages" not in s.filename), "")
    pfad = (getattr(request, "path", "") or "")[:300]
    schluessel = hashlib.sha256(f"{art}|{ort}|{pfad}".encode()).hexdigest()
    text = "".join(traceback.format_exception(typ, wert, tb))[-6000:]
    jetzt = timezone.now()
    eintrag = Fehlermeldung.objects.filter(schluessel=schluessel).first()
    if eintrag is None:
        Fehlermeldung.objects.create(schluessel=schluessel, zuletzt=jetzt, mandant_nr=_mandant_nr(request), pfad=pfad,
                                     methode=getattr(request, "method", "") or "", art=art[:200], text=text)
    else:
        Fehlermeldung.objects.filter(pk=eintrag.pk).update(anzahl=eintrag.anzahl + 1, zuletzt=jetzt, text=text,
                                                           erledigt=False)
