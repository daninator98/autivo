"""Systemübersicht für den Entwickler-Bereich (/betreiber/system/): Version, Speicher, Datenbank, Dienste je Firma,
Datensicherung, Shop-Domains. Liest Firmendaten nur über mandant.aktiv(m) und nur Dienst-Protokolle (keine Kundendaten)."""
import os
import platform
import shutil
from pathlib import Path

import django
from django.conf import settings
from django.db import connection
from django.utils import timezone

from . import mandant as mandanten


def commit():
    """Aktueller Git-Stand ohne externe Programme (.git/HEAD lesen)."""
    git = Path(settings.BASE_DIR) / ".git"
    try:
        kopf = (git / "HEAD").read_text().strip()
        if kopf.startswith("ref: "):
            ref = kopf[5:]
            datei = git / ref
            if datei.exists():
                return datei.read_text().strip()[:7]
            gepackt = git / "packed-refs"
            if gepackt.exists():
                for zeile in gepackt.read_text().splitlines():
                    if zeile.endswith(" " + ref):
                        return zeile[:7]
            return ""
        return kopf[:7]
    except OSError:
        return ""


def _groesse(b):
    for einheit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or einheit == "TB":
            return f"{b:.0f} {einheit}" if einheit == "B" else f"{b:.1f} {einheit}"
        b /= 1024


def datenbank():
    if connection.vendor == "postgresql":
        with connection.cursor() as c:
            c.execute("SELECT pg_database_size(current_database())")
            return {"art": "PostgreSQL", "groesse": _groesse(c.fetchone()[0])}
    pfad = Path(connection.settings_dict["NAME"])
    gesamt = pfad.stat().st_size if pfad.exists() else 0
    ordner = Path(settings.AUTIVO_MANDANTEN_DIR)
    if ordner.exists():
        gesamt += sum(p.stat().st_size for p in ordner.glob("*.sqlite3"))
    return {"art": "SQLite", "groesse": _groesse(gesamt)}


def speicher():
    u = shutil.disk_usage(settings.BASE_DIR)
    return {"frei": _groesse(u.free), "gesamt": _groesse(u.total), "prozent": round(u.used * 100 / u.total)}


def sicherungen():
    """Dateien im Sicherungsordner (Server: /opt/autivo/backups, sonst daten/backups) – nur Namen, Größe, Datum."""
    ordner = Path(os.environ.get("AUTIVO_BACKUP_ORDNER") or settings.BACKUP_DIR)
    try:
        dateien = sorted((p for p in ordner.iterdir() if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return {"ordner": str(ordner), "lesbar": False, "dateien": []}
    return {"ordner": str(ordner), "lesbar": True, "dateien": [
        {"name": p.name, "groesse": _groesse(p.stat().st_size),
         "zeit": timezone.datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.get_current_timezone())}
        for p in dateien[:12]]}


def dienste_je_firma():
    """Letzter Lauf je Dienst und Firma; Fehler und überfällige Dienste zuerst."""
    from kern.dienste import DIENSTE
    from kern.models import Laufprotokoll

    from .models import Mandant

    zeilen = []
    jetzt = timezone.now()
    for m in Mandant.objects.order_by("nr"):
        if not m.ist_haupt and not m.db_bereit:
            continue
        try:
            with mandanten.aktiv(None if m.ist_haupt else m):
                for d in DIENSTE:
                    if d.get("nur_firma_eins") and not m.ist_haupt:
                        continue
                    lauf = Laufprotokoll.objects.filter(dienst=d["schluessel"]).first()
                    if lauf is None:
                        zustand = "nie"
                    elif not lauf.ok:
                        zustand = "fehler"
                    elif lauf.start < jetzt - d["intervall"] * 2:
                        zustand = "ueberfaellig"
                    else:
                        zustand = "ok"
                    zeilen.append({"firma": m, "dienst": d["titel"], "zustand": zustand, "lauf": lauf,
                                   "meldung": lauf.meldung if lauf else ""})
        except Exception as e:  # noqa: BLE001 – eine kaputte Firmen-DB soll die Übersicht nicht verhindern
            zeilen.append({"firma": m, "dienst": "Datenbank", "zustand": "fehler", "lauf": None, "meldung": str(e)[:200]})
    rang = {"fehler": 0, "ueberfaellig": 1, "nie": 2, "ok": 3}
    return sorted(zeilen, key=lambda z: (rang[z["zustand"]], z["firma"].nr))


def uebersicht():
    from .models import Fehlermeldung, Mandant, ShopDomain

    return {
        "version": settings.AUTIVO_VERSION, "commit": commit(), "python": platform.python_version(),
        "django": django.get_version(), "debug": settings.DEBUG, "datenbank": datenbank(), "speicher": speicher(),
        "firmen": Mandant.objects.count(), "offene_fehler": Fehlermeldung.objects.filter(erledigt=False).count(),
        "domains": [(name, ShopDomain.objects.filter(status=s).count()) for s, name in ShopDomain.STATUS],
        "shops_aktiv": settings.AUTIVO_SHOPS,
    }
