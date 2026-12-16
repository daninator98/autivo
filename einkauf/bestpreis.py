"""Bestpreis-Vergleich für eine Belegposition: alle Lieferantenangebote (Preisliste + Live-Abfrage) mit Marge,
Versand, Lieferzeit; Sortierung günstigster / schnellster / bester; Übernehmen und Bestellen direkt aus der Position.

Nur intern (EK, Marge) – die Belegerfassung ruft das nur außerhalb der Kundenansicht auf.
"""
from decimal import Decimal

from django.db import transaction

from artikel import kalkulation as k
from kern.models import Firma

from . import logik
from .models import Lieferantenartikel, Lieferantenvorrang

NULL = Decimal("0")


class BestpreisFehler(Exception):
    pass


def _vorrang(artikel, kunde):
    """{lieferant_id: rang} aus den Vorrang-Regeln (Kunde+Hersteller vor Kunde vor Hersteller vor allgemein)."""
    from artikel.marken import schluessel

    marke = schluessel(artikel.hersteller) if artikel.hersteller else ""
    raenge = {}
    for r in Lieferantenvorrang.objects.all():
        if r.kunde_id and (kunde is None or r.kunde_id != kunde.pk):
            continue
        if r.hersteller and schluessel(r.hersteller) != marke:
            continue
        gewicht = (0 if r.kunde_id else 2) + (0 if r.hersteller else 1)
        wert = (gewicht, r.rang)
        if r.lieferant_id not in raenge or wert < raenge[r.lieferant_id]:
            raenge[r.lieferant_id] = wert
    return raenge


def angebote(artikel, menge=Decimal("1"), vk_netto=None, kunde=None, nur_bestand=None, live=True):
    """-> Liste von dicts, sortiert „bester zuerst“, plus Markierungen guenstigster/schnellster/bester."""
    from . import preisabfrage

    firma = Firma.laden()
    nur_bestand = firma.bestpreis_nur_bestand if nur_bestand is None else nur_bestand
    liste = logik.angebote(artikel)
    live_werte = preisabfrage.live(artikel, [a.lieferant_id for a in liste]) if live else {}
    vorrang = _vorrang(artikel, kunde)
    vk = artikel.vk_netto if vk_netto is None else vk_netto
    zeilen = []
    for a in liste:
        l, quelle, ek, verf, tage = a.lieferant, "Preisliste", a.ek_netto, a.verfuegbar, a.tage
        for la in live_werte.get(l.pk, []):
            if la.lieferanten_artnr == a.lieferanten_artnr:
                quelle, ek = "live", la.ek_netto
                verf = la.verfuegbar if la.verfuegbar is not None else verf
                tage = la.lieferzeit_tage if la.lieferzeit_tage is not None else tage
        lieferbar = (verf is None or verf >= menge) and not a.abgelaufen
        if nur_bestand and not (verf is not None and verf >= menge):
            continue
        wert = ek * menge
        versand = NULL if (l.versandfrei_ab is not None and wert >= l.versandfrei_ab) else (l.versandkosten or NULL)
        zeilen.append({
            "id": a.pk, "lieferant": l, "lieferant_name": str(l), "artnr": a.lieferanten_artnr, "ek": ek, "quelle": quelle,
            "verfuegbar": verf, "lieferbar": lieferbar, "tage": tage, "versand": versand, "mindestbestellwert": l.mindestbestellwert,
            "gueltig_bis": a.gueltig_bis, "abgelaufen": a.abgelaufen, "haupt": a.ist_haupt,
            "marge": k.marge(ek, vk) if vk else None, "rohertrag": (vk - ek) if vk else None,
            "vorrang": vorrang.get(l.pk, (9, 99)),
        })
    lieferbare = [z for z in zeilen if z["lieferbar"]]
    g = min(lieferbare, key=lambda z: (z["ek"] + z["versand"] / max(menge, Decimal("1")), z["lieferant"].prioritaet), default=None)
    s = min(lieferbare, key=lambda z: (z["tage"], z["ek"]), default=None)
    b = min(lieferbare, key=_bester_schluessel, default=None)
    for z in zeilen:
        z["guenstigster"], z["schnellster"], z["bester"] = z is g, z is s, z is b
    return sorted(zeilen, key=lambda z: (not z["lieferbar"], not z["bester"], _bester_schluessel(z)))


def _bester_schluessel(z):
    """„Bester“: Vorrang-Regel, dann Hauptlieferant, dann Preis inkl. Versand, dann Lieferzeit."""
    return (z["vorrang"], not z["haupt"], z["ek"] + z["versand"], z["tage"], z["lieferant"].prioritaet)


def sortieren(zeilen, nach):
    if nach == "preis":
        return sorted(zeilen, key=lambda z: (not z["lieferbar"], z["ek"] + z["versand"], z["tage"]))
    if nach == "zeit":
        return sorted(zeilen, key=lambda z: (not z["lieferbar"], z["tage"], z["ek"]))
    return sorted(zeilen, key=lambda z: (not z["lieferbar"], _bester_schluessel(z)))


@transaction.atomic
def uebernehmen(position, angebot_id, vk_modus="halten", benutzer=None, ek=None):
    """Lieferant + EK an die Position. vk_modus: 'halten' (VK bleibt, Marge neu) oder 'kalkulieren' (VK aus Kalkulation).
    Der EK des Artikels wird nicht überschrieben; die Preis-Historie bekommt nur dann einen Eintrag, wenn der Artikel
    noch keinen EK hatte. -> Position"""
    from artikel import preispflege

    if not position.beleg.ist_entwurf:
        raise BestpreisFehler("Der Beleg ist abgeschlossen.")
    la = Lieferantenartikel.objects.select_related("lieferant").filter(pk=angebot_id, artikel=position.artikel).first()
    if la is None:
        raise BestpreisFehler("Angebot nicht gefunden.")
    ek = la.ek_netto if ek is None else Decimal(ek)
    position.lieferant, position.ek_netto = la.lieferant, ek
    felder = ["lieferant", "ek_netto"]
    if vk_modus == "kalkulieren":
        vorschlag = preispflege.vk_vorschlag(position.artikel, ek=ek, lieferant=la.lieferant)
        position.einzelpreis_netto = vorschlag["vk_netto"]
        position.preisquelle = f"Kalkulation aus EK {la.lieferant}"[:100]
        felder += ["einzelpreis_netto", "preisquelle"]
    position.save(update_fields=felder)
    artikel = position.artikel
    if not artikel.ek_netto:
        preispflege.preis_aendern(artikel, ek=ek, quelle="preisliste", benutzer=benutzer, notiz=f"Bestpreis {la.lieferant}")
    return position


def automatisch(position):
    """Firmen-Option: fehlt eigener Bestand, günstigsten lieferbaren Lieferanten an der Position hinterlegen (VK bleibt)."""
    if not Firma.laden().bestpreis_automatisch or not position.artikel_id or position.lieferant_id:
        return None
    if position.artikel.frei >= position.menge:
        return None
    zeilen = [z for z in angebote(position.artikel, position.menge, position.einzelpreis_netto,
                                  position.beleg.kunde, live=False) if z["lieferbar"]]
    g = next((z for z in zeilen if z["guenstigster"]), None)
    if g is None:
        return None
    position.lieferant, position.ek_netto = g["lieferant"], g["ek"]
    position.save(update_fields=["lieferant", "ek_netto"])
    return g


@transaction.atomic
def bestellen(position, angebot_id, benutzer=None, menge=None):
    """Position beim Lieferanten bestellen: in dessen offenen Bestell-Entwurf (oder neu), verknüpft mit dem Kundenbeleg –
    so landet die Ware im Wareneingang direkt beim Auftrag (und in seiner Kiste). -> Bestellposition"""
    la = Lieferantenartikel.objects.select_related("lieferant").filter(pk=angebot_id, artikel=position.artikel).first()
    if la is None:
        raise BestpreisFehler("Angebot nicht gefunden.")
    menge = Decimal(menge) if menge else position.menge
    if menge <= 0:
        raise BestpreisFehler("Menge fehlt.")
    beleg = position.beleg
    try:
        bp = logik.in_bestellung_legen(la, menge, benutzer, kundenbeleg=beleg if beleg.typ in ("AU", "LS", "RE") else None)
    except logik.EinkaufFehler as e:
        raise BestpreisFehler(str(e)) from e
    if position.lieferant_id != la.lieferant_id and beleg.ist_entwurf:
        position.lieferant, position.ek_netto = la.lieferant, la.ek_netto
        position.save(update_fields=["lieferant", "ek_netto"])
    return bp
