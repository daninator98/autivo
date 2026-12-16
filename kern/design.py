"""Firmen-Design: Farben → CSS-Variablen, Kontrastprüfung, Vorlagen, Export/Import und sichere Uploads.

Nicht gestaltbar (bewusst fest): Signalfarben der Belegerfassung (orange VK, blau EK, blaue aktive Zeile) und
Warn-/Statusfarben (rot/grün/gelb). „Autivo“ bleibt überall sichtbar – das Design ändert nur Firmenteile.
"""
import json
import re

from django.core.files.base import ContentFile

FARBE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_BYTES = 2 * 1024 * 1024
FARB_FELDER = ["hauptfarbe", "akzentfarbe", "kopffarbe", "hintergrund_farbe", "hintergrund_farbe2"]
WERT_FELDER = FARB_FELDER + ["firmenname", "slogan", "begruessung", "hintergrund", "abdunkeln", "icon_form", "icon_stil",
                             "schrift", "auf_belegen", "belege_autivo_hinweis"]

SCHRIFT_STAPEL = {
    "system": '"Segoe UI", system-ui, -apple-system, Roboto, sans-serif',
    "rund": '"Nunito", "Varela Round", "Segoe UI", "Trebuchet MS", system-ui, sans-serif',
    "schmal": '"Bahnschrift", "DIN Alternate", "Roboto Condensed", "Arial Narrow", system-ui, sans-serif',
    "klassisch": 'Georgia, "Cambria", "Times New Roman", serif',
    "mono": '"Cascadia Mono", "Consolas", "SF Mono", ui-monospace, monospace',
}

VORLAGEN = {
    "autivo": {"titel": "Autivo Blau", "hauptfarbe": "#1f5fae", "akzentfarbe": "#f59e0b", "kopffarbe": "#18212d",
               "hintergrund": "farbe", "hintergrund_farbe": "#f5f7fa", "hintergrund_farbe2": "#dbe7f6",
               "icon_form": "abgerundet", "icon_stil": "farbig", "schrift": "system"},
    "werkstatt_rot": {"titel": "Werkstatt Rot", "hauptfarbe": "#b91c1c", "akzentfarbe": "#facc15", "kopffarbe": "#1f1f1f",
                      "hintergrund": "verlauf", "hintergrund_farbe": "#fafafa", "hintergrund_farbe2": "#f3dede",
                      "icon_form": "abgerundet", "icon_stil": "farbig", "schrift": "schmal"},
    "gruen": {"titel": "Tannengrün", "hauptfarbe": "#166534", "akzentfarbe": "#f97316", "kopffarbe": "#14291d",
              "hintergrund": "verlauf", "hintergrund_farbe": "#f3f7f4", "hintergrund_farbe2": "#d7eadc",
              "icon_form": "rund", "icon_stil": "farbig", "schrift": "rund"},
    "anthrazit": {"titel": "Anthrazit & Orange", "hauptfarbe": "#334155", "akzentfarbe": "#ea580c", "kopffarbe": "#0f172a",
                  "hintergrund": "farbe", "hintergrund_farbe": "#f1f5f9", "hintergrund_farbe2": "#e2e8f0",
                  "icon_form": "eckig", "icon_stil": "einfarbig", "schrift": "schmal"},
    "petrol": {"titel": "Petrol klassisch", "hauptfarbe": "#0e7490", "akzentfarbe": "#e11d48", "kopffarbe": "#083344",
               "hintergrund": "verlauf", "hintergrund_farbe": "#f0f9fb", "hintergrund_farbe2": "#cfe9ef",
               "icon_form": "abgerundet", "icon_stil": "einfarbig", "schrift": "klassisch"},
}


# ---------- Farben ----------

def _rgb(hexwert):
    h = hexwert.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#" + "".join(f"{max(0, min(255, round(c))):02x}" for c in rgb)


def mischen(a, b, anteil):
    """anteil 0 = a, 1 = b."""
    ra, rb = _rgb(a), _rgb(b)
    return _hex(tuple(x + (y - x) * anteil for x, y in zip(ra, rb)))


def leuchtdichte(hexwert):
    def kanal(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (kanal(c) for c in _rgb(hexwert))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def kontrast(a, b):
    la, lb = sorted((leuchtdichte(a), leuchtdichte(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def textfarbe(hintergrund):
    """Weiß oder fast-Schwarz – was besser lesbar ist."""
    return "#ffffff" if kontrast(hintergrund, "#ffffff") >= kontrast(hintergrund, "#111827") else "#111827"


def lesbare_linkfarbe(farbe, flaeche="#ffffff"):
    """Hauptfarbe so lange abdunkeln, bis sie auf weißer Fläche lesbar ist (WCAG AA 4,5:1)."""
    f = farbe
    for _ in range(12):
        if kontrast(f, flaeche) >= 4.5:
            return f
        f = mischen(f, "#000000", 0.15)
    return f


def pruefung(d):
    """Kontrastprüfung für den Editor: Liste von (stufe, text). stufe: ok | warnung."""
    hinweise = []
    k = kontrast(d.hauptfarbe, "#ffffff")
    if k < 3:
        hinweise.append(("warnung", f"Hauptfarbe ist auf Weiß schwer lesbar (Kontrast {k:.1f}:1) – Links werden automatisch abgedunkelt."))
    k = kontrast(d.kopffarbe, textfarbe(d.kopffarbe))
    if k < 4.5:
        hinweise.append(("warnung", f"Schrift in der Kopfleiste schwach lesbar ({k:.1f}:1)."))
    if d.hintergrund != "bild":
        k = kontrast(d.hintergrund_farbe, textfarbe(d.hintergrund_farbe))
        if k < 4.5:
            hinweise.append(("warnung", f"Text auf dem Startseiten-Hintergrund schwach lesbar ({k:.1f}:1)."))
    if not hinweise:
        hinweise.append(("ok", "Kontrast in Ordnung – alles gut lesbar."))
    return hinweise


def css_variablen(d):
    """CSS-Variablen fürs <style> im Kopf. Feste Signal-/Statusfarben werden NICHT überschrieben."""
    haupt = d.hauptfarbe if FARBE.match(d.hauptfarbe or "") else "#1f5fae"
    kopf = d.kopffarbe if FARBE.match(d.kopffarbe or "") else "#18212d"
    akzent = d.akzentfarbe if FARBE.match(d.akzentfarbe or "") else "#f59e0b"
    hg1 = d.hintergrund_farbe if FARBE.match(d.hintergrund_farbe or "") else "#f5f7fa"
    hg2 = d.hintergrund_farbe2 if FARBE.match(d.hintergrund_farbe2 or "") else hg1
    link = lesbare_linkfarbe(haupt)
    v = {
        "--blau": link, "--blau-dunkel": mischen(link, "#000000", 0.2), "--blau-hell": mischen(haupt, "#ffffff", 0.9),
        "--haupt": haupt, "--haupt-text": textfarbe(haupt), "--akzent": akzent, "--akzent-text": textfarbe(akzent),
        "--seite": kopf, "--kopf-text": textfarbe(kopf), "--kopf-hover": mischen(kopf, textfarbe(kopf), 0.12),
        "--start-hg1": hg1, "--start-hg2": hg2, "--start-text": textfarbe(hg1),
        "--abdunkeln": f"{max(0, min(80, int(d.abdunkeln or 0))) / 100:.2f}",
        "--schrift": SCHRIFT_STAPEL.get(d.schrift, SCHRIFT_STAPEL["system"]),
    }
    return ";".join(f"{k}:{w}" for k, w in v.items())


def body_klassen(d):
    return f"icons-{d.icon_form} icons-{d.icon_stil} hg-{d.hintergrund}"


def name(d):
    from .models import Firma

    return d.firmenname or Firma.laden().name or "Autivo"


# ---------- Stand sichern / Vorlagen / Export ----------

def werte(d):
    return {f: getattr(d, f) for f in WERT_FELDER}


def anwenden(d, daten):
    """Nur bekannte Felder mit gültigen Werten übernehmen (für Vorlage, Rückgängig, Import)."""
    from .models import Design

    wahl = {"hintergrund": dict(Design.HINTERGRUND), "icon_form": dict(Design.ICON_FORM),
            "icon_stil": dict(Design.ICON_STIL), "schrift": dict(Design.SCHRIFTEN)}
    for f, w in (daten or {}).items():
        if f in FARB_FELDER and isinstance(w, str) and FARBE.match(w):
            setattr(d, f, w.lower())
        elif f in wahl and w in wahl[f]:
            setattr(d, f, w)
        elif f == "abdunkeln" and isinstance(w, int) and 0 <= w <= 80:
            setattr(d, f, w)
        elif f in ("auf_belegen", "belege_autivo_hinweis") and isinstance(w, bool):
            setattr(d, f, w)
        elif f in ("firmenname", "slogan", "begruessung") and isinstance(w, str):
            setattr(d, f, w.strip()[:{"firmenname": 80, "slogan": 120, "begruessung": 160}[f]])


def export_json(d):
    return json.dumps({"format": "autivo-design", "version": 1, "werte": werte(d)}, ensure_ascii=False, indent=2)


def import_json(d, text):
    try:
        daten = json.loads(text)
    except ValueError as e:
        raise ValueError("Die Datei ist kein gültiges JSON.") from e
    if not isinstance(daten, dict) or daten.get("format") != "autivo-design" or not isinstance(daten.get("werte"), dict):
        raise ValueError("Das ist keine Autivo-Design-Datei.")
    anwenden(d, daten["werte"])


# ---------- Uploads: nur Bilder, Größe begrenzt, SVG bereinigt ----------

SIGNATUREN = [(b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF87a", "gif"), (b"GIF89a", "gif")]


def _ist_webp(kopf):
    return kopf[:4] == b"RIFF" and kopf[8:12] == b"WEBP"


SVG_VERBOTEN = re.compile(r"<\s*(script|foreignObject|iframe|object|embed|audio|video|handler|listener)\b.*?(</\s*\1\s*>|/>)",
                          re.I | re.S)
SVG_ATTR = re.compile(r"\s(on[a-z]+)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.I)
SVG_HREF = re.compile(r"\s((?:xlink:)?href)\s*=\s*(\"|')\s*(?!#)[^\"']*\2", re.I)
SVG_STYLE_URL = re.compile(r"url\(\s*['\"]?\s*(?!#)[^)]*\)", re.I)


def svg_bereinigen(text):
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise ValueError("SVG mit DOCTYPE/ENTITY ist nicht erlaubt.")
    if not re.search(r"<svg[\s>]", text, re.I):
        raise ValueError("Das ist keine SVG-Grafik.")
    alt = None
    while alt != text:          # verschachtelte Tricks: so lange entfernen, bis nichts mehr passt
        alt = text
        text = SVG_VERBOTEN.sub("", text)
        text = re.sub(r"<\s*(script|foreignObject)\b[^>]*>", "", text, flags=re.I)
    text = SVG_ATTR.sub("", text)
    text = SVG_HREF.sub("", text)
    text = SVG_STYLE_URL.sub("none", text)
    text = re.sub(r"javascript:", "", text, flags=re.I)
    return text


def bild_pruefen(datei):
    """Gibt (inhalt_bytes, endung) zurück oder wirft ValueError mit verständlicher Meldung."""
    if datei.size > MAX_BYTES:
        raise ValueError(f"Die Datei ist zu groß ({datei.size // 1024} KB) – höchstens 2 MB.")
    inhalt = datei.read()
    kopf = inhalt[:16]
    for sig, endung in SIGNATUREN:
        if kopf.startswith(sig):
            return inhalt, endung
    if _ist_webp(kopf):
        return inhalt, "webp"
    try:
        text = inhalt.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ValueError("Nur Bilder erlaubt: PNG, JPG, GIF, WebP oder SVG.") from e
    return svg_bereinigen(text).encode("utf-8"), "svg"


def bild_speichern(d, feld, datei):
    inhalt, endung = bild_pruefen(datei)
    alt = getattr(d, feld)
    if alt:
        alt.delete(save=False)
    getattr(d, feld).save(f"{feld}.{endung}", ContentFile(inhalt), save=False)
