"""Jahresbonus: Umsatz eines Kunden im Jahr gegen die Bonusstaffel (Kunde vor Kundengruppe) -> Gutschrift-Entwurf.

Die Gutschrift wird nach Steuersätzen aufgeteilt (Entgeltminderung im Verhältnis des Umsatzes) und bleibt Entwurf,
bis das Büro sie prüft und abschließt. Bonus-Positionen tragen die Artikelnummer BONUS-<Jahr>; sie zählen nicht
zur Bonusgrundlage und verhindern eine doppelte Gutschrift."""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db import transaction

from belege.auswertung import beitrag, positionen
from belege.models import Beleg, Position, runden
from kunden.models import Bonusstaffel, Kunde

from .verdichtung import BONUS_PRAEFIX

NULL = Decimal("0")


class BonusFehler(ValueError):
    pass


def staffel_fuer(kunde, staffeln):
    eigene = [s for s in staffeln if s.kunde_id == kunde.pk]
    if eigene:
        return eigene
    return [s for s in staffeln if s.kunde_id is None and s.kundengruppe_id and s.kundengruppe_id == kunde.kundengruppe_id]


def _umsatz_je_satz(jahr, kunden_ids):
    werte = defaultdict(lambda: defaultdict(lambda: NULL))
    qs = (positionen(date(jahr, 1, 1), date(jahr, 12, 31)).filter(beleg__kunde_id__in=kunden_ids)
          .exclude(artikelnummer__startswith=BONUS_PRAEFIX))
    for p in qs:
        netto, _ = beitrag(p)
        werte[p.beleg.kunde_id][p.steuersatz] += netto
    return werte


def vorschlag(jahr):
    """-> Liste {kunde, umsatz, staffel, prozent, betrag, schon} für alle Kunden mit Staffel."""
    staffeln = list(Bonusstaffel.objects.all())
    gruppen = {s.kundengruppe_id for s in staffeln if s.kundengruppe_id}
    kunden = list(Kunde.objects.filter(pk__in=[s.kunde_id for s in staffeln if s.kunde_id])
                  | Kunde.objects.filter(kundengruppe_id__in=gruppen))
    umsatz = _umsatz_je_satz(jahr, [k.pk for k in kunden])
    schon = set(Position.objects.filter(artikelnummer=f"{BONUS_PRAEFIX}{jahr}", beleg__typ=Beleg.GUTSCHRIFT)
                .values_list("beleg__kunde_id", flat=True))
    ergebnis = []
    for k in kunden:
        summe = sum(umsatz[k.pk].values(), NULL)
        passend = [s for s in staffel_fuer(k, staffeln) if s.ab_umsatz <= summe]
        s = max(passend, key=lambda s: s.ab_umsatz) if passend else None
        ergebnis.append({"kunde": k, "umsatz": summe, "staffel": s, "prozent": s.prozent if s else NULL,
                         "betrag": runden(summe * s.prozent / 100) if s and summe > 0 else NULL, "schon": k.pk in schon})
    ergebnis.sort(key=lambda z: (-z["betrag"], z["kunde"].name))
    return ergebnis


@transaction.atomic
def gutschrift_erzeugen(kunde, jahr, benutzer):
    zeile = next((z for z in vorschlag(jahr) if z["kunde"].pk == kunde.pk), None)
    if zeile is None or not zeile["betrag"]:
        raise BonusFehler(f"{kunde.name}: kein Bonus für {jahr}.")
    if zeile["schon"]:
        raise BonusFehler(f"{kunde.name}: Bonus {jahr} wurde schon gutgeschrieben.")
    saetze = {satz: wert for satz, wert in _umsatz_je_satz(jahr, [kunde.pk])[kunde.pk].items() if wert > 0}
    gesamt = sum(saetze.values(), NULL)
    gs = Beleg.objects.create(typ=Beleg.GUTSCHRIFT, kunde=kunde, erstellt_von=benutzer,
                              bemerkung=f"Jahresbonus {jahr}: {zeile['prozent']} % auf {zeile['umsatz']} € Umsatz netto.")
    rest = zeile["betrag"]
    for i, (satz, wert) in enumerate(sorted(saetze.items(), key=lambda x: -x[1]), start=1):
        anteil = rest if i == len(saetze) else runden(zeile["betrag"] * wert / gesamt)
        rest -= anteil
        Position.objects.create(beleg=gs, pos=i, artikelnummer=f"{BONUS_PRAEFIX}{jahr}", steuersatz=satz,
                                bezeichnung=f"Jahresbonus {jahr} ({zeile['prozent']} %)"
                                + (f" – Umsatz zu {satz:g} % MwSt." if len(saetze) > 1 else ""),
                                menge=Decimal("1"), einheit="psch", einzelpreis_netto=anteil)
    return gs
