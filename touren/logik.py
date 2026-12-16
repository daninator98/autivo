"""Tourplanung, Zustellung und Kommissionierliste."""
import base64
import binascii
from collections import OrderedDict
from datetime import timedelta
from decimal import Decimal

from django.core.files.base import ContentFile
from django.db.models import Max, Q
from django.utils import timezone

from belege.models import Beleg, Position

from .models import Fahrereinstellung, Stopp, Tourfahrt

FENSTER_TAGE = 14
MAX_UNTERSCHRIFT = 400 * 1024
FOTO_ENDUNGEN = ("jpg", "jpeg", "png", "webp", "heic", "heif")


class TourFehler(Exception):
    pass


def offene_belege(tour=None):
    """Abgeschlossene Lieferscheine/Rechnungen der letzten 14 Tage, die noch auf keiner (offenen oder erfolgreichen) Fahrt
    sind. Rechnungen zu Lieferscheinen zählen nicht (die Ware ist mit dem Lieferschein unterwegs)."""
    seit = timezone.localdate() - timedelta(days=FENSTER_TAGE)
    qs = (Beleg.objects.filter(status=Beleg.ABGESCHLOSSEN, typ__in=[Beleg.LIEFERSCHEIN, Beleg.RECHNUNG], datum__gte=seit,
                               kunde__isnull=False)
          .exclude(stopps__status__in=[Stopp.OFFEN, Stopp.GELIEFERT])
          .exclude(typ=Beleg.RECHNUNG, vorgaenger__typ=Beleg.LIEFERSCHEIN)
          .exclude(Q(typ=Beleg.RECHNUNG) & Q(positionen__quelle__beleg__typ=Beleg.LIEFERSCHEIN))
          .select_related("kunde").distinct().order_by("kunde__name", "datum"))
    if tour is not None:
        qs = qs.filter(kunde__wunschtour=tour)
    return qs


def fahrt_fuer(tour, datum):
    fahrt, _ = Tourfahrt.objects.get_or_create(tour=tour, datum=datum, defaults={"fahrer": tour.fahrer})
    return fahrt


def zuordnen(fahrt, belege):
    if fahrt.status == Tourfahrt.FERTIG:
        raise TourFehler("Die Fahrt ist schon beendet.")
    naechste = (fahrt.stopps.aggregate(m=Max("reihenfolge"))["m"] or 0) + 1
    neu = 0
    for b in belege:
        if b.status != Beleg.ABGESCHLOSSEN or b.typ not in (Beleg.LIEFERSCHEIN, Beleg.RECHNUNG):
            raise TourFehler(f"{b} kann nicht ausgeliefert werden (nur abgeschlossene Lieferscheine/Rechnungen).")
        if Stopp.objects.filter(beleg=b, status__in=[Stopp.OFFEN, Stopp.GELIEFERT]).exclude(fahrt=fahrt).exists():
            raise TourFehler(f"{b} ist schon auf einer anderen Fahrt.")
        _, angelegt = Stopp.objects.get_or_create(fahrt=fahrt, beleg=b, defaults={"reihenfolge": naechste})
        if angelegt:
            naechste += 1
            neu += 1
    return neu


def verschieben(stopp, richtung):
    stopps = list(stopp.fahrt.stopps.all())
    i = stopps.index(stopp)
    j = i - 1 if richtung == "hoch" else i + 1
    if 0 <= j < len(stopps):
        stopps[i], stopps[j] = stopps[j], stopps[i]
    for n, s in enumerate(stopps, start=1):
        if s.reihenfolge != n:
            Stopp.objects.filter(pk=s.pk).update(reihenfolge=n)


def _unterschrift_png(daten_url):
    praefix = "data:image/png;base64,"
    if not daten_url:
        return None
    if not daten_url.startswith(praefix):
        raise TourFehler("Unterschrift hat ein unbekanntes Format.")
    try:
        roh = base64.b64decode(daten_url[len(praefix):], validate=True)
    except (binascii.Error, ValueError):
        raise TourFehler("Unterschrift ist beschädigt.")
    if len(roh) > MAX_UNTERSCHRIFT or not roh.startswith(b"\x89PNG"):
        raise TourFehler("Unterschrift ist zu groß oder kein Bild.")
    return roh


def zustellen(stopp, status, benutzer, empfaenger="", unterschrift="", foto=None, notiz=""):
    if status not in dict(Stopp.STATUS) or status == Stopp.OFFEN:
        raise TourFehler("Unbekannter Status.")
    if stopp.erledigt:
        raise TourFehler("Dieser Stopp ist schon erledigt.")
    png = _unterschrift_png(unterschrift)
    if status == Stopp.GELIEFERT and not (png or foto):
        raise TourFehler("Bitte unterschreiben lassen oder ein Foto der abgestellten Ware machen.")
    stopp.status, stopp.empfaenger, stopp.notiz = status, empfaenger.strip()[:100], notiz.strip()[:300]
    stopp.zeit, stopp.fahrer = timezone.now(), benutzer
    stopp.angekommen_am = stopp.angekommen_am or stopp.zeit
    if png:
        stopp.unterschrift.save(f"stopp{stopp.pk}.png", ContentFile(png), save=False)
    if foto:
        endung = (foto.name.rsplit(".", 1)[-1] if "." in foto.name else "jpg").lower()
        if endung not in FOTO_ENDUNGEN or foto.size > 15 * 1024 * 1024:
            raise TourFehler("Foto bitte als JPG/PNG/HEIC, höchstens 15 MB.")
        stopp.foto.save(f"stopp{stopp.pk}.{endung}", foto, save=False)
    stopp.save()
    if status == Stopp.GELIEFERT:
        kisten_abgeben(stopp, benutzer)
    fahrt = stopp.fahrt
    if fahrt.status == Tourfahrt.GEPLANT:
        fahrt.status, fahrt.gestartet_am = Tourfahrt.UNTERWEGS, fahrt.gestartet_am or timezone.now()
        fahrt.save(update_fields=["status", "gestartet_am"])
    if fahrt.km_start is None and not any(not s.erledigt for s in fahrt.stopps.all()):
        fahrt.status, fahrt.beendet_am = Tourfahrt.FERTIG, timezone.now()
        fahrt.save(update_fields=["status", "beendet_am"])
    return stopp


def pickliste(fahrt):
    """-> (sammel: [{artikel, nummer, bezeichnung, lagerplatz, menge, einheit}], kisten: [(stopp, [positionen])])"""
    sammel = OrderedDict()
    kisten = []
    for s in fahrt.stopps.filter(beleg__isnull=False).select_related("beleg__kunde"):
        positionen = list(Position.objects.filter(beleg=s.beleg, ist_pfand=False).exclude(menge__lte=0)
                          .select_related("artikel__standard_lagerplatz").order_by("pos"))
        s.kisten_nummern = ", ".join(k.nummer for k in stopp_kisten(s))
        kisten.append((s, positionen))
        for p in positionen:
            schluessel = p.artikel_id or f"frei-{p.bezeichnung}"
            z = sammel.setdefault(schluessel, {"nummer": p.artikelnummer, "bezeichnung": p.bezeichnung, "einheit": p.einheit,
                                               "lagerplatz": str(p.artikel.standard_lagerplatz) if p.artikel and p.artikel.standard_lagerplatz else "",
                                               "menge": Decimal("0"), "kisten": []})
            z["menge"] += p.menge
            z["kisten"].append(s.reihenfolge)
    zeilen = sorted(sammel.values(), key=lambda z: (z["lagerplatz"] == "", z["lagerplatz"], z["nummer"]))
    return zeilen, kisten


# --- Fahrten mit Kunden-/Sonderstopps, Route, Kilometer (Fahrtenbuch) ----------------------------------------

def firmenadresse():
    from kern.models import Firma

    f = Firma.laden()
    return ", ".join(t for t in [f.strasse, f"{f.plz} {f.ort}".strip()] if t)


def start_von(fahrt):
    return fahrt.start_adresse or firmenadresse()


def ziel_von(fahrt):
    return fahrt.ziel_adresse or firmenadresse()


def _offen(fahrt):
    if fahrt.status == Tourfahrt.FERTIG:
        raise TourFehler("Die Fahrt ist schon beendet.")


def fahrt_anlegen(datum, fahrer=None, name="", fahrzeug=None, start="", ziel=""):
    return Tourfahrt.objects.create(datum=datum, fahrer=fahrer, name=name.strip()[:80] or "Fahrt", fahrzeug=fahrzeug,
                                    start_adresse=start.strip()[:200], ziel_adresse=ziel.strip()[:200])


def _naechste(fahrt):
    return (fahrt.stopps.aggregate(m=Max("reihenfolge"))["m"] or 0) + 1


def kunde_hinzufuegen(fahrt, kunde, belege=()):
    _offen(fahrt)
    if not (kunde.strasse or kunde.ort):
        raise TourFehler(f"{kunde.name} hat keine Adresse – bitte in den Kundendaten ergänzen.")
    s = Stopp.objects.create(fahrt=fahrt, art=Stopp.KUNDE, kunde=kunde, reihenfolge=_naechste(fahrt))
    belege_zuordnen(s, belege)
    return s


def sonderstopp_hinzufuegen(fahrt, zweck, adresse):
    _offen(fahrt)
    zweck, adresse = (zweck or "").strip()[:100], (adresse or "").strip()[:200]
    if not zweck or not adresse:
        raise TourFehler("Bitte Zweck und Adresse angeben.")
    return Stopp.objects.create(fahrt=fahrt, art=Stopp.SONDER, zweck=zweck, adresse_text=adresse, reihenfolge=_naechste(fahrt))


def belege_zuordnen(stopp, belege):
    """Lieferscheine/Aufträge des Kunden einem Kundenstopp zuordnen (nur Zuordnung, bucht nichts)."""
    for b in belege:
        if stopp.kunde_id is None or b.kunde_id != stopp.kunde_id:
            raise TourFehler(f"{b} gehört nicht zu diesem Kunden.")
        if b.typ not in (Beleg.LIEFERSCHEIN, Beleg.AUFTRAG, Beleg.RECHNUNG):
            raise TourFehler(f"{b}: nur Lieferscheine, Aufträge oder Rechnungen.")
    stopp.belege.add(*belege)


def kundenbelege(kunde):
    """Belege eines Kunden, die man einem Stopp zuordnen kann (letzte 30 Tage)."""
    seit = timezone.localdate() - timedelta(days=30)
    return (Beleg.objects.filter(kunde=kunde, typ__in=[Beleg.LIEFERSCHEIN, Beleg.AUFTRAG, Beleg.RECHNUNG], datum__gte=seit)
            .exclude(status=Beleg.ENTWURF).order_by("-datum")[:20])


def reihenfolge_setzen(fahrt, stopp_ids):
    """Drag & Drop: neue Reihenfolge als Liste von Stopp-IDs (erledigte bleiben vorne)."""
    _offen(fahrt)
    stopps = {s.pk: s for s in fahrt.stopps.all()}
    ids = [int(i) for i in stopp_ids if str(i).strip().isdigit() and int(i) in stopps]
    ids += [pk for pk in stopps if pk not in ids]
    erledigt = [pk for pk in ids if stopps[pk].erledigt]
    reihe = erledigt + [pk for pk in ids if pk not in erledigt]
    for n, pk in enumerate(reihe, start=1):
        if stopps[pk].reihenfolge != n:
            Stopp.objects.filter(pk=pk).update(reihenfolge=n)


def route_berechnen(fahrt, dienst=None):
    from . import routen

    stopps = [s.routen_adresse for s in fahrt.stopps.all() if s.routen_adresse]
    km, minuten = routen.berechnen(start_von(fahrt), stopps, ziel_von(fahrt), dienst)
    fahrt.km_berechnet, fahrt.fahrzeit_min = km, minuten
    fahrt.route_anbieter = (dienst or routen.anbieter()).name
    fahrt.save(update_fields=["km_berechnet", "fahrzeit_min", "route_anbieter"])
    _abweichung_pruefen(fahrt)
    return km, minuten


def optimieren(fahrt, dienst=None):
    """Kürzeste Reihenfolge der offenen Stopps (erledigte bleiben, wo sie sind), danach Route neu berechnen."""
    from . import routen

    _offen(fahrt)
    alle = list(fahrt.stopps.all())
    erledigt = [s for s in alle if s.erledigt]
    offen = [s for s in alle if not s.erledigt and s.routen_adresse]
    ohne = [s for s in alle if not s.erledigt and not s.routen_adresse]
    start = erledigt[-1].routen_adresse if erledigt and erledigt[-1].routen_adresse else start_von(fahrt)
    reihe = routen.optimieren(start, [s.routen_adresse for s in offen], ziel_von(fahrt), dienst)
    reihenfolge_setzen(fahrt, [s.pk for s in erledigt] + [offen[i].pk for i in reihe] + [s.pk for s in ohne])
    return route_berechnen(fahrt, dienst)


def navi_link(fahrt):
    from . import routen

    offene = [s.routen_adresse for s in fahrt.stopps.all() if not s.erledigt and s.routen_adresse]
    return routen.navi_link(start_von(fahrt), offene, ziel_von(fahrt))


def km_vorschlag(fahrzeug):
    return fahrzeug.km_stand if fahrzeug else None


def fahrt_starten(fahrt, benutzer, fahrzeug, km_start, luecke_bestaetigt=False):
    """Tacho bei Abfahrt (Pflicht). Start < letzter Endstand = Fehler; Lücke = Warnung (bestätigen, wird markiert)."""
    from .models import Fahrzeug
    from .zeiten import sperre_pruefen

    _offen(fahrt)
    sperre_pruefen(fahrt.datum)
    if fahrt.km_start is not None:
        raise TourFehler("Die Fahrt ist schon gestartet.")
    if not isinstance(fahrzeug, Fahrzeug):
        raise TourFehler("Bitte das Fahrzeug wählen.")
    if Fahrereinstellung.laden().scan_pflicht:
        fehlen = scan_stand(fahrt)["fehlen"]
        if fehlen:
            raise TourFehler(f"Vor der Abfahrt bitte alle Belege und Kisten scannen – es fehlen noch {len(fehlen)}: "
                             + ", ".join(getattr(b, "nummer", str(b)) for b in fehlen[:6]) + (" …" if len(fehlen) > 6 else ""))
    try:
        km = int(str(km_start).strip())
    except (TypeError, ValueError):
        raise TourFehler("Bitte den Kilometerstand vom Tacho eintragen.")
    if km < fahrzeug.km_stand:
        raise TourFehler(f"Der Kilometerstand ist kleiner als der letzte Stand des {fahrzeug.name} "
                         f"({fahrzeug.km_stand:,} km). Bitte Tacho prüfen.".replace(",", "."))
    hinweis = ""
    if km > fahrzeug.km_stand and fahrzeug.km_stand:
        luecke = km - fahrzeug.km_stand
        if not luecke_bestaetigt:
            raise LueckeFehler(f"Seit der letzten Fahrt fehlen {luecke} km (letzter Stand {fahrzeug.km_stand}). "
                               "Stimmt der Tacho? Dann bitte bestätigen – die Lücke wird vermerkt.")
        hinweis = f"Lücke von {luecke} km zum letzten Stand ({fahrzeug.km_stand})"
    fahrt.fahrzeug, fahrt.km_start, fahrt.km_hinweis = fahrzeug, km, hinweis
    fahrt.status, fahrt.gestartet_am = Tourfahrt.UNTERWEGS, fahrt.gestartet_am or timezone.now()
    fahrt.fahrer = fahrt.fahrer or benutzer
    fahrt.save(update_fields=["fahrzeug", "km_start", "km_hinweis", "status", "gestartet_am", "fahrer"])
    return fahrt


class LueckeFehler(TourFehler):
    """Startstand größer als letzter Endstand – nur nach Bestätigung."""


def fahrt_beenden(fahrt, km_ende):
    from .zeiten import sperre_pruefen

    sperre_pruefen(fahrt.datum)
    if fahrt.km_start is None:
        raise TourFehler("Bitte zuerst die Fahrt mit Kilometerstand starten.")
    try:
        km = int(str(km_ende).strip())
    except (TypeError, ValueError):
        raise TourFehler("Bitte den Kilometerstand vom Tacho eintragen.")
    if km <= fahrt.km_start:
        raise TourFehler(f"Der Endstand muss größer als der Startstand ({fahrt.km_start}) sein.")
    if km - fahrt.km_start > 2000:
        raise TourFehler("Mehr als 2.000 km an einem Tag? Bitte Tacho prüfen.")
    fahrt.km_ende, fahrt.status, fahrt.beendet_am = km, Tourfahrt.FERTIG, timezone.now()
    fahrt.save(update_fields=["km_ende", "status", "beendet_am"])
    if fahrt.fahrzeug and km > fahrt.fahrzeug.km_stand:
        fahrt.fahrzeug.km_stand = km
        fahrt.fahrzeug.save(update_fields=["km_stand"])
    _abweichung_pruefen(fahrt)
    return fahrt


def _abweichung_pruefen(fahrt):
    from .models import Fahrereinstellung

    if fahrt.km_gefahren is None or not fahrt.km_berechnet:
        return
    grenze = Fahrereinstellung.laden().km_abweichung_prozent
    abw = (Decimal(fahrt.km_gefahren) - fahrt.km_berechnet) / fahrt.km_berechnet * 100
    teile = [t for t in fahrt.km_hinweis.split(" · ") if t and not t.startswith("Abweichung")]
    if abs(abw) > grenze:
        teile.append(f"Abweichung {abw:+.0f} % zur berechneten Strecke ({fahrt.km_berechnet} km)")
    neu = " · ".join(teile)[:200]
    if neu != fahrt.km_hinweis:
        fahrt.km_hinweis = neu
        fahrt.save(update_fields=["km_hinweis"])


def ankommen(stopp, benutzer, notiz="", foto=None, unterschrift="", breite=None, laenge=None):
    """Kunden-/Sonderstopp abhaken (Uhrzeit = Serverzeit). Lieferstopps laufen über zustellen()."""
    from .models import Fahrereinstellung

    if stopp.art == Stopp.LIEFERUNG:
        raise TourFehler("Lieferungen bitte mit Unterschrift oder Foto zustellen.")
    if stopp.angekommen_am:
        raise TourFehler("Dieser Stopp ist schon abgehakt.")
    _offen(stopp.fahrt)
    png = _unterschrift_png(unterschrift)
    stopp.angekommen_am, stopp.fahrer, stopp.notiz = timezone.now(), benutzer, (notiz or "").strip()[:300]
    stopp.zeit = stopp.angekommen_am
    if png:
        stopp.unterschrift.save(f"stopp{stopp.pk}.png", ContentFile(png), save=False)
    if foto:
        endung = (foto.name.rsplit(".", 1)[-1] if "." in foto.name else "jpg").lower()
        if endung not in FOTO_ENDUNGEN or foto.size > 15 * 1024 * 1024:
            raise TourFehler("Foto bitte als JPG/PNG/HEIC, höchstens 15 MB.")
        stopp.foto.save(f"stopp{stopp.pk}.{endung}", foto, save=False)
    if Fahrereinstellung.laden().standort_beim_abhaken and breite and laenge:
        try:
            stopp.breite = Decimal(str(breite)).quantize(Decimal("0.000001"))
            stopp.laenge = Decimal(str(laenge)).quantize(Decimal("0.000001"))
        except Exception:  # noqa: BLE001 – ungültige Koordinaten einfach weglassen
            stopp.breite = stopp.laenge = None
    stopp.save()
    fahrt = stopp.fahrt
    if fahrt.status == Tourfahrt.GEPLANT:
        fahrt.status, fahrt.gestartet_am = Tourfahrt.UNTERWEGS, fahrt.gestartet_am or timezone.now()
        fahrt.save(update_fields=["status", "gestartet_am"])
    return stopp


# --- Planung im Büro: Fahrer zuteilen, offene Bestellungen einplanen ----------------------------------------

def fahrer_name(user):
    """„LW – Lothar Wagner“ für Fahrer mit Kürzel, sonst der Name des Benutzers."""
    if user is None:
        return ""
    p = getattr(user, "fahrer_profil", None)
    if p is not None:
        return f"{p.kuerzel} – {p.name}"
    return user.get_full_name() or user.username


def fahrer_auswahl():
    """Wer eine Fahrt bekommen kann: aktive Fahrer mit Kürzel, dann übrige Benutzer mit Rolle Fahrer."""
    from django.contrib.auth.models import User

    from .models import Fahrer

    liste = [(f.benutzer, f"{f.kuerzel} – {f.name}") for f in Fahrer.objects.filter(aktiv=True, benutzer__is_active=True)
             .select_related("benutzer")]
    schon = {u.pk for u, _ in liste}
    for u in User.objects.filter(is_active=True, groups__name="Fahrer").exclude(pk__in=schon).order_by("first_name", "username"):
        liste.append((u, u.get_full_name() or u.username))
    return liste


def planbare_belege():
    """Was ausgeliefert werden muss: abgeschlossene Lieferscheine/Rechnungen (wie bisher) und offene Aufträge der letzten
    60 Tage, die noch auf keiner Fahrt stehen."""
    from belege.logik import offene_auftraege

    seit = timezone.localdate() - timedelta(days=60)
    auftraege = (offene_auftraege().filter(kunde__isnull=False, datum__gte=seit)
                 .exclude(tourstopps_zugeordnet__isnull=False).exclude(stopps__isnull=False))
    liste = list(offene_belege().exclude(tourstopps_zugeordnet__isnull=False)) + list(auftraege)
    return sorted(liste, key=lambda b: (b.kunde.name.lower(), b.datum or timezone.localdate(), b.nummer or ""))


def belege_einplanen(fahrt, belege):
    """Lieferscheine/Rechnungen -> Lieferstopp (Zustellung mit Unterschrift); Aufträge -> Kundenstopp, ein Stopp je Kunde.
    -> Anzahl neuer Stopps"""
    _offen(fahrt)
    vorher = fahrt.stopps.count()
    zustellen = [b for b in belege if b.typ in (Beleg.LIEFERSCHEIN, Beleg.RECHNUNG)]
    if zustellen:
        zuordnen(fahrt, zustellen)
    auftraege = OrderedDict()
    for b in belege:
        if b.typ == Beleg.AUFTRAG and b.kunde_id:
            auftraege.setdefault(b.kunde, []).append(b)
    for kunde, liste in auftraege.items():
        stopp = fahrt.stopps.filter(art=Stopp.KUNDE, kunde=kunde, angekommen_am__isnull=True).first()
        if stopp is None:
            stopp = kunde_hinzufuegen(fahrt, kunde)
        belege_zuordnen(stopp, liste)
    return fahrt.stopps.count() - vorher


# --- Belege vor der Abfahrt scannen (Vollständigkeit) -----------------------------------------------------

def fahrt_belege(fahrt):
    """Alle Lieferbelege der Fahrt (Lieferungs-Stopps und den Kundenstopps zugeordnete Belege), in Stopp-Reihenfolge."""
    belege = []
    for s in fahrt.stopps.select_related("beleg__kunde").prefetch_related("belege__kunde").order_by("reihenfolge", "pk"):
        for b in ([s.beleg] if s.beleg_id else []) + list(s.belege.all()):
            if b not in belege:
                belege.append(b)
    return belege


def stopp_kisten(stopp):
    """Kisten, die an diesem Stopp abgegeben werden (über die Belege und deren Auftrag)."""
    from kisten.logik import belegungen_von

    kisten = []
    for b in ([stopp.beleg] if stopp.beleg_id else []) + list(stopp.belege.all()):
        for kb in belegungen_von(b):
            if kb.kiste not in kisten:
                kisten.append(kb.kiste)
    return kisten


def fahrt_kisten(fahrt):
    """[(kiste, beleg)] aller Kisten der Fahrt."""
    from kisten.logik import belegungen_von

    liste, gesehen = [], set()
    for b in fahrt_belege(fahrt):
        for kb in belegungen_von(b):
            if kb.kiste_id not in gesehen:
                gesehen.add(kb.kiste_id)
                liste.append((kb.kiste, b))
    return liste


def scan_stand(fahrt):
    """-> dict(belege=[(beleg, gescannt_am|None)], kisten=[(kiste, beleg, gescannt_am|None)], gescannt=n,
    fehlen=[beleg|kiste], vollstaendig=bool)"""
    from kisten.models import Kistenereignis

    gescannt = dict(fahrt.scans.values_list("beleg_id", "gescannt_am"))
    zeilen = [(b, gescannt.get(b.pk)) for b in fahrt_belege(fahrt)]
    k_gescannt = dict(Kistenereignis.objects.filter(fahrt=fahrt, art=Kistenereignis.TOUR).values_list("kiste_id", "zeit"))
    kisten = [(k, b, k_gescannt.get(k.pk)) for k, b in fahrt_kisten(fahrt)]
    fehlen = [b for b, z in zeilen if z is None] + [k for k, _, z in kisten if z is None]
    gesamt = len(zeilen) + len(kisten)
    return {"belege": zeilen, "kisten": kisten, "gescannt": gesamt - len(fehlen), "gesamt": gesamt, "fehlen": fehlen,
            "vollstaendig": not fehlen}


def beleg_scannen(fahrt, code, benutzer):
    """Scan einer Belegnummer (QR/Barcode auf dem Beleg oder getippt). -> (ok: bool, meldung)."""
    from .models import Belegscan

    code = (code or "").strip()
    if not code:
        return False, "Bitte Beleg scannen oder Nummer eingeben."
    from kisten import logik as kisten_logik

    kiste = kisten_logik.finde(code)
    if kiste is not None:
        return kiste_laden(fahrt, kiste, benutzer)
    beleg = Beleg.objects.filter(nummer__iexact=code).first()
    if beleg is None:
        return False, f"Beleg „{code}“ nicht gefunden."
    if beleg not in fahrt_belege(fahrt):
        andere = (Stopp.objects.filter(Q(beleg=beleg) | Q(belege=beleg)).exclude(fahrt=fahrt)
                  .select_related("fahrt").order_by("-fahrt__datum").first())
        wo = f" Er ist auf „{andere.fahrt.titel}“ eingeplant." if andere else " Er ist auf keiner Tour eingeplant."
        return False, f"⚠ {beleg.nummer} gehört nicht zu dieser Tour!{wo}"
    _, neu = Belegscan.objects.get_or_create(fahrt=fahrt, beleg=beleg, defaults={"benutzer": benutzer})
    kunde = f" ({beleg.kunde.name})" if beleg.kunde_id else ""
    return True, (f"✓ {beleg.nummer}{kunde} gescannt." if neu else f"{beleg.nummer} war schon gescannt.")


def kiste_laden(fahrt, kiste, benutzer):
    """Kiste beim Beladen gescannt: gehört sie zu dieser Tour? -> (ok, meldung)"""
    from kisten import logik as kisten_logik
    from kisten.models import Kiste, Kistenereignis

    beleg = next((b for k, b in fahrt_kisten(fahrt) if k.pk == kiste.pk), None)
    if beleg is None:
        b = kiste.belegung
        return False, f"⚠ Kiste {kiste} gehört nicht zu dieser Tour!" + (f" ({b.vorgang_text})" if b else " (leer)")
    if Kistenereignis.objects.filter(fahrt=fahrt, kiste=kiste, art=Kistenereignis.TOUR).exists():
        return True, f"Kiste {kiste} war schon gescannt."
    kisten_logik.status_setzen(kiste, Kiste.TOUR, Kistenereignis.TOUR, benutzer, fahrt=fahrt, text=beleg.nummer or "")
    return True, f"✓ Kiste {kiste} geladen ({beleg.kunde.name if beleg.kunde_id else beleg.nummer})."


def kisten_abgeben(stopp, benutzer):
    """Nach der Zustellung: Kisten des Stopps stehen jetzt beim Kunden (Leergut-Übersicht)."""
    from kisten import logik as kisten_logik
    from kisten.models import Kiste, Kistenereignis

    kunde = stopp.kunde or (stopp.beleg.kunde if stopp.beleg_id else None)
    for k in stopp_kisten(stopp):
        if k.status in (Kiste.BELEGT, Kiste.TOUR):
            kisten_logik.status_setzen(k, Kiste.KUNDE, Kistenereignis.ABGEGEBEN, benutzer, kunde=kunde, fahrt=stopp.fahrt)


def kisten_fuer_tour(fahrt, benutzer):
    """Jeder Stopp ohne Kiste bekommt die nächste freie (an den ersten Beleg des Stopps). -> Anzahl"""
    from kisten import logik as kisten_logik

    n = 0
    for s in fahrt.stopps.select_related("beleg").prefetch_related("belege").order_by("reihenfolge", "pk"):
        belege = ([s.beleg] if s.beleg_id else []) + list(s.belege.all())
        if not belege or stopp_kisten(s):
            continue
        try:
            kisten_logik.zuordnen(beleg=belege[0], benutzer=benutzer)
            n += 1
        except kisten_logik.KistenFehler as e:
            raise TourFehler(str(e)) from e
    return n
