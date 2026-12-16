"""KI: Fahrzeugschein (Zulassungsbescheinigung Teil I) aus Foto oder PDF auslesen."""
import re
from typing import Optional

from pydantic import BaseModel, Field

from kern import ki


class FahrzeugscheinDaten(BaseModel):
    kennzeichen: Optional[str] = Field(None, description="Amtliches Kennzeichen (Feld A), z. B. 'B-AB 1234'")
    fin: Optional[str] = Field(None, description="Fahrzeug-Identifizierungsnummer (Feld E), 17 Zeichen")
    hsn: Optional[str] = Field(None, description="Herstellerschlüsselnummer (Feld 2.1), 4 Ziffern")
    tsn: Optional[str] = Field(None, description="Typschlüsselnummer (Feld 2.2), erste 3 Zeichen")
    hersteller: Optional[str] = Field(None, description="Marke (Feld D.1)")
    modell: Optional[str] = Field(None, description="Handelsbezeichnung (Feld D.3), sonst Typ (D.2)")
    erstzulassung: Optional[str] = Field(None, description="Datum der Erstzulassung (Feld B) als JJJJ-MM-TT")
    leistung_kw: Optional[int] = Field(None, description="Nennleistung in kW (Feld P.2)")
    hubraum_ccm: Optional[int] = Field(None, description="Hubraum in cm³ (Feld P.1)")
    kraftstoff: Optional[str] = Field(None, description="Kraftstoffart (Feld P.3), z. B. Diesel, Benzin")
    unsicher: list[str] = Field(default_factory=list, description="Felder, die schlecht lesbar waren")


ANWEISUNG = (
    "Das ist ein Foto oder Scan eines deutschen Fahrzeugscheins (Zulassungsbescheinigung Teil I). "
    "Lies nur die Fahrzeugdaten aus (keine Angaben zum Halter). Trage schlecht lesbare Felder zusätzlich in "
    "'unsicher' ein. Ist es kein Fahrzeugschein, lass alle Felder leer."
)


def fahrzeugschein_lesen(dateiname, daten, benutzer=None):
    """Gibt (initialwerte für das Fahrzeugformular, Hinweise) zurück."""
    block = ki.datei_block(daten, ki.mime_von(dateiname, daten))
    d = ki.extrahiere(FahrzeugscheinDaten, [block], ANWEISUNG, "Fahrzeugschein", benutzer)
    werte = {
        "kennzeichen": (d.kennzeichen or "").upper().strip(),
        "fin": re.sub(r"\s", "", (d.fin or "").upper()),
        "hsn": re.sub(r"\D", "", d.hsn or "")[:4],
        "tsn": re.sub(r"\s", "", (d.tsn or "").upper())[:10],
        "hersteller": d.hersteller or "",
        "modell": d.modell or "",
        "erstzulassung": ki.datum(d.erstzulassung),
        "leistung_kw": d.leistung_kw,
        "hubraum_ccm": d.hubraum_ccm,
        "kraftstoff": d.kraftstoff or "",
    }
    hinweise = [f"Bitte prüfen: {f}" for f in d.unsicher]
    if werte["fin"] and (len(werte["fin"]) != 17 or re.search(r"[IOQ]", werte["fin"])):
        hinweise.append("Die FIN sieht nicht gültig aus (17 Zeichen, ohne I, O, Q) – bitte mit dem Schein vergleichen.")
    if werte["hsn"] and len(werte["hsn"]) != 4:
        hinweise.append("Die HSN hat normalerweise 4 Ziffern – bitte prüfen.")
    if not any(werte.values()):
        hinweise.append("Es wurden keine Fahrzeugdaten erkannt. Ist das ein Fahrzeugschein?")
    return werte, hinweise
