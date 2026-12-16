"""KI-Baustein (Claude über die Anthropic-API).

Grundregel aus dem Konzept: Die KI schlägt vor, ein Mensch bestätigt. Kasse, TSE und Buchungen
laufen nie über die KI. Fällt die KI aus oder ist sie nicht eingerichtet, funktioniert alles andere weiter.

Schlüssel: ANTHROPIC_API_KEY in daten/geheim.env. Modell: AUTIVO_KI_MODELL (Standard claude-opus-5-5).
Daten gehen an Anthropic – nur so viel schicken wie nötig (Datenschutz, Auftragsverarbeitungsvertrag).
"""
import base64
import os
import time
from decimal import Decimal

from django.conf import settings

# USD je 1 Mio. Token (Eingabe, Ausgabe) – Stand der Preisliste, nur für die Kostenanzeige
PREISE = {
    "claude-opus-5-5": (Decimal("4"), Decimal("20")),
    "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}
BILDTYPEN = {"image/jpeg", "image/png", "image/webp", "image/gif"}

SYSTEM = (
    "Du bist ein sorgfältiger Datenerfasser in einem deutschen Kfz-Ersatzteilehandel. "
    "Übernimm nur Angaben, die im Dokument bzw. in der Nachricht wirklich stehen. "
    "Wenn etwas fehlt oder unleserlich ist, lass das Feld leer (null) statt zu raten. "
    "Zahlen mit Punkt als Dezimaltrennzeichen, Datumsangaben als JJJJ-MM-TT."
)


class KiFehler(Exception):
    pass


def schluessel_status():
    """'fehlt', 'platzhalter' oder 'ok' – ohne den Schlüssel selbst preiszugeben."""
    wert = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not wert:
        return "fehlt"
    if not wert.startswith("sk-ant-") or "hier" in wert.lower() or "schluessel" in wert.lower():
        return "platzhalter"
    return "ok"


def gebucht():
    """KI-Paket bei der aktiven Firma gebucht? (Firma 1 / eigener Betrieb: immer)"""
    from plattform.module import hat

    return hat("ki")


def verfuegbar():
    return schluessel_status() == "ok" and gebucht()


def datei_block(daten, mime):
    """Bild oder PDF als Inhaltsblock für die Anfrage."""
    b64 = base64.standard_b64encode(daten).decode("ascii")
    if mime == "application/pdf":
        return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}}
    if mime in BILDTYPEN:
        return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}}
    raise KiFehler("Bitte ein Foto (JPG, PNG) oder ein PDF hochladen.")


def mime_von(dateiname, daten):
    if daten[:5] == b"%PDF-":
        return "application/pdf"
    if daten[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if daten[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if daten[:4] == b"RIFF" and daten[8:12] == b"WEBP":
        return "image/webp"
    raise KiFehler(f"Dateityp von „{dateiname}“ wird nicht unterstützt (JPG, PNG, WEBP oder PDF).")


WEBSUCHE_USD = Decimal("0.01")  # je Websuche (10 USD je 1.000 Suchen)


def _protokoll(zweck, benutzer, antworten, fehler, start):
    """antworten: eine Antwort oder eine Liste (bei Websuche mehrere Runden) – alles zusammen ein Eintrag."""
    from .models import KiAufruf

    if antworten is None:
        antworten = []
    elif not isinstance(antworten, list):
        antworten = [antworten]
    modell = settings.KI_MODELL
    ein = aus = suchen = 0
    for antwort in antworten:
        modell = getattr(antwort, "model", modell) or modell
        ein += (antwort.usage.input_tokens or 0) + (getattr(antwort.usage, "cache_read_input_tokens", 0) or 0)
        aus += antwort.usage.output_tokens or 0
        server = getattr(antwort.usage, "server_tool_use", None)
        suchen += (getattr(server, "web_search_requests", 0) or 0) if server else 0
    preis_ein, preis_aus = PREISE.get(modell, PREISE["claude-opus-5-5"])
    KiAufruf.objects.create(
        benutzer=benutzer if getattr(benutzer, "is_authenticated", False) else None,
        zweck=zweck, modell=modell, eingabe_tokens=ein, ausgabe_tokens=aus,
        kosten_usd=(Decimal(ein) * preis_ein + Decimal(aus) * preis_aus) / Decimal(1_000_000) + suchen * WEBSUCHE_USD,
        erfolg=not fehler, fehler=(fehler or "")[:500], dauer_ms=int((time.monotonic() - start) * 1000),
    )


def websuche(max_suchen=5):
    """Websuche als Server-Werkzeug: läuft bei Anthropic, Autivo bekommt nur das fertige Ergebnis."""
    return {"type": "web_search_20260209", "name": "web_search", "max_uses": max_suchen,
            "user_location": {"type": "approximate", "country": "DE", "timezone": "Europe/Berlin"}}


def _als_eingabe(block):
    """Antwortblock für die nächste Runde zurückschicken (ohne SDK-eigene Zusatzfelder)."""
    d = block.to_dict() if hasattr(block, "to_dict") else dict(block)
    d.pop("parsed_output", None)
    return d


def extrahiere(schema, inhalt, anweisung, zweck, benutzer=None, werkzeuge=None, timeout=120.0, max_runden=4):
    """Lässt Claude Daten aus Bild/PDF/Text in ein Pydantic-Schema übertragen. Gibt die Schema-Instanz zurück.
    werkzeuge: z. B. [websuche()] – dann recherchiert Claude selbst im Internet (mehrere Runden bei pause_turn)."""
    import anthropic

    if not gebucht():
        raise KiFehler("Das KI-Paket ist nicht gebucht (Einstellungen → Abo & Module).")
    if not verfuegbar():
        if schluessel_status() == "platzhalter":
            raise KiFehler("In daten/geheim.env steht bei ANTHROPIC_API_KEY noch kein gültiger Schlüssel (beginnt mit sk-ant-).")
        raise KiFehler("Die KI ist nicht eingerichtet (ANTHROPIC_API_KEY in daten/geheim.env fehlt).")
    client = anthropic.Anthropic(timeout=timeout, max_retries=2)
    nachrichten = [{"role": "user", "content": list(inhalt) + [{"type": "text", "text": anweisung}]}]
    parameter = {
        "model": settings.KI_MODELL,
        "max_tokens": 16000 if werkzeuge else 8000,
        "system": SYSTEM,
        "messages": nachrichten,
        "output_format": schema,
    }
    if werkzeuge:
        parameter["tools"] = list(werkzeuge)
    start, antwort, fehler, antworten = time.monotonic(), None, None, []
    try:
        for _ in range(max_runden):
            if os.environ.get("AUTIVO_KI_FALLBACK", "1") == "1":
                # Lehnt das Hauptmodell aus Sicherheitsgründen ab, springt serverseitig ein passendes Modell ein.
                antwort = client.beta.messages.parse(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **parameter
                )
            else:
                antwort = client.messages.parse(**parameter)
            antworten.append(antwort)
            if antwort.stop_reason != "pause_turn":
                break
            # Server-Werkzeug (Websuche) hat pausiert: Antwort zurückschicken, der Server macht weiter
            nachrichten.append({"role": "assistant", "content": [_als_eingabe(b) for b in antwort.content]})
    except anthropic.AuthenticationError:
        fehler = "Der KI-Schlüssel ist ungültig oder abgelaufen."
    except anthropic.PermissionDeniedError:
        fehler = "Der KI-Schlüssel hat keine Berechtigung für dieses Modell."
    except anthropic.RateLimitError:
        fehler = "Die KI ist gerade ausgelastet. Bitte in einer Minute erneut versuchen."
    except anthropic.BadRequestError as e:
        fehler = f"Die KI konnte die Anfrage nicht verarbeiten: {e.message}"
    except anthropic.APIStatusError as e:
        fehler = f"KI-Dienst meldet Fehler {e.status_code}. Bitte später erneut versuchen."
    except anthropic.APIConnectionError:
        fehler = "Die KI ist nicht erreichbar (Internetverbindung?)."
    if fehler is None:
        if antwort.stop_reason == "pause_turn":
            fehler = "Die Recherche hat zu lange gedauert. Bitte noch einmal versuchen."
        elif antwort.stop_reason == "refusal":
            fehler = "Die KI hat die Anfrage abgelehnt."
        elif antwort.stop_reason == "max_tokens":
            fehler = "Die Antwort der KI war zu lang und wurde abgeschnitten."
        elif antwort.parsed_output is None:
            fehler = "Die KI hat keine verwertbaren Daten geliefert."
    _protokoll(zweck, benutzer, antworten, fehler, start)
    if fehler:
        raise KiFehler(fehler)
    return antwort.parsed_output


def dezimal(wert):
    if wert is None or wert == "":
        return None
    try:
        return Decimal(str(wert)).quantize(Decimal("0.01"))
    except Exception:
        return None


def datum(wert):
    from datetime import date

    try:
        return date.fromisoformat(str(wert)[:10]) if wert else None
    except ValueError:
        return None


def alle_pflicht(schema, _modell):
    """Für model_config = ConfigDict(json_schema_extra=alle_pflicht): alle Felder als Pflicht melden.
    Die API verkraftet nur wenige optionale Felder („Schema is too complex“); leere Texte kommen dann als ""."""
    schema["required"] = list(schema.get("properties", {}))
