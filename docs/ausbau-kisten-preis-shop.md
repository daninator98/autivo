# Ausbau: Kistenkommissionierung, Bestpreis-Vergleich, Autivo Shop (Dez. 2026)

## Schritt 0 – Bestand vor dem Ausbau

| Punkt | Status vorher | Was gemacht wird |
| --- | --- | --- |
| Kisten verwalten (Nummer, QR, Status, Farbe) | fehlt | neue App `kisten/` |
| Kistenkommissionierung (Kiste → Artikel scannen, grün/rot, Fortschritt, mehrere Kisten) | fehlt | neu (`kisten/logik.py`, Seite `/kisten/packen/`) |
| Kommissionierliste je Tour | vorhanden (`touren.logik.pickliste`, „Kiste“ = Stopp-Nr.) | erweitert: echte Kistennummern |
| Hinweis zur Kistenkommissionierung auf Packschein/LS/RE | fehlt | neues Belegfeld `kommissionier_hinweis` |
| Wareneingang mit Ziel Kunde/Werkstatt | vorhanden (`einkauf/annahme.py`) | erweitert: „→ Kiste K-047“ |
| Tour-Scan vor Abfahrt | vorhanden (Paket 3: Belege) | erweitert: Kisten scannen, Kisten je Stopp |
| Leergut-Rückgabe | fehlt | neu in der Fahrer-App |
| Werkstatt-Kiste | fehlt | neu: Kiste am Werkstattauftrag |
| Lieferanten-Preislisten (CSV/Excel/Datanorm, Importprofil) | vorhanden (`einkauf/importformate.py`) | nur getestet |
| Zusammenführen über Hersteller-Nr./EAN | vorhanden (`Lieferantenartikel.hnr_norm`, EAN) | nur getestet |
| Bestellung je Lieferant mit Adapter | vorhanden (`einkauf/adapter.py`) | erweitert: Online-Abfrage-Adapter (Schnittstelle) |
| Preisvergleich in der Belegerfassung | teilweise („Online-Verfügbarkeit“: nur Anzeige) | erweitert: F6, Sortierung, Marge, Übernehmen, direkt bestellen, Auto-Günstigster |
| Lieferant/EK an der Position | teilweise (EK ja, Lieferant nein) | neues Feld `Position.lieferant` |
| Zugangsdaten je Lieferant verschlüsselt | fehlt | neu: `kern/tresor.py` (Schlüssel `AUTIVO_TRESOR_SCHLUESSEL` aus `geheim.env`, je Firma abgeleitet; Fernet, falls `cryptography` installiert, sonst HMAC-SHA256-Verfahren aus der Standardbibliothek) |
| Webshop für Geschäftskunden | teilweise (Werkstattportal `/portal/`: Suche, Warenkorb, Webbestellung, Belege) | bleibt; Shop ist eigenständig |
| Öffentlicher Webshop je Firma, eigene Domain | fehlt | neue App `shop/` |
| Firma per Domain erkennen | fehlt (nur `/f/<kennung>` und Cookie) | `MandantMiddleware` erkennt Shop-Domains |
| Modul/Add-on-System | vorhanden (`plattform/module.py`) | neuer Baustein `shop` |
| Zahlungsanbieter | vorhanden für das Autivo-Abo (Stripe/Simulation) | neu für Shops: Stripe Connect (Testmodus/Simulation) |

## Ergebnis (Stand 10.12.2026)

| Punkt | Status | Wo |
| --- | --- | --- |
| Kisten anlegen, QR-Etiketten (A4 3×8), Status/Farbe/Bereich | fertig | `/kisten/`, `kisten/logik.py` |
| Nächste freie Kiste / per Scan, mehrere Kisten je Auftrag | fertig | Beleganzeige „+ Kiste“, Werkstattauftrag |
| Packen per Scan (grün/rot, „x von y“), Artikel wieder raus | fertig | `/kisten/packen/` |
| Hinweis auf Packschein/LS/RE, Kistennummern im Druck | fertig | Belegdetails, `druck.html` |
| Wareneingang „→ Kiste K-…“ | fertig | Zwei-Knopf-Wareneingang |
| Tour: Kisten scannen/zuordnen, Kisten je Stopp, Abgabe beim Zustellen, Leergut | fertig | Tourfahrt, Fahrer-App |
| Übersicht Kisten beim Kunden | fertig | `/kisten/?status=kunde`, Leergut-Seite |
| Bestpreis (F6): Lieferant, EK, Verfügbar, Lieferzeit, Versand/MBW, Marge, Sortierung | fertig | Belegerfassung |
| Übernehmen (EK; VK halten/kalkulieren), direkt bestellen, Lieferant an Position | fertig | `einkauf/bestpreis.py` |
| Firmenoption „automatisch günstigster“, „nur mit Bestand“ | fertig | Firmendaten |
| Vorrang je Hersteller/Kunde, Online-Zugang verschlüsselt, Testabfrage | fertig | Lieferant → „🔐 Online-Abfrage & Vorrang“ |
| Echte Online-Schnittstellen einzelner Großhändler | vorbereitet (Simulation) | `einkauf/preisabfrage.py` – je Händler Zugang/Vertrag nötig |
| Shop: Domain-Assistent, Status, Prüfung alle 15 Min., TLS-Freigabe | fertig | `/shop/domain/`, `shop_domains_pruefen`, `/_shop/tls-freigabe` |
| Vorschau nur Mitarbeiter, noindex, Umleitung nach Verbindung | fertig | `<kennung>.vorschau.<Basis>` |
| Katalog, Suche, Kategorien, Liste/Kacheln, Filter, Detail, „oft zusammen“ | fertig | `shop/views_laden.py` |
| B2B: eigene Preise, Schnellbestellung, Nachbestellen, Belege/E-Rechnung, Merklisten, Tour, Kommission | fertig | Kundenkonto = Portalzugang |
| Kasse: Gast/Konto, Abholung/Versand, Vorkasse/Abholung/Online/Rechnung/Lastschrift, Gutschein | fertig | Online-Zahlung im Testmodus |
| Bestellung → Auftrag (Quelle Shop), Reservierung, Nachbestellung, Kiste, Mails, Push | fertig | `shop/bestellung.py` |
| Widerruf/Rücksendung ohne Login → Reklamation | fertig | `/service/widerruf/`, `/service/retoure/` |
| Rechtsseiten Pflicht, online nur mit Domain + Pflichtseiten | fertig | `/shop/recht/` |
| Betreiber-Übersicht, Webseite „Autivo Shop“, Modul-Add-on | fertig | `/betreiber/shops/`, `/web/shop/` |
| Fahrzeugauswahl | vorbereitet, ausgeblendet | erscheint erst mit lizenzierten Katalogdaten |
| Server (Caddy On-Demand-TLS) | Vorlage | `server/caddy-shops.Caddyfile` – nicht automatisch aktiv |
