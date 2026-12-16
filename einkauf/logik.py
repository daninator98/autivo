"""Einkaufslogik: Preisliste, Preisvergleich, Bestellung, Bestellvorschlag, Wareneingang."""
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from artikel.importer import _dezimal
from artikel.models import Artikel
from kern.models import Firma, Nummernkreis
from lager.models import Lagerbewegung, buchen

from .adapter import AdapterFehler, adapter_fuer
from .models import (
    Ablage,
    AblagePosition,
    Benachrichtigung,
    Bestellposition,
    Bestellung,
    Lieferant,
    Lieferantenartikel,
    bestellt_offen,
)

NULL = Decimal("0")


class EinkaufFehler(Exception):
    pass


def norm(nummer):
    """Herstellernummern vergleichbar machen: '0 986-494.104' -> '0986494104'"""
    return re.sub(r"[^0-9A-Z]", "", (nummer or "").upper())


# --- Preisliste -----------------------------------------------------------------------

PREIS_SPALTEN = ["lieferanten_artnr", "bezeichnung", "hersteller", "herstellernummer", "ean", "ek_netto",
                 "verfuegbar", "lieferzeit_tage", "gueltig_bis", "bild_url", "vergleichsnummern"]
PFLICHT = ("lieferanten_artnr", "bezeichnung", "ek_netto")
# Felder fürs Importprofil: (Feld, Beschriftung). Spaltennamen werden zusätzlich über PREIS_ALIASE erkannt.
PREIS_FELDER = [
    ("lieferanten_artnr", "Artikelnummer des Lieferanten *"), ("bezeichnung", "Bezeichnung *"),
    ("ek_netto", "EK netto bzw. Listenpreis *"), ("hersteller", "Hersteller/Marke"), ("herstellernummer", "Herstellernummer"),
    ("ean", "EAN"), ("verfuegbar", "Verfügbar/Bestand"), ("lieferzeit_tage", "Lieferzeit (Tage)"),
    ("gueltig_bis", "Preis gültig bis"), ("bild_url", "Bild-URL"),
    ("vergleichsnummern", "OE-/Vergleichsnummern"), ("preiseinheit", "Preiseinheit (Preis je 1/10/100 Stück)"),
]
PREIS_ALIASE = {
    "lieferanten_artnr": ["lieferanten_artnr", "artnr", "art-nr", "art.-nr.", "artikelnummer", "artikelnr", "artikel-nr",
                          "materialnummer", "lieferantenartikelnummer"],
    "bezeichnung": ["bezeichnung", "artikelbezeichnung", "beschreibung", "kurztext", "text", "artikeltext"],
    "ek_netto": ["ek_netto", "ek", "einkaufspreis", "nettopreis", "netto", "ihr preis", "preis", "listenpreis"],
    "hersteller": ["hersteller", "marke", "brand", "fabrikat"],
    "herstellernummer": ["herstellernummer", "hersteller-nr", "herstellerartikelnummer", "hersteller_artnr", "hnr"],
    "ean": ["ean", "gtin", "ean-code", "barcode"],
    "verfuegbar": ["verfuegbar", "verfügbar", "verfügbarkeit", "bestand", "lagerbestand"],
    "lieferzeit_tage": ["lieferzeit_tage", "lieferzeit"],
    "gueltig_bis": ["gueltig_bis", "gültig bis", "gueltig bis", "gültigkeit", "preis gültig bis", "valid_to"],
    "bild_url": ["bild_url", "bild", "bildurl", "image", "bild-url"],
    "vergleichsnummern": ["vergleichsnummern", "oe_nummern", "oe", "oe-nummern", "oe-nummer"],
    "preiseinheit": ["preiseinheit", "pe"],
}


def _kopfzeile(zeilen, profil):
    """Index der Spaltenkopf-Zeile: aus dem Profil oder die erste Zeile (unter den ersten 20), in der die Pflichtfelder erkannt werden."""
    from . import importformate as fmt

    if profil.get("kopfzeile"):
        return min(max(int(profil["kopfzeile"]) - 1, 0), len(zeilen) - 1)
    for i, z in enumerate(zeilen[:20]):
        if set(PFLICHT) <= set(fmt.spalten_finden(z, PREIS_ALIASE)):
            return i
    return 0


def preis_datensaetze(lieferant, roh, dateiname="", profil=None):
    """Preisliste lesen (CSV, .xlsx oder Datanorm) -> (Format, [{feld: text}], erste Datenzeilennummer).
    profil: {"kopfzeile": n, "spalten": {feld: Spaltenname}} – Standard ist das gespeicherte Importprofil des Lieferanten."""
    from . import importformate as fmt

    if not fmt.ist_xlsx(roh) and fmt.ist_datanorm(roh):
        return "Datanorm", fmt.datanorm(roh), 1
    zeilen = fmt.tabelle(dateiname, roh)
    profil = lieferant.importprofil if profil is None else profil
    profil = profil or {}
    k = _kopfzeile(zeilen, profil)
    kopf = zeilen[k]
    if profil.get("spalten"):
        index = {}
        for feld, name in profil["spalten"].items():
            if not name:
                continue
            if name not in kopf:
                raise EinkaufFehler(f"Spalte „{name}“ aus dem Importprofil fehlt in der Datei (Kopfzeile {k + 1}).")
            index[feld] = kopf.index(name)
    else:
        index = fmt.spalten_finden(kopf, PREIS_ALIASE)
    fehlend = set(PFLICHT) - set(index)
    if fehlend:
        namen = dict(PREIS_FELDER)
        raise EinkaufFehler("Spalten nicht erkannt: " + ", ".join(namen[f].rstrip(" *") for f in PFLICHT if f in fehlend)
                            + " – bitte beim Lieferanten unter „Importprofil“ zuordnen.")
    daten = [{f: (z[i].strip() if i < len(z) else "") for f, i in index.items()} for z in zeilen[k + 1:]]
    return ("Excel" if fmt.ist_xlsx(roh) else "CSV"), daten, k + 2


class Zuordner:
    """Ordnet Lieferantenartikel dem eigenen Artikelstamm zu (EAN, dann Hersteller + Herstellernummer)."""

    def __init__(self):
        self.ean = {}
        self.hnr = defaultdict(list)
        for a in Artikel.objects.all().only("id", "ean", "hersteller", "herstellernummer"):
            if a.ean:
                self.ean[a.ean] = a
            if a.herstellernummer:
                self.hnr[norm(a.herstellernummer)].append(a)

    def finde(self, ean, hersteller, herstellernummer):
        if ean and ean in self.ean:
            return self.ean[ean]
        kandidaten = self.hnr.get(norm(herstellernummer), []) if herstellernummer else []
        if hersteller:
            passend = [a for a in kandidaten if a.hersteller.lower() == hersteller.lower()]
            if len(passend) == 1:
                return passend[0]
        return kandidaten[0] if len(kandidaten) == 1 else None


def artikel_aus_angebot(la, aufschlag=None):
    """Legt für ein Lieferantenangebot einen eigenen Artikel an (VK = EK + Aufschlag)."""
    from artikel.preispflege import bezugspreis, vk_vorschlag

    basis = (la.hersteller[:3].upper() + "-" if la.hersteller else "") + (norm(la.herstellernummer) or norm(la.lieferanten_artnr))
    nummer, i = basis[:45], 2
    while Artikel.objects.filter(artikelnummer=nummer).exists():
        nummer, i = f"{basis[:42]}-{i}", i + 1
    a = Artikel(artikelnummer=nummer, bezeichnung=la.bezeichnung[:200], hersteller=la.hersteller,
                herstellernummer=la.herstellernummer, ean=la.ean, ek_netto=bezugspreis(la.ek_netto, la.lieferant))
    if aufschlag is None:  # Kalkulationsstaffel, Bezugskosten, Teuerung und Rundung
        a.vk_netto = vk_vorschlag(a, la.ek_netto, la.lieferant)["vk_netto"]
    else:
        a.vk_netto = (a.ek_netto * (1 + Decimal(str(aufschlag)) / 100)).quantize(Decimal("0.01"))
    a.save()
    return a


@transaction.atomic
def _datum(text):
    """„31.12.2026“, „2026-12-31“ oder „20261231“ (Datanorm) -> date; leer -> None; sonst ValueError."""
    from datetime import datetime

    text = (text or "").strip()
    if not text:
        return None
    for f in ("%d.%m.%Y", "%Y-%m-%d", "%Y%m%d", "%d.%m.%y"):
        try:
            return datetime.strptime(text, f).date()
        except ValueError:
            pass
    raise ValueError(text)


def preisliste_importieren(lieferant, roh_bytes, neue_artikel_anlegen=False, aufschlag=None, dateiname="", profil=None):
    """Preisliste als CSV, Excel (.xlsx) oder Datanorm 4. Spalten über Importprofil oder automatisch erkannt;
    Lieferanten-Rabatt (preisliste_rabatt_prozent) und Preiseinheit werden auf den EK angerechnet."""
    from . import importformate as fmt

    try:
        format_, daten, erste = preis_datensaetze(lieferant, roh_bytes, dateiname, profil)
    except fmt.FormatFehler as e:
        raise EinkaufFehler(str(e)) from e
    rabatt = lieferant.preisliste_rabatt_prozent or NULL
    zuordner = Zuordner()
    ergebnis = {"neu": 0, "aktualisiert": 0, "zugeordnet": 0, "angelegt": 0, "fehler": [], "format": format_}
    for nr, werte in enumerate(daten, start=erste):
        if not any(werte.values()):
            continue
        try:
            ek = _dezimal(werte.get("ek_netto"))
            pe = _dezimal(werte.get("preiseinheit")) if werte.get("preiseinheit") else None
            if ek is not None and pe and pe > 1:
                ek = ek / pe
            if ek is not None and rabatt:
                ek = ek * (1 - rabatt / 100)
            if ek is not None:
                ek = ek.quantize(Decimal("0.01"))
            verfuegbar = _dezimal(werte.get("verfuegbar"))
            lz = werte.get("lieferzeit_tage")
            lieferzeit = int(Decimal(lz.replace(",", "."))) if lz else None
            gueltig_bis = _datum(werte.get("gueltig_bis"))
        except (InvalidOperation, ValueError):
            ergebnis["fehler"].append(f"Zeile {nr}: ungültige Zahl")
            continue
        if not werte.get("lieferanten_artnr") or not werte.get("bezeichnung") or ek is None:
            ergebnis["fehler"].append(f"Zeile {nr}: Artikelnummer, Bezeichnung oder EK fehlt")
            continue
        la, neu = Lieferantenartikel.objects.get_or_create(
            lieferant=lieferant, lieferanten_artnr=werte["lieferanten_artnr"],
            defaults={"bezeichnung": werte["bezeichnung"], "ek_netto": ek},
        )
        la.bezeichnung = werte["bezeichnung"][:300]
        la.hersteller = werte.get("hersteller", "")
        la.herstellernummer = werte.get("herstellernummer", "")
        la.ean = werte.get("ean", "")
        la.ek_netto, la.verfuegbar, la.lieferzeit_tage = ek, verfuegbar, lieferzeit
        if "gueltig_bis" in werte:
            la.gueltig_bis = gueltig_bis
        bild = werte.get("bild_url", "")
        la.bild_url = bild if bild.startswith(("https://", "http://")) else ""
        if "vergleichsnummern" in werte:
            la.vergleichsnummern = werte["vergleichsnummern"][:1000]
        if la.artikel_id is None:
            la.artikel = zuordner.finde(la.ean, la.hersteller, la.herstellernummer)
            if la.artikel is None and neue_artikel_anlegen:
                la.artikel = artikel_aus_angebot(la, aufschlag)
                ergebnis["angelegt"] += 1
        la.save()
        if la.artikel_id and la.vergleichsnummern:
            from artikel.models import Vergleichsnummer, nummern_aus_text, vergleichsnummer_hinzufuegen

            for marke, vn in nummern_aus_text(la.vergleichsnummern):
                vergleichsnummer_hinzufuegen(la.artikel, vn, marke, quelle=Vergleichsnummer.PREISLISTE)
        ergebnis["neu" if neu else "aktualisiert"] += 1
        if la.artikel_id:
            ergebnis["zugeordnet"] += 1
    return ergebnis


# --- Preisvergleich -------------------------------------------------------------------

def angebote(artikel):
    """Alle Angebote zu einem Artikel; markiert günstigstes, schnellstes und das des Hauptlieferanten."""
    liste = list(Lieferantenartikel.objects.filter(artikel=artikel, lieferant__aktiv=True).select_related("lieferant"))
    haupt = hauptlieferant(artikel, [a.lieferant for a in liste])
    for a in liste:
        a.ist_haupt = haupt is not None and a.lieferant_id == haupt.pk
    return markieren(liste)


def hauptlieferant(artikel, kandidaten=None):
    """Hauptlieferant des Artikels, sonst der Lieferant, der für seine Marke als Hauptlieferant eingetragen ist."""
    if artikel.hauptlieferant_id and artikel.hauptlieferant.aktiv:
        return artikel.hauptlieferant
    if not artikel.hersteller:
        return None
    from artikel.marken import schluessel

    marke = schluessel(artikel.hersteller)
    if kandidaten is None:
        kandidaten = Lieferant.objects.filter(aktiv=True).exclude(hauptlieferant_fuer="")
    for l in sorted({l.pk: l for l in kandidaten}.values(), key=lambda l: (l.prioritaet, l.name)):
        if l.aktiv and l.hauptlieferant_fuer and marke in l.marken:
            return l
    return None


def markieren(liste):
    from django.utils import timezone

    heute = timezone.localdate()
    for a in liste:
        a.abgelaufen = bool(getattr(a, "gueltig_bis", None) and a.gueltig_bis < heute)
    lieferbar = [a for a in liste if (a.verfuegbar is None or a.verfuegbar > 0) and not a.abgelaufen]
    guenstig = min(lieferbar, key=lambda a: (a.ek_netto, a.lieferant.prioritaet), default=None)
    schnell = min(lieferbar, key=lambda a: (a.tage, a.ek_netto), default=None)
    for a in liste:
        a.ist_guenstigste = a is guenstig
        a.ist_schnellste = a is schnell
        a.lieferbar = a in lieferbar
    return sorted(liste, key=lambda a: (not a.lieferbar, a.ek_netto, a.lieferant.prioritaet))


def bestes_angebot(artikel):
    """Lieferbares Angebot des Hauptlieferanten, sonst das günstigste lieferbare."""
    lieferbar = [a for a in angebote(artikel) if a.lieferbar]
    return next((a for a in lieferbar if a.ist_haupt), lieferbar[0] if lieferbar else None)


def suche(q):
    """Teileanfrage: eigene Artikel und alle Lieferantenangebote zu einem Suchbegriff."""
    filt = Q()
    for teil in q.split():
        n = norm(teil)
        filt &= (Q(lieferanten_artnr__icontains=teil) | Q(bezeichnung__icontains=teil) | Q(hersteller__icontains=teil)
                 | Q(herstellernummer__icontains=teil) | Q(ean=teil) | Q(artikel__artikelnummer__icontains=teil)
                 | (Q(hnr_norm__icontains=n) if n else Q(pk__in=[]))
                 | (Q(vergleich_norm__contains=n) if len(n) >= 4 else Q(pk__in=[])))
    treffer = Lieferantenartikel.objects.filter(filt, lieferant__aktiv=True).select_related("lieferant", "artikel")[:200]
    return gruppieren(treffer)


def gruppieren(treffer):
    """Lieferantenangebote je Teil zusammenfassen (eigener Artikel oder Hersteller + Herstellernummer)."""
    gruppen = defaultdict(list)
    for la in treffer:
        schluessel = ("a", la.artikel_id) if la.artikel_id else ("h", la.hersteller.lower(), norm(la.herstellernummer) or la.pk)
        gruppen[schluessel].append(la)
    ergebnis = []
    for liste in gruppen.values():
        erster = liste[0]
        ergebnis.append({"artikel": erster.artikel, "titel": erster.artikel.bezeichnung if erster.artikel else erster.bezeichnung,
                         "hersteller": erster.hersteller, "herstellernummer": erster.herstellernummer,
                         "angebote": markieren(liste)})
    ergebnis.sort(key=lambda g: (g["artikel"] is None, g["titel"]))
    return ergebnis


# --- Bestellungen ---------------------------------------------------------------------

def entwurf_fuer(lieferant, benutzer, strecke=False, lieferanschrift=""):
    """Offener Bestellentwurf beim Lieferanten. Streckengeschäfte bekommen je Lieferanschrift einen eigenen Entwurf."""
    b = Bestellung.objects.filter(lieferant=lieferant, status=Bestellung.ENTWURF, strecke=strecke,
                                  lieferanschrift=lieferanschrift if strecke else "").order_by("pk").first()
    if b:
        return b
    if strecke:
        return Bestellung.objects.create(
            lieferant=lieferant, erstellt_von=benutzer, strecke=True, lieferanschrift=lieferanschrift,
            bemerkung=f"Streckengeschäft – bitte direkt liefern an:\n{lieferanschrift}")
    return Bestellung.objects.create(lieferant=lieferant, erstellt_von=benutzer)


@transaction.atomic
def in_bestellung_legen(angebot, menge, benutzer, kundenbeleg=None, strecke=False, lieferanschrift=""):
    """Legt ein Lieferantenangebot in den offenen Bestellentwurf dieses Lieferanten."""
    menge = Decimal(menge)
    if menge <= 0:
        raise EinkaufFehler("Die Menge muss größer als 0 sein.")
    if angebot.artikel is None:
        angebot.artikel = artikel_aus_angebot(angebot)
        angebot.save(update_fields=["artikel"])
    bestellung = entwurf_fuer(angebot.lieferant, benutzer, strecke, lieferanschrift)
    pos = bestellung.positionen.filter(artikel=angebot.artikel, kundenbeleg=kundenbeleg).first()
    if pos:
        pos.menge += menge
        pos.save(update_fields=["menge"])
    else:
        pos = Bestellposition.objects.create(
            bestellung=bestellung, artikel=angebot.artikel, lieferanten_artnr=angebot.lieferanten_artnr,
            bezeichnung=angebot.bezeichnung, menge=menge, ek_netto=angebot.ek_netto, kundenbeleg=kundenbeleg,
        )
    return pos


def versenden(bestellung, benutzer, weg="auto"):
    if bestellung.status != Bestellung.ENTWURF:
        raise EinkaufFehler("Die Bestellung wurde bereits versendet.")
    if not bestellung.positionen.exists():
        raise EinkaufFehler("Die Bestellung ist leer.")
    adapter = adapter_fuer(bestellung.lieferant, weg)
    with transaction.atomic():
        frisch = Bestellung.objects.select_for_update().get(pk=bestellung.pk)
        if not frisch.nummer:
            frisch.nummer = Nummernkreis.ziehe("bestellung", "BE")
            frisch.save(update_fields=["nummer"])
        bestellung.nummer = frisch.nummer
    try:
        meldung = adapter.bestellen(bestellung)
    except AdapterFehler as e:
        raise EinkaufFehler(str(e)) from e
    bestellung.status = Bestellung.BESTELLT
    bestellung.versandweg = adapter.weg
    bestellung.bestellt_am = timezone.now()
    bestellung.bestellt_von = benutzer
    bestellung.save()
    if bestellung.summe_netto < bestellung.lieferant.mindestbestellwert:
        meldung += f" Hinweis: Mindestbestellwert von {bestellung.lieferant.mindestbestellwert} € unterschritten."
    return meldung


def bestellvorschlag():
    """Artikel unter Mindestbestand (Saison berücksichtigt): Nachbestellen bis zum Idealbestand, abzüglich bereits
    bestellter Mengen, aufgerundet auf die Bestelleinheit, mit bestem Angebot."""
    from django.db.models import DecimalField, Sum, Value
    from django.db.models.functions import Coalesce

    artikel = (
        Artikel.objects.filter(aktiv=True, auslauf=False, mindestbestand__gt=0, bestandteile__isnull=True)  # Sets sind virtuell
        .annotate(lagerbestand=Coalesce(Sum("lagerbewegungen__menge"), Value(0), output_field=DecimalField()))
        .order_by("artikelnummer")
    )
    vorschlaege = []
    for a in artikel:
        mindest, ideal = a.bestaende()
        if a.lagerbestand >= mindest:
            continue
        unterwegs = bestellt_offen(a)
        menge = max(ideal, mindest) - a.lagerbestand - unterwegs
        if menge <= 0:
            continue
        menge = a.bestellmenge(menge)  # auf Bestelleinheit (VPE) aufrunden
        vorschlaege.append({"artikel": a, "bestand": a.lagerbestand, "unterwegs": unterwegs, "menge": menge,
                            "angebot": bestes_angebot(a)})
    return vorschlaege


@transaction.atomic
def parken(name, eintraege, benutzer):
    """eintraege: [(artikel, menge, angebot|None)] -> Ablage"""
    ablage = Ablage.objects.create(name=(name or "").strip()[:100] or f"Ablage {timezone.localtime():%d.%m.%Y %H:%M}",
                                   erstellt_von=benutzer)
    for artikel, menge, angebot in eintraege:
        AblagePosition.objects.create(ablage=ablage, artikel=artikel, menge=menge, angebot=angebot)
    return ablage


@transaction.atomic
def ablage_bestellen(ablage, benutzer):
    """Geparkte Positionen in Bestellentwürfe legen (gespeichertes Angebot, sonst aktuell bestes). -> (gelegt, ohne Angebot)"""
    gelegt, ohne = 0, []
    for p in ablage.positionen.select_related("artikel", "angebot__lieferant"):
        angebot = p.angebot if p.angebot and p.angebot.lieferant.aktiv else bestes_angebot(p.artikel)
        if angebot is None:
            ohne.append(p.artikel.artikelnummer)
            continue
        in_bestellung_legen(angebot, p.menge, benutzer)
        gelegt += 1
    if not ohne:
        ablage.delete()
    else:
        ablage.positionen.exclude(artikel__artikelnummer__in=ohne).delete()
    return gelegt, ohne


def fehlmengen_fuer_auftrag(beleg):
    """Was für einen Kundenauftrag nicht am Lager und noch nicht bestellt ist."""
    ergebnis = []
    for pos in beleg.positionen.filter(artikel__isnull=False, ist_pfand=False).select_related("artikel"):
        teile = pos.artikel.set_teile or None
        bedarf = [(t.bestandteil, pos.menge * t.menge) for t in teile] if teile else [(pos.artikel, pos.menge)]
        for artikel, menge in bedarf:  # Set: die Bestandteile werden bestellt
            schon = sum((p.menge for p in Bestellposition.objects.filter(kundenbeleg=beleg, artikel=artikel)
                         .exclude(bestellung__status=Bestellung.STORNIERT)), NULL)
            fehl = menge - max(artikel.bestand, NULL) - schon
            if fehl > 0:
                ergebnis.append({"position": pos, "artikel": artikel, "menge": fehl, "angebot": bestes_angebot(artikel)})
    return ergebnis


# --- Wareneingang ---------------------------------------------------------------------

@transaction.atomic
def wareneingang(bestellung, mengen, lieferschein_nr, ek_uebernehmen, benutzer, lagerplatz=None):
    """mengen: {bestellposition_id: gelieferte Menge}. Bucht Lager, aktualisiert Status, erzeugt Benachrichtigungen.
    lagerplatz: Ziel-Lagerplatz (z. B. LADEN), sonst Standard-Lagerplatz des Artikels."""
    from .models import Wareneingang, WareneingangPosition

    bestellung = Bestellung.objects.select_for_update().get(pk=bestellung.pk)
    if bestellung.status not in (Bestellung.BESTELLT, Bestellung.TEILGELIEFERT):
        raise EinkaufFehler("Für diese Bestellung ist kein Wareneingang möglich.")
    if not any(m > 0 for m in mengen.values()):
        raise EinkaufFehler("Es wurde keine Menge eingetragen.")
    we = Wareneingang.objects.create(bestellung=bestellung, lieferschein_nr=lieferschein_nr, benutzer=benutzer)
    fuer_kunden = defaultdict(list)
    for pos in bestellung.positionen.select_related("artikel", "kundenbeleg__kunde"):
        menge = mengen.get(pos.pk, NULL)
        if menge <= 0:
            continue
        if menge > pos.offen:
            raise EinkaufFehler(f"{pos.bezeichnung}: mehr geliefert als offen ({pos.offen}). Bitte Bestellung anpassen.")
        text = (f"Strecke {bestellung.nummer} (direkt an Kunde)" if bestellung.strecke else f"Wareneingang {bestellung.nummer}") \
            + (f" / LS {lieferschein_nr}" if lieferschein_nr else "")
        neuer_ek = None
        if ek_uebernehmen:
            from artikel.preispflege import bezugspreis, durchschnitts_ek

            neuer_ek = bezugspreis(pos.ek_netto, bestellung.lieferant)
            if Firma.laden().ek_methode == "durchschnitt":
                neuer_ek = durchschnitts_ek(pos.artikel, menge, neuer_ek)  # vor der Buchung: Bestand ohne Zugang
        buchen(pos.artikel, menge, Lagerbewegung.ZUGANG, text, lagerplatz=lagerplatz)
        if pos.werkstattauftrag_id:
            from werkstatt.teile import geliefert

            geliefert(pos.werkstattauftrag, pos.artikel)
        pos.geliefert += menge
        pos.save(update_fields=["geliefert"])
        WareneingangPosition.objects.create(wareneingang=we, bestellposition=pos, artikel=pos.artikel, menge=menge,
                                            ek_netto=pos.ek_netto)
        if neuer_ek is not None and pos.artikel.ek_netto != neuer_ek:
            pos.artikel.ek_netto, pos.artikel._preisquelle = neuer_ek, "wareneingang"
            pos.artikel.save()
        if pos.kundenbeleg_id:
            fuer_kunden[pos.kundenbeleg].append(f"{menge.normalize():f}x {pos.bezeichnung}")
    for beleg, teile in fuer_kunden.items():
        kunde = beleg.kunde
        Benachrichtigung.objects.create(
            kunde=kunde, beleg=beleg,
            text=f"{kunde.name if kunde else 'Kunde'}: Ware für {beleg} ist da – {', '.join(teile)}"[:500],
        )
    bestellung.status_aktualisieren()
    return we, len(fuer_kunden)



# --- Rückstände bei Lieferanten -------------------------------------------------------

def rueckstaende(lieferant=None):
    """Offene Bestellpositionen (bestellt, noch nicht geliefert) mit Alter und Überfällig-Kennzeichen."""
    qs = (Bestellposition.objects.filter(bestellung__status__in=[Bestellung.BESTELLT, Bestellung.TEILGELIEFERT])
          .select_related("bestellung__lieferant", "artikel", "kundenbeleg__kunde")
          .order_by("bestellung__lieferant__name", "bestellung__bestellt_am", "pk"))
    if lieferant:
        qs = qs.filter(bestellung__lieferant=lieferant)
    heute = timezone.localdate()
    liste = []
    for p in qs:
        if p.offen <= 0:
            continue
        bestellt = timezone.localdate(p.bestellung.bestellt_am) if p.bestellung.bestellt_am else heute
        p.alter_tage = (heute - bestellt).days
        p.ueberfaellig = p.alter_tage > p.bestellung.lieferant.lieferzeit_tage
        liste.append(p)
    return liste
