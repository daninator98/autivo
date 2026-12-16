"""Terminplanung: freie Zeiten berechnen, buchen, verschieben, stornieren.

Freie Zeit = innerhalb der Öffnungszeiten, kein Feiertag, keine Sperrzeit, weniger gleichzeitige Termine als
Mitarbeiter, und ein passender Arbeitsplatz (Hebebühne bzw. Montageplatz) ist frei.
Doppelbuchungen verhindert eine Schreibsperre: Buchungen laufen nacheinander und prüfen die Belegung neu.
"""
import re
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import F, Value
from django.db.models.functions import Replace, Upper
from django.utils import timezone

from kunden.models import Fahrzeug, Kunde

from .feiertage import feiertag
from .models import Arbeitsplatz, Aufgabe, Einstellung, Oeffnungszeit, Reifensatz, Sperrzeit, Termin


class TerminFehler(Exception):
    pass


def _ueberlappt(a_von, a_bis, b_von, b_bis):
    return a_von < b_bis and b_von < a_bis


def lokal(tag, uhrzeit):
    return timezone.make_aware(datetime.combine(tag, uhrzeit))


def dauer(leistungen, einstellung=None):
    """Summe der Leistungsdauern, aufgerundet auf das Termin-Raster."""
    raster = (einstellung or Einstellung.laden()).raster_min or 15
    minuten = sum(l.dauer_min for l in leistungen) or raster
    return timedelta(minutes=-(-minuten // raster) * raster)


def passende_arbeitsplaetze(leistungen):
    """Hebebühnen-Arbeit nur auf Hebebühnen; Montage-Arbeit bevorzugt auf dem Montageplatz, sonst Hebebühne."""
    plaetze = list(Arbeitsplatz.objects.filter(aktiv=True))
    if any(l.arbeitsplatz_art == Arbeitsplatz.HEBEBUEHNE for l in leistungen):
        return [p for p in plaetze if p.art == Arbeitsplatz.HEBEBUEHNE]
    return sorted(plaetze, key=lambda p: (p.art != Arbeitsplatz.MONTAGE, p.reihenfolge, p.name))


def oeffnungsfenster(tag, einstellung=None):
    e = einstellung or Einstellung.laden()
    if feiertag(tag, e.bundesland):
        return []
    return [(lokal(tag, o.von), lokal(tag, o.bis)) for o in Oeffnungszeit.objects.filter(wochentag=tag.weekday())
            if o.bis > o.von]


def freie_zeiten(tag, leistungen, ausser=None, online=False, jetzt=None):
    """Liste (Beginn, Arbeitsplatz) aller freien Anfangszeiten an einem Tag."""
    e = Einstellung.laden()
    leistungen = list(leistungen)
    plaetze = passende_arbeitsplaetze(leistungen)
    fenster = oeffnungsfenster(tag, e)
    if not plaetze or not fenster:
        return []
    laenge = dauer(leistungen, e)
    raster = timedelta(minutes=e.raster_min or 15)
    tag_von, tag_bis = min(f[0] for f in fenster), max(f[1] for f in fenster)
    termine = list(Termin.objects.filter(status__in=Termin.BELEGEND, beginn__lt=tag_bis, ende__gt=tag_von)
                   .exclude(pk=getattr(ausser, "pk", None)).values("beginn", "ende", "arbeitsplatz_id"))
    sperren = list(Sperrzeit.objects.filter(von__lt=tag_bis, bis__gt=tag_von).values("von", "bis", "arbeitsplatz_id"))
    jetzt = jetzt or timezone.now()
    frueheste = jetzt + timedelta(hours=e.vorlauf_stunden) if online else jetzt
    if online and tag > timezone.localtime(jetzt).date() + timedelta(days=e.horizont_tage):
        return []
    ergebnis = []
    for von, bis in fenster:
        start = von
        while start + laenge <= bis:
            ende = start + laenge
            if start >= frueheste and not any(
                    s["arbeitsplatz_id"] is None and _ueberlappt(start, ende, s["von"], s["bis"]) for s in sperren):
                gleichzeitig = sum(1 for t in termine if _ueberlappt(start, ende, t["beginn"], t["ende"]))
                if not e.mitarbeiter_parallel or gleichzeitig < e.mitarbeiter_parallel:
                    for p in plaetze:
                        belegt = any(t["arbeitsplatz_id"] == p.pk and _ueberlappt(start, ende, t["beginn"], t["ende"])
                                     for t in termine)
                        gesperrt = any(s["arbeitsplatz_id"] == p.pk and _ueberlappt(start, ende, s["von"], s["bis"])
                                       for s in sperren)
                        if not belegt and not gesperrt:
                            ergebnis.append((start, p))
                            break
            start += raster
    return ergebnis


def tage_mit_freien_zeiten(leistungen, ab=None, anzahl=14, online=True, ausser=None):
    """Die nächsten Tage mit mindestens einer freien Zeit: [(datum, anzahl_freie)]."""
    e = Einstellung.laden()
    tag = ab or timezone.localdate()
    ergebnis, geprueft = [], 0
    while len(ergebnis) < anzahl and geprueft <= e.horizont_tage:
        n = len(freie_zeiten(tag, leistungen, ausser=ausser, online=online))
        if n:
            ergebnis.append((tag, n))
        tag += timedelta(days=1)
        geprueft += 1
    return ergebnis


def _schreibsperre():
    """Sperrt die Einstellungen-Zeile bis zum Ende der Transaktion – Buchungen laufen so streng nacheinander.

    Ein UPDATE sperrt in PostgreSQL die Zeile und holt in SQLite die Schreibsperre der Datenbank.
    """
    Einstellung.laden()
    Einstellung.objects.filter(pk=1).update(raster_min=F("raster_min"))


def _arbeitsplatz_fuer(beginn, leistungen, ausser=None, online=False):
    tag = timezone.localtime(beginn).date()
    for start, platz in freie_zeiten(tag, leistungen, ausser=ausser, online=online):
        if start == beginn:
            return platz
    raise TerminFehler("Diese Uhrzeit ist leider nicht mehr frei. Bitte eine andere wählen.")


def _vortag(tag, e):
    """Letzter Öffnungstag vor dem Termin (für „Reifen aus dem Lager holen“), höchstens heute."""
    heute = timezone.localdate()
    for i in range(1, 8):
        kandidat = tag - timedelta(days=i)
        if kandidat <= heute:
            return heute
        if oeffnungsfenster(kandidat, e):
            return kandidat
    return max(tag - timedelta(days=1), heute)


def _reifen_vorbereiten(termin, leistungen, reifensatz=None):
    if not any(l.reifenwechsel for l in leistungen):
        return
    satz = reifensatz
    if satz is None:
        qs = Reifensatz.objects.filter(kunde=termin.kunde, status__in=Reifensatz.IM_LAGER)
        if termin.fahrzeug_id:
            qs = qs.filter(fahrzeug=termin.fahrzeug) or qs.filter(fahrzeug__isnull=True)
        satz = qs.order_by("-eingelagert_am").first()
    if satz is None:
        return
    termin.reifensatz = satz
    termin.save(update_fields=["reifensatz"])
    _aufgabe_reifen(termin)


def _aufgabe_reifen(termin):
    termin.aufgaben.filter(art="reifen_holen", erledigt_am__isnull=True).delete()
    satz = termin.reifensatz
    if satz is None or not satz.im_lager:
        return
    beginn = timezone.localtime(termin.beginn)
    Aufgabe.objects.create(
        text=f"Reifen aus Lager holen – Platz {satz.lagerort} ({satz.kennzeichen or termin.kunde.name}, "
             f"Termin {beginn:%d.%m. %H:%M} Uhr)",
        faellig_am=_vortag(beginn.date(), Einstellung.laden()), termin=termin, reifensatz=satz, art="reifen_holen")


@transaction.atomic
def buchen(kunde, leistungen, beginn, fahrzeug=None, quelle=Termin.INTERN, anliegen="", benutzer=None,
           reifensatz=None):
    leistungen = list(leistungen)
    if not leistungen:
        raise TerminFehler("Bitte mindestens eine Leistung wählen.")
    _schreibsperre()
    e = Einstellung.laden()
    online = quelle == Termin.ONLINE
    platz = _arbeitsplatz_fuer(beginn, leistungen, online=online)
    termin = Termin.objects.create(
        kunde=kunde, fahrzeug=fahrzeug, arbeitsplatz=platz, beginn=beginn, ende=beginn + dauer(leistungen, e),
        anliegen=anliegen[:2000], quelle=quelle, erstellt_von=benutzer,
        status=Termin.ANGEFRAGT if online and not e.sofort_fest else Termin.GEBUCHT)
    termin.leistungen.set(leistungen)
    _reifen_vorbereiten(termin, leistungen, reifensatz)
    return termin


@transaction.atomic
def verschieben(termin, neuer_beginn, online=False):
    if termin.status not in Termin.BELEGEND:
        raise TerminFehler("Dieser Termin kann nicht mehr verschoben werden.")
    _schreibsperre()
    leistungen = list(termin.leistungen.all())
    platz = _arbeitsplatz_fuer(neuer_beginn, leistungen, ausser=termin, online=online)
    laenge = termin.ende - termin.beginn
    termin.beginn, termin.ende, termin.arbeitsplatz = neuer_beginn, neuer_beginn + laenge, platz
    termin.save(update_fields=["beginn", "ende", "arbeitsplatz"])
    if termin.reifensatz_id:
        _aufgabe_reifen(termin)
    return termin


@transaction.atomic
def stornieren(termin):
    if termin.status not in Termin.BELEGEND:
        raise TerminFehler("Dieser Termin ist nicht mehr aktiv.")
    termin.status = Termin.STORNIERT
    termin.save(update_fields=["status"])
    termin.aufgaben.filter(erledigt_am__isnull=True).delete()
    return termin


def kunde_darf_aendern(termin, jetzt=None):
    e = Einstellung.laden()
    jetzt = jetzt or timezone.now()
    return termin.status in Termin.BELEGEND and jetzt <= termin.beginn - timedelta(hours=e.storno_frist_stunden)


# --- Kunde bei der Online-Buchung finden oder anlegen -------------------------------------------------

def norm_kennzeichen(kz):
    return re.sub(r"[^0-9A-ZÄÖÜ]", "", (kz or "").upper())


def kennzeichen_schreibweise(kz):
    """„ms ab 123“ / „MS-AB123“ -> „MS-AB 123“ wenn eindeutig erkennbar, sonst Großschrift."""
    kz = (kz or "").strip().upper()
    m = re.fullmatch(r"([A-ZÄÖÜ]{1,3})[\s-]*([A-Z]{1,2})[\s-]*(\d{1,4}[EH]?)", kz)
    return f"{m[1]}-{m[2]} {m[3]}" if m else re.sub(r"\s+", " ", kz)[:15]


def kunde_fuer_buchung(name, email, mobil, kennzeichen, hersteller="", modell=""):
    """Bestehenden Kunden wiederverwenden, wenn Kennzeichen + (E-Mail oder Mobil) oder die E-Mail passen.

    Es werden nie Daten eines bestehenden Kunden angezeigt oder überschrieben – nur fehlendes ergänzt.
    Rückgabe (kunde, fahrzeug, sicher): sicher = neu angelegt oder über Kennzeichen + Kontakt erkannt. Nur dann
    dürfen Einwilligungen/Kontaktkanal aus der Buchung übernommen werden (nicht bei reiner E-Mail-Übereinstimmung).
    """
    email = (email or "").strip().lower()
    mobil_norm = re.sub(r"\D", "", mobil or "")
    kz = norm_kennzeichen(kennzeichen)
    kunde = fahrzeug = None
    sicher = False
    if kz:
        for f in (Fahrzeug.objects.select_related("kunde").filter(kunde__isnull=False, kunde__aktiv=True)
                  .annotate(kz_norm=Replace(Replace(Upper("kennzeichen"), Value(" "), Value("")), Value("-"), Value("")))
                  .filter(kz_norm=kz)):
            k = f.kunde
            if (email and k.email.lower() == email) or (mobil_norm and mobil_norm in {
                    re.sub(r"\D", "", k.mobil), re.sub(r"\D", "", k.telefon)} - {""}):
                kunde, fahrzeug, sicher = k, f, True
                break
    if kunde is None and email:
        kunde = Kunde.objects.filter(email__iexact=email, aktiv=True, typ=Kunde.PRIVAT).first()
    if kunde is None:
        kunde = Kunde.objects.create(name=name.strip()[:200], email=email, mobil=(mobil or "").strip()[:50],
                                     notiz="Angelegt über die Online-Terminbuchung")
        sicher = True
    else:
        geaendert = []
        if email and not kunde.email:
            kunde.email = email
            geaendert.append("email")
        if mobil and not kunde.mobil:
            kunde.mobil = mobil.strip()[:50]
            geaendert.append("mobil")
        if geaendert:
            kunde.save(update_fields=geaendert)
    if fahrzeug is None and kz:
        fahrzeug = next((f for f in kunde.fahrzeuge.all() if norm_kennzeichen(f.kennzeichen) == kz), None)
        if fahrzeug is None:
            fahrzeug = Fahrzeug.objects.create(kunde=kunde, kennzeichen=kennzeichen_schreibweise(kennzeichen),
                                               hersteller=hersteller.strip()[:80], modell=modell.strip()[:120])
    return kunde, fahrzeug, sicher
