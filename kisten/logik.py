"""Kistenkommissionierung.

Ein Vorgang (Kundenbeleg – meist der Auftrag – oder ein Werkstattauftrag) bekommt eine oder mehrere Kisten.
Beim Packen wird die Kiste und dann jeder Artikel gescannt; Autivo prüft gegen die Positionen des Vorgangs.
Folgebelege (Lieferschein, Rechnung) finden die Kisten über die Belegkette.
"""
import re
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Kiste, Kistenbelegung, Kistenereignis, Kisteninhalt

NULL = Decimal("0")


class KistenFehler(Exception):
    pass


# --- Kisten anlegen / finden ---------------------------------------------------------------------------------

def nummer_text(praefix, n, stellen=3):
    return f"{praefix}{n:0{stellen}d}"


@transaction.atomic
def anlegen(praefix, von, bis, farbe="", bereich="", benutzer=None):
    """Kisten in Serie anlegen, z. B. K-001 … K-200. Vorhandene Nummern werden übersprungen. -> Anzahl neu."""
    if von < 1 or bis < von or bis - von > 999:
        raise KistenFehler("Bitte einen Bereich von höchstens 1000 Kisten angeben (z. B. 1 bis 200).")
    stellen = max(3, len(str(bis)))
    neu = 0
    for n in range(von, bis + 1):
        k, angelegt = Kiste.objects.get_or_create(nummer=nummer_text(praefix, n, stellen),
                                                  defaults={"farbe": farbe, "bereich": bereich})
        if angelegt:
            Kistenereignis.objects.create(kiste=k, art=Kistenereignis.ANGELEGT, benutzer=benutzer)
            neu += 1
    return neu


def finde(code):
    """Kiste zu gescanntem/getipptem Code (Groß-/Kleinschreibung, „KISTE:“-Präfix und Leerzeichen egal)."""
    code = re.sub(r"^KISTE:", "", (code or "").strip(), flags=re.I).replace(" ", "")
    if not code:
        return None
    return Kiste.objects.filter(nummer__iexact=code, aktiv=True).first()


def naechste_freie(farbe="", bereich=""):
    qs = Kiste.objects.filter(aktiv=True, status__in=[Kiste.FREI, Kiste.ZURUECK])
    if farbe:
        qs = qs.filter(farbe=farbe)
    if bereich:
        qs = qs.filter(bereich=bereich)
    return qs.order_by("nummer").first()


# --- Vorgang ↔ Kiste ------------------------------------------------------------------------------------------

def _vorgang_filter(beleg=None, werkstattauftrag=None):
    if werkstattauftrag is not None:
        return {"werkstattauftrag": werkstattauftrag}
    return {"beleg": beleg}


def kette_ids(beleg):
    """Beleg und alle Vorgänger (Auftrag → Lieferschein → Rechnung): die Kisten hängen meist am Auftrag."""
    ids, b = [], beleg
    while b is not None and len(ids) < 10:
        ids.append(b.pk)
        b = b.vorgaenger
    return ids


def belegungen_von(beleg=None, werkstattauftrag=None, nur_aktiv=True):
    qs = Kistenbelegung.objects.select_related("kiste")
    if werkstattauftrag is not None:
        qs = qs.filter(werkstattauftrag=werkstattauftrag)
    else:
        qs = qs.filter(beleg_id__in=kette_ids(beleg))
    if nur_aktiv:
        qs = qs.filter(beendet_am__isnull=True)
    return list(qs.order_by("nr", "pk"))


def kisten_text(beleg=None, werkstattauftrag=None):
    """„K-047, K-048“ für Druck und Hinweise ('' ohne Kisten) – auch bereits zurückgegebene Kisten des Vorgangs."""
    return ", ".join(dict.fromkeys(b.kiste.nummer for b in belegungen_von(beleg, werkstattauftrag, nur_aktiv=False)))


@transaction.atomic
def zuordnen(beleg=None, werkstattauftrag=None, code="", benutzer=None, farbe="", bereich=""):
    """Kiste für den Vorgang: gescannt (code) oder die nächste freie. -> Kistenbelegung"""
    if (beleg is None) == (werkstattauftrag is None):
        raise KistenFehler("Bitte genau einen Auftrag angeben.")
    if beleg is not None and beleg.typ not in ("AU", "LS", "RE"):
        raise KistenFehler("Kisten gibt es für Aufträge, Lieferscheine und Rechnungen.")
    kiste = finde(code) if code else naechste_freie(farbe, bereich)
    if kiste is None:
        raise KistenFehler(f"Kiste „{code}“ nicht gefunden." if code else "Keine freie Kiste mehr – bitte Kisten anlegen "
                           "oder leere Kisten zurückbuchen.")
    kiste = Kiste.objects.select_for_update().get(pk=kiste.pk)
    if kiste.status not in (Kiste.FREI, Kiste.ZURUECK):
        b = kiste.belegung
        raise KistenFehler(f"Kiste {kiste} ist in Benutzung{f' ({b.vorgang_text})' if b else ''}.")
    Kistenbelegung.objects.filter(kiste=kiste, beendet_am__isnull=True).update(beendet_am=timezone.now())
    vorhanden = Kistenbelegung.objects.filter(**_vorgang_filter(beleg, werkstattauftrag), beendet_am__isnull=True).count()
    belegung = Kistenbelegung.objects.create(kiste=kiste, beleg=beleg, werkstattauftrag=werkstattauftrag,
                                             nr=vorhanden + 1, benutzer=benutzer)
    kiste.status, kiste.kunde, kiste.status_seit = Kiste.BELEGT, None, timezone.now()
    kiste.save(update_fields=["status", "kunde", "status_seit"])
    Kistenereignis.objects.create(kiste=kiste, art=Kistenereignis.BELEGT, benutzer=benutzer, text=belegung.vorgang_text[:200])
    return belegung


@transaction.atomic
def freigeben(kiste, benutzer=None, art=Kistenereignis.FREI, kunde=None):
    """Kiste wird leer (frei oder zurück): Belegung beenden."""
    kiste = Kiste.objects.select_for_update().get(pk=kiste.pk)
    Kistenbelegung.objects.filter(kiste=kiste, beendet_am__isnull=True).update(beendet_am=timezone.now())
    kiste.status = Kiste.ZURUECK if art == Kistenereignis.ZURUECK else Kiste.FREI
    kiste.kunde, kiste.status_seit = None, timezone.now()
    kiste.save(update_fields=["status", "kunde", "status_seit"])
    Kistenereignis.objects.create(kiste=kiste, art=art, benutzer=benutzer, kunde=kunde)
    return kiste


def status_setzen(kiste, status, art, benutzer=None, kunde=None, fahrt=None, text=""):
    kiste.status, kiste.status_seit = status, timezone.now()
    if status == Kiste.KUNDE:
        kiste.kunde = kunde
    kiste.save(update_fields=["status", "kunde", "status_seit"])
    Kistenereignis.objects.create(kiste=kiste, art=art, benutzer=benutzer, kunde=kunde, fahrt=fahrt, text=text[:200])


# --- Packen ----------------------------------------------------------------------------------------------------

def _vorgang(belegung):
    return (belegung.beleg, None) if belegung.beleg_id else (None, belegung.werkstattauftrag)


def soll(beleg=None, werkstattauftrag=None):
    """Was in die Kisten gehört: {artikel_id: {artikel, menge, bezeichnung}} – ohne Pfand, Texte, Arbeitslohn."""
    ergebnis = {}
    if werkstattauftrag is not None:
        positionen = werkstattauftrag.positionen.filter(artikel__isnull=False).exclude(art="lohn").select_related("artikel")
    else:
        positionen = beleg.positionen.filter(artikel__isnull=False, ist_pfand=False).select_related("artikel")
    for p in positionen:
        z = ergebnis.setdefault(p.artikel_id, {"artikel": p.artikel, "menge": NULL, "bezeichnung": p.bezeichnung})
        z["menge"] += p.menge
    return ergebnis


def stand(beleg=None, werkstattauftrag=None):
    """Fortschritt des Vorgangs über alle seine Kisten.
    -> dict(zeilen=[{artikel, bezeichnung, soll, gepackt, kisten:[nummern], fertig}], fertig=n, gesamt=n, kisten=[belegungen])"""
    belegungen = [b for b in Kistenbelegung.objects.filter(**_vorgang_filter(beleg, werkstattauftrag), beendet_am__isnull=True)
                  .select_related("kiste")]
    gepackt, wo = defaultdict(lambda: NULL), defaultdict(list)
    for i in Kisteninhalt.objects.filter(belegung__in=belegungen).select_related("belegung__kiste"):
        gepackt[i.artikel_id] += i.menge
        if i.menge > 0:
            wo[i.artikel_id].append(i.belegung.kiste.nummer)
    zeilen = []
    for aid, z in soll(beleg, werkstattauftrag).items():
        zeilen.append({"artikel": z["artikel"], "bezeichnung": z["bezeichnung"], "soll": z["menge"], "gepackt": gepackt[aid],
                       "kisten": wo[aid], "fertig": gepackt[aid] >= z["menge"]})
    zeilen.sort(key=lambda z: (z["fertig"], z["artikel"].artikelnummer))
    return {"zeilen": zeilen, "fertig": sum(1 for z in zeilen if z["fertig"]), "gesamt": len(zeilen), "kisten": belegungen}


@transaction.atomic
def packen(kiste, artikel_code, benutzer=None, menge=Decimal("1")):
    """Artikel in die Kiste legen. -> (ok, meldung). ok=False: falscher Artikel oder zu viel (rot)."""
    from artikel.models import finde_per_code

    belegung = kiste.belegung
    if belegung is None:
        return False, f"Kiste {kiste} gehört zu keinem Auftrag – erst einem Auftrag zuordnen."
    artikel = finde_per_code(artikel_code)
    if artikel is None:
        return False, f"Artikel „{artikel_code}“ nicht gefunden."
    beleg, auftrag = _vorgang(belegung)
    s = soll(beleg, auftrag).get(artikel.pk)
    if s is None:
        return False, f"✖ FALSCHER ARTIKEL: {artikel.artikelnummer} {artikel.bezeichnung} gehört nicht zu {belegung.vorgang_text}."
    schon = sum((i.menge for i in Kisteninhalt.objects.filter(belegung__in=[b for b in
                Kistenbelegung.objects.filter(**_vorgang_filter(beleg, auftrag), beendet_am__isnull=True)], artikel=artikel)), NULL)
    if schon + menge > s["menge"]:
        return False, f"✖ ZU VIEL: {artikel.artikelnummer} – nur {s['menge']:g} gehören in den Auftrag, {schon:g} sind schon gepackt."
    inhalt, _ = Kisteninhalt.objects.get_or_create(belegung=belegung, artikel=artikel)
    inhalt.menge += menge
    inhalt.save()
    if not Kistenereignis.objects.filter(kiste=kiste, art=Kistenereignis.GEPACKT, zeit__gte=belegung.angelegt).exists():
        Kistenereignis.objects.create(kiste=kiste, art=Kistenereignis.GEPACKT, benutzer=benutzer)
    return True, f"✓ {artikel.artikelnummer} {artikel.bezeichnung} – {schon + menge:g} von {s['menge']:g} in Kiste {kiste}."


@transaction.atomic
def auspacken(kiste, artikel, menge=Decimal("1")):
    """Versehentlich gescannt: wieder herausnehmen."""
    belegung = kiste.belegung
    i = Kisteninhalt.objects.filter(belegung=belegung, artikel=artikel).first() if belegung else None
    if i is None or i.menge <= 0:
        raise KistenFehler("Dieser Artikel liegt nicht in der Kiste.")
    i.menge = max(i.menge - menge, NULL)
    i.save()


# --- Übersichten -------------------------------------------------------------------------------------------------

def bei_kunden():
    """Leergut-Übersicht: welche Kisten stehen bei welchem Kunden (seit wann)."""
    je = defaultdict(list)
    for k in Kiste.objects.filter(status=Kiste.KUNDE).select_related("kunde").order_by("kunde__name", "nummer"):
        je[k.kunde].append(k)
    return list(je.items())
