"""App-Katalog: die EINE Stelle, an der jede Funktion von Autivo als App registriert ist.

Daraus entstehen Startseite, „Alle Apps“, Schnellwechsel, Strg+K-Suche, Tabs und die Rechte-Tabelle.
Jede App: (schlüssel, titel, icon, farbe, url-name, gruppe, rollen, pfad-präfixe, beschreibung)

Wer eine App sieht, bestimmt die Zielseite selbst: Ist sie mit @rolle(...) geschützt, gelten genau diese Rollen
(`autivo_rollen` am View) – Icon und Zugriff passen so immer zusammen, Recht entzogen = Icon weg. Für Seiten ohne
@rolle gilt die Rollenliste hier ([] = alle angemeldeten Mitarbeiter). Ausnahme „dashboard“: Firma.dashboard_rollen.
Steuerberater (nur lesen) sehen nur Apps, deren Liste hier STEUERBERATER enthält. Chef sieht alles.
Neue Seite? Hier eintragen – der Test kern/test_katalog.py meldet jede Seite, die im Katalog fehlt.
"""
from functools import lru_cache

from django.urls import resolve, reverse

from .rollen import (  # noqa: F401
    AZUBI,
    BUERO,
    CHEF,
    FAHRER,
    LAGER,
    STEUERBERATER,
    THEKE,
    WERKSTATT,
    hat_rolle,
    ist_nur_steuerberater,
)

UEB, VER, LAG, WER, FIN, VERW = "Übersicht", "Verkauf", "Lager & Einkauf", "Werkstatt", "Finanzen", "Verwaltung"
GRUPPEN = [UEB, VER, LAG, WER, FIN, VERW]
ALLE = []  # alle angemeldeten Mitarbeiter
STB = STEUERBERATER

# Immer erreichbar, nicht von der Startseite entfernbar (Inhalt richtet sich nach den Rechten)
IMMER = ["alle_apps", "einstellungen"]

APPS = [
    # --- Übersicht ---
    ("dashboard", "Dashboard", "📊", "dunkelblau", "dashboard", UEB, ALLE, ["/dashboard/"], "Zahlen & Listen auf einen Blick"),
    ("alle_apps", "Alle Apps", "🔲", "grau", "alle_apps", UEB, ALLE, ["/apps/"], "Jede Funktion von Autivo"),
    ("einstellungen", "Einstellungen", "⚙️", "grau", "einstellungen", UEB, ALLE, ["/einstellungen/", "/ueber/", "/passwort/"], "Profil, Firma, Benutzer, System"),
    ("suche", "Teilesuche", "🔍", "blau", "suche", UEB, [THEKE, LAGER, BUERO], ["/suche/$"], "Schnell & mit KI finden"),
    ("fotosuche", "Teil per Foto", "📸", "lila", "fotosuche", UEB, [THEKE, LAGER, BUERO, WERKSTATT], ["/suche/foto/"], "Foto → Nummern → Angebote"),
    ("geraete", "Geräte & Apps", "📲", "grau", "meine_geraete", UEB, ALLE, ["/geraete/"], "PC-Programm, Handy-Apps, Anmeldungen"),
    # --- Verkauf ---
    ("belegerfassung", "Belegerfassung", "⌨️", "blau", "belege:platz", VER, [THEKE, BUERO], ["/belege/platz/$", "/belege/platz/kunde"], "Kunden als Tabs, alles per Tastatur"),
    ("belege", "Belege", "📄", "blau", "belege:liste", VER, [THEKE, BUERO, STB], ["/belege/"], "Angebot bis Rechnung"),
    ("kasse", "Kasse", "💶", "gruen", "kasse:kasse", VER, [THEKE, BUERO], ["/kasse/$", "/kasse/bon/", "/kasse/neu"], "Barverkauf mit TSE"),
    ("kassenbons", "Kassenbons", "🧾", "gruen", "kasse:bons", VER, [THEKE, BUERO, STB], ["/kasse/bons"], "Bons ansehen, drucken, stornieren"),
    ("kunden", "Kunden", "👥", "lila", "kunden:liste", VER, [THEKE, BUERO], ["/kunden/"], "Werkstätten & Privat"),
    ("anrufer", "Wer ruft an?", "📞", "lila", "kunden:anrufer", VER, [THEKE, BUERO, WERKSTATT], ["/kunden/anrufer/"], "Kunde zur Telefonnummer"),
    ("ki_bestellung", "Bestellung aus Nachricht", "🤖", "lila", "belege:ki_bestellung", VER, [THEKE, BUERO], ["/belege/aus-nachricht/"], "KI liest WhatsApp & E-Mail"),
    ("shop", "Shop", "🛒", "dunkelblau", "shop:start", VER, [CHEF, BUERO, THEKE], ["/shop/"], "Online-Shop mit eigener Domain"),
    ("rueckstaende", "Rückstände", "⏳", "orange", "belege:rueckstaende", VER, [THEKE, BUERO], ["/belege/rueckstaende"], "Nachliefern, sobald da"),
    ("pfandteile", "Pfand & Altteile", "♻️", "tuerkis", "belege:pfandteile", VER, [THEKE, BUERO], ["/belege/platz/pfandteile"], "Offene Pfand- und Altteilrückgaben"),
    ("gutscheine", "Gutscheine", "🎁", "pink", "kasse:gutscheine", VER, [THEKE, BUERO, STB], ["/kasse/gutschein"], "Restwert, Sperren, Druck"),
    ("flyer", "Angebotsflyer", "📣", "pink", "flyer:liste", VER, [THEKE, BUERO], ["/flyer/"], "Aktionen mit Bild & Preis"),
    ("preispruefer", "Preisprüfer", "🏷️", "gruen", "preispruefer", VER, [THEKE, LAGER, BUERO], ["/preis/"], "Scanterminal für Kunden"),
    # --- Lager & Einkauf ---
    ("artikel", "Artikel", "🔧", "grau", "artikel:liste", LAG, [THEKE, LAGER, BUERO, WERKSTATT], ["/artikel/"], "Stammdaten & Bestand"),
    ("etiketten", "Etiketten", "🏷️", "grau", "artikel:etiketten", LAG, [THEKE, LAGER, BUERO], ["/artikel/etiketten"], "Regal- und Preisetiketten drucken"),
    ("artikel_import", "Artikel-Import", "📤", "grau", "artikel:import", LAG, [BUERO], ["/artikel/import"], "CSV-Datei einlesen"),
    ("bestandsplanung", "Bestandsplanung", "📐", "braun", "artikel:bestandsplanung", LAG, [LAGER, BUERO], ["/artikel/bestandsplanung"], "Verbrauch & Mindestbestände"),
    ("marken", "Marken", "®️", "grau", "artikel:marken", LAG, [BUERO], ["/artikel/marken"], "Hersteller zusammenführen"),
    ("lager", "Lagerjournal", "📦", "braun", "lager:journal", LAG, [LAGER, BUERO], ["/lager/$", "/lager/journal"], "Alle Bewegungen"),
    ("lagerbuchung", "Lagerbuchung", "➕", "braun", "lager:buchung", LAG, [LAGER, BUERO], ["/lager/buchung"], "Zugang, Abgang, Umbuchung"),
    ("kisten", "Kisten", "🧺", "braun", "kisten:uebersicht", LAG, [LAGER, THEKE, BUERO, WERKSTATT], ["/kisten/"], "Kommissionieren in Kisten"),
    ("inventur", "Inventur", "🧮", "braun", "lager:inventur", LAG, [LAGER, BUERO], ["/lager/inventur"], "Zählen & Differenzen buchen"),
    ("mindestbestand", "Mindestbestände", "📉", "braun", "lager:mindestbestand", LAG, [LAGER, BUERO], ["/lager/mindestbestand"], "Was nachbestellt werden muss"),
    ("lagerplaetze", "Lagerplätze", "🗄️", "braun", "lager:plaetze", LAG, [LAGER, BUERO], ["/lager/plaetze", "/lager/platz"], "Regale & Fächer"),
    ("wareneingang", "Wareneingang", "📥", "gruen", "einkauf:annahmen", LAG, [LAGER, THEKE, BUERO], ["/einkauf/annahme"], "Scannen, Ziel bestätigen, fertig"),
    ("wareneingaenge", "Wareneingänge (Liste)", "📋", "gruen", "einkauf:wareneingaenge", LAG, [LAGER, BUERO], ["/einkauf/wareneingang"], "Gebuchte Eingänge"),
    ("lieferschein_import", "Lieferschein einlesen", "📑", "gruen", "einkauf:lieferschein", LAG, [LAGER, BUERO], ["/einkauf/lieferschein"], "Datei oder Foto des Lieferscheins"),
    ("einkauf", "Einkauf", "🚚", "tuerkis", "einkauf:anfrage", LAG, [THEKE, LAGER, BUERO], ["/einkauf/"], "Preise & Verfügbarkeit bei Großhändlern"),
    ("bestellungen", "Bestellungen", "🛒", "tuerkis", "einkauf:bestellungen", LAG, [THEKE, LAGER, BUERO], ["/einkauf/bestellung"], "Offene & gelieferte Bestellungen"),
    ("bestellvorschlag", "Bestellvorschlag", "💡", "tuerkis", "einkauf:vorschlag", LAG, [LAGER, BUERO], ["/einkauf/vorschlag"], "Was fehlt, sortiert nach Lieferant"),
    ("nachbestellung", "Nachbestellung", "🔁", "tuerkis", "einkauf:automatik", LAG, [LAGER, BUERO], ["/einkauf/automatik"], "Bestand 0 → automatisch bestellt"),
    ("lieferanten", "Lieferanten", "🏭", "tuerkis", "einkauf:lieferanten", LAG, [LAGER, BUERO], ["/einkauf/lieferant"], "Großhändler, Preislisten, Anbindung"),
    ("einkauf_rueckstaende", "Lieferrückstände", "⌛", "orange", "einkauf:rueckstaende", LAG, [LAGER, BUERO], ["/einkauf/rueckstaende"], "Was Lieferanten noch schulden"),
    ("reklamationen", "Reklamationen", "⚠️", "rot", "einkauf:reklamationen", LAG, [THEKE, LAGER, BUERO], ["/einkauf/reklamation"], "Garantie & Gewährleistung"),
    ("retouren", "Lieferanten-Retouren", "↩️", "rot", "einkauf:retouren", LAG, [LAGER, BUERO], ["/einkauf/retoure"], "Rücksendungen an Lieferanten"),
    ("benachrichtigen", "Ware eingetroffen", "🔔", "gruen", "einkauf:benachrichtigungen", LAG, [THEKE, LAGER, BUERO], ["/einkauf/benachrichtigung"], "Kunden informieren"),
    ("touren", "Touren & Lieferung", "🗺️", "tuerkis", "touren:planung", LAG, [LAGER, BUERO, THEKE], ["/touren/"], "Planen, Kommissionieren, Nachweis"),
    ("fahrer", "Fahrer-App", "📱", "orange", "touren:fahrer", LAG, [FAHRER, LAGER], ["/touren/fahrer/"], "Arbeitszeit, Tour, Kilometer"),
    # Schlüssel „fahrten“ bleibt (gespeicherte Startseiten); die App heißt jetzt „Mitarbeiter“
    ("fahrten", "Mitarbeiter", "👥", "blau", "mitarbeiter:start", FIN, [THEKE, LAGER, BUERO, WERKSTATT, AZUBI, STB],
     ["/mitarbeiter/", "/touren/fahrten/"], "Arbeitszeit stempeln, wer ist da, Touren, Stundenzettel, Fahrtenbuch, Paket für den Steuerberater"),
    # --- Werkstatt ---
    ("werkstatt", "Werkstatt", "🛠️", "orange", "werkstatt:tafel", WER, [WERKSTATT, THEKE, BUERO], ["/werkstatt/"], "Aufträge & Tagesplan"),
    ("termine", "Termine", "📅", "blau", "werkstatt:termine", WER, [THEKE, WERKSTATT, BUERO], ["/werkstatt/termine/", "/werkstatt/aufgabe/"], "Kalender & Online-Buchung"),
    ("reifenlager", "Reifenlager", "🛞", "braun", "werkstatt:reifen", WER, [THEKE, WERKSTATT, LAGER, BUERO], ["/werkstatt/reifen/"], "Einlagern, Etikett, Suche"),
    ("reifenplaetze", "Reifen-Lagerplätze", "🧱", "braun", "werkstatt:reifen_plaetze", WER, [WERKSTATT, LAGER, BUERO], ["/werkstatt/reifen/lagerpl", "/werkstatt/reifen/plaetze"], "Plätze für Kundenreifen"),
    ("nachrichten", "Benachrichtigungen", "💬", "gruen", "werkstatt:nachrichten", WER, [THEKE, WERKSTATT, BUERO], ["/werkstatt/nachrichten/"], "E-Mail & WhatsApp an Kunden"),
    ("termin_einstellungen", "Werkstatt-Einstellungen", "🔩", "orange", "werkstatt:termine_einstellungen", WER, [BUERO], ["/werkstatt/termine/einstellungen"], "Öffnungszeiten, Bühnen, Leistungen"),
    # --- Finanzen ---
    ("kassenbuch", "Kassenbuch & Z-Bon", "📒", "gruen", "kasse:kassenbuch", FIN, [THEKE, BUERO, STB], ["/kasse/buch", "/kasse/abschluss", "/kasse/geld", "/kasse/export"], "Tagesabschluss"),
    ("op", "Offene Posten", "⏰", "orange", "belege:offene_posten", FIN, [BUERO, STB], ["/belege/offene-posten"], "Zahlungen & Mahnungen"),
    ("sammelrechnung", "Sammelrechnung", "🧾", "blau", "belege:sammelrechnung", FIN, [BUERO], ["/belege/sammelrechnung"], "Lieferscheine abrechnen"),
    ("sepa", "SEPA-Lastschrift", "🏦", "orange", "sepa:liste", FIN, [BUERO], ["/sepa/"], "Rechnungen einziehen"),
    ("eingang", "Eingangsrechnungen", "📨", "tuerkis", "einkauf:rechnungen", FIN, [BUERO, STB], ["/einkauf/rechnung"], "E-Rechnung & KI"),
    ("datev", "DATEV-Export", "📊", "dunkelblau", "datev", FIN, [BUERO, STB], ["/datev/"], "Für den Steuerberater"),
    ("rohertrag", "Rohertrag", "📈", "gruen", "belege:auswertung", FIN, [BUERO], ["/belege/auswertung"], "Umsatz, Rohertrag & Marge je Tag/Monat"),
    ("auswertungen", "Auswertungen", "📊", "blau", "auswertung:start", FIN, [BUERO, LAGER, STB], ["/auswertung/"], "Alle Auswertungen im Überblick"),
    ("lagerwert", "Lagerwert", "💰", "blau", "auswertung:lagerwert", FIN, [BUERO, LAGER, STB], ["/auswertung/lagerwert"], "Bestand × EK zum Stichtag"),
    ("lageranalyse", "Lageranalyse", "🔎", "blau", "auswertung:lageranalyse", FIN, [BUERO, LAGER], ["/auswertung/lageranalyse"], "Ladenhüter, Renner, ABC"),
    ("zaehlliste", "Zählliste", "📝", "blau", "auswertung:zaehlliste", FIN, [BUERO, LAGER], ["/auswertung/zaehlliste"], "Inventurliste drucken"),
    ("jahresvergleich", "Jahresvergleich", "📅", "blau", "auswertung:jahresvergleich", FIN, [BUERO, STB], ["/auswertung/jahresvergleich"], "Umsatz über mehrere Jahre"),
    ("verdichtung", "Umsatz-Verdichtung", "🧮", "blau", "auswertung:verdichtung", FIN, [BUERO, STB], ["/auswertung/verdichtung"], "Nach Kunde, Gruppe, Artikel"),
    ("provision", "Vertreter-Provision", "🤝", "blau", "auswertung:provision", FIN, [BUERO], ["/auswertung/provision"], "Provision je Vertreter"),
    ("konditionen", "Einkaufskonditionen", "📃", "blau", "auswertung:konditionen", FIN, [BUERO], ["/auswertung/konditionen"], "Was Lieferanten uns geben"),
    ("bonus", "Jahresbonus", "🏆", "blau", "auswertung:bonus", FIN, [BUERO], ["/auswertung/bonus"], "Bonus berechnen → Gutschrift"),
    ("kundenliste", "Kundenliste", "📇", "blau", "auswertung:kundenliste", FIN, [BUERO], ["/auswertung/kundenliste"], "Liste drucken/exportieren"),
    ("preisliste", "Preisliste", "💲", "blau", "auswertung:preisliste", FIN, [BUERO, THEKE], ["/auswertung/preisliste"], "Preise je Kundengruppe"),
    ("nein_verkauf", "Nein-Verkäufe", "🚫", "rot", "belege:nein_verkaeufe", FIN, [BUERO], ["/belege/nein-verkaeufe"], "Was Kunden nicht kauften"),
    # --- Verwaltung ---
    ("kundengruppen", "Kundengruppen & Rabatte", "🏷️", "lila", "kunden:gruppen", VERW, [BUERO], ["/kunden/gruppen"], "Rabattmatrix, Festpreise"),
    ("kalkulation", "Kalkulation", "🧮", "gruen", "artikel:kalkulation", VERW, [BUERO], ["/artikel/kalkulation"], "Aufschlag-Staffel & Rundung"),
    ("margenschutz", "Margenschutz", "🛡️", "gruen", "artikel:margenschutz", VERW, [BUERO], ["/artikel/margenschutz"], "Unter-EK-Verkäufe verhindern"),
    ("aktionen", "Aktionspreise", "🔥", "rot", "artikel:aktionen", VERW, [BUERO], ["/artikel/aktionen"], "Sonderpreise von/bis"),
    ("textbausteine", "Textbausteine", "📝", "grau", "belege:textbausteine", VERW, [BUERO], ["/belege/textbausteine"], "Texte für Belege"),
    ("firma", "Firmendaten", "🏢", "grau", "firma", VERW, [CHEF], ["/firma/"], "Adresse, Bank, Steuer, Druck"),
    ("design", "Firmen-Design", "🎨", "pink", "design", VERW, [CHEF], ["/einstellungen/design"], "Logo, Farben, Hintergrund"),
    ("benutzer", "Benutzer & Rechte", "🔐", "rot", "benutzer_liste", VERW, [CHEF], ["/benutzer/", "/verwaltung/", "/einstellungen/rechte", "/einstellungen/vorlagen"], "Zugänge, Rollen, Startseiten-Vorlagen"),
    ("kassen", "Kassen & ELSTER", "🏛️", "grau", "kasse:elster", VERW, [CHEF], ["/kasse/elster", "/kasse/einstellungen"], "TSE & Meldung"),
    ("protokoll", "Änderungsprotokoll", "📜", "grau", "protokoll", VERW, [CHEF, STB], ["/protokoll/"], "Wer hat was geändert"),
    ("dienste", "Hintergrunddienste", "🔄", "grau", "dienste", VERW, [BUERO], ["/dienste/"], "Zeitpläne, Läufe, Backups"),
    ("ki", "KI-Verbrauch", "🧠", "lila", "ki_verbrauch", VERW, [CHEF], ["/ki/"], "Kosten der KI"),
    ("demo", "Demo-Daten", "🧪", "grau", "demo", VERW, [CHEF], ["/demo/"], "Testdaten anlegen/löschen"),
]

KATALOG = {a[0]: a for a in APPS}

# Farbe je Bereich (Gruppenköpfe, einfarbiger Icon-Stil)
BEREICH_FARBE = {UEB: "dunkelblau", VER: "blau", LAG: "tuerkis", WER: "orange", FIN: "gruen", VERW: "grau"}


@lru_cache(maxsize=None)
def view_rollen(url_name):
    """Rollen aus @rolle(...) der Zielseite, oder None (Seite ohne Rollenschutz)."""
    try:
        rollen = getattr(resolve(reverse(url_name)).func, "autivo_rollen", None)
    except Exception:  # noqa: BLE001 – unbekannte URL: Katalogliste gilt
        return None
    return tuple(rollen) if rollen else None


def rollen_der_app(app):
    """Rollen, die die App sehen (ohne Steuerberater-Kennzeichen); leer = alle Mitarbeiter."""
    vr = view_rollen(app[4])
    if vr is not None:
        return tuple(r for r in vr if r != STB)
    return tuple(r for r in app[6] if r != STB)


def _treffer(pfad, praefixe):
    """Länge des genauesten passenden Präfixes (0 = passt nicht). '$' am Ende = exakt."""
    laenge = 0
    for p in praefixe:
        if p.endswith("$"):
            if pfad == p[:-1]:
                laenge = max(laenge, len(p))
        elif pfad.startswith(p):
            laenge = max(laenge, len(p))
    return laenge


def darf_app(user, app):
    if not getattr(user, "is_authenticated", False):
        return False
    schluessel = app[0]
    if schluessel == "dashboard":
        from .dashboard import darf_dashboard

        return darf_dashboard(user)
    if schluessel in IMMER or schluessel == "geraete":
        return True
    if ist_nur_steuerberater(user):
        return STB in app[6]
    rollen = rollen_der_app(app)
    if not rollen:
        return True
    return hat_rolle(user, *rollen)


def darf_schluessel(user, schluessel):
    app = KATALOG.get(schluessel)
    return bool(app) and darf_app(user, app)


def modul_markierung(schluessel):
    """Buchbare Module (plattform/module.py): nicht gebuchte Apps grau mit Schloss -> Link auf „Abo & Module“,
    gekündigte nur lesen. Für Firma 1 (eigener Betrieb) immer leer."""
    from plattform import mandant as mandanten
    from plattform import module

    m = mandanten.aktueller()
    if m is None or m.eigenbetrieb:
        return {}
    baustein = module.baustein_der_app(schluessel)
    z = module.zugriff(baustein, m)
    if z == module.GESPERRT:
        return {"gesperrt": True, "url": reverse("plattform:abo") + f"?baustein={baustein}"}
    return {"nur_lesen": True} if z == module.LESEND else {}


def app_dict(app, pfad=""):
    schluessel, titel, icon, farbe, url, gruppe, _, praefixe, text = app
    return {"schluessel": schluessel, "titel": titel, "icon": icon, "farbe": farbe, "url": reverse(url),
            "gruppe": gruppe, "text": text, "treffer": _treffer(pfad, praefixe),
            "bereich_farbe": BEREICH_FARBE.get(gruppe, "grau"), "immer": schluessel in IMMER,
            **modul_markierung(schluessel)}


def apps_fuer(user, pfad=""):
    """Sichtbare Apps des Benutzers, mit URL; aktiv ist die App mit dem genauesten Pfad-Treffer."""
    ergebnis = [app_dict(app, pfad) for app in APPS if darf_app(user, app)]
    bester = max((a["treffer"] for a in ergebnis), default=0)
    for a in ergebnis:
        a["aktiv"] = bester > 0 and a["treffer"] == bester
    return ergebnis


def app_zum_pfad(pfad):
    """Katalog-App, zu der ein Pfad gehört (für Tabs/Titel), oder None."""
    bester, treffer = None, 0
    for app in APPS:
        t = _treffer(pfad, app[7])
        if t > treffer:
            bester, treffer = app, t
    return bester


def gruppiert(apps):
    gruppen = []
    for g in GRUPPEN:
        liste = [a for a in apps if a["gruppe"] == g]
        if liste:
            gruppen.append({"name": g, "apps": liste, "farbe": BEREICH_FARBE[g]})
    return gruppen
