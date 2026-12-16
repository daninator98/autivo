# Autivo – Warenwirtschaft & Kasse für einen Kfz-Teilehandel

Web-App (Django) für einen kleinen Kfz-Ersatzteilehändler: Warenwirtschaft, Kasse mit TSE, Einkauf bei
Großhändlern, E-Rechnung, DATEV, SEPA, Werkstattportal und KI-Funktionen. Sprache in Code, Oberfläche und
Dokumentation: **Deutsch** (Bezeichner ohne Umlaute, z. B. `pruefe_iban`, `Lieferantenartikel`).

Code: https://github.com/daninator98/autivo (öffentliche Fassung, Branch `main`; `daten/` nie einchecken).
Bedienung und Betrieb: `LIESMICH.md`.

## Technik

- Python 3.10+, Django 5.2, serverseitige Templates (kein JS-Framework), eigenes CSS `static/css/autivo.css`
- Datenbank: SQLite in `daten/autivo.sqlite3` (Entwicklung); PostgreSQL per `AUTIVO_DB_*`-Umgebungsvariablen
- Abhängigkeiten: `requirements.txt` (segno=QR, anthropic=KI, pypdf=ZUGFeRD, whitenoise+waitress=Betrieb)
- Virtuelle Umgebung: `.venv` – Befehle immer mit `.venv/Scripts/python.exe manage.py …`

## Befehle

```
.venv/Scripts/python.exe manage.py runserver          # Entwicklung (oder start.bat)
.venv/Scripts/python.exe manage.py test               # alle Tests (aktuell 789), müssen grün bleiben
.venv/Scripts/ruff.exe check .                         # Lint (Regeln in pyproject.toml; pip install -r requirements-dev.txt)
.venv/Scripts/python.exe manage.py makemigrations / migrate
.venv/Scripts/python.exe manage.py einrichten         # Rollen, Firma, Hauptlager (idempotent)
.venv/Scripts/python.exe manage.py beispieldaten      # Demo-Daten + Demo-Benutzer (Passwörter -> daten/demo-zugaenge.txt)
.venv/Scripts/python.exe manage.py demo_anlegen | demo_loeschen --ja   # großer Demo-Bestand (kern/demodaten.py, Kennzeichen DemoDatensatz)
.venv/Scripts/python.exe manage.py zugaenge_anlegen   # feste Admin-Zugänge
.venv/Scripts/python.exe manage.py lieferanten_vorlage | fiskaly_einrichten | backup
ssh -i ~/.ssh/autivo_server root@<server-ip> 'bash /opt/autivo/app/server/aktualisieren.sh'   # Server (1blu) auf GitHub-Stand main bringen
teilen.bat   # Online-Modus (DEBUG=0, waitress :8080) für Cloudflare Quick-Tunnel
online.bat   # fester Tunnel mit eigener Domain
```

## Aufbau (Django-Apps)

| App | Inhalt |
| --- | --- |
| `wawi/` | settings, urls, wsgi. Lädt `daten/geheim.env` (Schlüssel) und `daten/einstellungen.env` (z. B. `AUTIVO_DOMAIN`) |
| `kern/` | Geräte/App-API (`geraete.py`, `views_app.py`, `push.py`), Firma, Nummernkreis, Protokoll (Änderungslog), KiAufruf, DatevExport; Rollen (`rollen.py`, inkl. Azubi), App-Katalog (`menue.py`: `APPS` = einzige Stelle für Apps), Startseiten-Layout je Benutzer + Rollen-Vorlagen (`startlayout.py`), Firmen-Design (`design.py`, `views_design.py`), Kopfleiste/Palette (`views_shell.py`, JS `static/js/rahmen.js`), Einstellungen-App + Rechte + Über (`views_einstellungen.py`), Schnellsuche (`suche.py`), Hintergrunddienste (`dienste.py`: `ProtokollBefehl` für Zeitplan-Befehle → `Laufprotokoll`, Seite `/dienste/`), PDF (`pdf.py`, WeasyPrint, unter Windows aus), Preisprüfer `/preis/`, Teil per Foto inkl. Internet-Recherche (`fotosuche.py`), KI-Baustein (`ki.py`, `alle_pflicht` für Schemas, `websuche()` als Werkzeug), DATEV (`datev.py`, ZIP mit Belegen, Konto `rundung`), USt-IdNr. beim BZSt (`ustid.py`, Nachweis `UstIdPruefung`), Anmeldung mit Sperre (`anmeldung.py`, Sperrzeit `Firma.anmeldesperre_minuten`), Startpasswort + Pflicht zur Änderung (`passwort.py`: `startpasswort_setzen`, `PasswortPflichtMiddleware`, `AutivoPasswortValidator`; Modell `Zugang`; Seiten `views_benutzer.py`: `/benutzer/`, `/passwort/`), Steuerberater-Middleware (`steuerberater.py`), Startseite nur mit App-Icons (`views_start.py`, kundensicher: keine Beträge/Namen/Entwürfe, Badges nur Anzahlen) und Dashboard `/dashboard/` (`dashboard.py`: Kacheln, Badges, Rollen in `Firma.dashboard_rollen`; Reihenfolge/Ausblenden je Benutzer in `Benutzereinstellung`) |
| `artikel/` | Artikelstamm, CSV-Import, Produktbild, Kalkulation (`kalkulation.py`), Margenschutz (`margenschutz.py`), `finde_per_code`, Vergleichsnummern (OE/Fremdnummern, `vergleich_q` in jeder Artikelsuche verwenden), Suchindex (`Artikel.suchindex`, in `save` gebaut). E2: Preisfindung je Kunde (`preise.py:preis_fuer` – einzige Quelle für Verkaufspreise), Staffel/Bezugskosten/Rundung/Preis-Historie/geplante Preise (`preispflege.py`, Befehl `preise_anwenden`), KI-Marktpreise/Verkaufstext (`ki_preis.py`, `ki_texte.py`), Sets (`Setbestandteil`, `set_teile`), Ersatz/Zubehör (`Artikelbezug`), Bestandsplanung (`bestandsplanung.py`, `bestaende()`), Etiketten/Code 128/GiroCode (`etiketten.py`) |
| `lager/` | Lagerplätze, Lagerbewegungen (unveränderbar), `buchen()`, Inventur |
| `kunden/` | Kunden, Fahrzeuge, KI-Fahrzeugschein (`ki.py`), Vertreter, Bonusstaffeln, Anrufer-Suche (`anrufer.py`, `/kunden/anrufer/`) |
| `belege/` | Angebot → Auftrag → Lieferschein → Rechnung → Gutschrift + Kassenbon (Typ BO); `logik.py` (Abschluss, Pfand, Kette), `erechnung.py` (XRechnung UBL), `zugferd.py` (CII + PDF/A-3), `versand.py` (PDF/E-Mail, `BelegVersand`), `ki.py` (Bestellung aus Nachricht), Zahlungen, Mahnungen, Unterschrift an der Theke (`unterschrift.py`: Tablet `/belege/tablet/` oder QR-Link `/unterschrift/<token>/`, `Unterschrift` unveränderbar). Belegerfassung `/belege/platz/`: Logik `platz.py` (Zeilen, Status, Summen ohne Pfand/Anzahlung, `zeile_neu`/`zelle_setzen`), JSON-Views `views_platz.py`, JS `static/js/platz.js`, Kunden-Tabs in der Session (Tab 0 = Laufkunde). Einziger Erfassungsbildschirm: `views.detail`/`neu` leiten dorthin um; die alte Seite `bearbeiten.html` ist nur noch „Belegdetails“ (`?details=1`: Kopf + Zusatzfunktionen, keine Positionen). „Dazu passt“ = `platz.dazu_passt`, unbekannter Code → `platz.NichtGefunden` (Inline „Neuer Artikel“) |
| `kasse/` | Kassen, TSE (`tse.py`: Simulation + fiskaly v2), Bon (80/58 mm), Storno, Geldtransit, Tagesabschluss, DSFinV-K (`dsfinvk.py`, `gv_typ`), Mehrzweck-Gutscheine (`gutscheine.py`, Bonzeilen `zusatz` gs_kauf/gs_einl, `aufteilen()` trennt sie vom Umsatz) |
| `einkauf/` | Bestpreis F6 (`bestpreis.py`, Online-Abfrage `preisabfrage.py`, `Lieferantenzugang` verschlüsselt über `kern/tresor.py`, `Lieferantenvorrang`), Lieferanten-Register, Preislisten (CSV/Excel/Datanorm über `importformate.py`, Importprofil je Lieferant), Preisvergleich (Hauptlieferant zuerst), Bestellungen (Adapter je Anbindung in `adapter.py`, Streckengeschäft), Bestellvorschlag + Ablagen, Wareneingang (`WareneingangPosition`, Lieferschein-Import `lieferschein.py`), Rückstände, Reklamationen + Lieferanten-Retouren (`reklamation.py`), Kundenbenachrichtigung, Auto-Nachbestellung bei Bestand ≤ 0 (`automatik.py`, aus `lager.buchen`), Wareneingang Zwei-Knopf (`annahme.py`, `views_annahme.py`, Codesuche `codes.py`), Eingangsrechnungen (`eingang.py`, `rechnungen.py`), TecDoc-Platzhalter `katalog.py` |
| `kisten/` | Kistenkommissionierung: `Kiste`/`Kistenbelegung`/`Kisteninhalt`/`Kistenereignis`, `logik.py` (`zuordnen`, `packen`, `freigeben`, `stand`), Etiketten, Leergut; Hooks in `touren/logik.py` (`kiste_laden`, `kisten_abgeben`) und `einkauf/annahme.py` |
| `shop/` | Autivo Shop (Add-on): Domains zentral `plattform.ShopDomain`, Host-Erkennung `hosts.py` (Shop/Vorschau/Umleiten) + `ShopHostMiddleware` (TLS-Freigabe, Hostprüfung bei `AUTIVO_SHOPS`), öffentliche Seiten `views_laden.py`/`urls_host.py` (urlconf je Shop-Host), Einrichtung `views.py` (`/shop/`), `domains.py`, `katalog.py`, `bestellung.py` (→ Auftrag Quelle Shop), `zahlung.py` (Stripe Connect/Simulation), Befehl `shop_domains_pruefen` |
| `auswertung/` | E4: Lagerwert zum Stichtag, Lageranalyse/Ladenhüter/ABC, Inventur-Zählliste (`lager.py`), Umsatz-Verdichtung + Provision (`verdichtung.py`, nutzt `belege/auswertung.beitrag`), Einkaufskonditionen (`einkauf.py`), Jahresbonus → Gutschrift-Entwurf (`bonus.py`), Kunden-/Preislisten. CSV/Druck über `views.ausgabe()`; `nur_intern` für Seiten mit EK |
| `touren/` | E5d: Touren (Wochentage, Fahrer), `Kunde.wunschtour`, Tourfahrt + Stopps (`logik.py`: `offene_belege`, `zuordnen`, `zustellen` mit Unterschrift-PNG/Foto, `pickliste`), Fahrer-App `/touren/fahrer/` (Rolle `Fahrer`; reine Fahrer per `touren/middleware.py` nur dort, eigener Rahmen `fahrer_basis.html`, sehen nur zugeteilte Fahrten; Büro plant in `views.fahrt`: Fahrer-Auswahl `logik.fahrer_auswahl`, `planbare_belege`/`belege_einplanen`; `views_fahrer.py`: PIN-Login `zeiten.pin_pruefen`, Arbeitszeit `zeiten.stempeln` inkl. Offline-Nachtrag, Kunden-/Sonderstopps, km Start/Ende `logik.fahrt_starten/fahrt_beenden`), Routen austauschbar `routen.py` (Google/ORS, Cache `Strecke`, Schlüssel nur geheim.env), Navigation `navigation.py` + `static/js/navi.js` (eigene OSM-Karte, ORS-Abbiegehinweise, Ansagen, GPS-Spur `GpsPunkt` nur während der Fahrt → `km_gps`), App „Fahrer & Fahrten“ `views_fahrten.py` + `auswertung.py` (Stundenzettel, Fahrtenbuch, CSV/Druck, Korrekturen nur Chef → `Zeitkorrektur` unveränderbar, `Monatsabschluss` sperrt), Befehl `arbeitszeit_pruefen`, Nachweis-Dateien nur über `stopp_datei` |
| `mitarbeiter/` | App „Mitarbeiter“: Stempeluhr für alle mit Zeiterfassung (`touren.Fahrer`, `zeiten.mitarbeiter_anlegen` ohne PIN), „Wer ist da“/Touren je Tag (`logik.anwesenheit`, `fahrten_am`), GPS-Strecke nur Chef (`strecke`, JS `karte.js` + `strecke.js`), Tagesbericht `logik.tagesbericht` (Druck/PDF/CSV), Monat + Paket für den Steuerberater (`logik.paket` = ZIP mit PDF/CSV, auch per `touren.auswertung.monat_mail`) |
| `plattform/` | SaaS: Firmen (`Mandant`, Firma 1 = ATW-Handel auf der bisherigen DB), eine DB je Firma (`mandant.py`: Umschalten von `default`, `aktiv(m)`; SQLite `daten/mandanten/m<Nr>.sqlite3` bzw. PG-Schema `m<Nr>`; zentrale DB-Alias `zentrale` per `router.py`), `MandantMiddleware`/`ModulMiddleware` (`middleware.py`), Module/Bausteine + Zugriff voll/lesend/gesperrt (`module.py`: `hat()`, `zugriff()`), Preise (`preise.py`), Abo (`abo.py`, `abos_pruefen`), Zahlung Simulation/Stripe (`zahlung.py`), Registrierung + Assistent, 2FA (`totp.py`), Betreiber-Bereich `/betreiber/` (eigene Sitzung + Pflicht-2FA) mit Entwickler-Bereich (`system.py`, Fehlerprotokoll `fehler.py` → `Fehlermeldung` per LOGGING, Wartungshinweise `Systemhinweis`, Bildschirm-Fernwartung `fernwartung.py` (eigener RustDesk-Server, Sitzungen als Ereignis `support_fernwartung`), Shop für Firmen einrichten nur mit Support-Freigabe), Support-Zugang (`abo.support_erlauben`, `support.m<Nr>`), Export. Doku `docs/plattform.md` |
| `webseite/` | Öffentliche Webseite (Start, Funktionen, Preise mit Rechner, FAQ, Kontakt/Demo, Recht-Platzhalter, sitemap) unter `/web/` bzw. auf `AUTIVO_WEBSEITE_HOSTS`; CSS `static/css/webseite.css`, Screenshots `static/webseite/` |
| `portal/` | Werkstattportal unter `/portal/`; `PortalTrennungMiddleware` sperrt Portal-Benutzer aus allem anderen aus |
| `sepa/` | Mandate (CORE/B2B, FRST/RCUR), Lastschriftläufe (zusammenfassbar je Kunde), Bankdatei pain.008.001.08, Vorabankündigung, Rücklastschrift, Bankarbeitstage, Überweisungen pain.001.001.09 (`ueberweisung.py`: Lieferanten + Erstattungen) |
| `flyer/` | Angebotsflyer mit Bild, Art.-Nr., Preis, KI-Werbetexten |
| `werkstatt/` | Reifenlager (`reifen.py`: einlagern/umlagern/auslagern, Platz nie doppelt per DB-Regel, Historie unveränderbar, QR-Etikett), Termine (`termine.py` Slots/Buchen mit Schreibsperre, `feiertage.py`, `links.py` signierte Kundenlinks, `views_oeffentlich.py` = einzige Seiten ohne Login, Liste in `kern/test_anmeldung.py:OEFFENTLICH`), Werkstattaufträge (`auftraege.py` inkl. Teile-Reservierung und Rechnung, Teile bei Terminbuchung + Sofortbestellung + Teilestatus `teile.py`, Tafel `views_werkstatt.py`, Hooks in `ereignisse.py`), Benachrichtigungen (`nachrichten.py`: Service über Kontaktkanal, Werbung nur mit Einwilligung, Versand nur per `nachrichten_senden`), Dashboard `heute.py`. Kundenreifen sind **kein** Lagerbestand. Rolle `Werkstatt` |

Apps (Anleitung `ANLEITUNG-APPS.md`): eine Codebasis, alle laden die Oberfläche vom Server. PWA (`kern/views_app.py`:
Manifest, `/sw.js` aus `static/js/sw.js` – erst Netz, Cache nur offline –, `/offline/`), PC-Programm Tauri 2 (`apps/src-tauri`,
Bondruck ohne Dialog `still_drucken`, Updater mit `latest.json` aus `/downloads/pc/`), Handy-Apps Capacitor 8 (`apps/android`,
`apps/ios`). Zentrale Einstellungen: `VERSION` + `apps/autivo.config.json`, übertragen von `apps/scripts/konfig.mjs`
(`npm run build:web|windows|android|ios` in `apps/`). Geräte-Funktionen nur über `static/js/app.js` (`window.AutivoApp`,
lädt in `base.html` vor `scanner.js`). Geräte-Token (`kern/geraete.py`, Modell `Geraet`, nur Hash) gilt nur unter `/api/app/`;
„Auf allen Geräten abmelden“ = `abmelden_ueberall`. Push nur über `kern.push.an_rollen` (FCM, nach Commit, im Thread).
Belegerfassung am Handy (< 700 px): Karten-Ansicht in `platz.js` (`handyAn`/`handyZeichnen`).

Barcode-Scan: `static/js/scanner.js` – Eingabefeld mit `data-scan="absenden"` (Suche) oder `"zaehlen"` (Ereignis `autivo:scan`) bekommt einen 📷-Knopf. Ohne BarcodeDetector (iPhone) wird `static/js/vendor/zxing.min.js` nachgeladen.

Ladeanzeige: Formular (oder Knopf) mit `data-warten="KI liest …"` sperrt beim Absenden die Knöpfe (`static/js/warten.js`).

Gemeinsame Templates: `templates/base.html` (Kopfleiste ohne Seitenleiste, Tabs/Schnellwechsel/Palette aus `apps`), `templates/formular.html`, `templates/teile/`.

Inline-Anlage (Seitenfenster): Link mit `data-inline` öffnet das Formular mit `?inline=1` (`basis` = `inline_basis.html`); die View
antwortet nach dem Speichern mit `kern.inline.fertig()` und braucht `@xframe_options_sameorigin`. Ergebnis: Ereignis `autivo:angelegt`.

Belegpositionen per Tastatur: nur noch in der Belegerfassung (`static/js/platz.js`; Alt+↑/↓ → `belege:platz_verschieben`).

Funktionstasten: `static/js/tasten.js` löst Elemente mit `data-taste="F3"` aus (seiteneigene im `<main>` vor globalen aus
`kern/context_processors.F_TASTEN`); F1/F5 bleiben dem Browser. Vorgangsleiste (offene Entwürfe) kommt aus dem Context-Processor.

Positionsherkunft: `Position.quelle` zeigt auf die Position im Vorgängerbeleg (Weiterführen, Rückstand, Sammelrechnung,
Anzahlungsabzug). Daran hängen „schon abgerechnet/geliefert“ und die Lagerregel: Rechnungspositionen aus Lieferscheinen buchen
kein Lager. Rückstand/Reservierung (`Position.status`) gibt es nur im Auftrag.

Zusatzpositionen (`Position.ist_pfand=True`, Art in `Position.zusatz`: Pfand, Umweltbeitrag, Altteilwert + Rückgabe Altteil) hängen
per `bezug` an der Artikelposition, folgen ihr (`pfand_mitziehen`) und buchen kein Lager; DSFinV-K „Pfand“ nur für echtes Pfand.

## Regeln, die nicht gebrochen werden dürfen

- **GoBD:** Abgeschlossene Belege, Positionen, Lagerbewegungen, Protokoll, TSE-Vorgänge und Tagesabschlüsse sind
  unveränderbar (Model-`save`/`delete` werfen Fehler). Korrekturen nur per Gutschrift/Storno/Gegenbuchung.
  Belegnummern erst beim Abschluss über `Nummernkreis.ziehe()` in einer Transaktion (lückenlos).
- **Kasse/TSE:** keine KI in Kasse, TSE oder Buchungen. TSE-Ausfall = Notfallbetrieb, nie Verkauf blockieren.
- **KI:** schlägt nur vor, ein Mensch bestätigt. Aufrufe nur über `kern/ki.py` (`extrahiere()` mit Pydantic-Schema,
  Modell `settings.KI_MODELL`, Standard `claude-opus-5-5`, serverseitiges Fallback), jeder Aufruf wird in `KiAufruf` protokolliert.
- **Rechte:** Views mit `@rolle(...)` aus `kern.rollen` schützen (Theke, Lager, Büro, Werkstatt, Fahrer, Chef, Steuerberater).
  Neue App? In `kern/menue.py` eintragen. Steuerberater = nur lesen; neue lesbare Seiten in `kern/steuerberater.py` freigeben.
  Portal-Benutzer erreichen nur `/portal/`. Test `kern/test_anmeldung.py` prüft, dass jede URL ohne Login gesperrt ist.
- **Geheimnisse** (API-Schlüssel, Passwörter) nie in Code, Chat oder Repo – nur `daten/geheim.env`. `daten/` ist nicht versioniert.
  Neue Benutzer immer über `kern.passwort.startpasswort_setzen` (Startpasswort nur einmal anzeigen, nie protokollieren/loggen).
- **Dateien:** Originale (Eingangsrechnungen) in `MEDIA_ROOT=daten/dateien`; `/dateien/` liefert nur `artikelbilder/` und `flyer/` aus.
- Geldbeträge immer `Decimal`, Rundung über `belege.models.runden` (kaufmännisch); Anzeige mit Filter `euro`/`zahl`/`prozent` (`kern/templatetags/autivo.py`).
  Preise: gespeichert nur EK netto, VK netto, MwSt; Brutto/Netto/Kennzahlen nur aus `artikel/kalkulation.py`; 19 % nur als `artikel.models.REGELSTEUERSATZ`.
- **Kundenansicht:** EK, Rohertrag, Marge, Aufschlag, Margen-Warnungen und interne Notizen nur innerhalb
  `{% intern %}…{% endintern %}` ausgeben (serverseitig weggelassen); in Formularen die Felder bei
  `kundenansicht_aktiv(user)` entfernen. Druck/PDF/E-Rechnung/Portal enthalten interne Zahlen nie.
- Externe Formate (XRechnung, DSFinV-K, DATEV EXTF 700/21/13, pain.008) haben Tests; bei Änderungen Tests anpassen, nicht abschwächen.

- **Mandanten:** Firmendaten nie über Firmengrenzen lesen; Code außerhalb einer Anfrage mit `plattform.mandant.aktiv(m)`.
  Neue App/Seite einem Baustein in `plattform/module.py` zuordnen; neue öffentliche Seiten in `IMMER_FREI` bzw. `OEFFENTLICH`.
  Zahlungsschlüssel nur in `geheim.env`; live erst mit `AUTIVO_ZAHLUNG_LIVE=1`.

## Arbeitsweise

- Neue Zeitplan-Befehle erben von `kern.dienste.ProtokollBefehl` und kommen in `DIENSTE`.
- Nach jeder Änderung `manage.py test` ausführen; neue Funktionen bekommen Tests (externe Dienste per Mock, z. B. `kasse/test_fiskaly.py`, `kern/test_ki.py`).
- Oberfläche muss auf Desktop und Handy funktionieren (Breakpoint 860 px in `autivo.css`).
- `LIESMICH.md` (für den Betreiber) bei größeren Änderungen mitpflegen.
