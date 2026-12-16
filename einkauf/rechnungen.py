"""Eingangsrechnungen erfassen (E-Rechnung oder KI), zuordnen und gegen Bestellung/Wareneingang prüfen."""
import re
from decimal import Decimal
from typing import Optional

from django.core.files.base import ContentFile
from pydantic import BaseModel, ConfigDict, Field

from kern import ki

from . import eingang
from .models import Bestellung, Eingangsrechnung, Lieferant


def _alle_pflicht(schema, _modell):
    # Die API verkraftet nur wenige optionale Felder (sonst "Schema is too complex"): alle Felder als Pflicht
    # melden, leere Texte = "", unbekannte Zahlen = null. Die Python-Standardwerte bleiben fuer Tests/Code erhalten.
    schema["required"] = list(schema.get("properties", {}))


class RechnungsZeile(BaseModel):
    model_config = ConfigDict(json_schema_extra=_alle_pflicht)
    artnr: str = Field("", description="Artikelnummer des Lieferanten")
    bezeichnung: str
    menge: Optional[float] = None
    einzelpreis_netto: Optional[float] = None
    gesamt_netto: Optional[float] = None
    steuersatz: Optional[float] = None


class RechnungsDaten(BaseModel):
    model_config = ConfigDict(json_schema_extra=_alle_pflicht)
    ist_rechnung: bool = Field(description="false, wenn das Dokument keine Rechnung/Gutschrift ist")
    gutschrift: bool = False
    lieferant_name: str = ""
    lieferant_ust_id: str = Field("", description="USt-IdNr. des Rechnungsstellers, z. B. DE123456789")
    rechnungsnummer: str = ""
    datum: str = Field("", description="Rechnungsdatum JJJJ-MM-TT")
    faellig_am: str = Field("", description="Fälligkeitsdatum JJJJ-MM-TT")
    bestellnummer: str = Field("", description="Unsere Bestellnummer / Ihre Referenz, falls angegeben")
    netto: Optional[float] = None
    steuer: Optional[float] = None
    brutto: Optional[float] = None
    iban: str = ""
    positionen: list[RechnungsZeile] = Field(default_factory=list)


KI_ANWEISUNG = (
    "Das ist eine Eingangsrechnung eines Lieferanten an einen Kfz-Teilehändler. Erfasse Kopfdaten, Summen und "
    "alle Positionen. Beträge netto, sofern nicht anders gekennzeichnet."
)


def _ki_lesen(dateiname, daten, benutzer):
    block = ki.datei_block(daten, ki.mime_von(dateiname, daten))
    d = ki.extrahiere(RechnungsDaten, [block], KI_ANWEISUNG, "Eingangsrechnung", benutzer)
    if not d.ist_rechnung:
        raise ki.KiFehler("Das Dokument sieht nicht wie eine Rechnung aus.")
    return {
        "format": "PDF/Bild (KI)", "gutschrift": d.gutschrift, "lieferant_name": d.lieferant_name or "",
        "lieferant_ust_id": d.lieferant_ust_id or "", "rechnungsnummer": d.rechnungsnummer or "",
        "datum": ki.datum(d.datum), "faellig_am": ki.datum(d.faellig_am), "bestellnummer": d.bestellnummer or "",
        "netto": ki.dezimal(d.netto), "steuer": ki.dezimal(d.steuer), "brutto": ki.dezimal(d.brutto),
        "iban": d.iban or "",
        "positionen": [{"artnr": p.artnr or "", "bezeichnung": p.bezeichnung, "menge": ki.dezimal(p.menge),
                        "einzelpreis_netto": ki.dezimal(p.einzelpreis_netto), "gesamt_netto": ki.dezimal(p.gesamt_netto),
                        "steuersatz": ki.dezimal(p.steuersatz)} for p in d.positionen],
    }


def _ust(text):
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def lieferant_finden(daten):
    if daten.get("lieferant_ust_id"):
        ust = _ust(daten["lieferant_ust_id"])
        for l in Lieferant.objects.exclude(ust_id=""):
            if _ust(l.ust_id) == ust:
                return l
    name = (daten.get("lieferant_name") or "").strip()
    if name:
        exakt = Lieferant.objects.filter(name__iexact=name).first()
        if exakt:
            return exakt
        erstes_wort = name.split()[0]
        treffer = Lieferant.objects.filter(name__icontains=erstes_wort)
        if len(erstes_wort) >= 4 and treffer.count() == 1:
            return treffer.first()
    return None


def bestellung_finden(lieferant, bestellnummer):
    if bestellnummer:
        b = Bestellung.objects.filter(nummer__iexact=bestellnummer.strip()).first()
        if b:
            return b
    if lieferant:
        return (Bestellung.objects.filter(lieferant=lieferant, rechnungen__isnull=True)
                .exclude(status__in=[Bestellung.ENTWURF, Bestellung.STORNIERT]).order_by("-bestellt_am").first())
    return None


def _json(positionen):
    """Decimal -> str für das JSON-Feld."""
    return [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in p.items()} for p in positionen]


def erfassen(datei, benutzer):
    """Liest eine hochgeladene Rechnung ein und legt sie an. Wirft eingang.KeineERechnung oder ki.KiFehler."""
    roh = datei.read()
    try:
        daten = eingang.lese_datei(datei.name, roh)
        quelle = Eingangsrechnung.XRECHNUNG if "UBL" in daten["format"] else Eingangsrechnung.ZUGFERD
    except eingang.KeineERechnung as grund:
        if not ki.verfuegbar():
            raise eingang.KeineERechnung(f"{grund} Für reine PDFs/Fotos bitte die KI einrichten.") from grund
        daten = _ki_lesen(datei.name, roh, benutzer)
        quelle = Eingangsrechnung.KI
    hinweise = eingang.pruefe_rechnung(daten)
    lieferant = lieferant_finden(daten)
    if lieferant is None:
        hinweise.append("Lieferant nicht im Register gefunden – bitte zuordnen.")
    if daten.get("rechnungsnummer") and Eingangsrechnung.objects.filter(
            rechnungsnummer=daten["rechnungsnummer"], lieferant=lieferant).exists():
        hinweise.append("Achtung: Eine Rechnung mit dieser Nummer von diesem Lieferanten gibt es schon (Doppelerfassung?).")
    if quelle == Eingangsrechnung.KI:
        hinweise.insert(0, "Von der KI aus PDF/Foto gelesen – Beträge bitte mit dem Original vergleichen.")
    r = Eingangsrechnung(
        lieferant=lieferant, lieferant_name=daten["lieferant_name"], lieferant_ust_id=daten["lieferant_ust_id"],
        rechnungsnummer=daten["rechnungsnummer"], datum=daten["datum"], faellig_am=daten["faellig_am"],
        bestellnummer=daten["bestellnummer"], netto=daten["netto"], steuer=daten["steuer"], brutto=daten["brutto"],
        iban=daten["iban"], gutschrift=daten["gutschrift"], positionen=_json(daten["positionen"]), quelle=quelle,
        format=daten["format"], dateiname=datei.name[:200], bestellung=bestellung_finden(lieferant, daten["bestellnummer"]),
        hinweise=hinweise, erfasst_von=benutzer,
    )
    r.datei.save(datei.name, ContentFile(roh), save=False)
    r.save()
    return r


def abgleich(rechnung):
    """Vergleicht jede Rechnungsposition mit der Bestellung (Menge geliefert, EK-Preis)."""
    zeilen, hinweise = [], []
    bestellpos = list(rechnung.bestellung.positionen.select_related("artikel")) if rechnung.bestellung else []
    benutzt = set()
    for p in rechnung.positionen:
        artnr = (p.get("artnr") or "").strip()
        bp = next((b for b in bestellpos if b.pk not in benutzt and artnr and
                   (b.lieferanten_artnr == artnr or (b.artikel and eingang_norm(b.artikel.herstellernummer) == eingang_norm(artnr)))), None)
        menge = Decimal(p["menge"]) if p.get("menge") not in (None, "") else None
        preis = Decimal(p["einzelpreis_netto"]) if p.get("einzelpreis_netto") not in (None, "") else None
        status, text = "ok", ""
        if rechnung.bestellung is None:
            status, text = "offen", "keine Bestellung zugeordnet"
        elif bp is None:
            status, text = "fehlt", "nicht bestellt"
        else:
            benutzt.add(bp.pk)
            if menge is not None and menge > bp.geliefert:
                status, text = "abweichung", f"berechnet {menge.normalize():f}, geliefert {bp.geliefert.normalize():f}"
            elif preis is not None and abs(preis - bp.ek_netto) > Decimal("0.01"):
                status, text = "abweichung", f"Preis {preis} statt bestellt {bp.ek_netto}"
        zeilen.append({"rechnung": p, "bestellung": bp, "status": status, "text": text})
    if rechnung.bestellung:
        for bp in bestellpos:
            if bp.pk not in benutzt and bp.geliefert > 0:
                hinweise.append(f"Geliefert, aber nicht berechnet: {bp.bezeichnung} ({bp.geliefert.normalize():f})")
    return zeilen, hinweise


def eingang_norm(nr):
    return re.sub(r"[^0-9A-Z]", "", (nr or "").upper())
