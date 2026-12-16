"""Startseite je Benutzer: Icons, Ordner, eigene Verknüpfungen, Icon-Größe – plus Vorlagen je Rolle.

Format (JSON, in Benutzereinstellung.start_layout bzw. Rollenvorgabe.start_layout):
    {"groesse": "s" | "m" | "l",
     "elemente": [
        {"t": "app", "k": "kasse"},
        {"t": "ordner", "name": "Auswertungen", "kinder": [{"t": "app", "k": "lagerwert"}, …]},
        {"t": "link", "name": "Neuer Auftrag", "ziel": "aktion:neu_AU", "icon": "📝"},
        {"t": "link", "name": "Großhändler-Shop", "ziel": "https://…", "icon": "🛒"}]}

Rechte gehen immer vor: Beim Anzeigen fällt jede App weg, die der Benutzer nicht (mehr) darf – serverseitig, die
Zielseite prüft zusätzlich selbst. „Alle Apps“ und „Einstellungen“ sind immer da (IMMER in kern/menue.py).
Leeres Layout = Vorlage der Rolle (vom Chef gepflegt, sonst die eingebaute hier).
"""
from urllib.parse import urlparse

from django.urls import reverse

from .menue import IMMER, KATALOG, darf_app
from .rollen import AZUBI, BUERO, CHEF, FAHRER, LAGER, STEUERBERATER, THEKE, WERKSTATT, ist_nur_steuerberater

GROESSEN = {"s": "Klein", "m": "Mittel", "l": "Groß"}

# Eigene Verknüpfungen auf feste Aktionen (POST-Formulare in Autivo); Ziel "aktion:<schlüssel>"
AKTIONEN = {
    "neu_AU": ("Neuer Auftrag", "📝", "belege:neu", ["AU"], (THEKE, BUERO)),
    "neu_AN": ("Neues Angebot", "📄", "belege:neu", ["AN"], (THEKE, BUERO)),
    "neu_LS": ("Neuer Lieferschein", "🚚", "belege:neu", ["LS"], (THEKE, BUERO)),
    "neu_RE": ("Neue Rechnung", "🧾", "belege:neu", ["RE"], (THEKE, BUERO)),
    "neuer_kunde": ("Neuer Kunde", "👤", "kunden:neu", [], (THEKE, BUERO)),
}
# Aktionen, die per GET erreichbar sind (Link statt Formular)
GET_AKTIONEN = {"neuer_kunde"}

# Eingebaute Vorlagen je Rolle (Reihenfolge = Reihenfolge der Icons). Chef kann sie in den Einstellungen überschreiben.
VORLAGEN = {
    THEKE: ["belegerfassung", "kasse", "suche", "kunden", "fotosuche", "einkauf", "belege", "termine", "anrufer",
            "rueckstaende", "wareneingang", "gutscheine", "reifenlager", "dashboard"],
    WERKSTATT: ["werkstatt", "termine", "reifenlager", "fotosuche", "anrufer", "nachrichten", "dashboard"],
    LAGER: ["wareneingang", "artikel", "lagerbuchung", "inventur", "bestellvorschlag", "bestellungen", "einkauf",
            "lager", "etiketten", "touren", "fahrer", "dashboard"],
    BUERO: ["belegerfassung", "belege", "op", "eingang", "sepa", "datev", "kunden", "artikel", "einkauf",
            "auswertungen", "kassenbuch", "dashboard"],
    CHEF: ["dashboard", "belegerfassung", "kasse", "belege", "kunden", "artikel", "einkauf", "werkstatt",
           {"t": "ordner", "name": "Auswertungen", "kinder": ["rohertrag", "auswertungen", "lagerwert", "lageranalyse",
                                                             "verdichtung", "nein_verkauf"]},
           {"t": "ordner", "name": "Finanzen", "kinder": ["op", "kassenbuch", "sepa", "eingang", "datev"]},
           "benutzer", "design"],
    AZUBI: ["suche", "artikel", "wareneingang", "lagerbuchung", "inventur", "etiketten", "fotosuche"],
    FAHRER: ["fahrer", "touren"],
    STEUERBERATER: ["belege", "kassenbuch", "op", "eingang", "datev", "auswertungen", "protokoll"],
}
# Reihenfolge, in der bei mehreren Rollen die Vorlage gewählt wird
VORRANG = [CHEF, BUERO, THEKE, WERKSTATT, LAGER, AZUBI, FAHRER, STEUERBERATER]


def _norm_vorlage(liste):
    elemente = []
    for e in liste:
        if isinstance(e, str):
            elemente.append({"t": "app", "k": e})
        else:
            elemente.append({"t": "ordner", "name": e["name"], "kinder": [{"t": "app", "k": k} for k in e["kinder"]]})
    return {"groesse": "m", "elemente": elemente}


def eingebaute_vorlage(rolle):
    return _norm_vorlage(VORLAGEN.get(rolle, VORLAGEN[THEKE]))


def rolle_fuer_vorlage(benutzer):
    if benutzer.is_superuser:
        return CHEF
    namen = set(benutzer.groups.values_list("name", flat=True))
    return next((r for r in VORRANG if r in namen), THEKE)


def vorlage_der_rolle(rolle):
    from .models import Rollenvorgabe

    v = Rollenvorgabe.objects.filter(rolle=rolle).first()
    if v and v.start_layout.get("elemente"):
        return bereinigen(v.start_layout)
    return eingebaute_vorlage(rolle)


# ---------- Prüfen & Bereinigen (alles, was vom Browser kommt) ----------

def _text(wert, laenge):
    return str(wert or "").strip()[:laenge]


def _ziel_ok(ziel):
    if ziel.startswith("aktion:"):
        return ziel[7:] in AKTIONEN
    if ziel.startswith("/") and not ziel.startswith("//"):
        return True
    u = urlparse(ziel)
    return u.scheme in ("http", "https") and bool(u.netloc)


def _element(e, tiefe=0):
    if not isinstance(e, dict):
        return None
    t = e.get("t")
    if t == "app" and e.get("k") in KATALOG:
        return {"t": "app", "k": e["k"]}
    if t == "link":
        ziel = _text(e.get("ziel"), 500)
        name = _text(e.get("name"), 40)
        if name and ziel and _ziel_ok(ziel):
            return {"t": "link", "name": name, "ziel": ziel, "icon": _text(e.get("icon"), 4) or "🔗"}
        return None
    if t == "ordner" and tiefe == 0:
        kinder = [k for k in (_element(x, 1) for x in (e.get("kinder") or [])[:40]) if k]
        name = _text(e.get("name"), 40) or "Ordner"
        return {"t": "ordner", "name": name, "kinder": kinder}
    return None


def bereinigen(layout):
    """Nur bekannte Elementarten, Apps aus dem Katalog, Links mit erlaubtem Ziel; App nur einmal."""
    if not isinstance(layout, dict):
        raise ValueError("Layout muss ein Objekt sein")
    roh = layout.get("elemente")
    if not isinstance(roh, list) or len(roh) > 120:
        raise ValueError("Ungültige Elemente")
    gesehen, elemente = set(), []
    for e in roh:
        el = _element(e)
        if not el:
            continue
        if el["t"] == "app":
            if el["k"] in gesehen:
                continue
            gesehen.add(el["k"])
        if el["t"] == "ordner":
            el["kinder"] = [k for k in el["kinder"] if k["t"] != "app" or k["k"] not in gesehen]
            gesehen |= {k["k"] for k in el["kinder"] if k["t"] == "app"}
        elemente.append(el)
    groesse = layout.get("groesse") if layout.get("groesse") in GROESSEN else "m"
    return {"groesse": groesse, "elemente": elemente}


# ---------- Für die Anzeige auflösen ----------

def layout_fuer(benutzer):
    """Gespeichertes Layout des Benutzers; sonst Vorlage seiner Rolle (neue Benutzer bekommen so ihre Vorlage)."""
    from .models import Benutzereinstellung

    e = Benutzereinstellung.fuer(benutzer)
    if e.start_layout.get("elemente"):
        try:
            return bereinigen(e.start_layout), True
        except ValueError:
            pass
    if e.start_reihenfolge:   # alter Stand (nur Reihenfolge) weiter anzeigen
        return {"groesse": "m", "elemente": [{"t": "app", "k": k} for k in e.start_reihenfolge if k in KATALOG]}, True
    return vorlage_der_rolle(rolle_fuer_vorlage(benutzer)), False


def _app_anzeige(benutzer, k, ausblenden):
    app = KATALOG.get(k)
    if not app or k in ausblenden or not darf_app(benutzer, app):
        return None
    from .menue import modul_markierung

    return {"t": "app", "schluessel": k, "titel": app[1], "icon": app[2], "farbe": app[3], "url": reverse(app[4]),
            "gruppe": app[5], "text": app[8], "immer": k in IMMER, **modul_markierung(k)}


def _link_anzeige(benutzer, e):
    from .rollen import hat_rolle

    ziel = e["ziel"]
    d = {"t": "link", "titel": e["name"], "icon": e["icon"], "ziel": ziel, "extern": ziel.startswith("http")}
    if ziel.startswith("aktion:"):
        titel, icon, url, args, rollen = AKTIONEN[ziel[7:]]
        if not hat_rolle(benutzer, *rollen) or ist_nur_steuerberater(benutzer):
            return None
        d.update(url=reverse(url, args=args), post=ziel[7:] not in GET_AKTIONEN)
    else:
        d.update(url=ziel, post=False)
    return d


def anzeige(benutzer, layout, ausblenden=()):
    """Layout → Liste für das Template; verbotene Apps fallen weg, leere Ordner auch. IMMER-Apps werden angehängt."""
    ergebnis, da = [], set()
    for e in layout["elemente"]:
        if e["t"] == "app":
            a = _app_anzeige(benutzer, e["k"], ausblenden)
            if a:
                ergebnis.append(a)
                da.add(e["k"])
        elif e["t"] == "link":
            a = _link_anzeige(benutzer, e)
            if a:
                ergebnis.append(a)
        elif e["t"] == "ordner":
            kinder = []
            for k in e["kinder"]:
                a = _app_anzeige(benutzer, k["k"], ausblenden) if k["t"] == "app" else _link_anzeige(benutzer, k)
                if a:
                    kinder.append(a)
                    if a["t"] == "app":
                        da.add(a["schluessel"])
            if kinder:
                ergebnis.append({"t": "ordner", "titel": e["name"], "kinder": kinder, "icon": "📁"})
    for k in IMMER:
        if k not in da:
            a = _app_anzeige(benutzer, k, ausblenden)
            if a:
                ergebnis.append(a)
    return ergebnis


def flach(anzeige_liste):
    """Alle Apps/Links in Anzeigereihenfolge (für Strg+1–9 und die Favoritenleiste)."""
    for e in anzeige_liste:
        if e["t"] == "ordner":
            yield from e["kinder"]
        else:
            yield e


def schnellstart(anzeige_liste):
    """Strg+1–9 und Favoritenleiste: die ersten neun Elemente der obersten Ebene, die per Link erreichbar sind
    (Apps und eigene Verknüpfungen ohne Formular; Ordner zählen nicht). Setzt e["strg"] = 1…9."""
    liste = [e for e in anzeige_liste if e["t"] == "app" or (e["t"] == "link" and not e.get("post"))][:9]
    for n, e in enumerate(liste, 1):
        e["strg"] = n
    return liste
