"""Belegerfassung als Arbeitsplatz: Kunden als Tabs, Register je Belegart, Positionstabelle mit Live-Summen.

Alles hier ist Logik ohne HTTP: Zeilen-/Summendaten für die Tabelle (`daten`), Zelle ändern (`zelle_setzen`),
Artikel/Text/Arbeitslohn erfassen (`zeile_neu`), Positionen löschen. Interne Zahlen (EK, Marge, Rohertrag,
Lieferant) nur, wenn `intern=True` – bei eingeschalteter Kundenansicht fehlen sie komplett.
"""
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Sum

from artikel.models import REGELSTEUERSATZ

from . import logik
from .models import Beleg, NeinVerkauf, Position, runden

NULL = Decimal("0")
TEXT, LOHN = "Text", "Std"  # Einheit kennzeichnet Text- und Arbeitslohnzeilen

# Register unter dem Kundenkopf (Schlüssel -> Titel, Belegart)
REGISTER = [
    ("auftraege", "Aufträge", Beleg.AUFTRAG),
    ("rechnungen", "Rechnungen", Beleg.RECHNUNG),
    ("lieferscheine", "Lieferscheine", Beleg.LIEFERSCHEIN),
    ("packscheine", "Packscheine", None),
    ("angebote", "Angebote", Beleg.ANGEBOT),
    ("positionen", "Positionen", None),
    ("reklamationen", "Reklamationen", Beleg.GUTSCHRIFT),   # Gutschriften + Reklamationsliste
]
REGISTER_TYP = {k: t for k, _, t in REGISTER if t}
TYP_REGISTER = {t: k for k, t in REGISTER_TYP.items()}
NEU_TITEL = {Beleg.AUFTRAG: "Neuer Auftrag", Beleg.RECHNUNG: "Neue Rechnung", Beleg.LIEFERSCHEIN: "Neuer Lieferschein",
             Beleg.ANGEBOT: "Neues Angebot", Beleg.GUTSCHRIFT: "Neue Gutschrift"}
# Typen, die in der Belegerfassung bearbeitet werden (Kassenbon und Anzahlungsrechnung nicht)
PLATZ_TYPEN = set(REGISTER_TYP.values())


class Laufkunde:
    """Platzhalter-„Kunde“ für Belege ohne Kundenkonto (eigener Tab, Nummer 0)."""
    pk = 0
    kundennummer = "Laufkunde"
    name = "ohne Kundenkonto"
    zusatz = strasse = plz = ort = telefon = mobil = email = notiz = ""
    kundengruppe = None
    wunschtour_id = None
    skonto_prozent = 0
    ist_laufkunde = True


LAUFKUNDE = Laufkunde()

# Aktionen je Position (Auswahlliste in der Spalte „Aktion“)
AUSWAHL, RESERVIEREN, BESTELLEN = "", "reservieren", "bestellen"


class Fehler(Exception):
    pass


class NichtGefunden(Fehler):
    """Suche ohne Treffer – die Oberfläche bietet „Als neuen Artikel anlegen“ an."""
    def __init__(self, code):
        self.code = code
        super().__init__(f"Nichts gefunden zu „{code}“.")


# --- Kunden-Tabs (in der Sitzung) -------------------------------------------------------------------------------

def tabs(session):
    return [int(x) for x in session.get("platz_kunden", [])]


def tab_oeffnen(session, kunde_pk):
    liste = tabs(session)
    if kunde_pk not in liste:
        liste.append(kunde_pk)
    session["platz_kunden"] = liste[-12:]


def tab_schliessen(session, kunde_pk):
    liste = [k for k in tabs(session) if k != kunde_pk]
    session["platz_kunden"] = liste
    return liste


# --- Zahlen ------------------------------------------------------------------------------------------------------

def zahl(text):
    """Deutsche oder englische Schreibweise -> Decimal ("1.234,5" / "1234.5" / "12 %")."""
    t = str(text).strip().replace("€", "").replace("%", "").replace("≈", "").replace(" ", "")
    if not t:
        raise Fehler("Bitte eine Zahl eingeben.")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return Decimal(t)
    except InvalidOperation:
        raise Fehler(f"„{text}“ ist keine Zahl.")


def _brutto(netto, satz):
    from artikel.kalkulation import brutto

    return brutto(netto, satz)


def ist_anzahlung(p):
    """Anzahlung bzw. Anzahlungsabzug: Zahlungsvorgang, kein Umsatz – zählt nicht in Rohertrag/Marge."""
    return not p.artikel_id and p.artikelnummer == logik.ANZAHLUNG_NR


def art(p):
    if p.ist_pfand:
        return p.get_zusatz_display() or "Pfand"
    if ist_anzahlung(p):
        return "Anzahlung"
    if p.artikel_id:
        return "Artikel"
    if p.einheit == TEXT:
        return "Text"
    if p.einheit == LOHN:
        return "Arbeitslohn"
    return "Position"


def ist_text(p):
    return not p.artikel_id and not p.ist_pfand and p.einheit == TEXT


# --- Status / Aktion je Position ---------------------------------------------------------------------------------

def _bestellstatus(p):
    from einkauf.models import Bestellposition, Bestellung

    bp = (Bestellposition.objects.filter(kundenbeleg_id=p.beleg_id, artikel_id=p.artikel_id)
          .exclude(bestellung__status=Bestellung.STORNIERT).select_related("bestellung").first())
    if bp is None:
        return "Rückstand", "rueckstand"
    if bp.geliefert >= bp.menge:
        return "Geliefert", "geliefert"
    if bp.bestellung.status == Bestellung.ENTWURF:
        return "Angefragt", "angefragt"
    return "Bestellt", "bestellt"


def status(p, beleg):
    """-> (Text, Kennung für das Symbol)."""
    if p.ist_pfand or ist_text(p):
        return "", ""
    if beleg.typ == Beleg.AUFTRAG:
        if p.status == Position.RESERVIERT:
            return "Reserviert", "reserviert"
        if p.status == Position.RUECKSTAND:
            return _bestellstatus(p) if p.artikel_id else ("Rückstand", "rueckstand")
        if not beleg.ist_entwurf:
            return ("Übernommen", "geliefert") if p.folgepositionen.exists() else ("Offen", "offen")
        return "Erfasst", "erfasst"
    if beleg.ist_entwurf:
        return ("Angeboten", "angefragt") if beleg.typ == Beleg.ANGEBOT else ("Erfasst", "erfasst")
    return {Beleg.ANGEBOT: ("Angeboten", "angefragt"), Beleg.LIEFERSCHEIN: ("Geliefert", "geliefert"),
            Beleg.RECHNUNG: ("Berechnet", "geliefert"), Beleg.GUTSCHRIFT: ("Gutgeschrieben", "geliefert")}.get(
        beleg.typ, ("", ""))


def aktion(p):
    if p.status == Position.RESERVIERT:
        return RESERVIEREN
    if p.status == Position.RUECKSTAND:
        return BESTELLEN
    return AUSWAHL


def aktionen(p, beleg):
    if not beleg.ist_entwurf or p.ist_pfand or not p.artikel_id:
        return []
    wahl = [(AUSWAHL, "Auswahl")]
    if beleg.typ == Beleg.AUFTRAG:
        wahl += [(RESERVIEREN, "Reservieren"), (BESTELLEN, "Bestellen")]
    if beleg.typ in (Beleg.ANGEBOT, Beleg.AUFTRAG, Beleg.RECHNUNG, Beleg.LIEFERSCHEIN):
        wahl += [(f"nein:{k}", f"Nein-Verkauf: {t}") for k, t in NeinVerkauf.GRUENDE]
    return wahl


def _kurz(hersteller):
    return (hersteller or "").strip()[:10]


def _farbe(text):
    """Eigenes Herstellersymbol: Kästchen mit Anfangsbuchstabe, Farbe aus dem Namen (immer gleich)."""
    if not text:
        return ""
    h = sum(ord(c) * (i + 1) for i, c in enumerate(text.lower())) % 360
    return f"hsl({h} 55% 42%)"


# --- Tabellen-Daten ----------------------------------------------------------------------------------------------

def zeile(p, beleg, intern):
    a = p.artikel
    lp = a.uvp_netto if a is not None and a.uvp_netto else None
    ep = p.preis_nach_rabatt
    st = p.steuersatz
    text = ist_text(p)
    if lp:
        rabatt, rabatt_berechnet = (runden((1 - ep / lp) * 100) if lp else NULL), True
    else:
        rabatt, rabatt_berechnet = p.rabatt_prozent, False
    s_text, s_art = status(p, beleg)
    bestand = warnung = None
    if a is not None:
        gesamt, frei = a.bestand, a.frei
        bestand = f"{_z(frei)} ({_z(gesamt)})" if frei != gesamt else _z(gesamt)
        warnung = "bestand" if gesamt <= 0 else None
    if intern and p.ek_netto is not None and not p.ist_pfand and ep < p.ek_netto:  # Margenwarnung nur intern
        warnung = "unter_ek"
    z = {
        "pk": p.pk, "pos": p.pos, "art": art(p), "pfand": p.ist_pfand, "text": text,
        "artikel": a.pk if a else None, "artikelnummer": p.artikelnummer,
        "hersteller": _kurz(a.hersteller) if a else "", "hersteller_farbe": _farbe(a.hersteller) if a else "",
        "bezeichnung": p.bezeichnung, "langtext": p.langtext, "kommission": p.kommission,
        "lp": _e(lp) if lp and not text else "",
        "rabatt": "" if text else (("≈ " if rabatt_berechnet else "") + _z(rabatt) + " %") if (rabatt or rabatt_berechnet) else "",
        "menge": "" if text else _z(p.menge), "einheit": "" if text else p.einheit,
        "aktion": aktion(p), "aktionen": aktionen(p, beleg),
        "aktion_text": dict(aktionen(p, beleg)).get(aktion(p), "Auswahl") if p.artikel_id and not p.ist_pfand else "",
        "status": s_text, "status_art": s_art, "bestand": bestand or "",
        "ep_netto": "" if text else _e(ep), "ep_brutto": "" if text else _e(_brutto(ep, st)),
        "preis_brutto": "" if text else _e(_brutto(p.gesamt_netto, st)),
        "steuersatz": _z(st), "warnung": warnung,
    }
    if intern:
        from artikel.kalkulation import marge

        roh = None if ist_anzahlung(p) else p.rohertrag
        z.update({
            "ek": "" if p.ek_netto is None or text else _e(p.ek_netto),
            "rohertrag": "" if roh is None or text or p.ist_pfand else _e(roh),
            "marge": "" if roh is None or text or p.ist_pfand or not p.gesamt_netto else _z(marge(p.ek_gesamt, p.gesamt_netto)) + " %",
            "lieferant": (("⚖ " + p.lieferant.name) if p.lieferant_id else
                          (a.hauptlieferant.name if a and a.hauptlieferant_id else "")),
        })
    else:
        z["warnung"] = "bestand" if warnung == "bestand" else None
    return z


def _z(wert):
    if wert is None:
        return ""
    d = Decimal(wert).normalize()
    if d == d.to_integral():
        d = d.quantize(Decimal("1"))
    t = f"{d:f}"
    if "." in t:
        ganz, rest = t.split(".")
    else:
        ganz, rest = t, ""
    neg = ganz.startswith("-")
    ganz = ganz.lstrip("-")
    gruppen = []
    while len(ganz) > 3:
        gruppen.insert(0, ganz[-3:])
        ganz = ganz[:-3]
    gruppen.insert(0, ganz)
    return ("-" if neg else "") + ".".join(gruppen) + ("," + rest if rest else "")


def _e(wert):
    """Betrag mit 2 Nachkommastellen, deutsch."""
    if wert is None:
        return ""
    t = _z(runden(wert))
    if "," not in t:
        t += ",00"
    elif len(t.split(",")[1]) == 1:
        t += "0"
    return t


def summen(beleg, positionen, intern):
    from artikel.kalkulation import marge

    menge = stamm_ek = lp_brutto = roh = NULL
    ohne_ek = 0
    for p in positionen:
        if p.ist_pfand or ist_text(p) or ist_anzahlung(p):
            continue
        if p.artikel_id:
            menge += p.menge
            stamm_ek += p.menge * (p.artikel.ek_netto or NULL)
            if p.artikel.uvp_netto:
                lp_brutto += _brutto(p.menge * p.artikel.uvp_netto, p.steuersatz)
        if p.rohertrag is None:
            ohne_ek += 1
        else:
            roh += p.rohertrag
    s = beleg.berechne_summen()
    netto_ohne_pfand = sum((p.gesamt_netto for p in positionen if not p.ist_pfand and not ist_anzahlung(p)), NULL)
    erg = {"artikel": _z(menge), "listenpreis_brutto": _e(lp_brutto), "vk_netto": _e(s["netto"]), "vk_brutto": _e(s["brutto"]),
           "positionen": len(positionen)}
    if intern:
        erg.update({"stammdaten_ek": _e(stamm_ek), "rohertrag": _e(roh),
                    "marge": _z(marge(netto_ohne_pfand - roh, netto_ohne_pfand)) + " %" if netto_ohne_pfand else "–",
                    "ohne_ek": ohne_ek})
    return erg


def dazu_passt(beleg):
    """Zubehör zu den Artikeln im Beleg (noch nicht enthalten) und Ersatz für Artikel ohne Bestand (max. 8)."""
    from artikel.models import Artikelbezug

    ids = set(beleg.positionen.filter(artikel__isnull=False).values_list("artikel_id", flat=True))
    if not ids:
        return []
    vorschlaege, gesehen = [], set()
    for b in (Artikelbezug.objects.filter(artikel_id__in=ids, ziel__aktiv=True).exclude(ziel_id__in=ids)
              .select_related("artikel", "ziel")):
        if b.ziel_id in gesehen or (b.art == Artikelbezug.ERSATZ and b.artikel.bestand > 0):
            continue
        gesehen.add(b.ziel_id)
        vorschlaege.append(b)
    return vorschlaege[:8]


def daten(beleg, intern):
    positionen = list(beleg.positionen.select_related("artikel__hauptlieferant", "lieferant").order_by("pos", "id"))
    return {
        "beleg": beleg.pk, "entwurf": beleg.ist_entwurf, "typ": beleg.typ, "intern": intern,
        "zeilen": [zeile(p, beleg, intern) for p in positionen],
        "summen": summen(beleg, positionen, intern),
        "dazu_passt": [{"pk": b.ziel_id, "artikelnummer": b.ziel.artikelnummer, "bezeichnung": b.ziel.bezeichnung,
                        "vk": _e(b.ziel.vk_netto), "ersatz": b.art == "ersatz", "zu": b.artikel.artikelnummer,
                        "hinweis": b.hinweis, "art": b.get_art_display()}
                       for b in dazu_passt(beleg)] if beleg.ist_entwurf else [],
        "angezahlt": _e(logik.angezahlt(beleg)) if beleg.typ == Beleg.AUFTRAG and not beleg.ist_entwurf else None,
    }


# --- Ändern ------------------------------------------------------------------------------------------------------

def _position(beleg, pos_pk):
    p = beleg.positionen.select_related("artikel").filter(pk=pos_pk).first()
    if p is None:
        raise Fehler("Diese Position gibt es nicht mehr – bitte neu laden.")
    return p


@transaction.atomic
def zelle_setzen(beleg, pos_pk, feld, wert, benutzer, intern=True):
    """Eine Zelle der Tabelle speichern. Gibt eine Meldung zurück (oder "")."""
    if not beleg.ist_entwurf:
        raise Fehler("Der Beleg ist abgeschlossen und kann nicht mehr geändert werden.")
    p = _position(beleg, pos_pk)
    if p.ist_pfand and feld != "kommission":
        raise Fehler("Zusatzpositionen (Pfand, Umweltbeitrag) folgen ihrem Artikel und werden nicht einzeln geändert.")
    wert = (wert or "").strip()
    meldung = ""
    if feld == "bezeichnung":
        if not wert:
            raise Fehler("Die Beschreibung darf nicht leer sein.")
        p.bezeichnung = wert[:300]
    elif feld == "kommission":
        p.kommission = wert[:100]
    elif ist_text(p):
        raise Fehler("Textzeilen haben nur eine Beschreibung.")
    elif feld == "menge":
        m = zahl(wert)
        if m <= 0:
            raise Fehler("Die Menge muss größer als 0 sein (Position löschen mit F9).")
        p.menge = m
    elif feld == "rabatt":
        r = zahl(wert)
        if not (NULL <= r < 100):
            raise Fehler("Der Rabatt muss zwischen 0 und 100 % liegen.")
        lp = p.artikel.uvp_netto if p.artikel_id and p.artikel.uvp_netto else None
        if lp:  # Rabatt auf den Listenpreis -> Einzelpreis
            p.einzelpreis_netto, p.rabatt_prozent = runden(lp * (1 - r / 100)), NULL
        else:
            p.rabatt_prozent = r
        p.preisquelle = "Hand (Rabatt)"
    elif feld in ("ep_netto", "ep_brutto", "preis_brutto"):
        v = zahl(wert)
        if v < 0:
            raise Fehler("Der Preis darf nicht negativ sein.")
        if feld == "preis_brutto":
            v = v / p.menge
        netto = v / (1 + p.steuersatz / 100) if feld != "ep_netto" else v
        p.einzelpreis_netto, p.rabatt_prozent = runden(netto), NULL
        p.preisquelle = "Hand"
    elif feld == "ek":
        if not intern:
            raise Fehler("Der EK ist in der Kundenansicht ausgeblendet.")
        p.ek_netto = None if wert in ("", "-", "–") else runden(zahl(wert))
    elif feld == "aktion":
        return aktion_setzen(beleg, p, wert, benutzer)
    else:
        raise Fehler(f"Das Feld „{feld}“ kann hier nicht geändert werden.")
    p.save()
    logik.pfand_mitziehen(p)
    if feld == "menge" and beleg.typ == Beleg.AUFTRAG and p.status == Position.RUECKSTAND:
        meldung = _nachbestellen(beleg, p, benutzer)
    return meldung


def _nachbestellen(beleg, p, benutzer):
    """Fehlmenge dieser Position beim besten Lieferanten in den Bestellentwurf legen (verknüpft mit dem Auftrag)."""
    from einkauf import logik as einkauf

    fehl = [f for f in einkauf.fehlmengen_fuer_auftrag(beleg) if f["position"].pk == p.pk]
    gelegt = []
    for f in fehl:
        if f["angebot"] is None:
            continue
        einkauf.in_bestellung_legen(f["angebot"], f["menge"], benutzer, kundenbeleg=beleg)
        gelegt.append(f"{_z(f['menge'])}× {f['artikel'].artikelnummer} bei {f['angebot'].lieferant}")
    if gelegt:
        return "In den Bestellentwurf gelegt: " + ", ".join(gelegt)
    if fehl:
        return "Kein lieferbares Lieferantenangebot – bitte im Einkauf bestellen."
    return ""


def aktion_setzen(beleg, p, wert, benutzer):
    if wert not in dict(aktionen(p, beleg)):
        raise Fehler("Diese Aktion gibt es hier nicht.")
    if wert.startswith("nein:"):
        logik.nein_verkauf(p, wert[5:], benutzer)
        logik.neu_nummerieren(beleg)
        return "Als Nein-Verkauf erfasst und entfernt."
    p.status = {AUSWAHL: Position.VERKAUF, RESERVIEREN: Position.RESERVIERT, BESTELLEN: Position.RUECKSTAND}[wert]
    p.save(update_fields=["status"])
    if wert == BESTELLEN:
        return _nachbestellen(beleg, p, benutzer) or "Als Rückstand markiert."
    return ""


def finde_artikel(code):
    """Art.-Nr., EAN, Barcode, Hersteller-/Lieferanten-/Vergleichsnummer, sonst Suchbegriff. -> Liste Artikel."""
    from artikel.models import Artikel
    from artikel.views import suche_artikel
    from einkauf.codes import finde

    treffer = finde(code, limit=20)
    if treffer:
        return treffer
    return list(suche_artikel(code, Artikel.objects.filter(aktiv=True))[:30])


@transaction.atomic
def zeile_neu(beleg, benutzer, art_=None, code="", artikel_pk=None, bezeichnung="", menge="1", nach=None, scan=False):
    """Neue Position aus einer leeren Zeile. -> (position | None, treffer-Liste, meldung).

    scan=True (Barcode): Steht der Artikel schon im Beleg, erhöht sich dort die Menge statt einer neuen Zeile."""
    from artikel.models import Artikel

    if not beleg.ist_entwurf:
        raise Fehler("Der Beleg ist abgeschlossen. Neue Positionen nur in einem Entwurf.")
    m = zahl(menge or "1")
    if m <= 0:
        raise Fehler("Die Menge muss größer als 0 sein.")
    meldung = ""
    if art_ in ("Text", "Arbeitslohn") or (not code and not artikel_pk):
        if not bezeichnung.strip():
            raise Fehler("Bitte eine Beschreibung eingeben.")
        if art_ == "Arbeitslohn":
            from werkstatt.models import Einstellung

            satz = Einstellung.laden().stundensatz_netto or NULL
            p = logik.freie_position(beleg, bezeichnung.strip()[:300], m, satz, REGELSTEUERSATZ, einheit=LOHN, ek_netto=NULL)
        else:
            p = logik.freie_position(beleg, bezeichnung.strip()[:300], Decimal("1"), NULL, REGELSTEUERSATZ, einheit=TEXT,
                                     ek_netto=NULL)
    else:
        if artikel_pk:
            artikel = Artikel.objects.filter(pk=artikel_pk, aktiv=True).first()
            if artikel is None:
                raise Fehler("Diesen Artikel gibt es nicht (mehr).")
        else:
            treffer = finde_artikel(code.strip())
            if not treffer:
                raise NichtGefunden(code.strip())
            if len(treffer) > 1:
                return None, treffer, ""
            artikel = treffer[0]
        if scan:
            vorhanden = beleg.positionen.filter(artikel=artikel, ist_pfand=False).order_by("-pos").first()
            if vorhanden is not None:
                zelle_setzen(beleg, vorhanden.pk, "menge", str(vorhanden.menge + m), benutzer, intern=True)
                vorhanden.refresh_from_db()
                return vorhanden, [], f"{artikel.artikelnummer}: Menge jetzt {_z(vorhanden.menge)}"
        p = logik.artikel_hinzufuegen(beleg, artikel, m)
        try:
            from einkauf.bestpreis import automatisch

            automatisch(p)
        except Exception:  # noqa: BLE001 – Bestpreis ist Komfort, darf die Erfassung nie stören
            pass
        if beleg.typ == Beleg.AUFTRAG and not artikel.set_teile and artikel.frei < m:
            # Bestand reicht nicht: Aktion „Bestellen“, Fehlmenge in den Bestellentwurf (verknüpft mit dem Auftrag)
            p.status = Position.RUECKSTAND
            p.save(update_fields=["status"])
            meldung = _nachbestellen(beleg, p, benutzer) or "Kein Bestand – als Rückstand markiert."
    if nach is not None and str(nach).strip() != "":
        logik.position_einreihen(p, int(nach))
    return p, [], meldung


def _bestellentwurf_bereinigen(beleg, p):
    """Gelöschte Rückstandsposition: noch nicht versendete Bestellmenge für diesen Auftrag wieder herausnehmen."""
    from einkauf.models import Bestellposition, Bestellung

    if beleg.typ != Beleg.AUFTRAG or p.status != Position.RUECKSTAND or not p.artikel_id:
        return
    rest = p.menge
    for bp in Bestellposition.objects.filter(kundenbeleg=beleg, artikel_id=p.artikel_id,
                                             bestellung__status=Bestellung.ENTWURF).order_by("-pk"):
        if rest <= 0:
            break
        if bp.menge <= rest:
            rest -= bp.menge
            bp.delete()
        else:
            bp.menge -= rest
            bp.save(update_fields=["menge"])
            rest = NULL


@transaction.atomic
def loeschen(beleg, pos_pks):
    if not beleg.ist_entwurf:
        raise Fehler("Der Beleg ist abgeschlossen – Korrektur nur per Gutschrift/Storno.")
    n = 0
    for p in beleg.positionen.filter(pk__in=pos_pks, ist_pfand=False):
        _bestellentwurf_bereinigen(beleg, p)
        p.delete()  # Pfand hängt per CASCADE daran
        n += 1
    logik.neu_nummerieren(beleg)
    return n


# --- Register-Inhalte ---------------------------------------------------------------------------------------------

def belege_des_kunden(kunde, typ):
    filt = {"kunde__isnull": True} if getattr(kunde, "ist_laufkunde", False) else {"kunde": kunde}
    return Beleg.objects.filter(typ=typ, ist_anzahlung=False, **filt).order_by("-erstellt_am", "-id")


def gekaufte_positionen(kunde, limit=300):
    """„Positionen“: alles, was der Kunde bisher bekommen hat (abgeschlossene Rechnungen, Lieferscheine, Bons)."""
    return (Position.objects.filter(beleg__kunde=kunde, beleg__status=Beleg.ABGESCHLOSSEN, ist_pfand=False,
                                    beleg__typ__in=[Beleg.RECHNUNG, Beleg.KASSENBON, Beleg.LIEFERSCHEIN])
            .exclude(einheit=TEXT).select_related("beleg", "artikel").order_by("-beleg__datum", "-beleg_id", "pos")[:limit])


def pfand_salden():
    """Pfandteile: berechnetes Altteilpfand (Rechnung/Bon) minus Rückgaben (Gutschrift) je Kunde."""
    qs = (Position.objects.filter(zusatz=Position.PFAND, beleg__status=Beleg.ABGESCHLOSSEN)
          .values("beleg__kunde", "beleg__kunde__name", "beleg__kunde__kundennummer", "beleg__typ")
          .annotate(menge=Sum("menge")))
    salden = {}
    for z in qs:
        k = z["beleg__kunde"]
        eintrag = salden.setdefault(k, {"kunde": k, "name": z["beleg__kunde__name"] or "Barverkauf / ohne Kunde",
                                        "nummer": z["beleg__kunde__kundennummer"] or "", "raus": NULL, "zurueck": NULL})
        if z["beleg__typ"] == Beleg.GUTSCHRIFT:
            eintrag["zurueck"] += z["menge"] or NULL
        elif z["beleg__typ"] in (Beleg.RECHNUNG, Beleg.KASSENBON):
            eintrag["raus"] += z["menge"] or NULL
    for e in salden.values():
        e["offen"] = e["raus"] - e["zurueck"]
    return sorted(salden.values(), key=lambda e: (-e["offen"], e["name"]))
