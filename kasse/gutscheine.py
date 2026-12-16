"""Mehrzweck-Gutscheine an der Kasse.

- Verkauf: Bonzeile „Mehrzweck-Gutschein GS-XXXX-XXXX“ mit 0 % (nicht steuerbar). Der Gutschein entsteht beim Bezahlen.
- Einlösung: Bonzeile mit negativem Betrag (0 %) – die Ware bleibt normal mit ihrer MwSt. auf dem Bon, der Rest wird
  bar/Karte bezahlt. Restwert bleibt auf dem Gutschein.
- DSFinV-K: Geschäftsvorfälle „MehrzweckgutscheinKauf“ / „MehrzweckgutscheinEinloesung“, USt-Schlüssel 5.
Vor dem Echtbetrieb mit dem Steuerberater abstimmen (Konto für die Gutschein-Verbindlichkeit im DATEV-Export).
"""
import re
import secrets
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from belege import logik as beleg_logik
from belege.models import Position, runden

from .models import Gutschein, GutscheinBuchung

NULL = Decimal("0")
ZEICHEN = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # ohne 0/O, 1/I
HOECHSTWERT = Decimal("2500")


class GutscheinFehler(Exception):
    pass


def neuer_code():
    while True:
        roh = "".join(secrets.choice(ZEICHEN) for _ in range(8))
        code = f"GS-{roh[:4]}-{roh[4:]}"
        if not Gutschein.objects.filter(code=code).exists() and not Position.objects.filter(artikelnummer=code).exists():
            return code


def normalisieren(text):
    """'gs ab cd ef gh' / 'GSABCDEFGH' -> 'GS-ABCD-EFGH'; kein Gutschein-Code -> ''."""
    roh = re.sub(r"[^A-Z0-9]", "", (text or "").upper())
    if re.fullmatch(r"GS[A-Z0-9]{8}", roh):
        return f"GS-{roh[2:6]}-{roh[6:]}"
    return ""


def standard_gueltig_bis(heute=None):
    """Regelmäßige Verjährung: 3 Jahre zum Jahresende (§§ 195, 199 BGB)."""
    heute = heute or timezone.localdate()
    return date(heute.year + 3, 12, 31)


def gutschein_zeilen(beleg):
    return [p for p in beleg.positionen.all() if p.ist_pfand and p.zusatz in Position.GUTSCHEIN_ARTEN]


def aufteilen(beleg):
    """-> (saetze ohne Gutscheinzeilen [wie berechne_summen], Gutschein-Verkauf, Gutschein-Einlösung (≤ 0))"""
    kauf = einl = NULL
    for p in gutschein_zeilen(beleg):
        if p.zusatz == Position.GS_KAUF:
            kauf += p.gesamt_netto
        else:
            einl += p.gesamt_netto
    saetze = []
    for s in beleg.berechne_summen()["saetze"]:
        if s["satz"] == 0 and (kauf or einl):
            s = {**s, "netto": s["netto"] - kauf - einl}
            if not s["netto"]:
                continue
        saetze.append(s)
    return saetze, kauf, einl


def pruefen(g):
    if g.gesperrt:
        raise GutscheinFehler(f"Gutschein {g.code} ist gesperrt.")
    if g.abgelaufen:
        raise GutscheinFehler(f"Gutschein {g.code} ist seit {g.gueltig_bis:%d.%m.%Y} abgelaufen.")
    if g.restwert <= 0:
        raise GutscheinFehler(f"Gutschein {g.code} ist bereits vollständig eingelöst.")


def verkaufen(bon, betrag):
    """Gutschein-Verkaufszeile auf den offenen Bon (der Gutschein entsteht beim Bezahlen)."""
    from .logik import _tse_sicherstellen

    betrag = runden(Decimal(betrag))
    if betrag <= 0 or betrag > HOECHSTWERT:
        raise GutscheinFehler(f"Gutscheinwert muss zwischen 0,01 € und {HOECHSTWERT:.0f} € liegen.")
    _tse_sicherstellen(bon.kassenvorgang)
    code = neuer_code()
    return Position.objects.create(
        beleg=bon, pos=beleg_logik._naechste_pos(bon), artikelnummer=code, bezeichnung=f"Mehrzweck-Gutschein {code}",
        menge=Decimal("1"), einzelpreis_netto=betrag, steuersatz=NULL, ist_pfand=True, zusatz=Position.GS_KAUF, ek_netto=NULL)


def einloesen(bon, code):
    """Gutschein auf den offenen Bon anrechnen: höchstens Restwert, höchstens bis der Bon 0 € ergibt."""
    code = normalisieren(code) or (code or "").strip().upper()
    g = Gutschein.objects.filter(code=code).first()
    if g is None:
        raise GutscheinFehler(f"Gutschein „{code}“ ist unbekannt.")
    pruefen(g)
    if bon.positionen.filter(artikelnummer=g.code, zusatz=Position.GS_EINL).exists():
        raise GutscheinFehler(f"Gutschein {g.code} ist auf diesem Bon schon angerechnet.")
    offen = bon.berechne_summen()["brutto"]
    if offen <= 0:
        raise GutscheinFehler("Erst die Ware scannen, dann den Gutschein einlösen.")
    betrag = min(g.restwert, offen)
    return Position.objects.create(
        beleg=bon, pos=beleg_logik._naechste_pos(bon), artikelnummer=g.code,
        bezeichnung=f"Gutschein {g.code} eingelöst", menge=Decimal("1"), einzelpreis_netto=-betrag, steuersatz=NULL,
        ist_pfand=True, zusatz=Position.GS_EINL, ek_netto=NULL)


@transaction.atomic
def nach_abschluss_buchen(kv, benutzer):
    """Beim Bezahlen (in derselben Transaktion wie der Abschluss): Gutscheine anlegen bzw. Einlösungen abbuchen."""
    if kv.training:
        return
    storno = kv.storno_von_id is not None
    for p in gutschein_zeilen(kv.beleg):
        betrag = p.gesamt_netto
        if p.zusatz == Position.GS_KAUF:
            if storno:  # Verkauf storniert: Gutschein auf 0 und sperren
                g = Gutschein.objects.select_for_update().get(code=p.artikelnummer)
                GutscheinBuchung.objects.create(gutschein=g, art=GutscheinBuchung.STORNO, betrag=betrag, kassenvorgang=kv, benutzer=benutzer)
                Gutschein.objects.filter(pk=g.pk).update(gesperrt=True, notiz=f"Verkauf storniert ({kv.beleg.nummer})"[:200])
            else:
                g = Gutschein.objects.create(code=p.artikelnummer, wert=betrag, gueltig_bis=standard_gueltig_bis(), verkauf=kv)
                GutscheinBuchung.objects.create(gutschein=g, art=GutscheinBuchung.VERKAUF, betrag=betrag, kassenvorgang=kv, benutzer=benutzer)
        else:
            g = Gutschein.objects.select_for_update().get(code=p.artikelnummer)
            if not storno and g.restwert < -betrag:
                raise GutscheinFehler(f"Gutschein {g.code} hat nur noch {g.restwert} € – bitte Zeile entfernen und neu einlösen.")
            GutscheinBuchung.objects.create(gutschein=g, art=GutscheinBuchung.STORNO if storno else GutscheinBuchung.EINLOESUNG,
                                            betrag=betrag, kassenvorgang=kv, benutzer=benutzer)


def vor_zahlung_pruefen(bon):
    """Vor dem Abschluss: Einlösungen noch gedeckt und gültig?"""
    for p in gutschein_zeilen(bon):
        if p.zusatz == Position.GS_EINL:
            g = Gutschein.objects.filter(code=p.artikelnummer).first()
            if g is None:
                raise GutscheinFehler(f"Gutschein {p.artikelnummer} ist unbekannt.")
            pruefen(g)
            if g.restwert < -p.gesamt_netto:
                raise GutscheinFehler(f"Gutschein {g.code} hat nur noch {g.restwert} € – bitte Zeile entfernen und neu einlösen.")


def storno_pruefen(bon):
    """Ein Bon mit verkauftem Gutschein lässt sich nur stornieren, solange der Gutschein unbenutzt ist."""
    for p in gutschein_zeilen(bon):
        if p.zusatz == Position.GS_KAUF:
            g = Gutschein.objects.filter(code=p.artikelnummer).first()
            if g and (g.restwert != g.wert or g.gesperrt):
                raise GutscheinFehler(f"Gutschein {g.code} wurde schon (teilweise) eingelöst – Storno nicht möglich.")
