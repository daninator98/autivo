"""Wareneingang nach der Zwei-Knopf-Methode – morgens mit so wenig Klicks wie möglich.

1. Lieferschein erfassen: Foto (KI liest Lieferant, Nummer, Datum, Positionen) oder von Hand.
2. Artikel erfassen: ein Eingabefeld für Barcode, EAN oder Artikelnummer (Knopf 1).
3. Ziel bestätigen (Knopf 2): Autivo schlägt Kunde → Werkstatt → Laden → Lager vor und teilt die Menge auf;
   von Hand überschreibbar (Tasten 1–4). Aus Korrekturen Laden/Lager lernt Autivo.
4. Abschließen: Abweichungen ansehen, ein Klick bucht Bestand, Bestellungen, EK-Preise und benachrichtigt Kunden.

Gebucht wird erst beim Abschluss – vorher ist alles korrigierbar.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from lager.models import Lagerbewegung, Lagerplatz, buchen

from . import codes
from .models import Annahme, AnnahmeZeile, Bestellposition, Bestellung, Lieferant, ZielVorliebe

NULL = Decimal("0")
Z = AnnahmeZeile
ZIEL_TASTE = {Z.KUNDE: "1", Z.WERKSTATT: "2", Z.LADEN: "3", Z.LAGER: "4"}
LERNEN_AB = 2  # so oft von Hand auf Laden/Lager gestellt -> künftig Vorschlag


class AnnahmeFehler(Exception):
    pass


def laden_platz():
    platz, _ = Lagerplatz.objects.get_or_create(bezeichnung="LADEN", defaults={"beschreibung": "Verkaufsraum / Ladenregal"})
    return platz


# --- Schritt 1: Lieferschein --------------------------------------------------------------

def lieferant_erkennen(name):
    name = (name or "").strip()
    if len(name) < 3:
        return None
    aktiv = Lieferant.objects.filter(aktiv=True)
    treffer = aktiv.filter(name__iexact=name).first() or aktiv.filter(name__icontains=name).first()
    if treffer:
        return treffer
    for l in aktiv:  # „Stahlgruber GmbH & Co. KG“ auf dem Lieferschein, „Stahlgruber“ im Register
        if l.name.lower() in name.lower():
            return l
    return None


def _datum(text):
    try:
        return date.fromisoformat((text or "").strip()[:10])
    except ValueError:
        return None


def soll_aus_zeilen(zeilen):
    """Lieferscheinzeilen -> gespeicherte Soll-Positionen mit erkanntem Artikel."""
    soll = []
    for z in zeilen:
        artikel = None
        for code in (z.get("ean"), z.get("artnr"), z.get("hnr")):
            treffer = codes.finde(code, limit=2) if code else []
            if len(treffer) == 1:
                artikel = treffer[0]
                break
        soll.append({"text": " ".join(x for x in (z.get("artnr") or z.get("ean") or z.get("hnr"), z.get("bezeichnung")) if x)[:200],
                     "menge": str(Decimal(z["menge"])), "artikel": artikel.pk if artikel else None})
    return soll


def foto_auslesen(annahme, benutzer=None):
    """KI liest das Foto: Lieferant, Lieferscheinnummer, Datum, Positionen (nur Vorschlag – alles änderbar)."""
    from . import lieferschein

    annahme.foto.open("rb")
    try:
        roh = annahme.foto.read()
    finally:
        annahme.foto.close()
    daten = lieferschein.lesen(annahme.foto.name, roh, benutzer)
    if annahme.lieferant_id is None:
        annahme.lieferant = lieferant_erkennen(daten.get("lieferant_name"))
    annahme.lieferschein_nr = annahme.lieferschein_nr or (daten.get("lieferschein_nr") or "")[:60]
    annahme.lieferschein_datum = annahme.lieferschein_datum or _datum(daten.get("datum"))
    annahme.soll = soll_aus_zeilen(daten["zeilen"])
    annahme.save()
    return daten


# --- Schritt 2/3: Bedarfe und Vorschlag ---------------------------------------------------

def _schon_zugeteilt(artikel, ausser=None):
    """In offenen Wareneingängen schon zugeteilte Mengen je (Ziel, Beleg/Auftrag)."""
    zugeteilt = defaultdict(lambda: NULL)
    qs = AnnahmeZeile.objects.filter(artikel=artikel, annahme__status=Annahme.OFFEN)
    if ausser is not None:
        qs = qs.exclude(pk__in=[z.pk for z in ausser])
    for z in qs:
        zugeteilt[(z.ziel, z.kundenbeleg_id or z.werkstattauftrag_id)] += z.menge
    return zugeteilt


def bedarfe(artikel, ausser=None):
    """Wer wartet auf diesen Artikel? Kundenbestellungen (älteste zuerst), dann Werkstattaufträge (frühester Termin).
    -> [{'ziel', 'menge', 'beleg'|'auftrag', 'text'}]"""
    from belege.models import Position, offene_positionen
    from werkstatt.teile import warten_auf_teile

    zugeteilt = _schon_zugeteilt(artikel, ausser)
    liste, kunden = [], {}
    for bp in (Bestellposition.objects.filter(artikel=artikel, kundenbeleg__isnull=False, bestellung__strecke=False,
                                              bestellung__status__in=[Bestellung.BESTELLT, Bestellung.TEILGELIEFERT])
               .select_related("kundenbeleg__kunde").order_by("kundenbeleg__datum", "pk")):
        if bp.offen > 0:
            kunden[bp.kundenbeleg] = kunden.get(bp.kundenbeleg, NULL) + bp.offen
    rueckstand = (offene_positionen(Position.RUECKSTAND).filter(artikel=artikel, beleg__status="abgeschlossen")
                  .select_related("beleg__kunde").order_by("beleg__datum", "pk"))
    abgeschlossen = defaultdict(lambda: NULL)  # Rückstand ohne Bestellung: auch schon gebuchte Zuteilungen zählen
    for z in AnnahmeZeile.objects.filter(artikel=artikel, ziel=Z.KUNDE, annahme__status=Annahme.ABGESCHLOSSEN):
        abgeschlossen[z.kundenbeleg_id] += z.menge
    for p in rueckstand:
        if p.beleg not in kunden:
            kunden[p.beleg] = max(p.menge - abgeschlossen[p.beleg_id], NULL)
    for beleg, menge in sorted(kunden.items(), key=lambda kv: (kv[0].datum or date.min, kv[0].pk)):
        rest = menge - zugeteilt[(Z.KUNDE, beleg.pk)]
        if rest > 0:
            kiste = _kiste(beleg=beleg)
            name = beleg.kunde.name if beleg.kunde else "Kunde"
            liste.append({"ziel": Z.KUNDE, "menge": rest, "beleg": beleg, "kiste": kiste,
                          "text": f"→ Kiste {kiste} ({name}, {beleg.nummer})" if kiste else f"Abholregal – {name} ({beleg.nummer})"})
    for p in warten_auf_teile(artikel):
        rest = p.menge - zugeteilt[(Z.WERKSTATT, p.auftrag_id)]
        if rest > 0:
            a = p.auftrag
            kz = f" / {a.fahrzeug.kennzeichen}" if a.fahrzeug_id and a.fahrzeug.kennzeichen else ""
            kiste = _kiste(auftrag=a)
            liste.append({"ziel": Z.WERKSTATT, "menge": rest, "auftrag": a, "kiste": kiste,
                          "text": f"Werkstatt – Auftrag {a.nummer}{kz}" + (f" → Kiste {kiste}" if kiste else "")})
    return liste


def standardziel(artikel):
    """Ohne Bedarf: Laden, wenn der Artikel dort steht oder oft dorthin gestellt wurde – sonst Lager."""
    v = ZielVorliebe.objects.filter(artikel=artikel).first()
    if v and v.laden >= LERNEN_AB and v.laden > v.lager:
        return Z.LADEN
    if v and v.lager >= LERNEN_AB and v.lager > v.laden:
        return Z.LAGER
    platz = artikel.standard_lagerplatz
    return Z.LADEN if platz and platz.bezeichnung.upper() == "LADEN" else Z.LAGER


def lagerplatz_fuer(artikel, ziel):
    if ziel == Z.LADEN:
        return laden_platz()
    platz = artikel.standard_lagerplatz
    if platz and platz.bezeichnung.upper() != "LADEN":
        return platz
    letzte = (Lagerbewegung.objects.filter(artikel=artikel, menge__gt=0).exclude(lagerplatz__bezeichnung="LADEN")
              .select_related("lagerplatz").first())
    return letzte.lagerplatz if letzte else Lagerplatz.standard()


def _kiste(beleg=None, auftrag=None):
    from kisten.logik import belegungen_von

    liste = belegungen_von(beleg, auftrag)
    return ", ".join(b.kiste.nummer for b in liste)


def ziel_text(zeile):
    if zeile.ziel == Z.KUNDE and zeile.kundenbeleg_id:
        b = zeile.kundenbeleg
        kiste = _kiste(beleg=b)
        if kiste:
            return f"→ Kiste {kiste} ({b.kunde.name if b.kunde else 'Kunde'}, {b.nummer})"
        return f"Abholregal – {b.kunde.name if b.kunde else 'Kunde'} ({b.nummer})"
    if zeile.ziel == Z.WERKSTATT and zeile.werkstattauftrag_id:
        a = zeile.werkstattauftrag
        kz = f" / {a.fahrzeug.kennzeichen}" if a.fahrzeug_id and a.fahrzeug.kennzeichen else ""
        kiste = _kiste(auftrag=a)
        return f"Werkstatt – Auftrag {a.nummer}{kz}" + (f" → Kiste {kiste}" if kiste else "")
    if zeile.ziel == Z.LADEN:
        return "Verkaufsraum / Ladenregal"
    return f"Lager – Lagerplatz {zeile.lagerplatz or '–'}"


def vorschlag(artikel, menge, ausser=None):
    """Menge auf die Bedarfe aufteilen, Rest ins Standardziel. -> [{'ziel', 'menge', 'beleg', 'auftrag', 'lagerplatz'}]"""
    teile, rest = [], Decimal(menge)
    for b in bedarfe(artikel, ausser):
        if rest <= 0:
            break
        m = min(rest, b["menge"])
        teile.append({"ziel": b["ziel"], "menge": m, "beleg": b.get("beleg"), "auftrag": b.get("auftrag"), "lagerplatz": None})
        rest -= m
    if rest > 0:
        ziel = standardziel(artikel)
        teile.append({"ziel": ziel, "menge": rest, "beleg": None, "auftrag": None, "lagerplatz": lagerplatz_fuer(artikel, ziel)})
    return teile


def offen(annahme):
    """Die erfasste, noch nicht bestätigte Eingabe (Zeilen eines Artikels)."""
    return list(annahme.zeilen.filter(bestaetigt=False).select_related(
        "artikel", "kundenbeleg__kunde", "werkstattauftrag__fahrzeug", "lagerplatz"))


def _pruefe_offen(annahme):
    """Status frisch aus der DB (mit Sperre) – ein zweites Gerät darf nicht in einen abgeschlossenen Eingang buchen."""
    status = Annahme.objects.select_for_update().filter(pk=annahme.pk).values_list("status", flat=True).first()
    annahme.status = status or annahme.status
    if annahme.status != Annahme.OFFEN:
        raise AnnahmeFehler("Dieser Wareneingang ist bereits abgeschlossen.")


@transaction.atomic
def erfassen(annahme, artikel, menge=Decimal("1"), eingabe=""):
    """Knopf 1: Artikel erfasst. Gleicher Artikel nochmal = Menge hochzählen; ein anderer Artikel bestätigt
    den vorherigen Vorschlag automatisch (Scannen geht ohne Zwischenklick weiter). -> offene Zeilen"""
    from kern.models import Firma

    _pruefe_offen(annahme)
    menge = Decimal(menge)
    if menge <= 0:
        raise AnnahmeFehler("Die Menge muss größer als 0 sein.")
    vorher = offen(annahme)
    if vorher and vorher[0].artikel_id != artikel.pk:
        bestaetigen(annahme)
        vorher = []
    gesamt = sum((z.menge for z in vorher), NULL) + menge
    for z in vorher:
        z.delete()
    for t in vorschlag(artikel, gesamt):
        AnnahmeZeile.objects.create(annahme=annahme, artikel=artikel, eingabe=eingabe[:60], menge=t["menge"], ziel=t["ziel"],
                                    vorschlag=t["ziel"], kundenbeleg=t["beleg"], werkstattauftrag=t["auftrag"],
                                    lagerplatz=t["lagerplatz"])
    if Firma.laden().wareneingang_auto_bestaetigen:
        bestaetigen(annahme)
    return offen(annahme)


def _lernen(artikel, vorschlag_ziel, ziel):
    if ziel not in (Z.LADEN, Z.LAGER) or vorschlag_ziel == ziel:
        return
    v, _ = ZielVorliebe.objects.get_or_create(artikel=artikel)
    setattr(v, ziel, getattr(v, ziel) + 1)
    v.save(update_fields=[ziel])


@transaction.atomic
def bestaetigen(annahme, ziel=None, beleg=None, auftrag=None, lagerplatz=None):
    """Knopf 2: Vorschlag übernehmen (ziel=None) oder alles auf ein Ziel stellen (Taste 1–4). -> bestätigte Zeilen"""
    _pruefe_offen(annahme)
    zeilen = offen(annahme)
    if not zeilen:
        return []
    if ziel is None:
        for z in zeilen:
            z.bestaetigt = True
            z.save(update_fields=["bestaetigt"])
        return zeilen
    if ziel not in dict(Z.ZIELE):
        raise AnnahmeFehler("Unbekanntes Ziel.")
    if ziel == Z.KUNDE and beleg is None:
        raise AnnahmeFehler("Bitte die Kundenbestellung auswählen.")
    if ziel == Z.WERKSTATT and auftrag is None:
        raise AnnahmeFehler("Bitte den Werkstattauftrag auswählen.")
    artikel, menge = zeilen[0].artikel, sum((z.menge for z in zeilen), NULL)
    vorschlag_ziel = zeilen[-1].vorschlag  # Ziel für den Rest (Laden/Lager), daraus wird gelernt
    eingabe = zeilen[0].eingabe
    for z in zeilen:
        z.delete()
    _lernen(artikel, vorschlag_ziel, ziel)
    if ziel in (Z.LADEN, Z.LAGER) and lagerplatz is None:
        lagerplatz = lagerplatz_fuer(artikel, ziel)
    z = AnnahmeZeile.objects.create(annahme=annahme, artikel=artikel, eingabe=eingabe, menge=menge, ziel=ziel,
                                    vorschlag=vorschlag_ziel, kundenbeleg=beleg if ziel == Z.KUNDE else None,
                                    werkstattauftrag=auftrag if ziel == Z.WERKSTATT else None,
                                    lagerplatz=lagerplatz if ziel in (Z.LADEN, Z.LAGER) else None, bestaetigt=True)
    return [z]


def verwerfen(annahme, zeile):
    _pruefe_offen(annahme)
    zeile.delete()


def offene_kundenbestellungen(q=""):
    """Für die Auswahl „Kunde“: abgeschlossene Aufträge mit Rückstand oder Bestellung, sonst die jüngsten Aufträge."""
    from belege.models import Beleg

    qs = Beleg.objects.filter(typ=Beleg.AUFTRAG, status=Beleg.ABGESCHLOSSEN).select_related("kunde")
    if q:
        qs = qs.filter(Q(nummer__icontains=q) | Q(kunde__name__icontains=q))
    return list(qs.order_by("-datum", "-pk")[:30])


def offene_werkstattauftraege(q=""):
    from werkstatt.models import Auftrag

    qs = Auftrag.objects.filter(status__in=Auftrag.OFFEN).select_related("kunde", "fahrzeug", "termin")
    if q:
        qs = qs.filter(Q(nummer__icontains=q) | Q(kunde__name__icontains=q) | Q(fahrzeug__kennzeichen__icontains=q))
    return list(qs.order_by("termin__beginn", "pk")[:30])


# --- Abgleich und Abschluss ----------------------------------------------------------------

def bestellt_beim_lieferanten(annahme, artikel):
    qs = Bestellposition.objects.filter(artikel=artikel, bestellung__strecke=False,
                                        bestellung__status__in=[Bestellung.BESTELLT, Bestellung.TEILGELIEFERT])
    if annahme.lieferant_id:
        qs = qs.filter(bestellung__lieferant=annahme.lieferant)
    return sum((p.offen for p in qs), NULL)


def abgleich(annahme):
    """Lieferschein (Soll) – erfasst (Ist) – offene Bestellungen je Artikel.
    -> [{'artikel', 'text', 'soll', 'ist', 'bestellt', 'status', 'hinweis'}], Status ok|zu_viel|zu_wenig|nicht_bestellt|falsch"""
    from artikel.models import Artikel

    soll = defaultdict(lambda: NULL)
    ohne_artikel = []
    for s in annahme.soll or []:
        if s.get("artikel"):
            soll[s["artikel"]] += Decimal(s["menge"])
        else:
            ohne_artikel.append(s)
    ist = defaultdict(lambda: NULL)
    for z in annahme.zeilen.all():
        ist[z.artikel_id] += z.menge
    artikel = {a.pk: a for a in Artikel.objects.filter(pk__in=set(soll) | set(ist))}
    hat_soll = bool(annahme.soll)
    zeilen = []
    for pk in sorted(set(soll) | set(ist), key=lambda k: artikel[k].artikelnummer):
        a = artikel[pk]
        bestellt = bestellt_beim_lieferanten(annahme, a)
        s, i = soll.get(pk, NULL), ist.get(pk, NULL)
        if hat_soll and s == 0:
            status, hinweis = "falsch", "nicht auf dem Lieferschein – falscher Artikel?"
        elif hat_soll and i > s:
            status, hinweis = "zu_viel", f"{(i - s).normalize():f} mehr erfasst als auf dem Lieferschein"
        elif hat_soll and i < s:
            status, hinweis = "zu_wenig", f"{(s - i).normalize():f} weniger erfasst als auf dem Lieferschein"
        elif bestellt <= 0:
            status, hinweis = "nicht_bestellt", "nicht bestellt – wird als Zugang ohne Bestellung gebucht"
        elif i > bestellt:
            status, hinweis = "zu_viel", f"{(i - bestellt).normalize():f} mehr als bestellt"
        else:
            status, hinweis = "ok", ""
        zeilen.append({"artikel": a, "text": f"{a.artikelnummer} {a.bezeichnung}", "soll": s if hat_soll else None,
                       "ist": i, "bestellt": bestellt, "status": status, "hinweis": hinweis})
    for s in ohne_artikel:
        zeilen.append({"artikel": None, "text": s["text"], "soll": Decimal(s["menge"]), "ist": NULL, "bestellt": None,
                       "status": "unbekannt", "hinweis": "auf dem Lieferschein, aber keinem Artikel zugeordnet – bitte scannen"})
    return zeilen


def _bestellpositionen_fuer(annahme, zeile):
    qs = (Bestellposition.objects.select_for_update().filter(
        artikel=zeile.artikel, bestellung__strecke=False,
        bestellung__status__in=[Bestellung.BESTELLT, Bestellung.TEILGELIEFERT]).select_related("bestellung"))
    if annahme.lieferant_id:
        qs = qs.filter(bestellung__lieferant=annahme.lieferant)
    liste = list(qs.order_by("bestellung__bestellt_am", "pk"))

    def rang(bp):  # passende Kunden-/Werkstattbestellung zuerst, dann Lagerbestellung, dann fremde Zuordnung
        if zeile.ziel == Z.KUNDE and bp.kundenbeleg_id == zeile.kundenbeleg_id:
            return 0
        if zeile.ziel == Z.WERKSTATT and bp.werkstattauftrag_id == zeile.werkstattauftrag_id:
            return 0
        return 1 if not (bp.kundenbeleg_id or bp.werkstattauftrag_id) else 2
    return sorted(liste, key=rang)


@transaction.atomic
def abschliessen(annahme, benutzer):
    """Ein Klick: offene Eingabe bestätigen, Bestellpositionen beliefern (Lager, EK, Status), Rest als Zugang ohne
    Bestellung buchen, Kunden benachrichtigen, Werkstattteile auf „geliefert“. -> Ergebnis-Dict"""
    from werkstatt import nachrichten
    from werkstatt.teile import geliefert

    from .logik import wareneingang
    from .models import Benachrichtigung

    annahme = Annahme.objects.select_for_update().get(pk=annahme.pk)
    _pruefe_offen(annahme)
    bestaetigen(annahme)
    zeilen = list(annahme.zeilen.select_related("artikel", "kundenbeleg__kunde", "werkstattauftrag", "lagerplatz"))
    if not zeilen:
        raise AnnahmeFehler("Es wurde noch kein Artikel erfasst.")
    ls_nr = annahme.lieferschein_nr
    rest_offen = {}
    gruppen = defaultdict(lambda: defaultdict(lambda: NULL))  # (bestellung, lagerplatz) -> {pos: menge}
    ohne_bestellung = []
    for z in zeilen:
        platz = z.lagerplatz if z.ziel in (Z.LADEN, Z.LAGER) else None
        rest = z.menge
        for bp in _bestellpositionen_fuer(annahme, z):
            frei = rest_offen.setdefault(bp.pk, bp.offen)
            m = min(rest, frei)
            if m <= 0:
                continue
            gruppen[(bp.bestellung, platz)][bp.pk] += m
            rest_offen[bp.pk] -= m
            rest -= m
            if rest <= 0:
                break
        if rest > 0:
            ohne_bestellung.append((z, rest, platz))
    eingaenge = []
    for (bestellung, platz), mengen in gruppen.items():
        we, _ = wareneingang(bestellung, dict(mengen), ls_nr, True, benutzer, lagerplatz=platz)
        eingaenge.append(we.pk)
    lieferant = annahme.lieferant.name if annahme.lieferant_id else "ohne Lieferant"
    for z, menge, platz in ohne_bestellung:
        buchen(z.artikel, menge, Lagerbewegung.ZUGANG,
               f"Wareneingang ohne Bestellung ({lieferant})" + (f" / LS {ls_nr}" if ls_nr else ""), lagerplatz=platz)
    benachrichtigt = 0
    kunden_teile = defaultdict(list)
    for z in zeilen:
        if z.ziel == Z.WERKSTATT and z.werkstattauftrag_id:
            geliefert(z.werkstattauftrag, z.artikel)
        if z.ziel == Z.KUNDE and z.kundenbeleg_id:
            kunden_teile[z.kundenbeleg].append(f"{z.menge.normalize():f}x {z.artikel.bezeichnung}")
    for beleg, teile in kunden_teile.items():
        kunde = beleg.kunde
        if not Benachrichtigung.objects.filter(beleg=beleg, erledigt_am__isnull=True).exists():
            Benachrichtigung.objects.create(kunde=kunde, beleg=beleg, text=(
                f"{kunde.name if kunde else 'Kunde'}: Ware für {beleg} ist da – {', '.join(teile)}")[:500])
        if kunde:
            n = nachrichten.einreihen(kunde, "ware_da", details=f"Auftrag {beleg.nummer}: " + ", ".join(teile),
                                      schluessel=f"ware-da-{annahme.pk}-{beleg.pk}")
            benachrichtigt += 1 if n is not None and n.status == "wartend" else 0
    annahme.status = Annahme.ABGESCHLOSSEN
    annahme.abgeschlossen_am = timezone.now()
    annahme.ergebnis = {"wareneingaenge": eingaenge, "ohne_bestellung": len(ohne_bestellung), "kunden": len(kunden_teile),
                        "nachrichten": benachrichtigt, "zeilen": len(zeilen)}
    annahme.save()
    return annahme.ergebnis
