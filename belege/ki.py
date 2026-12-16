"""KI: Bestellung aus E-Mail- oder Messenger-Text in einen Auftragsentwurf übersetzen."""
from decimal import Decimal
from typing import Optional

from django.db.models import Q
from pydantic import BaseModel, Field

from artikel.models import Artikel
from artikel.views import suche_artikel
from kern import ki
from kunden.models import Kunde
from kunden.views import suche_kunden


class Bestellzeile(BaseModel):
    suchbegriff: str = Field(description="Teil in eigenen Worten, kurz, z. B. 'Ölfilter' oder 'Bremsbeläge vorne'")
    artikelnummer: Optional[str] = Field(None, description="Artikel- oder Herstellernummer, falls genannt")
    menge: float = Field(1, description="Bestellmenge; 'ein Satz' = 1")
    hinweis: Optional[str] = Field(None, description="Zusatz zur Position, z. B. Marke oder Achse")


class BestellungAusText(BaseModel):
    kunde: Optional[str] = Field(None, description="Name der Werkstatt / des Absenders, falls erkennbar")
    telefon_oder_email: Optional[str] = Field(None, description="Telefon oder E-Mail des Absenders, falls genannt")
    fahrzeug: Optional[str] = Field(None, description="Fahrzeugangaben (Kennzeichen, Modell, HSN/TSN), falls genannt")
    positionen: list[Bestellzeile] = Field(default_factory=list)
    bemerkung: Optional[str] = Field(None, description="Lieferwunsch, Termin oder Sonstiges")


ANWEISUNG = (
    "Oben steht eine Nachricht (E-Mail, WhatsApp, Notiz) an einen Kfz-Teilehändler. "
    "Erfasse daraus die bestellten Teile mit Menge sowie Absender und Fahrzeug. "
    "Grüße und Smalltalk ignorieren. Erfinde keine Teile, die nicht genannt sind."
)


def treffer_fuer(zeile, limit=5):
    """Mögliche Artikel zu einer erkannten Zeile, bester zuerst."""
    if zeile.get("artikelnummer"):
        nr = zeile["artikelnummer"].strip()
        exakt = list(Artikel.objects.filter(aktiv=True).filter(
            Q(artikelnummer__iexact=nr) | Q(herstellernummer__iexact=nr) | Q(ean=nr))[:limit])
        if exakt:
            return exakt
    begriff = " ".join(t for t in [zeile.get("suchbegriff"), zeile.get("hinweis")] if t)
    gefunden = list(suche_artikel(begriff, Artikel.objects.filter(aktiv=True))[:limit])
    if not gefunden and zeile.get("suchbegriff"):
        # Fallback: nur das wichtigste Wort (z. B. 'Ölfilter')
        gefunden = list(suche_artikel(zeile["suchbegriff"].split()[0], Artikel.objects.filter(aktiv=True))[:limit])
    return gefunden


def nachricht_auslesen(text, benutzer=None):
    if len(text) > 20000:
        raise ki.KiFehler("Die Nachricht ist sehr lang – bitte nur den relevanten Teil einfügen.")
    d = ki.extrahiere(BestellungAusText, [{"type": "text", "text": text}], ANWEISUNG, "Bestellung aus Nachricht", benutzer)
    zeilen = []
    for p in d.positionen:
        z = {"suchbegriff": p.suchbegriff, "artikelnummer": p.artikelnummer or "", "hinweis": p.hinweis or "",
             "menge": Decimal(str(p.menge)).quantize(Decimal("0.01")) if p.menge and p.menge > 0 else Decimal("1")}
        z["treffer"] = treffer_fuer(z)
        zeilen.append(z)
    kunden = []
    for hinweis in [d.kunde, d.telefon_oder_email]:
        if hinweis:
            kunden += [k for k in suche_kunden(hinweis, Kunde.objects.filter(aktiv=True))[:5] if k not in kunden]
    return {"kunde_text": d.kunde or "", "kontakt": d.telefon_oder_email or "", "fahrzeug": d.fahrzeug or "",
            "bemerkung": d.bemerkung or "", "zeilen": zeilen, "kunden": kunden}
