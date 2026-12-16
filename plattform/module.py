"""Modulsystem: Bausteine (technische Freischalt-Einheiten), Standard-Module mit Preisen und die Frage
„Darf die aktive Firma diesen Bereich nutzen – voll, nur lesend oder gar nicht?“.

Ein Baustein schaltet Apps aus dem App-Katalog (`kern/menue.py`) und zusätzliche Pfade frei. Module (Grundpakete,
Add-ons, Komplettpaket) bündeln Bausteine; ihre Preise und Inhalte pflegt der Betreiber im Betreiber-Bereich.
"""

from django.utils import timezone

from . import mandant as mandanten

# Baustein -> App-Schlüssel aus kern/menue.py
BAUSTEINE = {
    "basis": ["dashboard", "alle_apps", "einstellungen", "geraete", "suche", "kunden", "anrufer", "belege",
              "belegerfassung", "op", "datev", "firma", "design", "benutzer", "protokoll", "dienste", "textbausteine",
              "demo", "kundenliste", "artikel", "marken", "artikel_import", "preispruefer", "rohertrag",
              "auswertungen", "verdichtung", "jahresvergleich", "kundengruppen"],
    "handel": ["kasse", "kassenbons", "kassenbuch", "kassen", "gutscheine", "rueckstaende", "pfandteile", "flyer",
               "etiketten", "bestandsplanung", "lager", "lagerbuchung", "inventur", "mindestbestand", "lagerplaetze", "kisten",
               "wareneingang", "wareneingaenge", "lieferschein_import", "einkauf", "bestellungen", "bestellvorschlag",
               "nachbestellung", "lieferanten", "einkauf_rueckstaende", "reklamationen", "retouren", "benachrichtigen",
               "sammelrechnung", "sepa", "eingang", "lagerwert", "lageranalyse", "zaehlliste", "provision",
               "konditionen", "bonus", "preisliste", "nein_verkauf", "kalkulation", "margenschutz", "aktionen"],
    "werkstatt": ["werkstatt", "termine", "termin_einstellungen", "nachrichten"],
    "reifen": ["reifenlager", "reifenplaetze"],
    "online_termine": [],
    "touren": ["touren", "fahrer"],
    # App „Mitarbeiter“ (/mitarbeiter/) + Stundenzettel/Fahrtenbuch/Monat (/touren/fahrten/)
    "zeiterfassung": ["fahrten"],
    "whatsapp": [],
    # Webshop je Firma mit eigener Domain (Einrichtung in Autivo unter /shop/einrichten/)
    "shop": ["shop"],
    "ki": ["ki_bestellung", "fotosuche", "ki"],
}
# Pfade außerhalb des App-Katalogs
PFADE = {
    "online_termine": ["/termin/"],
    "basis": ["/portal/", "/ustid/"],
}
BAUSTEIN_NAMEN = {"basis": "Grundfunktionen", "handel": "Teilehandel", "werkstatt": "Werkstatt", "reifen": "Reifeneinlagerung",
                  "online_termine": "Online-Terminbuchung", "touren": "Fahrer & Touren",
                  "zeiterfassung": "Zeiterfassung & Fahrtenbuch", "whatsapp": "WhatsApp", "shop": "Autivo Shop",
                  "ki": "KI-Paket"}
ALLE_BAUSTEINE = list(BAUSTEINE)

TOUREN_KURZ = "Tourplanung, Fahrer-App mit Navigation, Lieferung mit Unterschrift und Foto"
TOUREN_KURZ_ALT = "Tourplanung, Fahrer-App, Zeiterfassung, Kilometer, Stundenzettel"

# Vorschlag für Module und Preise (netto, €). Änderbar im Betreiber-Bereich; der Befehl plattform_einrichten legt
# nur an, was noch fehlt.
STANDARD_MODULE = [
    dict(schluessel="handel", name="Autivo Handel", kategorie="grundpaket", preis_monat="89", preis_jahr="890",
         bausteine="basis,handel", inklusive_benutzer=3, sortierung=10,
         kurz="Warenwirtschaft und Kasse für den Kfz-Teilehandel",
         beschreibung="Kunden, Artikel, Kalkulation, Angebote, Aufträge, Lieferscheine, Rechnungen, Sammelrechnungen, "
                      "Kasse mit TSE, Lager, Einkauf und Bestellungen, Wareneingang, Lieferanten, Offene Posten, SEPA, "
                      "Dashboard und Einstellungen."),
    dict(schluessel="werkstatt", name="Autivo Werkstatt", kategorie="grundpaket", preis_monat="69", preis_jahr="690",
         bausteine="basis,werkstatt", inklusive_benutzer=3, sortierung=20,
         kurz="Werkstattsoftware mit Aufträgen, Terminen und Rechnungen",
         beschreibung="Kunden und Fahrzeuge, Werkstattaufträge, interne Termine, Angebote, Rechnungen, einfache "
                      "Teileverwaltung, Offene Posten, Dashboard und Einstellungen."),
    dict(schluessel="komplett", name="Autivo Komplett", kategorie="komplett", preis_monat="199", preis_jahr="1990",
         bausteine=",".join(ALLE_BAUSTEINE), inklusive_benutzer=10, sortierung=30, hervorheben=True,
         kurz="Alles inklusive – Handel, Werkstatt und alle Add-ons",
         beschreibung="Alle Grundpakete und Add-ons zum Rabattpreis, 10 Benutzer inklusive."),
    dict(schluessel="addon_werkstatt", name="Werkstatt", kategorie="addon", preis_monat="29", preis_jahr="290",
         bausteine="werkstatt", abhaengig_von="handel", sortierung=40,
         kurz="Werkstattaufträge und Termine für Händler"),
    dict(schluessel="addon_handel", name="Teilehandel", kategorie="addon", preis_monat="39", preis_jahr="390",
         bausteine="handel", abhaengig_von="werkstatt", sortierung=41,
         kurz="Lager, Einkauf, Kasse und Kalkulation für Werkstätten"),
    dict(schluessel="reifen", name="Reifeneinlagerung", kategorie="addon", preis_monat="15", preis_jahr="150",
         bausteine="reifen", sortierung=50, kurz="Reifenhotel mit Lagerplätzen und QR-Etiketten"),
    dict(schluessel="online_termine", name="Online-Terminbuchung", kategorie="addon", preis_monat="15", preis_jahr="150",
         bausteine="online_termine", sortierung=51, kurz="Kunden buchen Werkstatttermine im Internet"),
    dict(schluessel="touren", name="Fahrer & Touren", kategorie="addon", preis_monat="25", preis_jahr="250",
         bausteine="touren", sortierung=52, kurz=TOUREN_KURZ),
    dict(schluessel="zeiterfassung", name="Zeiterfassung & Fahrtenbuch", kategorie="addon", preis_monat="19",
         preis_jahr="190", bausteine="zeiterfassung", sortierung=53,
         kurz="Arbeitszeit aller Mitarbeiter und Kilometer-Fahrtenbuch fürs Finanzamt",
         beschreibung="Stempeluhr für alle Mitarbeiter (PC, Handy, Fahrer-App), wer ist da, Stundenzettel, Tagesbericht, "
                      "Monatsabschluss, Korrekturen nur durch den Chef mit Protokoll; Fahrtenbuch mit Kilometerstand "
                      "Start/Ende und GPS-Strecke, Ausdruck und CSV; Monatspaket (PDF/CSV) für den Steuerberater."),
    dict(schluessel="whatsapp", name="WhatsApp-Benachrichtigungen", kategorie="addon", preis_monat="15",
         preis_jahr="150", bausteine="whatsapp", sortierung=54, kurz="Kundennachrichten per WhatsApp"),
    dict(schluessel="ki", name="KI-Paket", kategorie="addon", preis_monat="29", preis_jahr="290", bausteine="ki",
         sortierung=55, kurz="Bestellung aus Nachricht, Teil per Foto, Fahrzeugschein lesen"),
    dict(schluessel="shop", name="Autivo Shop", kategorie="addon", preis_monat="49", preis_jahr="490",
         bausteine="shop", sortierung=56, kurz="Eigener Online-Shop mit eigener Domain – Bestellungen landen als Auftrag",
         beschreibung="Webshop in Ihrem Design unter Ihrer eigenen Domain: Suche nach Art.-Nr., EAN, Hersteller- und "
                      "OE-Nummer, Kategorien, Bestandsampel, Warenkorb, Gast- und Kundenkonto, Abholung oder Versand, "
                      "Vorkasse und Online-Zahlung, Kundenpreise und Schnellbestellung für Geschäftskunden. Jede "
                      "Bestellung wird sofort zum Auftrag in Autivo."),
    dict(schluessel="benutzer", name="Zusätzlicher Benutzer", kategorie="addon", preis_monat="9", preis_jahr="90",
         mengenbasiert=True, sortierung=60, kurz="je weiterem Benutzer"),
    dict(schluessel="filiale", name="Zusätzliche Filiale", kategorie="addon", preis_monat="29", preis_jahr="290",
         mengenbasiert=True, sortierung=61, kurz="je weiterem Standort mit eigenem Lager und eigener Kasse"),
]

VOLL, LESEND, GESPERRT = "voll", "lesend", "gesperrt"


def baustein_der_app(app_schluessel):
    for b, apps in BAUSTEINE.items():
        if app_schluessel in apps:
            return b
    return "basis"


def baustein_zum_pfad(pfad):
    """Baustein für einen Pfad: zusätzliche Pfade zuerst, dann über den App-Katalog."""
    for b, praefixe in PFADE.items():
        if any(pfad.startswith(p) for p in praefixe):
            return b
    from kern.menue import app_zum_pfad

    app = app_zum_pfad(pfad)
    return baustein_der_app(app[0]) if app else None


def ist_komplett(m):
    return m is None or m.eigenbetrieb or (m.grundpaket_id and m.grundpaket.kategorie == "komplett")


def bausteine_von(m, heute=None):
    """(aktive Bausteine, früher gebuchte = nur lesen) einer Firma. None (Firma 1 ohne Eintrag) = alles."""
    if ist_komplett(m):
        return set(ALLE_BAUSTEINE), set()
    heute = heute or timezone.localdate()
    aktiv = set(m.grundpaket.bausteinliste) if m.grundpaket_id else set()
    frueher = set()
    for b in m.buchungen.select_related("modul"):
        if b.aktiv_am(heute):
            aktiv |= set(b.modul.bausteinliste)
        elif b.seit <= heute:
            frueher |= set(b.modul.bausteinliste)
    return aktiv, frueher - aktiv


def mandant_status(m, heute=None):
    """VOLL, LESEND (Test abgelaufen/gekündigt) oder GESPERRT für die ganze Firma."""
    if m is None or m.eigenbetrieb:
        return VOLL
    heute = heute or timezone.localdate()
    if m.status == m.GESPERRT:
        return GESPERRT
    if m.status == m.ABGELAUFEN:
        return LESEND
    if m.status == m.TEST and m.test_bis and m.test_bis < heute:
        return LESEND
    if m.status == m.GEKUENDIGT and m.gekuendigt_zum and m.gekuendigt_zum < heute:
        return LESEND
    return VOLL


def zugriff(baustein, m=None, heute=None):
    """VOLL, LESEND oder GESPERRT für einen Baustein der (aktiven) Firma."""
    m = m if m is not None else mandanten.aktueller()
    if baustein is None:
        return VOLL
    status = mandant_status(m, heute)
    if status == GESPERRT:
        return GESPERRT
    aktiv, frueher = _bausteine_cache(m, heute)
    if baustein in aktiv:
        return VOLL if status == VOLL else LESEND
    if baustein in frueher:
        return LESEND
    return GESPERRT


def _bausteine_cache(m, heute=None):
    if m is None:
        return set(ALLE_BAUSTEINE), set()
    cache = getattr(m, "_bausteine", None)
    if cache is None:
        cache = bausteine_von(m, heute)
        m._bausteine = cache
    return cache


def hat(baustein):
    """Für Programmcode: ist der Baustein bei der aktiven Firma voll nutzbar? (z. B. KI, WhatsApp)"""
    return zugriff(baustein) == VOLL


def modul_fuer_baustein(baustein, grundpaket=None):
    """Das Add-on, das einen Baustein freischaltet (für „Jetzt dazubuchen“)."""
    from .models import Modul

    for mod in Modul.objects.filter(kategorie=Modul.ADDON, aktiv=True):
        if baustein in mod.bausteinliste:
            if grundpaket is None or not mod.voraussetzungen or grundpaket.schluessel in mod.voraussetzungen:
                return mod
    return None


def benutzer_frei(m=None):
    """Wie viele Benutzer die aktive Firma noch anlegen darf (None = unbegrenzt). Fahrer ohne Login-Passwort zählen mit."""
    from django.contrib.auth.models import User

    m = m if m is not None else mandanten.aktueller()
    erlaubt = benutzer_erlaubt(m)
    if erlaubt is None:
        return None
    return erlaubt - User.objects.filter(is_active=True).count()


def benutzer_erlaubt(m):
    """Wie viele aktive Benutzer die Firma haben darf (None = unbegrenzt)."""
    if m is None or m.eigenbetrieb:
        return None
    basis = m.grundpaket.inklusive_benutzer if m.grundpaket_id else 0
    heute = timezone.localdate()
    extra = sum(b.menge for b in m.buchungen.select_related("modul") if b.modul.schluessel == "benutzer" and b.aktiv_am(heute))
    return basis + extra


