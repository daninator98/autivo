"""KI-Vorschlag für den Verkaufstext eines Artikels. Nur Vorschlag – gespeichert wird erst nach Klick (Mensch bestätigt)."""
from pydantic import BaseModel, ConfigDict, Field

from kern import ki

ANWEISUNG = """Schreibe einen kurzen Verkaufstext (Deutsch, sachlich, 1–3 Sätze oder bis zu 4 kurze Stichpunkte mit „– “)
für dieses Kfz-Ersatzteil, wie er in Angebot und Rechnung unter der Artikelbezeichnung steht: Lieferumfang, wichtige
Merkmale, ggf. Hinweis zum Einbau (z. B. „Schrauben mit tauschen“). Recherchiere die Herstellerangaben per Websuche.
Keine Preise, keine Werbefloskeln, keine erfundenen technischen Daten – lieber kürzer. Ohne Fahrzeugliste."""


class Verkaufstext(BaseModel):
    model_config = ConfigDict(json_schema_extra=ki.alle_pflicht)
    text: str = Field(description="Der Verkaufstext, höchstens 400 Zeichen")


def vorschlagen(artikel, benutzer=None):
    """-> str ; wirft ki.KiFehler"""
    zeilen = [f"Artikel: {artikel.bezeichnung}", f"Hersteller: {artikel.hersteller or 'unbekannt'}",
              f"Herstellernummer: {artikel.herstellernummer or '–'}", f"EAN: {artikel.ean or '–'}",
              f"Warengruppe: {artikel.warengruppe or '–'}"]
    if artikel.verkaufstext:
        zeilen.append(f"Bisheriger Text: {artikel.verkaufstext}")
    erg = ki.extrahiere(Verkaufstext, [{"type": "text", "text": "\n".join(zeilen)}], ANWEISUNG, "Verkaufstext",
                        benutzer, werkzeuge=[ki.websuche(3)], timeout=120.0)
    return erg.text.strip()[:600]
