"""Automatische Nachbestellung, sobald ein Artikel auf Bestand 0 fällt (Verkauf, Werkstatt-Entnahme, Korrektur, Inventur).

- Auslöser ist jede Abgangsbuchung in lager.buchen(); ein Fehler hier verhindert nie den Verkauf.
- Lieferant: Hauptlieferant des Artikels (bzw. der Marke), sonst das beste Angebot. Ohne Lieferant -> „Lieferant fehlt“.
- Keine Doppelbestellung: bereits bestellte, noch nicht gelieferte Mengen (auch Entwürfe) werden abgezogen.
- Menge: Standard-Bestellmenge des Artikels (sonst 1), auf die Bestelleinheit (VPE) aufgerundet; Minusbestand wird ausgeglichen.
- Firmendaten „Automatische Bestellung“: aus / nur vorbereiten (eine offene Sammelbestellung je Lieferant) / direkt senden.
"""
import logging
from decimal import Decimal

from django.db import transaction

from .models import AutoBestellung, Bestellposition, Bestellung, Lieferantenartikel, bestellt_offen

NULL = Decimal("0")
log = logging.getLogger(__name__)


def nach_buchung(bewegung):
    """Wird von lager.buchen() nach jeder Buchung aufgerufen. Nur Abgänge zählen."""
    if bewegung.menge >= 0:
        return None
    auslauf_pruefen(bewegung.artikel)
    from kern.models import Firma

    modus = Firma.laden().auto_bestellung
    if modus == Firma.AUTO_AUS:
        return None
    try:
        with transaction.atomic():  # Sicherungspunkt: ein Fehler hier rollt nur die Nachbestellung zurück
            return ausloesen(bewegung.artikel, modus, anlass=bewegung.text or bewegung.get_art_display())
    except Exception:  # noqa: BLE001 – Verkauf/Buchung darf nie an der Nachbestellung scheitern
        log.exception("Automatische Nachbestellung für %s fehlgeschlagen", bewegung.artikel_id)
        return None


def auslauf_pruefen(artikel):
    """Auslaufartikel ausverkauft -> inaktiv (taucht in Suche/Vorschlägen nicht mehr auf). -> True, wenn deaktiviert."""
    from artikel.models import Artikel

    if not (artikel.auslauf and artikel.aktiv) or artikel.bestand > 0:
        return False
    Artikel.objects.filter(pk=artikel.pk).update(aktiv=False)  # nur das Feld, ohne Suchindex/Preis-Logik
    artikel.aktiv = False
    log.info("Auslaufartikel %s ausverkauft – inaktiv gesetzt", artikel.artikelnummer)
    return True


def lieferant_und_angebot(artikel):
    """-> (Lieferant|None, Lieferantenartikel|None): Hauptlieferant zuerst, sonst bestes Angebot."""
    from .logik import bestes_angebot, hauptlieferant

    haupt = hauptlieferant(artikel)
    if haupt is not None:
        angebot = (Lieferantenartikel.objects.filter(lieferant=haupt, artikel=artikel).order_by("ek_netto").first())
        return haupt, angebot
    angebot = bestes_angebot(artikel)
    return (angebot.lieferant, angebot) if angebot else (None, None)


def bedarf(artikel):
    """Wie viel bei Bestand <= 0 bestellt werden muss (0 = nichts, schon genug unterwegs)."""
    bestand = artikel.bestand
    if bestand > 0:
        return NULL
    soll = artikel.auto_bestellmenge if artikel.auto_bestellmenge and artikel.auto_bestellmenge > 0 else Decimal("1")
    fehl = soll + max(-bestand, NULL) - bestellt_offen(artikel)
    return artikel.bestellmenge(fehl) if fehl > 0 else NULL


def ausloesen(artikel, modus=None, anlass="", benutzer=None):
    """Prüft den Artikel und legt ggf. eine Bestellposition an. -> AutoBestellung|None"""
    from artikel.models import Artikel
    from kern.models import Firma

    modus = modus or Firma.laden().auto_bestellung
    artikel = Artikel.objects.select_related("hauptlieferant").get(pk=artikel.pk)
    if not artikel.aktiv or artikel.auslauf or artikel.set_teile:
        return None  # Sets sind virtuell – bestellt werden die Bestandteile; Auslaufartikel nie
    menge = bedarf(artikel)
    if menge <= 0:
        return None
    lieferant, angebot = lieferant_und_angebot(artikel)
    offen_fehlt = AutoBestellung.objects.filter(artikel=artikel, status=AutoBestellung.LIEFERANT_FEHLT)
    if lieferant is None:
        vorhanden = offen_fehlt.first()
        if vorhanden:
            return vorhanden
        return AutoBestellung.objects.create(artikel=artikel, menge=menge, status=AutoBestellung.LIEFERANT_FEHLT,
                                             anlass=anlass[:200], meldung="Kein Hauptlieferant und kein Angebot hinterlegt.")
    offen_fehlt.update(status=AutoBestellung.ERLEDIGT)
    if modus == Firma.AUTO_SENDEN:
        bestellung = Bestellung.objects.create(lieferant=lieferant, erstellt_von=benutzer,
                                               bemerkung="Automatische Nachbestellung (Bestand 0)")
    else:
        from .logik import entwurf_fuer

        bestellung = entwurf_fuer(lieferant, benutzer)
    pos = bestellung.positionen.filter(artikel=artikel, kundenbeleg__isnull=True, werkstattauftrag__isnull=True).first()
    if pos:
        pos.menge += menge
        pos.save(update_fields=["menge"])
    else:
        pos = Bestellposition.objects.create(
            bestellung=bestellung, artikel=artikel, menge=menge,
            lieferanten_artnr=angebot.lieferanten_artnr if angebot else "",
            bezeichnung=(angebot.bezeichnung if angebot else f"{artikel.artikelnummer} {artikel.bezeichnung}")[:300],
            ek_netto=angebot.ek_netto if angebot else artikel.ek_netto)
    eintrag = AutoBestellung.objects.create(artikel=artikel, menge=menge, status=AutoBestellung.VORBEREITET,
                                            bestellposition=pos, anlass=anlass[:200],
                                            meldung=f"In Bestellung bei {lieferant} gelegt.")
    if modus == Firma.AUTO_SENDEN:
        transaction.on_commit(lambda: senden(bestellung.pk, eintrag.pk))
    return eintrag


def senden(bestellung_pk, eintrag_pk):
    """Nach dem Speichern: die automatische Bestellung an den Lieferanten senden (E-Mail/Schnittstelle)."""
    from .logik import EinkaufFehler, versenden

    bestellung = Bestellung.objects.get(pk=bestellung_pk)
    try:
        meldung = versenden(bestellung, None)
    except EinkaufFehler as e:
        AutoBestellung.objects.filter(pk=eintrag_pk).update(status=AutoBestellung.FEHLER, meldung=str(e)[:300])
        return False
    except Exception as e:  # noqa: BLE001 – z. B. Mailserver nicht erreichbar; Bestellung bleibt als Entwurf
        log.exception("Versand der automatischen Bestellung %s fehlgeschlagen", bestellung_pk)
        AutoBestellung.objects.filter(pk=eintrag_pk).update(status=AutoBestellung.FEHLER, meldung=str(e)[:300])
        return False
    AutoBestellung.objects.filter(pk=eintrag_pk).update(status=AutoBestellung.BESTELLT, meldung=meldung[:300])
    return True


def lieferant_fehlt():
    return AutoBestellung.objects.filter(status=AutoBestellung.LIEFERANT_FEHLT).select_related("artikel")
