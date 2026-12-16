"""KI-Preisvorschlag: Claude sucht auf Knopfdruck aktuelle Endkundenpreise im Internet (Websuche, kein Scraping)
und schlägt mit Begründung einen VK vor. Nur Information – übernommen wird von Hand (Mensch bestätigt)."""
from pydantic import BaseModel, ConfigDict, Field

from kern import ki

ANWEISUNG = """Recherchiere im Internet aktuelle Endkunden-Preise (brutto, inkl. MwSt., Deutschland) für genau dieses
Kfz-Teil. Nutze die Websuche (Online-Teilehändler, Preisvergleiche, Herstellerseiten). Nur Angebote für genau diese
Hersteller-/Artikelnummer bzw. ein eindeutig identisches Teil; keine Sets oder Paare, wenn ein Einzelteil gemeint ist
(sonst im Hinweis vermerken). Preise nicht erfinden – nur übernehmen, was auf der Seite steht, mit URL.
Schlage danach einen Verkaufspreis brutto für einen lokalen Teilehändler mit Beratung und sofortiger Verfügbarkeit vor
und begründe in 1–3 Sätzen. Halte die Mindestmarge über dem EK ein, wenn sie angegeben ist."""


class Angebot(BaseModel):
    model_config = ConfigDict(json_schema_extra=ki.alle_pflicht)
    anbieter: str = Field(description="Shop/Anbieter, z. B. 'kfzteile24'")
    preis_brutto: str = Field(description="Preis brutto in Euro als Zahl mit Punkt, z. B. '49.90'")
    url: str = Field("", description="URL des Angebots")
    hinweis: str = Field("", description="z. B. 'zzgl. Versand 4,95', 'Paarpreis', 'nicht lieferbar'; sonst leer")


class Marktpreise(BaseModel):
    model_config = ConfigDict(json_schema_extra=ki.alle_pflicht)
    gefunden: bool = Field(True, description="false, wenn keine verlässlichen Preise zu finden waren")
    angebote: list[Angebot] = Field(default_factory=list, description="Gefundene Angebote, günstigstes zuerst, höchstens 8")
    vorschlag_brutto: str = Field("", description="Vorgeschlagener VK brutto als Zahl mit Punkt, leer wenn keiner")
    begruendung: str = Field("", description="1–3 Sätze Begründung für den Vorschlag")


def recherchieren(artikel, benutzer=None):
    """-> (Marktpreise, [Marktpreis-Objekte]) ; wirft ki.KiFehler"""
    from kern.models import KiAufruf

    from . import kalkulation as k
    from .models import Marktpreis

    zeilen = [f"Artikel: {artikel.bezeichnung}", f"Hersteller: {artikel.hersteller or 'unbekannt'}",
              f"Herstellernummer: {artikel.herstellernummer or '–'}", f"EAN: {artikel.ean or '–'}",
              f"Unser VK brutto: {k.brutto(artikel.vk_netto, artikel.steuersatz)} €"]
    if artikel.ek_netto:
        zeilen.append(f"Unser EK netto: {artikel.ek_netto} € · Mindestmarge: {k.mindestmarge()} %")
    nummern = [v.nummer for v in artikel.vergleichsnummern.all()[:5]]
    if nummern:
        zeilen.append("Vergleichsnummern: " + ", ".join(nummern))
    erg = ki.extrahiere(Marktpreise, [{"type": "text", "text": "\n".join(zeilen)}], ANWEISUNG, "Preisvorschlag",
                        benutzer, werkzeuge=[ki.websuche(5)], timeout=180.0)
    aufruf = KiAufruf.objects.order_by("-pk").first()
    gespeichert = []
    for a in erg.angebote[:8]:
        preis = ki.dezimal(a.preis_brutto)
        if preis and preis > 0:
            gespeichert.append(Marktpreis.objects.create(
                artikel=artikel, anbieter=a.anbieter[:120], preis_brutto=preis, url=a.url[:500] if a.url.startswith("http") else "",
                hinweis=a.hinweis[:200], ki_aufruf=aufruf))
    return erg, gespeichert
