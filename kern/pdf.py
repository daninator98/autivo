"""PDF aus den vorhandenen HTML-Druckvorlagen (WeasyPrint).

WeasyPrint braucht Pango (Linux: Pakete libpango-1.0-0, libpangoft2-1.0-0). Auf dem Windows-Entwicklungsrechner fehlt das
meist – dann ist `verfuegbar()` False, die PDF-Knöpfe sind ausgeblendet und „Drucken / als PDF speichern“ im Browser bleibt.
Beim Erzeugen werden nur eigene Dateien aus /static/ und data:-Bilder geladen, nie etwas aus dem Internet.
"""
import mimetypes
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings

BASIS_URL = "http://autivo.intern/"


class PdfNichtVerfuegbar(Exception):
    pass


@lru_cache(maxsize=1)
def verfuegbar():
    try:
        import weasyprint  # noqa: F401
    except (ImportError, OSError):
        return False
    return True


def _statische_datei(pfad):
    from django.contrib.staticfiles import finders
    from django.utils._os import safe_join

    if not pfad.startswith(settings.STATIC_URL):
        return None
    rel = pfad[len(settings.STATIC_URL):]
    gefunden = finders.find(rel)
    if gefunden:
        return Path(gefunden)
    if settings.STATIC_ROOT:
        try:
            kandidat = Path(safe_join(settings.STATIC_ROOT, rel))
        except Exception:
            return None
        return kandidat if kandidat.is_file() else None
    return None


def _url_holen(url, *args, **kwargs):
    from weasyprint import default_url_fetcher

    if url.startswith("data:"):
        return default_url_fetcher(url)
    teile = urlparse(url)
    if f"{teile.scheme}://{teile.netloc}/" == BASIS_URL:
        datei = _statische_datei(teile.path)
        if datei:
            return {"string": datei.read_bytes(), "mime_type": mimetypes.guess_type(datei.name)[0] or "application/octet-stream"}
    raise ValueError(f"Quelle im PDF nicht erlaubt: {url}")


def html_zu_pdf(html, pdf_a3=False):
    """HTML (eine unserer Druckseiten) -> PDF-Bytes. pdf_a3=True erzeugt PDF/A-3b (Grundlage für ZUGFeRD)."""
    if not verfuegbar():
        raise PdfNichtVerfuegbar("PDF-Erzeugung ist auf diesem Rechner nicht eingerichtet (WeasyPrint/Pango fehlt).")
    from weasyprint import HTML

    optionen = {"pdf_variant": "pdf/a-3b"} if pdf_a3 else {}
    return HTML(string=html, base_url=BASIS_URL, url_fetcher=_url_holen).write_pdf(**optionen)
