"""Bildschirm-Fernwartung über den eigenen RustDesk-Server (Dienste rustdesk-hbbs/-hbbr auf dem Autivo-Server).
Der Kunde startet das Programm, nennt ID + Einmalpasswort und nimmt die Verbindung an. Die kostenlose Server-Version
führt kein Verbindungsprotokoll – deshalb trägt der Betreiber jede Sitzung ein (Ereignis „support_fernwartung“,
erscheint im Support-Protokoll der Firma)."""
import re
import socket

from django.conf import settings

DOWNLOAD = "https://github.com/rustdesk/rustdesk/releases/latest"  # offizielle Programm-Downloads
PORTS = {"Vermittlung (21116)": 21116, "Weiterleitung (21117)": 21117}


def einstellungen():
    host, key = settings.AUTIVO_FERNWARTUNG_HOST, settings.AUTIVO_FERNWARTUNG_KEY
    # Vorkonfiguration per Dateiname (vom Windows-Programm unterstützt); "/" ist im Dateinamen nicht erlaubt
    dateiname = f"rustdesk-host={host},key={key},.exe" if host and key and "/" not in key else ""
    return {"aktiv": bool(host and key), "host": host, "key": key, "dateiname": dateiname, "download": DOWNLOAD}


def erreichbar(host=None, zeit=2.0):
    """Status der Server-Dienste: Name -> True/False (TCP-Verbindung)."""
    host = host or settings.AUTIVO_FERNWARTUNG_HOST
    ergebnis = {}
    for name, port in PORTS.items():
        try:
            with socket.create_connection((host, port), timeout=zeit):
                ergebnis[name] = True
        except OSError:
            ergebnis[name] = False
    return ergebnis


class EingabeFehler(ValueError):
    pass


def sitzung_eintragen(m, wer, kunden_id, grund):
    from .models import Ereignis

    kunden_id = re.sub(r"\s", "", kunden_id or "")
    if not re.fullmatch(r"[0-9A-Za-z_-]{6,32}", kunden_id):
        raise EingabeFehler("Bitte die ID aus dem Fernwartungs-Programm des Kunden eintragen (6–32 Zeichen, ohne Leerzeichen).")
    grund = (grund or "").strip()
    if not grund:
        raise EingabeFehler("Bitte kurz den Grund angeben (z. B. „Bondrucker druckt nicht“).")
    return Ereignis.objects.create(mandant=m, wer=wer, art="support_fernwartung",
                                   text=f"Bildschirm-Fernwartung (ID {kunden_id}): {grund[:250]}")
