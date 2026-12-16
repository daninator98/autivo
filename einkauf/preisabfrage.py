"""Online-Preis-/Verfügbarkeitsabfrage beim Lieferanten (live, je Firma mit eigenen Zugangsdaten).

Jede Schnittstelle ist eine Klasse mit `abfragen(artikel) -> [LiveAngebot]`. Echte Lieferanten-APIs (TecCom, Händler-
Shops) werden hier ergänzt, sobald Zugang und Dokumentation vorliegen; bis dahin gibt es „simulation“ (für Tests/Demo).
Fehler einer Schnittstelle blockieren nie die Erfassung – dann gilt der Stand der Preisliste.
"""
import hashlib
from dataclasses import dataclass
from decimal import Decimal

from django.core.cache import cache


@dataclass
class LiveAngebot:
    lieferanten_artnr: str
    ek_netto: Decimal
    verfuegbar: Decimal | None = None
    lieferzeit_tage: int | None = None


class Abfrage:
    name = ""
    beschreibung = ""

    def __init__(self, zugang):
        self.zugang = zugang

    def abfragen(self, artikel):
        raise NotImplementedError


class Simulation(Abfrage):
    """Testschnittstelle: nimmt den Preislisten-Stand und würfelt reproduzierbar ±3 % / Bestand."""

    name = "simulation"
    beschreibung = "Simulation (Test/Demo, keine echte Verbindung)"

    def abfragen(self, artikel):
        aus = []
        for la in self.zugang.lieferant.artikel.filter(artikel=artikel):
            h = int(hashlib.sha256(f"{la.pk}".encode()).hexdigest()[:6], 16)
            faktor = Decimal(97 + h % 7) / 100
            aus.append(LiveAngebot(la.lieferanten_artnr, (la.ek_netto * faktor).quantize(Decimal("0.01")),
                                   Decimal(h % 12), la.lieferzeit_tage))
        return aus


SCHNITTSTELLEN = {k.name: k for k in (Simulation,)}


def auswahl():
    return [("", "– keine (nur Preisliste) –")] + [(k, v.beschreibung) for k, v in SCHNITTSTELLEN.items()]


def live(artikel, lieferanten_ids=None):
    """{lieferant_id: [LiveAngebot]} aller aktiven Zugänge; 5 Minuten zwischengespeichert. Fehler werden am Zugang vermerkt."""
    from plattform import mandant

    from .models import Lieferantenzugang

    ergebnis = {}
    qs = Lieferantenzugang.objects.filter(aktiv=True, lieferant__aktiv=True).exclude(adapter="").select_related("lieferant")
    if lieferanten_ids is not None:
        qs = qs.filter(lieferant_id__in=lieferanten_ids)
    for z in qs:
        klasse = SCHNITTSTELLEN.get(z.adapter)
        if klasse is None:
            continue
        schluessel = f"live:{mandant.aktuelle_nr()}:{z.lieferant_id}:{artikel.pk}"
        werte = cache.get(schluessel)
        if werte is None:
            try:
                werte = klasse(z).abfragen(artikel)
                cache.set(schluessel, werte, 300)
                if z.letzter_fehler:
                    z.letzter_fehler = ""
                    z.save(update_fields=["letzter_fehler"])
            except Exception as e:  # noqa: BLE001 – Lieferanten-Ausfall darf nie die Theke blockieren
                z.letzter_fehler = str(e)[:300]
                z.save(update_fields=["letzter_fehler"])
                continue
        ergebnis[z.lieferant_id] = werte
    return ergebnis
