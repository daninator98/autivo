"""Teile für Werkstattaufträge: bei der Terminbuchung erfassen, im Laden reservieren oder – wenn nicht am Lager –
sofort aus der Werkstatt beim Lieferanten bestellen (ohne dass im Laden jemand etwas tun muss).

Teilestatus je Position: reserviert → bestellt → geliefert → verbaut (bzw. „nicht bestellbar“ ohne Lieferant).
"""
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from .models import AuftragsPosition, TerminTeil

MENGE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(?:x|×|\*|stk\.?|stück)?\s+(.+?)\s*$", re.I)


def zeilen_lesen(text, limit=20):
    """„2x 0986494104“, „2 Bremsbeläge“ oder „Ölfilter“ -> [(Menge, Eingabe)]"""
    ergebnis = []
    for zeile in (text or "").replace(";", "\n").splitlines():
        zeile = zeile.strip()
        if not zeile:
            continue
        menge, eingabe = Decimal("1"), zeile
        m = MENGE.match(zeile)
        if m:
            try:
                menge, eingabe = Decimal(m.group(1).replace(",", ".")), m.group(2)
            except InvalidOperation:
                pass
        if menge > 0:
            ergebnis.append((min(menge, Decimal("99")), eingabe[:200]))
        if len(ergebnis) >= limit:
            break
    return ergebnis


def termin_teile_speichern(termin, text):
    """Teile aus dem Buchungsformular am Termin festhalten (Artikel, wenn eindeutig erkannt)."""
    from einkauf import codes

    angelegt = []
    for menge, eingabe in zeilen_lesen(text):
        treffer = codes.finde(eingabe, limit=2)
        angelegt.append(TerminTeil.objects.create(termin=termin, artikel=treffer[0] if len(treffer) == 1 else None,
                                                  text=eingabe, menge=menge))
    return angelegt


def _werktag(tag):
    while tag.weekday() >= 5:
        tag += timedelta(days=1)
    return tag


def voraussichtlich(angebot, lieferant, heute=None):
    tage = angebot.tage if angebot is not None else (lieferant.lieferzeit_tage if lieferant else 1)
    return _werktag((heute or timezone.localdate()) + timedelta(days=max(int(tage or 0), 0)))


@transaction.atomic
def bestellen(auftrag, position, menge, benutzer=None):
    """Fehlmenge eines Teils sofort beim Lieferanten bestellen; die Bestellung ist mit dem Auftrag verknüpft.
    -> Meldung für den Benutzer"""
    from einkauf.automatik import lieferant_und_angebot
    from einkauf.logik import EinkaufFehler, versenden
    from einkauf.models import AutoBestellung, Bestellposition, Bestellung

    artikel = position.artikel
    lieferant, angebot = lieferant_und_angebot(artikel)
    if lieferant is None:
        position.teilestatus = AuftragsPosition.FEHLT
        position.save(update_fields=["teilestatus"])
        AutoBestellung.objects.create(artikel=artikel, menge=menge, status=AutoBestellung.LIEFERANT_FEHLT,
                                      anlass=f"Werkstattauftrag {auftrag.nummer}",
                                      meldung="Kein Lieferant hinterlegt – bitte im Einkauf bestellen.")
        return f"{artikel.bezeichnung}: kein Lieferant hinterlegt – steht im Einkauf unter „Lieferant fehlt“."
    kz = f" / {auftrag.fahrzeug.kennzeichen}" if auftrag.fahrzeug_id and auftrag.fahrzeug.kennzeichen else ""
    bestellung = Bestellung.objects.create(lieferant=lieferant, erstellt_von=benutzer,
                                           bemerkung=f"Werkstattauftrag {auftrag.nummer}{kz}")
    Bestellposition.objects.create(
        bestellung=bestellung, artikel=artikel, menge=artikel.bestellmenge(menge), werkstattauftrag=auftrag,
        lieferanten_artnr=angebot.lieferanten_artnr if angebot else "",
        bezeichnung=(angebot.bezeichnung if angebot else f"{artikel.artikelnummer} {artikel.bezeichnung}")[:300],
        ek_netto=angebot.ek_netto if angebot else artikel.ek_netto)
    try:
        meldung = versenden(bestellung, benutzer)
    except EinkaufFehler as e:
        meldung = f"Bestellung {bestellung} als Entwurf angelegt – automatisch senden ging nicht: {e}"
    position.teilestatus = AuftragsPosition.BESTELLT
    position.liefertermin = voraussichtlich(angebot, lieferant)
    position.save(update_fields=["teilestatus", "liefertermin"])
    return f"{artikel.bezeichnung}: bei {lieferant} bestellt, voraussichtlich {position.liefertermin:%d.%m.%Y}. {meldung}"


def teil_mit_beschaffung(auftrag, artikel, menge, benutzer=None):
    """Teil in den Auftrag: reservieren, Fehlmenge sofort bestellen. -> (position, meldung|None)"""
    from .auftraege import teil_hinzufuegen

    position, fehlt = teil_hinzufuegen(auftrag, artikel, menge)
    if fehlt <= 0:
        return position, None
    return position, bestellen(auftrag, position, fehlt, benutzer)


def verspaetet(position):
    """Kommt das Teil voraussichtlich erst nach dem Termin?"""
    termin = getattr(position.auftrag, "termin", None)
    return bool(position.teilestatus == AuftragsPosition.BESTELLT and position.liefertermin and termin
                and position.liefertermin > timezone.localdate(termin.beginn))


def geliefert(auftrag, artikel):
    """Wareneingang: bestellte Teile dieses Auftrags stehen jetzt auf „geliefert“ (+ Push an die Werkstatt)."""
    n = AuftragsPosition.objects.filter(auftrag=auftrag, artikel=artikel, teilestatus__in=[
        AuftragsPosition.BESTELLT, AuftragsPosition.FEHLT]).update(teilestatus=AuftragsPosition.GELIEFERT)
    if n:
        from kern import push
        from kern.rollen import WERKSTATT

        push.an_rollen([WERKSTATT], "Teil eingetroffen", f"{artikel.bezeichnung} für Auftrag {auftrag}",
                       f"/werkstatt/auftrag/{auftrag.pk}/")
    return n


def verbaut(auftrag):
    return auftrag.positionen.filter(teilestatus__in=[AuftragsPosition.RESERVIERT, AuftragsPosition.GELIEFERT]).update(
        teilestatus=AuftragsPosition.VERBAUT)


def warten_auf_teile(artikel=None):
    """Offene Werkstattaufträge, die auf bestellte Teile warten (frühester Termin zuerst)."""
    from .models import Auftrag

    qs = (AuftragsPosition.objects.filter(teilestatus__in=[AuftragsPosition.BESTELLT, AuftragsPosition.FEHLT],
                                          auftrag__status__in=Auftrag.OFFEN)
          .select_related("auftrag__termin", "auftrag__kunde", "auftrag__fahrzeug"))
    if artikel is not None:
        qs = qs.filter(artikel=artikel)
    return sorted(qs, key=lambda p: (p.auftrag.termin.beginn if p.auftrag.termin_id else p.auftrag.angelegt, p.pk))
