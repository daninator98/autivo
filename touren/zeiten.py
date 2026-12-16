"""Fahrer-Arbeitszeit: Anmeldung mit Kürzel + PIN, Arbeit beginnen/Pause/beenden, Erinnerung, Korrekturen, Monatssperre.

Regeln:
- Zeiten sind immer Serverzeit. Ohne Netz erfasste Aktionen bringen die Handyzeit mit, korrigiert um den beim letzten
  Kontakt gemessenen Versatz; sie werden als „ohne Netz erfasst“ markiert und auf Plausibilität geprüft.
- Läuft ein Tag länger als die eingestellte Zeit, wird erinnert und der Tag zur Prüfung markiert (kein Weiterzählen).
- Nachträgliche Änderungen nur durch den Chef über `korrigieren()` – immer mit Grund und Protokoll (`Zeitkorrektur`).
- Abgeschlossene Monate sind gesperrt; Entsperren nur durch den Chef, ebenfalls protokolliert.
"""
import secrets
from datetime import date, datetime, timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import Group, User
from django.db import transaction
from django.utils import timezone

from kern.rollen import FAHRER

from .models import Arbeitstag, Fahrer, Fahrereinstellung, Monatsabschluss, Pause, Zeitkorrektur

MAX_FEHLVERSUCHE = 5
SPERRE = timedelta(minutes=15)
OFFLINE_MAX_ALTER = timedelta(hours=48)
OFFLINE_ZUKUNFT = timedelta(minutes=2)


class ZeitFehler(Exception):
    pass


# --- Fahrer anlegen, PIN ------------------------------------------------------------------------------------

def pin_gueltig(pin):
    return isinstance(pin, str) and pin.isdigit() and 4 <= len(pin) <= 6


def pin_zu_einfach(pin):
    """Gleiche Ziffern (1111) oder aufsteigend/absteigend (1234, 9876)."""
    if len(set(pin)) == 1:
        return True
    schritte = {int(b) - int(a) for a, b in zip(pin, pin[1:])}
    return schritte in ({1}, {-1})


def start_pin():
    while True:
        pin = f"{secrets.randbelow(10 ** 6):06d}"
        if not pin_zu_einfach(pin):
            return pin


def pin_vorgabe_pruefen(pin):
    """Vom Chef vergebene PIN: 4–6 Ziffern, keine einfache Folge."""
    if not pin_gueltig(pin):
        raise ZeitFehler("Die PIN muss aus 4 bis 6 Ziffern bestehen.")
    if pin_zu_einfach(pin):
        raise ZeitFehler("Bitte keine einfache Folge wie 1111 oder 1234.")
    return pin


def kuerzel_pruefen(kuerzel):
    kuerzel = (kuerzel or "").strip().upper()
    if not (2 <= len(kuerzel) <= 6 and kuerzel.isalnum()):
        raise ZeitFehler("Kürzel: 2–6 Buchstaben oder Ziffern.")
    if Fahrer.objects.filter(kuerzel=kuerzel).exists():
        raise ZeitFehler(f"Das Kürzel {kuerzel} ist schon vergeben.")
    if User.objects.filter(username__iexact=kuerzel).exists():
        raise ZeitFehler(f"Es gibt schon einen Benutzer mit dem Namen {kuerzel} – bitte anderes Kürzel.")
    return kuerzel


@transaction.atomic
def fahrer_anlegen(kuerzel, vorname, nachname, pin=None, pin_aendern=True, benutzer=None, **felder):
    """Legt den Fahrer an (Rolle Fahrer). Ohne `benutzer` wird ein eigener Benutzer ohne Passwort erzeugt – Anmeldung dann
    nur mit Kürzel + PIN. Ohne `pin` erzeugt Autivo eine zufällige Start-PIN. -> (fahrer, pin) – PIN nur einmal anzeigen."""
    kuerzel = kuerzel_pruefen(kuerzel)
    pin = pin_vorgabe_pruefen(pin) if pin else start_pin()
    if benutzer is None:
        name = f"fahrer.{kuerzel.lower()}"
        if User.objects.filter(username=name).exists():
            raise ZeitFehler(f"Benutzer {name} gibt es schon.")
        benutzer = User(username=name, first_name=vorname, last_name=nachname)
        benutzer.set_unusable_password()
        benutzer.save()
    elif hasattr(benutzer, "fahrer_profil"):
        raise ZeitFehler(f"{benutzer.username} ist schon als Fahrer eingerichtet.")
    benutzer.groups.add(Group.objects.get_or_create(name=FAHRER)[0])
    f = Fahrer.objects.create(benutzer=benutzer, kuerzel=kuerzel, vorname=vorname, nachname=nachname,
                              pin_hash=make_password(pin), pin_aendern=pin_aendern, **felder)
    return f, pin


def mitarbeiter_anlegen(benutzer, kuerzel, vorname, nachname, **felder):
    """Zeiterfassung für einen Mitarbeiter mit eigenem Login (Theke, Lager, Werkstatt …): stempelt in der App
    „Mitarbeiter“, keine Fahrer-Rolle, keine PIN. -> Profil (Modell `Fahrer`)"""
    if benutzer is None:
        raise ZeitFehler("Bitte den Benutzer wählen, mit dem sich der Mitarbeiter anmeldet.")
    if hasattr(benutzer, "fahrer_profil"):
        raise ZeitFehler(f"{benutzer.username} hat schon eine Zeiterfassung.")
    kuerzel = kuerzel_pruefen(kuerzel)
    return Fahrer.objects.create(benutzer=benutzer, kuerzel=kuerzel, vorname=vorname, nachname=nachname, pin_hash="",
                                 pin_aendern=False, **felder)


def pin_zuruecksetzen(fahrer, pin=None, pin_aendern=True):
    pin = pin_vorgabe_pruefen(pin) if pin else start_pin()
    fahrer.pin_hash, fahrer.pin_aendern, fahrer.fehlversuche, fahrer.gesperrt_bis = make_password(pin), pin_aendern, 0, None
    fahrer.save(update_fields=["pin_hash", "pin_aendern", "fehlversuche", "gesperrt_bis"])
    return pin


def pin_pruefen(kuerzel, pin):
    """-> Fahrer oder ZeitFehler (mit Sperre nach mehreren Fehlversuchen). Meldung verrät nicht, was falsch war."""
    jetzt = timezone.now()
    f = Fahrer.objects.select_related("benutzer").filter(kuerzel=(kuerzel or "").strip().upper()).first()
    if f is None or not f.aktiv or not f.benutzer.is_active:
        check_password(pin or "", make_password("x"))  # gleiche Laufzeit wie ein echter Versuch
        raise ZeitFehler("Kürzel oder PIN falsch.")
    if f.gesperrt_bis and f.gesperrt_bis > jetzt:
        minuten = int((f.gesperrt_bis - jetzt).total_seconds() // 60) + 1
        raise ZeitFehler(f"Zu viele Fehlversuche – bitte in {minuten} Minuten noch einmal versuchen.")
    if not check_password(pin or "", f.pin_hash):
        f.fehlversuche += 1
        if f.fehlversuche >= MAX_FEHLVERSUCHE:
            f.fehlversuche, f.gesperrt_bis = 0, jetzt + SPERRE
        f.save(update_fields=["fehlversuche", "gesperrt_bis"])
        raise ZeitFehler("Kürzel oder PIN falsch.")
    if f.fehlversuche or f.gesperrt_bis:
        f.fehlversuche, f.gesperrt_bis = 0, None
        f.save(update_fields=["fehlversuche", "gesperrt_bis"])
    return f


def pin_aendern(fahrer, neu, wiederholung):
    if not pin_gueltig(neu):
        raise ZeitFehler("Die PIN muss aus 4 bis 6 Ziffern bestehen.")
    if neu != wiederholung:
        raise ZeitFehler("Die beiden PINs stimmen nicht überein.")
    if pin_zu_einfach(neu):
        raise ZeitFehler("Bitte keine einfache Folge wie 1111 oder 1234.")
    if check_password(neu, fahrer.pin_hash):
        raise ZeitFehler("Bitte eine neue PIN wählen.")
    fahrer.pin_hash, fahrer.pin_aendern = make_password(neu), False
    fahrer.save(update_fields=["pin_hash", "pin_aendern"])


def fahrer_von(user):
    if not getattr(user, "is_authenticated", False):
        return None
    try:
        return user.fahrer_profil
    except Fahrer.DoesNotExist:
        return None


# --- Monatssperre, Aufbewahrung ---------------------------------------------------------------------------

def monat_gesperrt(tag):
    return Monatsabschluss.objects.filter(jahr=tag.year, monat=tag.month).exists()


def sperre_pruefen(tag):
    if monat_gesperrt(tag):
        raise ZeitFehler(f"Der Monat {tag:%m/%Y} ist abgeschlossen. Änderungen nur nach Entsperren durch den Chef.")


def aufbewahrung_pruefen(tag, was):
    jahre = Fahrereinstellung.laden().aufbewahrung_jahre
    grenze = date(timezone.localdate().year - jahre, timezone.localdate().month, 1)
    if tag >= grenze:
        raise ZeitFehler(f"{was} vom {tag:%d.%m.%Y} liegt in der Aufbewahrungsfrist ({jahre} Jahre) und wird nicht gelöscht.")


# --- Stempeln -----------------------------------------------------------------------------------------------

def offener_tag(fahrer):
    return (Arbeitstag.objects.filter(fahrer=fahrer, ende__isnull=True)
            .exclude(status=Arbeitstag.BEENDET).prefetch_related("pausen").first())


def _zeitpunkt(offline_ms=None, versatz_ms=0, letzter=None):
    """Serverzeit – oder bei Offline-Nachtrag Handyzeit + gemessener Versatz (geprüft)."""
    jetzt = timezone.now()
    if offline_ms is None:
        return jetzt, False
    try:
        zeit = datetime.fromtimestamp((int(offline_ms) + int(versatz_ms or 0)) / 1000, tz=timezone.get_current_timezone())
    except (TypeError, ValueError, OverflowError, OSError):
        raise ZeitFehler("Ungültige Zeitangabe aus der App.")
    if zeit > jetzt + OFFLINE_ZUKUNFT:
        raise ZeitFehler("Die Zeit aus der App liegt in der Zukunft – bitte Uhrzeit am Handy prüfen.")
    if zeit < jetzt - OFFLINE_MAX_ALTER:
        raise ZeitFehler("Der Nachtrag ist älter als 48 Stunden – bitte im Büro nachtragen lassen.")
    if letzter and zeit < letzter:
        zeit = letzter  # Reihenfolge bleibt erhalten
    return min(zeit, jetzt), True


def _letzte_zeit(tag):
    zeiten = [tag.beginn] + [z for p in tag.pausen.all() for z in (p.beginn, p.ende) if z]
    return max(zeiten)


@transaction.atomic
def stempeln(fahrer, aktion, offline_ms=None, versatz_ms=0):
    """aktion: beginnen | pause | pause_ende | beenden. -> Arbeitstag"""
    Fahrer.objects.select_for_update().filter(pk=fahrer.pk).first()
    tag = offener_tag(fahrer)
    if aktion == "beginnen":
        if tag:
            raise ZeitFehler("Die Arbeitszeit läuft schon.")
        zeit, offline = _zeitpunkt(offline_ms, versatz_ms)
        sperre_pruefen(timezone.localtime(zeit).date())
        return Arbeitstag.objects.create(fahrer=fahrer, datum=timezone.localtime(zeit).date(), beginn=zeit, offline=offline)
    if tag is None:
        raise ZeitFehler("Es läuft gerade keine Arbeitszeit.")
    zeit, offline = _zeitpunkt(offline_ms, versatz_ms, _letzte_zeit(tag))
    offene_pause = next((p for p in tag.pausen.all() if p.ende is None), None)
    if aktion == "pause":
        if offene_pause:
            raise ZeitFehler("Die Pause läuft schon.")
        Pause.objects.create(arbeitstag=tag, beginn=zeit)
        if tag.status == Arbeitstag.LAEUFT:
            tag.status = Arbeitstag.PAUSE
    elif aktion == "pause_ende":
        if not offene_pause:
            raise ZeitFehler("Es läuft keine Pause.")
        offene_pause.ende = zeit
        offene_pause.save(update_fields=["ende"])
        if tag.status == Arbeitstag.PAUSE:
            tag.status = Arbeitstag.LAEUFT
    elif aktion == "beenden":
        if offene_pause:
            offene_pause.ende = zeit
            offene_pause.save(update_fields=["ende"])
        tag.ende = zeit
        if tag.status != Arbeitstag.PRUEFEN:
            tag.status = Arbeitstag.BEENDET
    else:
        raise ZeitFehler("Unbekannte Aktion.")
    tag.offline = tag.offline or offline
    tag.save(update_fields=["status", "ende", "offline"])
    return Arbeitstag.objects.prefetch_related("pausen").get(pk=tag.pk)


def zusammenfassung(tag):
    """Für „Arbeit beenden“: Arbeitszeit, Pausen, Touren und Kilometer des Tages."""
    from .models import Tourfahrt

    bis = tag.ende or timezone.now()
    fahrten = Tourfahrt.objects.filter(datum=tag.datum, fahrer=tag.fahrer.benutzer)
    km = sum(f.km_gefahren or 0 for f in fahrten)
    return {"netto": tag.netto_sekunden(bis) or 0, "pausen": tag.pausen_sekunden(bis), "fahrten": len(fahrten),
            "stopps": sum(f.stopps.count() for f in fahrten), "km": km}


def dauer_text(sekunden):
    if sekunden is None:
        return "–"
    minuten = int(round(sekunden / 60))
    return f"{minuten // 60}:{minuten % 60:02d}"


# --- Vergessen abzumelden -----------------------------------------------------------------------------------

def vergessene_pruefen(fahrer=None):
    """Tage, die länger als eingestellt laufen: erinnern und zur Prüfung markieren. -> Anzahl"""
    from kern import push

    stunden = Fahrereinstellung.laden().erinnerung_stunden
    grenze = timezone.now() - timedelta(hours=stunden)
    qs = Arbeitstag.objects.filter(ende__isnull=True, beginn__lt=grenze, erinnert_am__isnull=True,
                                   status__in=[Arbeitstag.LAEUFT, Arbeitstag.PAUSE]).select_related("fahrer__benutzer")
    if fahrer is not None:
        qs = qs.filter(fahrer=fahrer)
    n = 0
    for tag in qs:
        tag.status, tag.erinnert_am = Arbeitstag.PRUEFEN, timezone.now()
        tag.save(update_fields=["status", "erinnert_am"])
        push.an_benutzer(tag.fahrer.benutzer, "Arbeitszeit noch offen",
                         f"Seit {stunden} Stunden angemeldet – bitte „Arbeit beenden“ drücken.",
                         "/touren/fahrer/" if tag.fahrer.ist_fahrer else "/mitarbeiter/")
        n += 1
    return n


# --- Korrekturen (nur Chef) ---------------------------------------------------------------------------------

def _text(wert):
    if wert is None:
        return "–"
    if isinstance(wert, datetime):
        return timezone.localtime(wert).strftime("%d.%m.%Y %H:%M")
    return str(wert)


def _protokoll(objekt, pk, tag, fahrer, feld, alt, neu, grund, benutzer):
    Zeitkorrektur.objects.create(objekt=objekt, objekt_id=pk, datum=tag, fahrer=fahrer, feld=feld,
                                 alt=_text(alt)[:200], neu=_text(neu)[:200], grund=grund[:300], benutzer=benutzer)


def _grund(grund):
    grund = (grund or "").strip()
    if len(grund) < 3:
        raise ZeitFehler("Bitte einen Grund für die Änderung angeben.")
    return grund


@transaction.atomic
def korrigieren(tag, benutzer, grund, beginn, ende, pausen):
    """Arbeitstag ändern. pausen = [(pause_pk|None, beginn, ende|None, loeschen)]. Jede Änderung wird protokolliert."""
    grund = _grund(grund)
    sperre_pruefen(tag.datum)
    if beginn is None:
        raise ZeitFehler("Beginn fehlt.")
    if ende is not None and ende <= beginn:
        raise ZeitFehler("Das Ende muss nach dem Beginn liegen.")
    neu_datum = timezone.localtime(beginn).date()
    sperre_pruefen(neu_datum)
    geaendert = False
    for feld, neu in (("beginn", beginn), ("ende", ende)):
        alt = getattr(tag, feld)
        if alt != neu:
            _protokoll("arbeitstag", tag.pk, tag.datum, tag.fahrer, feld, alt, neu, grund, benutzer)
            setattr(tag, feld, neu)
            geaendert = True
    vorhanden = {p.pk: p for p in tag.pausen.all()}
    for pk, p_beginn, p_ende, loeschen in pausen:
        p = vorhanden.get(pk) if pk else None
        if pk and p is None:
            raise ZeitFehler("Unbekannte Pause.")
        if loeschen and p:
            _protokoll("pause", p.pk, tag.datum, tag.fahrer, "pause", f"{_text(p.beginn)}–{_text(p.ende)}", "gelöscht",
                       grund, benutzer)
            p.delete()
            geaendert = True
            continue
        if loeschen or p_beginn is None:
            continue
        if p_ende and p_ende <= p_beginn:
            raise ZeitFehler("Pausenende muss nach dem Pausenbeginn liegen.")
        if p_beginn < beginn or (ende and (p_ende or p_beginn) > ende):
            raise ZeitFehler("Pausen müssen innerhalb der Arbeitszeit liegen.")
        if p is None:
            p = Pause.objects.create(arbeitstag=tag, beginn=p_beginn, ende=p_ende)
            _protokoll("pause", p.pk, tag.datum, tag.fahrer, "pause", "–", f"{_text(p_beginn)}–{_text(p_ende)}", grund, benutzer)
            geaendert = True
        elif (p.beginn, p.ende) != (p_beginn, p_ende):
            _protokoll("pause", p.pk, tag.datum, tag.fahrer, "pause", f"{_text(p.beginn)}–{_text(p.ende)}",
                       f"{_text(p_beginn)}–{_text(p_ende)}", grund, benutzer)
            p.beginn, p.ende = p_beginn, p_ende
            p.save(update_fields=["beginn", "ende"])
            geaendert = True
    if not geaendert:
        raise ZeitFehler("Es wurde nichts geändert.")
    tag.datum = neu_datum
    tag.geaendert = True
    if tag.ende is not None:
        tag.status = Arbeitstag.BEENDET
    tag.save()
    return tag


@transaction.atomic
def nachtragen(fahrer, benutzer, grund, beginn, ende, pausen=()):
    """Vergessenen Arbeitstag im Büro anlegen (als geändert markiert, protokolliert)."""
    grund = _grund(grund)
    if beginn is None or ende is None or ende <= beginn:
        raise ZeitFehler("Bitte Beginn und Ende angeben (Ende nach Beginn).")
    tag_datum = timezone.localtime(beginn).date()
    sperre_pruefen(tag_datum)
    tag = Arbeitstag.objects.create(fahrer=fahrer, datum=tag_datum, beginn=beginn, ende=ende,
                                    status=Arbeitstag.BEENDET, geaendert=True)
    _protokoll("arbeitstag", tag.pk, tag_datum, fahrer, "nachtrag", "–", f"{_text(beginn)}–{_text(ende)}", grund, benutzer)
    for p_beginn, p_ende in pausen:
        if p_beginn and p_ende and beginn <= p_beginn < p_ende <= ende:
            Pause.objects.create(arbeitstag=tag, beginn=p_beginn, ende=p_ende)
            _protokoll("pause", None, tag_datum, fahrer, "pause", "–", f"{_text(p_beginn)}–{_text(p_ende)}", grund, benutzer)
    return tag


# --- Monatsabschluss ----------------------------------------------------------------------------------------

def offene_tage(jahr, monat):
    return Arbeitstag.objects.filter(datum__year=jahr, datum__month=monat).exclude(status=Arbeitstag.BEENDET)


@transaction.atomic
def monat_abschliessen(jahr, monat, benutzer):
    if Monatsabschluss.objects.filter(jahr=jahr, monat=monat).exists():
        raise ZeitFehler("Der Monat ist schon abgeschlossen.")
    if date(jahr, monat, 1) > timezone.localdate():
        raise ZeitFehler("Ein Monat in der Zukunft kann nicht abgeschlossen werden.")
    offen = offene_tage(jahr, monat).count()
    if offen:
        raise ZeitFehler(f"{offen} Arbeitstag(e) sind noch offen oder zu prüfen – bitte zuerst klären.")
    from .models import Tourfahrt

    ohne_km = Tourfahrt.objects.filter(datum__year=jahr, datum__month=monat, km_start__isnull=False, km_ende__isnull=True).count()
    if ohne_km:
        raise ZeitFehler(f"{ohne_km} Fahrt(en) haben noch keinen Kilometerstand am Ende.")
    return Monatsabschluss.objects.create(jahr=jahr, monat=monat, abgeschlossen_von=benutzer)


@transaction.atomic
def monat_entsperren(jahr, monat, benutzer, grund):
    grund = _grund(grund)
    m = Monatsabschluss.objects.filter(jahr=jahr, monat=monat).first()
    if m is None:
        raise ZeitFehler("Der Monat ist nicht abgeschlossen.")
    _protokoll("monat", None, date(jahr, monat, 1), None, "abschluss",
               f"abgeschlossen {_text(m.abgeschlossen_am)}", "entsperrt", grund, benutzer)
    m.delete()
