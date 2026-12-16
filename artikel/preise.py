"""Preisfindung: Welcher Preis und Rabatt gilt für diesen Artikel bei diesem Kunden heute?

Reihenfolge (die erste passende Stufe gewinnt, eine günstigere Aktion schlägt alles außer dem Festpreis):

1. Festpreis für den Kunden, dann für seine Kundengruppe (vereinbarter Nettopreis, kein Rabatt)
2. Rabattregel des Kunden (genaueste zuerst: Hersteller + Warengruppe > Hersteller > Warengruppe > alle)
3. Rabattregel der Kundengruppe mit Hersteller/Warengruppe
4. Rabatt % am Kunden (wie bisher)
5. allgemeine Regel bzw. Grundrabatt der Kundengruppe
6. VK des Artikels
+ Aktionspreis (von/bis, gilt für alle, auch an der Kasse), wenn er für den Kunden günstiger ist.

Regelarten: Rabatt auf den VK, Rabatt auf den Listenpreis (UVP), Aufschlag auf den EK.
Nur Vorschläge für die Position – im Beleg bleibt alles von Hand änderbar.
"""
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

NULL = Decimal("0")


def _runden(wert):
    from belege.models import runden

    return runden(wert)


@dataclass
class Preis:
    preis_netto: Decimal
    rabatt_prozent: Decimal = NULL
    quelle: str = "VK"

    @property
    def effektiv(self):
        """Nettopreis je Einheit nach Rabatt."""
        return _runden(self.preis_netto * (1 - self.rabatt_prozent / 100))


def _passt(regel, artikel):
    h, w = regel.hersteller.strip().lower(), regel.warengruppe.strip().lower()
    if h and h != (artikel.hersteller or "").strip().lower():
        return False
    if w and w != (artikel.warengruppe or "").strip().lower():
        return False
    return True


def _genauigkeit(regel):
    return (2 if regel.hersteller.strip() else 0) + (1 if regel.warengruppe.strip() else 0)


def _beste_regel(regeln, artikel, nur_spezifisch=False):
    passend = [r for r in regeln if _passt(r, artikel) and (not nur_spezifisch or _genauigkeit(r) > 0)]
    return max(passend, key=lambda r: (_genauigkeit(r), r.pk), default=None)


def _aus_regel(regel, artikel, wer):
    from .models import Rabattregel

    ziel = " · ".join(t for t in (regel.hersteller, regel.warengruppe) if t.strip()) or "alle Artikel"
    if regel.art == Rabattregel.AUFSCHLAG_EK:
        return Preis(_runden(artikel.ek_netto * (1 + regel.wert / 100)), NULL, f"{wer}: EK + {regel.wert:g} % ({ziel})")
    if regel.art == Rabattregel.RABATT_UVP and artikel.uvp_netto:
        return Preis(artikel.uvp_netto, regel.wert, f"{wer}: Listenpreis − {regel.wert:g} % ({ziel})")
    return Preis(artikel.vk_netto, regel.wert, f"{wer}: − {regel.wert:g} % ({ziel})")


def aktionspreis(artikel, datum=None):
    from .models import Aktionspreis

    datum = datum or timezone.localdate()
    return (Aktionspreis.objects.filter(artikel=artikel, von__lte=datum)
            .filter(Q(bis__isnull=True) | Q(bis__gte=datum)).order_by("preis_netto").first())


def festpreis(artikel, kunde, datum=None):
    from .models import Festpreis

    if kunde is None:
        return None
    datum = datum or timezone.localdate()
    qs = Festpreis.objects.filter(artikel=artikel).filter(Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=datum))
    fp = qs.filter(kunde=kunde).first()
    if fp is None and kunde.kundengruppe_id:
        fp = qs.filter(kundengruppe_id=kunde.kundengruppe_id).first()
    return fp


def preis_fuer(artikel, kunde=None, datum=None):
    """-> Preis(preis_netto, rabatt_prozent, quelle)"""
    from .models import Rabattregel

    fp = festpreis(artikel, kunde, datum)
    if fp:
        bis = f" bis {fp.gueltig_bis:%d.%m.%Y}" if fp.gueltig_bis else ""
        return Preis(fp.preis_netto, NULL, f"Festpreis {'Kunde' if fp.kunde_id else 'Gruppe ' + str(fp.kundengruppe)}{bis}")

    standard = Preis(artikel.vk_netto)
    if kunde is not None:
        gruppe = kunde.kundengruppe if kunde.kundengruppe_id else None
        eigene = list(Rabattregel.objects.filter(kunde=kunde))
        gruppen = list(Rabattregel.objects.filter(kundengruppe=gruppe)) if gruppe else []
        r = _beste_regel(eigene, artikel)
        if r:
            standard = _aus_regel(r, artikel, "Kunde")
        elif gruppe and (r := _beste_regel(gruppen, artikel, nur_spezifisch=True)):
            standard = _aus_regel(r, artikel, f"Gruppe {gruppe}")
        elif kunde.rabatt_prozent:
            standard = Preis(artikel.vk_netto, kunde.rabatt_prozent, f"Kundenrabatt {kunde.rabatt_prozent:g} %")
        elif gruppe and (r := _beste_regel(gruppen, artikel)):
            standard = _aus_regel(r, artikel, f"Gruppe {gruppe}")
        elif gruppe and gruppe.rabatt_prozent:
            standard = Preis(artikel.vk_netto, gruppe.rabatt_prozent, f"Gruppe {gruppe}: − {gruppe.rabatt_prozent:g} %")

    aktion = aktionspreis(artikel, datum)
    if aktion and aktion.preis_netto < standard.effektiv:
        bis = f" bis {aktion.bis:%d.%m.%Y}" if aktion.bis else ""
        return Preis(aktion.preis_netto, NULL, f"Aktion{bis}")
    return standard
