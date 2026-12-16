"""Hilfen für Tests mit mehreren Firmen."""
import shutil

from django.conf import settings

from . import mandant as mandanten


def firmen_verbindungen_schliessen():
    mandanten.verbindungen_schliessen()


def firmen_ordner_leeren():
    """Vor einem Testfall: alte Firmen-Datenbanken aus dem Temp-Ordner entfernen (Nummern werden neu vergeben)."""
    firmen_verbindungen_schliessen()
    ordner = settings.AUTIVO_MANDANTEN_DIR
    if "autivo-mandanten-" not in str(ordner):  # Sicherung: nie im echten daten/mandanten löschen
        raise RuntimeError("firmen_ordner_leeren nur im Testlauf")
    shutil.rmtree(ordner, ignore_errors=True)
    ordner.mkdir(parents=True, exist_ok=True)
