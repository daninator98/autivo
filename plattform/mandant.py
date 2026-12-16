"""Mandantentrennung: jede Firma hat ihre EIGENE Datenbank (SQLite-Datei bzw. PostgreSQL-Schema).

Die Trennung wird zentral an einer Stelle erzwungen: Für die Dauer einer Anfrage (oder eines `aktiv(m)`-Blocks)
zeigt die Django-Verbindung `default` auf die Datenbank der Firma. Jede Abfrage im ganzen Programm – ORM,
Transaktionen, Nummernkreise, Sitzungen, Benutzer – landet dadurch automatisch dort. Daten einer anderen Firma
sind über diese Verbindung physisch nicht erreichbar, egal welche ID in einem Link steht.

Firma Nr. 1 (eigener Betrieb) nutzt die bisherige Datenbank unverändert.
"""
import copy
import threading
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.db import connections
from django.db.utils import load_backend

_lokal = threading.local()


def aktueller():
    """Aktiver Mandant (plattform.models.Mandant) oder None = Firma Nr. 1."""
    return getattr(_lokal, "mandant", None)


def aktuelle_nr():
    m = aktueller()
    return m.nr if m is not None else 1


def mandanten_ordner():
    return Path(getattr(settings, "AUTIVO_MANDANTEN_DIR", settings.BASE_DIR / "daten" / "mandanten"))


def alias(nr):
    return "default" if nr == 1 else f"mandant_{nr}"


def _ist_sqlite():
    return connections.settings["default"]["ENGINE"].endswith("sqlite3")


def schema(nr):
    return f"m{int(nr)}"


def einstellungen(nr):
    """Verbindungsdaten der Firma: Kopie der Haupt-Datenbank mit eigener Datei bzw. eigenem Schema."""
    cfg = copy.deepcopy(_original()["settings"])
    if _ist_sqlite():
        mandanten_ordner().mkdir(parents=True, exist_ok=True)
        cfg["NAME"] = str(mandanten_ordner() / f"m{int(nr)}.sqlite3")
    else:
        optionen = dict(cfg.get("OPTIONS") or {})
        optionen["options"] = f"-c search_path={schema(nr)}"
        cfg["OPTIONS"] = optionen
    return cfg


def verbindung(nr):
    """Datenbankverbindung der Firma (je Thread eine, wie bei Django üblich). Firma 1 = die normale Verbindung."""
    if nr == 1:
        return _original()["conn"]
    offen = getattr(_lokal, "verbindungen", None)
    if offen is None:
        offen = _lokal.verbindungen = {}
    conn = offen.get(nr)
    if conn is None:
        cfg = einstellungen(nr)
        # Alias „default“: Django löst Transaktionen über den Alias auf – und „default“ zeigt gerade auf diese Verbindung
        conn = load_backend(cfg["ENGINE"]).DatabaseWrapper(cfg, "default")
        offen[nr] = conn
    return conn


def verbindungen_schliessen():
    for conn in (getattr(_lokal, "verbindungen", None) or {}).values():
        conn.close()
    _lokal.verbindungen = {}


def _original():
    """Die ursprüngliche default-Verbindung dieses Threads (Firma 1)."""
    o = getattr(_lokal, "original", None)
    if o is None:
        o = {"conn": connections["default"], "settings": connections.settings["default"]}
        _lokal.original = o
    return o


def _setzen(mandant):
    nr = mandant.nr if mandant is not None else 1
    if nr == 1:
        connections["default"] = _original()["conn"]
    else:
        connections["default"] = verbindung(nr)
    _lokal.mandant = None if nr == 1 else mandant


@contextmanager
def aktiv(mandant):
    """Alles im Block läuft in der Datenbank dieser Firma (None oder Nr. 1 = eigener Betrieb)."""
    vorher_m, vorher_c = aktueller(), connections["default"]
    _setzen(mandant)
    try:
        yield mandant
    finally:
        connections["default"] = vorher_c
        _lokal.mandant = vorher_m


def umschalten(mandant):
    """Für den Rest der Anfrage auf diese Firma umschalten (z. B. bei der Anmeldung). Die Middleware stellt am Ende
    den vorherigen Zustand wieder her."""
    _setzen(mandant)


def zuruecksetzen():
    """Ende einer Anfrage: zurück auf Firma 1; Firmen-Verbindungen wie bei Django nach CONN_MAX_AGE schließen."""
    for conn in (getattr(_lokal, "verbindungen", None) or {}).values():
        if not conn.in_atomic_block:
            conn.close_if_unusable_or_obsolete()
    if getattr(_lokal, "original", None) is not None:
        connections["default"] = _lokal.original["conn"]
    _lokal.mandant = None


def oeffentlicher_praefix():
    """Präfix für Links, die Kunden ohne Anmeldung öffnen (Terminbuchung, Freigaben): /f/<kennung> bei Firma ≥ 2."""
    m = aktueller()
    return f"/f/{m.kennung}" if m is not None else ""


def medien_ordner():
    """Ablage für hochgeladene Dateien: Firma 1 wie bisher, andere Firmen getrennt."""
    basis = Path(settings.MEDIA_ROOT)
    m = aktueller()
    return basis if m is None else basis / "mandanten" / f"m{m.nr}"


def cache_schluessel(key, key_prefix, version):
    """Cache-Schlüssel je Firma getrennt (Anmeldesperren, Spam-Zähler …)."""
    return f"m{aktuelle_nr()}:{key_prefix}:{version}:{key}"


def weitere_firmen():
    """Alle eingerichteten Firmen ab Nr. 2, die nicht gesperrt sind (für Zeitplan-Befehle)."""
    from django.db import DatabaseError

    from .models import Mandant

    try:
        return list(Mandant.objects.select_related("grundpaket").filter(nr__gt=1, db_bereit=True)
                    .exclude(status=Mandant.GESPERRT))
    except DatabaseError:
        return []
