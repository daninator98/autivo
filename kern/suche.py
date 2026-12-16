"""Schnellsuche über alles (Teile, Kennzeichen, Kunden, Belege) – Marken zuerst, mit optionaler KI-Auslegung.

Marken-zuerst-Prinzip (Wunsch für TecDoc): Zuerst werden nur die Marken mit ihrer Trefferzahl geladen
(eine Zählabfrage), die Teile erst für die gewählte Marke bzw. die Kernmarken. So bleibt die Suche auch bei
Millionen Katalogeinträgen schnell; der TecDoc-Adapter (Etappe 3) liefert später dieselbe Struktur.
"""
import re
from typing import Optional

from django.db.models import Count, Q, Value
from django.db.models.functions import Replace, Upper
from pydantic import BaseModel, Field

from artikel.models import Artikel, vergleich_q
from belege.models import Beleg
from kunden.models import Fahrzeug, Kunde

from .models import Firma
from .rollen import BUERO, LAGER, THEKE, hat_rolle

# Alltagswörter an der Theke -> Begriffe im Artikelstamm
SYNONYME = {
    "klötze": ["bremsbelag"], "kloetze": ["bremsbelag"], "beläge": ["bremsbelag"], "belaege": ["bremsbelag"],
    "belag": ["bremsbelag"], "bremsklötze": ["bremsbelag"], "scheiben": ["bremsscheibe"], "scheibe": ["bremsscheibe"],
    "akku": ["batterie"], "batt": ["batterie"], "kerzen": ["zündkerze"], "kerze": ["zündkerze"],
    "wischer": ["wischer", "wischerblatt"], "wischblätter": ["wischer"], "lima": ["lichtmaschine"],
    "ölfilter": ["ölfilter", "oelfilter"], "oelfilter": ["ölfilter"], "luftfi": ["luftfilter"],
    "pollenfilter": ["innenraumfilter"], "innenraum": ["innenraumfilter"], "dieselfilter": ["kraftstofffilter"],
    "spritfilter": ["kraftstofffilter"], "vorne": ["vorderachse", "vorn"], "hinten": ["hinterachse"],
}
TREFFER_JE_MARKE = 25


def norm(text):
    return re.sub(r"[^0-9A-Z]", "", (text or "").upper())


def _begriffe(wort):
    w = wort.lower()
    begriffe = [w] + [s for s in SYNONYME.get(w, []) if s != w]
    # SQLite vergleicht Groß/klein nur bei a–z ohne Umlaute: „ölfilter“ fände „Ölfilter“ sonst nicht
    return list(dict.fromkeys(begriffe + [b[:1].upper() + b[1:] for b in begriffe] + [b.upper() for b in begriffe]))


def artikel_filter(q):
    """Jedes Wort muss passen (UND); je Wort reicht ein Feld oder ein Synonym (ODER)."""
    filt = Q()
    for wort in q.split():
        teil = Q()
        for b in _begriffe(wort):
            teil |= (Q(artikelnummer__icontains=b) | Q(bezeichnung__icontains=b) | Q(hersteller__icontains=b)
                     | Q(warengruppe__icontains=b) | Q(ean=b))
        n = norm(wort)
        if len(n) >= 3 and any(c.isdigit() for c in n):
            teil |= Q(hnr_norm__contains=n) | Q(artnr_norm__contains=n) | vergleich_q(wort)
        filt &= teil
    return filt


def _artikel_basis():
    weg = lambda feld: Replace(Replace(Replace(Replace(Upper(feld), Value(" "), Value("")), Value("-"), Value("")),
                                       Value("."), Value("")), Value("/"), Value(""))
    return Artikel.objects.filter(aktiv=True).annotate(hnr_norm=weg("herstellernummer"), artnr_norm=weg("artikelnummer"))


def kernmarken():
    return [m.strip() for m in Firma.laden().kernmarken.split(",") if m.strip()]


def marken_uebersicht(q):
    """Schritt 1: nur Marken + Anzahl (eine schnelle Zählabfrage)."""
    kern = {m.lower() for m in kernmarken()}
    zeilen = (_artikel_basis().filter(artikel_filter(q)).values("hersteller").annotate(anzahl=Count("id"))
              .order_by("hersteller"))
    marken = [{"name": z["hersteller"] or "ohne Marke", "wert": z["hersteller"], "anzahl": z["anzahl"],
               "kern": (z["hersteller"] or "").lower() in kern} for z in zeilen]
    marken.sort(key=lambda m: (not m["kern"], -m["anzahl"], m["name"].lower()))
    return marken


def artikel_der_marke(q, marke):
    """Schritt 2: Teile einer Marke laden (begrenzt)."""
    return list(_artikel_basis().filter(artikel_filter(q), hersteller=marke).order_by("bezeichnung")[:TREFFER_JE_MARKE])


def suche(q, user, marke=None):
    """Ergebnis-Dict je Bereich; berücksichtigt die Rechte des Benutzers."""
    q = q.strip()[:200]
    ergebnis = {"q": q, "marken": [], "artikel": [], "gewaehlt": marke, "kunden": [], "fahrzeuge": [], "belege": []}
    if not q:
        return ergebnis
    if hat_rolle(user, THEKE, LAGER, BUERO):
        ergebnis["marken"] = marken_uebersicht(q)
        if marke is None:
            # Ohne Auswahl: Teile der Kernmarken sofort zeigen, bei nur einer Marke diese
            vorauswahl = [m for m in ergebnis["marken"] if m["kern"]] or ergebnis["marken"][:1]
            for m in vorauswahl[:3]:
                ergebnis["artikel"] += artikel_der_marke(q, m["wert"])
        else:
            ergebnis["artikel"] = artikel_der_marke(q, marke)
    if hat_rolle(user, THEKE, BUERO):
        from kunden.views import suche_kunden

        ergebnis["kunden"] = list(suche_kunden(q, Kunde.objects.filter(aktiv=True))[:10])
        kz = norm(q)
        if len(kz) >= 3:
            fz = Fahrzeug.objects.select_related("kunde").annotate(
                kz_norm=Replace(Replace(Upper("kennzeichen"), Value(" "), Value("")), Value("-"), Value("")))
            ergebnis["fahrzeuge"] = list(fz.filter(Q(kz_norm__contains=kz) | Q(fin__icontains=kz))[:10])
        if re.search(r"\d", q):
            ergebnis["belege"] = list(Beleg.objects.filter(nummer__icontains=q.replace(" ", ""))
                                      .select_related("kunde").order_by("-erstellt_am")[:10])
    ergebnis["anzahl"] = sum(m["anzahl"] for m in ergebnis["marken"]) + len(ergebnis["kunden"]) + \
        len(ergebnis["fahrzeuge"]) + len(ergebnis["belege"])
    return ergebnis


# --- KI-Suche: Anfrage in normaler Sprache verstehen ------------------------------------

class SuchAnfrage(BaseModel):
    teile: list[str] = Field(default_factory=list,
                             description="Gesuchte Teile als Fachbegriffe im Singular, z. B. 'Bremsbelag', 'Bremsscheibe', 'Ölfilter'")
    einbauposition: Optional[str] = Field(None, description="z. B. 'Vorderachse', 'Hinterachse', 'links', 'rechts'")
    marke_teil: Optional[str] = Field(None, description="Gewünschter Teilehersteller, z. B. 'Bosch', falls genannt")
    fahrzeug: Optional[str] = Field(None, description="Fahrzeug in Kurzform, z. B. 'VW Golf 7 1.6 TDI'")
    kennzeichen: Optional[str] = Field(None, description="Amtliches Kennzeichen, falls genannt")
    sonstiges: Optional[str] = Field(None, description="Kunde, Belegnummer oder anderes Suchwort, falls kein Teil gemeint ist")


KI_ANWEISUNG = (
    "Oben steht eine Suchanfrage an der Theke eines Kfz-Teilehändlers, oft umgangssprachlich oder mit Tippfehlern. "
    "Übersetze sie in Fachbegriffe für die Artikelsuche. Erfinde nichts dazu."
)


def ki_auslegen(text, user):
    from . import ki

    d = ki.extrahiere(SuchAnfrage, [{"type": "text", "text": text[:500]}], KI_ANWEISUNG, "KI-Suche", user)
    suchbegriffe = [" ".join(t for t in [teil, d.marke_teil] if t) for teil in d.teile] or \
        [t for t in [d.kennzeichen, d.sonstiges] if t]
    return d, suchbegriffe
