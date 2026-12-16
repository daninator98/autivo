"""Saison-Erinnerungen für eingelagerte Reifen (Winter ab z. B. 01.10., Sommer ab 15.03.).

Läuft täglich (`manage.py erinnerungen`). Je Reifensatz und Jahr höchstens eine Erinnerung (Schlüssel).
Werbliche Nachricht: geht nur mit Einwilligung raus (siehe nachrichten.kanal_fuer).
"""
from datetime import date

from . import links, nachrichten
from .models import Einstellung, Reifensatz

FENSTER_TAGE = 45  # so lange nach dem Stichtag werden noch Erinnerungen verschickt (z. B. neue Kunden)


def stichtag(text, jahr):
    try:
        tag, monat = [int(x) for x in text.strip(" .").split(".")[:2]]
        return date(jahr, monat, tag)
    except (ValueError, TypeError):
        return None


def faellige_saison(heute=None):
    """-> 'winter', 'sommer' oder None."""
    heute = heute or date.today()
    e = Einstellung.laden()
    for saison, text in ((Reifensatz.WINTER, e.winter_ab), (Reifensatz.SOMMER, e.sommer_ab)):
        ab = stichtag(text, heute.year)
        if ab and 0 <= (heute - ab).days <= FENSTER_TAGE:
            return saison
    return None


def saison_erinnern(heute=None):
    """Vormerken für alle eingelagerten Sätze der fälligen Saison. -> Anzahl neu vorgemerkter Nachrichten."""
    heute = heute or date.today()
    saison = faellige_saison(heute)
    if saison is None:
        return 0
    e = Einstellung.laden()
    neu = 0
    saetze = (Reifensatz.objects.filter(saison=saison, status__in=Reifensatz.IM_LAGER, kunde__aktiv=True)
              .select_related("kunde", "fahrzeug"))
    for satz in saetze:
        schluessel = f"saison-{saison}-{satz.pk}-{heute.year}"
        details = f"Reifen: {satz.dimension}" if satz.dimension else ""
        if satz.profil_zu_gering(e):
            details += f"\nHinweis: Das Profil ist mit {satz.profil_min} mm gering – wir beraten Sie gern zu neuen Reifen."
        vorher = nachrichten.Nachricht.objects.filter(schluessel=schluessel).exists()
        nachrichten.einreihen(satz.kunde, f"saison_{saison}", reifensatz=satz, details=details.strip(),
                              link=links.einladung_link(satz.kunde, satz.fahrzeug, satz), schluessel=schluessel)
        neu += 0 if vorher else 1
    return neu
