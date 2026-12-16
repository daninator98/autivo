"""Kalkulation und Preispflege: vom Lieferanten-EK zum VK-Vorschlag, Preisrundung, Durchschnitts-EK,
Preis-Historie und geplante Preisänderungen.

VK-Vorschlag = (EK + Bezugskosten des Lieferanten) × (1 + Aufschlag) × (1 + Teuerungszuschlag), dann gerundet.
Aufschlag aus der Kalkulationsstaffel: erst Stufen der Warengruppe, dann allgemeine; je Stufe entweder nach
EK-Betrag („bis 5 € EK: 120 %“) oder nach EK-Rabatt auf den Listenpreis („bis 30 % Rabatt: 45 %“).
Ohne passende Stufe gilt der Standard-Aufschlag aus den Firmendaten. Alles nur Vorschlag – übernommen wird von Hand.
"""
from decimal import ROUND_CEILING, Decimal

from django.db import transaction
from django.utils import timezone

from . import kalkulation as k

NULL, HUNDERT = Decimal("0"), Decimal("100")


def _runden(wert):
    from belege.models import runden

    return runden(wert)


# ---------- Preisrundung ----------
def rundungsstufen(text=None):
    """Firmendaten-Text „bis brutto: Raster: Abzug“ je Zeile -> [(bis, raster, abzug)] aufsteigend.
    Beispiel: 10: 0,50: 0,01  (→ 4,49 / 4,99) · 100: 1: 0,10 (→ 24,90) · 100000: 5: 0,10 (→ 129,90)."""
    from kern.models import Firma

    text = Firma.laden().preisrundung if text is None else text
    stufen = []
    for zeile in text.replace("·", "\n").splitlines():
        teile = [t.strip().replace(",", ".") for t in zeile.split(":")]
        if len(teile) != 3:
            continue
        try:
            bis, raster, abzug = (Decimal(t) for t in teile)
        except ArithmeticError:
            continue
        if raster > 0 and 0 <= abzug < raster:
            stufen.append((bis, raster, abzug))
    return sorted(stufen)


def preis_runden(vk_netto, steuersatz, stufen=None):
    """Bruttopreis auf die nächste „schöne“ Endung aufrunden (nie darunter), zurück in netto. Ohne Regeln unverändert."""
    stufen = rundungsstufen() if stufen is None else stufen
    b = k.brutto(vk_netto, steuersatz)
    stufe = next(((r, a) for bis, r, a in stufen if b <= bis), None)
    if stufe is None:
        return _runden(vk_netto)
    raster, abzug = stufe
    ziel = (b / raster).to_integral_value(rounding=ROUND_CEILING) * raster - abzug
    if ziel < b:
        ziel += raster
    n = k.netto(ziel, steuersatz)
    while k.brutto(n, steuersatz) < ziel:
        n += Decimal("0.01")
    return n


# ---------- Kalkulation ----------
def bezugspreis(ek, lieferant=None):
    """EK + Beschaffungskosten (Fracht/Zoll) des Lieferanten."""
    ek = Decimal(ek or 0)
    if lieferant is not None and lieferant.bezugskosten_prozent:
        return _runden(ek * (1 + lieferant.bezugskosten_prozent / HUNDERT))
    return _runden(ek)


def aufschlag_fuer(artikel, ek):
    """-> (Aufschlag %, Erklärung) aus der Kalkulationsstaffel oder dem Standard."""
    from kern.models import Firma

    from .models import Kalkulationsstufe

    stufen = list(Kalkulationsstufe.objects.all())
    wg = (artikel.warengruppe or "").strip().lower()
    for nur_gruppe in (True, False):
        kandidaten = [s for s in stufen if (s.warengruppe.strip().lower() == wg if nur_gruppe else not s.warengruppe.strip())]
        if nur_gruppe and not wg:
            continue
        for art in (Kalkulationsstufe.EK_RABATT, Kalkulationsstufe.EK_BETRAG):
            if art == Kalkulationsstufe.EK_RABATT:
                if not artikel.uvp_netto:
                    continue
                wert = (1 - Decimal(ek) / artikel.uvp_netto) * HUNDERT
            else:
                wert = Decimal(ek)
            passend = sorted((s for s in kandidaten if s.art == art and wert <= s.bis_wert), key=lambda s: s.bis_wert)
            if passend:
                s = passend[0]
                return s.aufschlag_prozent, f"Staffel {s}"
    return Firma.laden().standard_aufschlag_prozent, "Standard-Aufschlag"


def vk_vorschlag(artikel, ek=None, lieferant=None, runden_an=True):
    """Vollständige Kalkulation als dict – für Anzeige („wie kommt der Preis zustande?“) und zum Übernehmen."""
    ek = Decimal(artikel.ek_netto if ek is None else ek)
    basis = bezugspreis(ek, lieferant)
    aufschlag, quelle = aufschlag_fuer(artikel, ek)
    roh = basis * (1 + aufschlag / HUNDERT)
    teuerung = lieferant.teuerung_prozent if lieferant is not None else NULL
    if teuerung:
        roh = roh * (1 + teuerung / HUNDERT)
    roh = _runden(roh)
    vk = preis_runden(roh, artikel.steuersatz) if runden_an else roh
    return {"ek": ek, "bezugspreis": basis, "aufschlag": aufschlag, "quelle": quelle, "teuerung": teuerung,
            "vk_roh": roh, "vk_netto": vk, "vk_brutto": k.brutto(vk, artikel.steuersatz), "marge": k.marge(basis, vk)}


def durchschnitts_ek(artikel, menge_neu, ek_neu):
    """Gleitender Durchschnitt aus Bestand × alter EK und Zugang × neuer EK (vor der Lagerbuchung aufrufen)."""
    bestand = max(artikel.bestand, NULL)
    menge_neu = Decimal(menge_neu)
    if bestand <= 0 or not artikel.ek_netto:
        return _runden(ek_neu)
    return _runden((bestand * artikel.ek_netto + menge_neu * Decimal(ek_neu)) / (bestand + menge_neu))


# ---------- Preisänderungen ----------
@transaction.atomic
def preis_aendern(artikel, ek=None, vk=None, quelle="hand", benutzer=None, gueltig_ab=None, notiz=""):
    """Sofort ändern (mit Historie) oder für einen Stichtag planen. -> Preisaenderung"""
    from .models import Artikel, Preisaenderung

    heute = timezone.localdate()
    artikel = Artikel.objects.select_for_update().get(pk=artikel.pk)
    ek = None if ek is None else _runden(Decimal(ek))
    vk = None if vk is None else _runden(Decimal(vk))
    if gueltig_ab and gueltig_ab > heute:
        return Preisaenderung.objects.create(
            artikel=artikel, ek_alt=artikel.ek_netto, ek_neu=ek, vk_alt=artikel.vk_netto, vk_neu=vk, quelle=quelle,
            gueltig_ab=gueltig_ab, benutzer=benutzer, notiz=notiz[:200])
    artikel._preisquelle, artikel._preisbenutzer, artikel._preisnotiz = quelle, benutzer, notiz
    if ek is not None:
        artikel.ek_netto = ek
    if vk is not None:
        artikel.vk_netto = vk
    artikel.save()
    return artikel.preisaenderungen.order_by("-pk").first()


def geplante_anwenden(heute=None):
    """Fällige geplante Preisänderungen ausführen (täglich per Zeitplan). -> Anzahl"""
    from .models import Preisaenderung

    heute = heute or timezone.localdate()
    n = 0
    for p in Preisaenderung.objects.filter(angewendet_am__isnull=True, gueltig_ab__lte=heute).select_related("artikel"):
        with transaction.atomic():
            a = p.artikel
            a._preisquelle, a._preisbenutzer, a._preisnotiz, a._preis_geplant = "geplant", p.benutzer, p.notiz, p
            if p.ek_neu is not None:
                a.ek_netto = p.ek_neu
            if p.vk_neu is not None:
                a.vk_netto = p.vk_neu
            a.save()
            n += 1
    return n
