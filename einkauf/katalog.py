"""Anbindung an einen Teilekatalog mit Vergleichsnummern (TecDoc von TecAlliance, Etappe 3).

Noch NICHT angeschlossen: Alle Funktionen liefern leere Ergebnisse. Sobald die TecDoc-Lizenz da ist, wird hier
der Adapter eingebaut – die Fotosuche (kern/fotosuche.py) und die Teilesuche nutzen ihn dann automatisch.
Vergleichsnummern kommen ausschließlich aus Katalogdaten, Preislisten oder von Menschen – nie von der KI.
"""


def verfuegbar():
    return False


def vergleichsnummern(nummer, marke=""):
    """Alle bekannten Alternativen zu einer OE- oder Herstellernummer.
    -> Liste von Dicts {"marke": str, "nummer": str, "art": "oe"|"hersteller"} (heute: leer)."""
    return []


def teile_fuer_fahrzeug(hsn, tsn, teileart):
    """Passende Teile für ein Fahrzeug (KBA-Nummer HSN/TSN) und eine Teileart. (heute: leer)"""
    return []
