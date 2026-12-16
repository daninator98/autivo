# Autivo – Warenwirtschaft & Kasse für den Kfz-Teilehandel

Stand: Etappe 1 (Grundsystem) aus dem Gesamtkonzept.

## Als PC-Programm oder Handy-App 📱💻

Autivo gibt es zusätzlich als Windows-Programm (mit Bondruck ohne Dialog und automatischen Updates) und als App für
Android/iPhone (Kamera-Scanner, Push, Fingerabdruck). Alles läuft über denselben Server – siehe **`ANLEITUNG-APPS.md`**.
Im Browser lässt sich Autivo außerdem „installieren“ (Symbol in der Adressleiste bzw. „Zum Startbildschirm“).
Unter **Meine Geräte** (Menü) sieht jeder, wo er angemeldet ist, und kann sich überall abmelden.

## Autivo als Mietsoftware (mehrere Firmen) 🏢

Autivo kann an andere Betriebe vermietet werden: eigene Datenbank je Firma, Module mit Preisen, Webseite mit Preisrechner,
Registrierung mit 30 Tagen Test, Abo und Betreiber-Bereich `/betreiber/`. ATW-Handel ist Firma Nr. 1 und läuft unverändert.
Alles Weitere (Preise, Zahlung, Firma von Hand anlegen, Sicherung) steht in **`docs/plattform.md`**.

## Starten

Doppelklick auf **`start.bat`** – oder in PowerShell im Projektordner:

```powershell
.\.venv\Scripts\python.exe manage.py runserver
```

Dann im Browser öffnen: <http://127.0.0.1:8000>

Demo-Zugänge (chef, theke, lager, buero) stehen in `daten/demo-zugaenge.txt`.
**Vor dem Echtbetrieb:** Demo-Benutzer löschen, echte Benutzer unter „Benutzer & Rechte“ anlegen.

## Wünsche aus dem Praxistest

| Wunsch | Umsetzung |
| --- | --- |
| Bedienfreundlich, bunte App-Icons | Keine Seitenleiste: Kopfleiste mit Tabs/Schnellwechsel/Suche, anpassbare Startseite mit App-Icons (kundensicher), Firmen-Design; jeder sieht nur seine Apps (zentral in `kern/menue.py`) |
| Schnelle, sichere Teilesuche mit KI | Schnellsuche oben auf jeder Seite: Teile (Alltagswörter, Herstellernr. ohne Trennzeichen), Kennzeichen, Kunden, Belege – nur im Rahmen der eigenen Rechte. „🤖 KI-Suche“ übersetzt ganze Sätze in Fachbegriffe |
| TecDoc: Kernmarke zuerst, nicht alles laden | Ergebnisse erst als Marken mit Trefferzahl, Kernmarken (Firmendaten) vorne; Teile werden erst für die gewählte Marke geladen. Der TecDoc-Adapter (Etappe 3) liefert dieselbe Struktur |
| Steuerberaterzugang | Rolle „Steuerberater“: nur lesen – Belege, Offene Posten, Kassenbuch/Z-Bons/DSFinV-K, Eingangsrechnungen, DATEV-Export, Protokoll. Absenden ist technisch gesperrt (außer DATEV-Download) |
| SEPA-Einzug | Mandate beim Kunden (inkl. Formular zum Unterschreiben), Vorabankündigung auf der Rechnung, Lastschriftlauf → Bankdatei pain.008.001.08, Buchung der Einzüge, Rücklastschriften |
| Angebotsflyer mit Bild, Art.-Nr., Preis | „Angebotsflyer“: Artikel wählen, Aktionspreis (Vorschlag −10 %, ,99), Bild aus Artikel oder Lieferanten-Preisliste (Spalte `bild_url`), KI-Werbetexte, A4 drucken/PDF |

Steuerberater-Zugang anlegen: „Benutzer & Rechte“ → „＋ Benutzer anlegen“ → nur die Rolle **Steuerberater** ankreuzen.
SEPA vorher einrichten: Gläubiger-ID (Bundesbank) und IBAN in den Firmendaten; Lastschriftverfahren bei der Hausbank freischalten.

## Anmeldung & Zugänge

- Alle Seiten sind nur nach Anmeldung erreichbar (automatisch getestet für jede Adresse).
- Nach 5 Fehlversuchen wird der Benutzername gesperrt – Standard 15 Minuten, einstellbar unter „Benutzer & Rechte“
  (20 Fehlversuche: auch die IP-Adresse).
- Sitzung endet nach 12 Stunden; Abmelden oben links bzw. im Handy-Menü.
- Feste Zugänge anlegen: `manage.py zugaenge_anlegen` (zwei feste Admin-Zugänge).
  Neue Passwörter vergeben: `manage.py zugaenge_anlegen --neues-passwort`. Passwörter werden nur einmal angezeigt.
- Passwörter werden als Argon2-Hash gespeichert (ältere Hashes werden beim nächsten Anmelden automatisch umgestellt).
  Regeln für jedes neue Passwort: mindestens 10 Zeichen, nicht der eigene Benutzer-, Vor- oder Nachname, keine einfachen
  Wörter wie „Passwort123“ oder „Autivo2026“, nicht nur Ziffern.
- Eigenes Passwort ändern: Link „Passwort ändern“ unten im Menü.

### Neue Benutzer: Startpasswort und Pflicht zur Änderung

1. **„Benutzer & Rechte“** (Menü Verwaltung, nur Chef) → **„＋ Benutzer anlegen“**: Benutzername, Name, E-Mail, Rollen.
   Das Feld „Startpasswort“ leer lassen – Autivo erzeugt dann 12 gut lesbare Zeichen (z. B. `Kp7-mXq-3Rt-a9W`).
2. Das Startpasswort erscheint **genau einmal** (Knopf „📋 Kopieren“). Optional per Häkchen „Zugangsdaten per E-Mail
   senden“ – das geht nur, wenn ein Mailserver (SMTP) eingerichtet ist; sonst zeigt Autivo einen Hinweis.
3. Das Startpasswort gilt **7 Tage** (einstellbar unter „Benutzer & Rechte“ → Einstellungen). Danach ist es abgelaufen
   und der Chef muss es neu erzeugen.
4. Bei der ersten Anmeldung landet die Person zwingend auf **„Eigenes Passwort festlegen“**. Bis dahin sind alle anderen
   Seiten und Daten-Abrufe gesperrt (vom Server, nicht nur in der Oberfläche) – erlaubt sind nur Passwort festlegen und
   Abmelden. Die Seite zeigt beim Tippen die Stärke und die Regeln an, das 👁 blendet die Eingabe ein/aus.
5. Nach dem Speichern: Startpasswort ungültig, alle anderen Sitzungen dieses Benutzers abgemeldet, Meldung „Passwort
   erfolgreich geändert“ (mit Mailserver zusätzlich eine Bestätigungs-E-Mail).

- **Status** in der Liste: „Startpasswort offen“, „Startpasswort abgelaufen“ oder „aktiv“.
- **Passwort vergessen:** Benutzer öffnen → **„Passwort zurücksetzen“** → neues Startpasswort, Ablauf wie oben. Das
  Passwort eines Administrators setzt nur ein Administrator zurück, das eigene ändert man über „Passwort ändern“.
- **Protokoll** je Benutzer: angelegt (von wem), erstmals angemeldet, Passwort geändert, zurückgesetzt (von wem).
  Das Startpasswort selbst steht nirgends – weder im Protokoll noch in Logs.
- Bestehende Benutzer werden zu nichts gezwungen, solange ihr Passwort nicht zurückgesetzt wird.
- Rollen nachträglich ändern oder Zugänge sperren: Benutzer öffnen → „Rollen & Sperre bearbeiten“ (Administrator).
- Werkstattportal-Zugänge (Kunde → Werkstattportal) bekommen dasselbe Startpasswort-Verfahren.

## Betrieb auf dem Server (1blu-VPS)

Autivo läuft dauerhaft auf einem eigenen Server (1blu VPS Eco, Ubuntu 24.04) – der PC muss dafür nicht an sein.

- **Adresse:** **https://app.autivode.online** – auch `autivode.online` und `www.autivode.online` leiten dorthin weiter
  (DNS bei 1blu: A-Einträge `app`, `www` und `@` → `<server-ip>`; `mail`, MX und TXT bleiben bei 1blu für die E-Mails). Die alte Adresse
  https://195-90-220-213.sslip.io funktioniert vorerst weiter, damit bereits installierte Apps nicht abreißen; neue
  App-Builds nutzen die Domain (`apps/autivo.config.json`). Zertifikate für beide verlängert certbot selbst.
- **Technik:** PostgreSQL, waitress (Dienst `autivo`), nginx mit Let's-Encrypt-Zertifikat (verlängert sich selbst),
  Firewall (nur SSH/HTTP/HTTPS), automatische Sicherheitsupdates. Code liegt in `/opt/autivo/app`, Schlüssel und
  Einstellungen in `/opt/autivo/app/daten/` (wie lokal).
- **Anmelden am Server:** nur per SSH-Schlüssel (Passwort-Login ist abgeschaltet):
  `ssh -i ~/.ssh/autivo_server root@<server-ip>`. Notfall ohne Schlüssel: VNC-Konsole im 1blu-Kundenbereich.
- **Zugänge:** Der Server hat eine eigene Datenbank und eigene Passwörter (`daten/server-zugaenge.txt` auf dem PC).
- **Neue Version einspielen:** Änderungen nach GitHub pushen, dann auf dem Server
  `bash /opt/autivo/app/server/aktualisieren.sh` (sichert vorher, holt `main` per Deploy-Key, migriert, startet neu, prüft).
- **Sicherung:** täglich 03:15 auf dem Server (`/opt/autivo/backups`, 14 Tage). Der PC holt sie täglich 07:30
  (Aufgabenplanung „Autivo Sicherung holen“, holt verpasste Läufe nach) nach `Dokumente\Autivo-Backups\sicherungen`
  (30 Tage), Protokoll `backup_holen.log`. Die Sicherungen enthalten auch `daten/geheim.env` – Ordner nicht weitergeben.
- **Wiederherstellen:** `cat autivo_<datum>.dump | sudo -u postgres pg_restore --clean -d autivo` und
  `tar -xzf daten_<datum>.tar.gz -C /opt/autivo/app`, danach `systemctl restart autivo`.
- **Neu einrichten** (z. B. anderer Server): Code nach `/opt/autivo/app`, dann
  `bash server/einrichten.sh <domain>` und `certbot --nginx -d <domain>`.

## Online teilen vom PC (Test/Vorführung)

1. Einmalig Cloudflare-Tunnel installieren (PowerShell): `winget install --id Cloudflare.cloudflared`
2. Doppelklick auf **`teilen.bat`** (startet Autivo im sicheren Modus auf Port 8080).
3. Zweites PowerShell-Fenster: `cloudflared tunnel --url http://localhost:8080`
4. Den angezeigten Link `https://….trycloudflare.com` weitergeben. Er gilt, solange beide Fenster offen sind
   und der PC läuft; bei jedem Start gibt es einen neuen Link.

### Feste Adresse (eigene Domain)

Einmalig: Cloudflare-Konto, Domain bei Cloudflare, dann `cloudflared tunnel login`, `cloudflared tunnel create autivo`,
`cloudflared tunnel route dns autivo <adresse>`; Konfiguration in `daten\cloudflared.yml`, Adresse als
`AUTIVO_DOMAIN=<adresse>` in `daten\einstellungen.env`. Danach startet **`online.bat`** App und Tunnel zusammen.

Nur mit Testdaten nutzen. Für den Dauerbetrieb gibt es den Server (siehe „Betrieb auf dem Server“).

## Erstinstallation auf einem neuen Rechner

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py einrichten
.\.venv\Scripts\python.exe manage.py createsuperuser
```

Optional Demodaten: `manage.py beispieldaten` (klein) oder `manage.py demo_anlegen` (groß, siehe „Demo-Daten“).

## Was Etappe 1 kann

| Bereich | Funktionen |
| --- | --- |
| Artikel | Stammdaten, Preise, Steuersatz, Altteilpfand, Mindestbestand, Suche (Nr., EAN, Hersteller), CSV-Import |
| Lager | Bestand je Lagerplatz, Bewegungsjournal (unveränderbar), Buchungen, Inventur, Nachbestell-Liste |
| Kunden | Werkstatt/Privat/Firma, Rabatt, Zahlungsziel, **Standard-Zahlungsart** (Bar, Karte, Rechnung, Sammelrechnung, SEPA-Lastschrift, Vorkasse – im Beleg änderbar), Fahrzeuge mit Motor-/Getriebecode, km-Stand und HU-Termin, Belegübersicht, offene Posten je Kunde |
| Theke & Verkauf | **Aktion je Position:** Verkauf, *Reservieren* (Ware zurückgelegt, „frei“ sinkt), *Rückstand* (wird nachgeliefert – Menü ⏳ Rückstände zeigt, wann es „lieferbar“ ist) oder *Nein-Verkauf* mit Grund (Auswertung 🚫 Nein-Verkäufe, Büro). **Kommission** je Position. **Laufkunde** ohne Kundennummer. **Kreditlimit** am Kunden: Abschluss gesperrt, Büro/Chef kann freigeben. **Skonto** (z. B. 2 % in 10 Tagen) wird auf die Rechnung gedruckt. **Rabatt ausweisen** an/aus je Kunde. **Liefer- und Rechnungsadressen** je Kunde. **Textbausteine** (Verwaltung → 📝) per Klick in die Bemerkung. Druck auch als **Proforma** und **Packschein** (mit Lagerplatz, ohne Preise). **Versandkosten** nach Gewicht (Staffel in den Firmendaten). **Anzahlung** am abgeschlossenen Auftrag – die Schlussrechnung zieht sie ab. **Rücknahmegebühr** in der Gutschrift |
| Sammelrechnung | Finanzen → 🧾 Sammelrechnung: offene Lieferscheine je Kunde ankreuzen → eine Rechnung. Kunden mit Intervall (Woche/Monat) bekommen jeden Morgen automatisch einen Rechnungsentwurf; abgeschlossen wird von Hand. Ein Lieferschein kann nie doppelt abgerechnet werden |
| Schneller arbeiten | Oben die Leiste **Offen:** springt zwischen begonnenen Belegen. Tasten: **F2** neuer Auftrag, **F3** Teilesuche (im Beleg: Artikelfeld), **F4** Teil per Foto, **F6** Kasse, **F7** Kunden, **F8** Einkauf, **F9** Belege (Übersicht links unter „⌨ Tastenkürzel“) |
| Schnell anlegen | Im Beleg neben Kunde, Fahrzeug und Artikel: **＋ Neu** öffnet rechts ein Seitenfenster (am Handy Vollbild). Nach dem Speichern ist der neue Eintrag sofort im Beleg ausgewählt bzw. der Artikel hinzugefügt – der Beleg bleibt offen. Fahrzeuge des Kunden erscheinen im Belegkopf zum Antippen und stehen auf Auftrag/Rechnung; beim Kunden startet „＋ Auftrag“ direkt mit dem Fahrzeug |
| Belege | Angebot → Auftrag → Lieferschein → Rechnung → Gutschrift, Scanner-Eingabe, automatisches Pfand, Druck/PDF |
| GoBD | Lückenlose Nummern erst beim Abschluss, abgeschlossene Belege unveränderbar, Änderungsprotokoll |
| Offene Posten | Zahlungen/Teilzahlungen, Gutschriften verrechnet, Zahlungserinnerung und Mahnstufen |
| Rollen | Theke, Lager, Büro, Chef |

## Regeln, die das Programm erzwingt

- Belegnummern werden erst beim **Abschließen** gezogen → keine Lücken durch gelöschte Entwürfe.
- Abgeschlossene Belege und Lagerbuchungen lassen sich **nicht ändern oder löschen**. Korrektur nur per Gutschrift bzw. Gegenbuchung.
- Lagerabgang beim Lieferschein, sonst bei der Rechnung (nie doppelt). Gutschrift bucht Ware zurück (abwählbar).
- Rechnungen über 250 € brutto brauchen einen Kunden mit Anschrift.

## Datensicherung

```powershell
.\.venv\Scripts\python.exe manage.py backup
```

Legt eine Kopie in `daten/backups` ab (die letzten 30 bleiben). Über die Windows-Aufgabenplanung täglich ausführen
und den Ordner zusätzlich **außer Haus** sichern (USB-Platte, Cloud).

## Technik

- Python 3.10+ / Django 5.2, Entwicklung mit SQLite (`daten/autivo.sqlite3`)
- Echtbetrieb mit PostgreSQL: Umgebungsvariablen `AUTIVO_DB_NAME`, `AUTIVO_DB_USER`, `AUTIVO_DB_PASSWORD`,
  `AUTIVO_DB_HOST` setzen, zusätzlich `AUTIVO_SECRET_KEY` und `AUTIVO_DEBUG=0`
- Tests: `manage.py test`

## Etappe 2: Kasse mit TSE

| Bereich | Funktionen |
| --- | --- |
| Kasse | Scannen (Artikelnr., EAN, Herstellernr.) oder Suchen, Menge +/−, Pfand automatisch, Bar mit Rückgeld oder Karte |
| TSE | Transaktion startet beim ersten Artikel, Signatur beim Bezahlen; Simulation oder fiskaly Cloud-TSE |
| Bon | 80-mm-Bon mit allen Pflichtangaben (KassenSichV) und QR-Code, Druck über den Browser |
| Sonderfälle | Belegabbruch (TSE-protokolliert), Storno-Bon (nur Büro/Chef), Trainingsmodus, Notfallbetrieb bei TSE-Ausfall |
| Kassenbuch | Einlagen/Entnahmen (TSE-signiert), Soll-Bestand, Tagesabschluss mit Zählprotokoll und Z-Bon |
| Finanzamt | DSFinV-K-Export je Z-Bon oder Zeitraum (Vorabversion), Übersicht der Daten für die ELSTER-Meldung |

### Von der Simulation zur echten TSE (fiskaly)

1. Bei fiskaly einen API-Schlüssel für die **Testumgebung** erzeugen (beginnt mit `test_`).
2. Datei `daten/geheim.env` anlegen (Vorlage: `geheim.env.beispiel`) und Schlüssel + Geheimnis eintragen.
   Diese Datei gehört nur auf den Kassenrechner – nie per Mail, Chat oder in die Versionsverwaltung.
3. Einrichten: `.\.venv\Scripts\python.exe manage.py fiskaly_einrichten`
   Legt bei fiskaly die TSE (TSS) an, setzt die Admin-PIN, meldet die Kasse als Client an und macht eine
   Trainingsbuchung als Test. Erst wenn die klappt, wird die Kasse auf fiskaly umgestellt.
   **Admin-PUK und -PIN werden nur einmal angezeigt** – sofort im Passwortmanager sichern.
4. Programm neu starten (damit es die Zugangsdaten liest), Testverkäufe machen, Bon prüfen.
5. Später prüfen: `manage.py fiskaly_einrichten --nur-test`
6. Für den Echtbetrieb: Live-Schlüssel von fiskaly, neue Datenbank/Kasse oder `--neu`, ELSTER-Meldung.

Ist fiskaly nicht erreichbar, arbeitet die Kasse im Notfallbetrieb und vermerkt „TSE ausgefallen“ auf dem Bon.

## Etappe 4: Großhändler

| Bereich | Funktionen |
| --- | --- |
| Lieferanten-Register | Anbindungsart (TecCom, API, Webshop, E-Mail, manuell), Status, Kundennummer, Lieferzeit, Mindestbestellwert, Priorität |
| Preislisten | CSV, Excel (.xlsx) oder Datanorm 4 je Lieferant, automatische Zuordnung über EAN bzw. Hersteller + Herstellernummer (Schreibweise egal); optionale Spalte `vergleichsnummern` (oder `oe_nummern`) mit OE-/Fremdnummern. Abweichende Spaltennamen einmal im **Importprofil** zuordnen; Listenpreis-Dateien: Rabatt % am Lieferanten |
| Teileanfrage | Eigener Bestand und alle Lieferanten nebeneinander, „günstigste“ und „schnellste“ markiert, mit einem Klick bestellen |
| Bestellungen | Entwurf je Lieferant, Versand per E-Mail mit CSV, Bestellformular zum Drucken, CSV-Download |
| Bestellvorschlag | Aus Mindestbestand minus bereits bestellter Menge, mit bestem Angebot |
| Kundenaufträge | „Fehlende Teile bestellen“ im Auftrag; beim Wareneingang erscheint der Kunde unter „Kunden benachrichtigen“ |
| Wareneingang | „✓ Komplett wie bestellt“ oder mit abweichenden Mengen, Lagerbuchung, EK-Übernahme, Lieferschein-Nr.; Lieferschein-Datei einlesen (siehe unten) |

- Großhändler-Liste aus dem Konzept übernehmen: `manage.py lieferanten_vorlage` (inaktiv, zum Ausfüllen)
- **E-Mails:** Ohne Mailserver landen Bestellungen nur als Datei in `daten/mails`. Für echten Versand setzen:
  `AUTIVO_SMTP_HOST`, `AUTIVO_SMTP_PORT`, `AUTIVO_SMTP_USER`, `AUTIVO_SMTP_PASSWORD`, `AUTIVO_MAIL_ABSENDER`
- TecCom / Händler-APIs: Platzhalter vorhanden. Solange der Status nicht „Live“ ist, wird automatisch per E-Mail
  (oder manuell) bestellt. Die echten Anbindungen folgen, sobald Zugänge und Dokumentation da sind.

## Einkauf & Lager (Etappe E3)

- **Hauptlieferant:** am Artikel oder am Lieferanten für Marken („ATE, Bosch“). Teileanfrage und Bestellvorschlag
  nehmen ihn zuerst, solange er liefern kann; sonst den günstigsten.
- **Marken vereinheitlichen:** Artikel → 🏭 Marken. Schreibweisen zusammenführen („BOSCH“, „Robert Bosch GmbH“ → Bosch);
  neue Artikel und Preislisten werden danach automatisch richtig geschrieben.
- **Bestellvorschläge parken:** Im Bestellvorschlag Zeilen markieren → „Markierte parken“ (mit Namen, z. B. „Monatsende“).
  Später mit einem Klick in die Bestellentwürfe legen.
- **Lieferschein einlesen:** Einkauf → Wareneingänge → Lieferant + Datei (CSV, Excel, PDF oder Foto; PDF/Foto liest die
  KI). Autivo ordnet die Zeilen den offenen Bestellungen zu (passende Bestellnummer zuerst, sonst älteste Bestellung)
  und zeigt sie zur Kontrolle: **„✓ Alles wie Lieferschein buchen“** oder Mengen ändern. Nicht Bestelltes und
  Überlieferungen werden angezeigt, aber nicht gebucht.
- **Wareneingangsliste:** gleiche Seite, nach Zeitraum und Lieferant, mit Wert und CSV-Export.
- **Rückstände:** alle bestellten, noch nicht gelieferten Positionen mit Alter; länger als die übliche Lieferzeit = ⚠.
  „Drucken“ ergibt eine Liste zum Nachhaken beim Lieferanten.
- **Streckengeschäft:** Im Auftrag „Fehlende Teile bestellen“ → Häkchen „Streckengeschäft“. Die Bestellung geht mit der
  Kundenanschrift raus; ist die Ware beim Kunden, „✓ Zustellung beim Kunden bestätigt“. Die Ware geht rechnerisch durch
  das Lager durch (Zugang bei Bestätigung, Abgang mit Lieferschein/Rechnung des Kunden).
- **Reklamationen:** Einkauf → Reklamationen → „+ Reklamation erfassen“ (Artikel scannen, Kundenbeleg, Foto). Jede
  Reklamation hat eine Nummer (RK…), eine Zeitleiste (unveränderbar) und Fotos (nur für angemeldete Mitarbeiter).
  „↩ Retoure an Lieferant“ legt die Rücksendung an; die Kunden-Gutschrift wird im Kundenbeleg erzeugt und ihre
  Nummer beim Status eingetragen.
- **Lieferanten-Retouren:** Einkauf → Retouren. Artikel scannen, „Versenden“ vergibt die Nummer (RT…), bucht die Ware
  aus dem Lager (abschaltbar) und druckt den Retourenschein. Antwort des Lieferanten: „Gutgeschrieben“ (Betrag) oder
  „Abgelehnt“ (Ware wahlweise wieder einbuchen). Verknüpfte Reklamationen bekommen den Status automatisch.

## Auswertungen (Etappe E4)

Menü **Finanzen → 📊 Auswertungen**. Jede Liste gibt es als **CSV** (für Excel) und zum **Drucken / als PDF**.

- **Lagerwert** zu jedem Stichtag: Bestand laut Lagerbuchungen × Einkaufspreis an diesem Tag (aus der Preis-Historie),
  je Warengruppe. Negative Bestände werden mit 0 bewertet und markiert. Auch der Steuerberater-Zugang darf diese Seite sehen.
- **Lageranalyse:** Absatz, Umschlag, Reichweite und ABC-Klasse (A = die Teile mit 80 % des Wareneinsatzes).
  **Ladenhüter** 🐢 = Bestand, aber seit 180 Tagen (einstellbar) weder verkauft noch neu eingegangen.
- **Inventur-Zählliste** je Lagerplatz und Warengruppe, wahlweise „blind“ ohne Sollbestand.
- **Umsatz verdichtet** nach Kunde, Kundengruppe, Vertreter, Warengruppe, Marke, Artikel, Monat oder Belegart –
  Umsatz, Anteil, Rohertrag, Marge, Menge.
- **Einkaufskonditionen** je Lieferant: Einkaufsvolumen, Ø Lieferzeit und Pünktlichkeit, offene Positionen,
  Retourenquote und Preisposition (bei wie vielen gemeinsamen Artikeln der Lieferant am günstigsten ist).
- **Vertreter & Provision:** Vertreter anlegen (Provision % auf Umsatz oder Rohertrag), in den Kundendaten zuordnen.
  Die Abrechnung zählt den Umsatz der Kunden, die dem Vertreter heute zugeordnet sind.
- **Jahresbonus:** Staffeln je Kundengruppe oder Kunde (z. B. ab 10.000 € → 2 %, ab 25.000 € → 3 %). Autivo rechnet
  den Jahresumsatz und legt die Bonus-Gutschrift als **Entwurf** an (nach Steuersätzen aufgeteilt) – prüfen und
  abschließen. Ein Bonus wird je Kunde und Jahr nur einmal angelegt. **Bitte einmal mit dem Steuerberater abstimmen.**
- **Kundenliste** (nach Gruppe, Vertreter, Typ) und **Preisliste für Kunden** (mit den Preisen und Rabatten des
  Kunden, ohne interne Zahlen) – auch für die Theke.
- **Nein-Verkäufe** zeigen jetzt den entgangenen Umsatz und lassen sich als CSV exportieren.

In der Kundenansicht (Auge 👁) sind alle Auswertungen mit EK/Rohertrag ausgeblendet.

## System & Betrieb (Etappe E5)

- **Hintergrunddienste** (Verwaltung → ⚙️): zeigt je Zeitplan-Aufgabe (Nachrichten senden, Saison-Erinnerungen,
  geplante Preise, Sammelrechnungen, Datensicherung) den letzten Lauf, Fehler und „überfällig“. Die sicheren Dienste lassen
  sich mit **▶ Jetzt ausführen** sofort starten. Läuft etwas nicht, erscheint auf der Startseite ein roter Hinweis (Büro/Chef).
- **PDF & E-Mail:** Belege gibt es als **PDF** und **✉ Per E-Mail** (Empfänger, Text, Blindkopie). Rechnungen und Gutschriften
  mit vollständigen Pflichtangaben werden automatisch zum **ZUGFeRD-PDF** (PDF/A-3 mit eingebetteter E-Rechnung, Profil
  EN 16931) – der Kunde kann sie direkt in seine Buchhaltung einlesen. Auf Wunsch zusätzlich die XRechnung (XML) anhängen.
  Jeder Versand wird am Beleg vermerkt. Ohne Mailserver-Einstellungen (`AUTIVO_SMTP_*`) landen die Mails in `daten/mails`.
  Die PDF-Erzeugung läuft auf dem Server (WeasyPrint); auf dem Windows-PC fehlt sie – dort bleibt „Drucken / als PDF speichern“.
- **Druckvorlage** (Firmendaten): **Logo**, **Akzentfarbe**, **Schlusstext** unter den Belegen, **Zusatz in der Fußzeile**
  (z. B. Handelsregister) und der **Text für Beleg-E-Mails** mit Platzhaltern.
- **Kassenbon:** je Kasse **80 mm oder 58 mm** und eigener Text unten; das Logo erscheint graustufig. Damit der Bon **ohne
  Druckdialog** rausgeht: Chrome mit `--kiosk-printing` starten (Verknüpfung) und den Bondrucker als Standarddrucker wählen.
- **🎁 Gutscheine (Mehrzweck-Gutschein):** an der Kasse „Gutschein verkaufen“ → Wert eingeben → bezahlen → Gutschein mit
  QR-Code drucken. Verkauf **ohne MwSt.** (die MwSt. fällt erst bei der Einlösung auf die gekaufte Ware an). Einlösen: QR
  ins Scanfeld scannen oder Code eingeben – der Betrag wird angerechnet, ein **Restwert bleibt** auf dem Gutschein. Gültig
  3 Jahre zum Jahresende, im Büro sperrbar (Verlust). Z-Bon, DSFinV-K und DATEV führen Gutscheine getrennt
  (DATEV-Konto „gutschein“, Standard SKR03 1700 / SKR04 3500). **Vor dem ersten echten Gutschein mit dem Steuerberater abstimmen.**
- **🏷️ Preisprüfer** (`/preis/`): Kiosk-Seite für Kunden – Barcode scannen, Bild, Endpreis und „vorrätig“ erscheinen groß,
  nach 20 Sekunden zurück. Auf einem Tablet mit eigenem Theke-Zugang im Vollbild/Kiosk-Modus öffnen.
- **📞 Wer ruft an?** (`/kunden/anrufer/?nummer=…`): findet den Kunden zur Telefonnummer (jede Schreibweise, auch +49/0049)
  mit letzten Belegen und Fahrzeugen. `&direkt=1` springt sofort in den Kunden, `&format=json` liefert die Treffer für eine
  Telefonanlage. Vorbereitung für die Anbindung (Fritzbox/Sipgate) – die Telefonanlage selbst ist noch nicht verbunden.
- **🗺️ Touren & Lieferung:** Touren anlegen (Wochentage, Abfahrt, Fahrer), im Kunden die **Liefertour** eintragen. Die Planung
  schlägt je Tag die abgeschlossenen Lieferscheine/Rechnungen der Tour-Kunden vor (14 Tage), weitere per Belegnummer.
  **📋 Kommissionierliste** je Fahrt: Sammelliste nach Lagerplatz und je Kiste/Kunde zum Abhaken.
  **📦 Belege scannen** je Fahrt (Büro: Fahrt-Seite, Fahrer: in der Fahrer-App vor „Tour starten“): QR-Code der Lieferscheine
  scannen – die Liste zeigt ✅/⬜, ein Beleg einer anderen Tour wird sofort gemeldet. Mit „Alle Lieferbelege vor der Abfahrt
  scannen“ (Fahrer & Fahrten → Einstellungen) startet die Fahrt erst, wenn alles gescannt ist.
- **📱 Fahrer-App** (`/touren/fahrer/`, Rolle **Fahrer**): Stopps der Reihe nach, Navigation, Anrufen, Ware; beim Kunden
  **Unterschrift auf dem Handy** und/oder **Foto**, „nicht angetroffen“ oder „Annahme verweigert“. Der Nachweis steht an der
  Fahrt und am Beleg. Nicht zugestellte Belege tauchen wieder in der Planung auf. Tipp: im Handy-Browser „Zum Startbildschirm“.

## Kisten (Kommissionieren) 🧺

**Kisten einrichten:** App „Kisten“ → Nummernbereich anlegen (z. B. K, 1 bis 100, Farbe/Bereich) → „Etiketten drucken“
(A4, 3×8, mit QR-Code) → auf die Kisten kleben.

**Packen:** Im Auftrag/Lieferschein „+ Kiste & packen“ (nimmt die nächste freie Kiste) oder Kistennummer scannen. Dann jeden
Artikel scannen: grün = richtig, rot = falscher Artikel oder zu viel. Oben steht „x von y“. Mehrere Kisten je Auftrag gehen.
Hinweis für das Lager im Feld „Kommissionier-Hinweis“ (Belegdetails) – er steht auf Packschein, Lieferschein und Rechnung.

**Wareneingang** zeigt bei bestellter Kundenware „→ Kiste K-047“. **Touren:** in der Fahrt „Kisten zuordnen“, vor der Abfahrt
Kisten scannen, die Fahrer-App zeigt Kisten je Stopp; beim Zustellen gehen sie auf „beim Kunden“. Leere Kisten nimmt der Fahrer
unter „↩ Leergut“ zurück (Scan), danach im Lager „frei“ setzen. Werkstatt: im Werkstattauftrag „+ Kiste“.

## Bestpreis-Vergleich (F6) ⚖

In der Belegerfassung auf einer Artikelzeile **F6** (oder „⚖ Bestpreis / Verfügbarkeit“): alle Lieferanten mit EK, Bestand,
Lieferzeit, Versand/Mindestbestellwert und Marge – sortierbar nach günstigster, schnellster, bester. Pfeiltasten + Enter
übernimmt den EK (VK bleibt oder wird neu kalkuliert); „Bestellen“ legt die Menge direkt in die Bestellung beim Lieferanten.
Lieferant und EK stehen danach an der Position. In der Kundenansicht ist das alles ausgeblendet.

**Lieferanten-Preislisten importieren:** Einkauf → Lieferant → „Preisliste importieren“ (CSV, Excel oder DATANORM). Spalten
werden erkannt (Art.-Nr., Hersteller-Nr., EAN, EK, Bestand, Lieferzeit, gültig bis). Artikel werden über Hersteller-Nr./EAN
zusammengeführt. Versandkosten und „versandfrei ab“ am Lieferanten pflegen.

**Online-Abfrage & Vorrang:** am Lieferanten „🔐 Online-Abfrage & Vorrang“: Zugangsdaten (verschlüsselt gespeichert, Schlüssel
`AUTIVO_TRESOR_SCHLUESSEL` in `daten/geheim.env`), „Testen“, Vorrang je Hersteller oder Kunde. Firmendaten: „Bestpreis
automatisch“ (günstigsten Lieferanten setzen, wenn kein Bestand) und „nur Lieferanten mit Bestand“.

## Autivo Shop (eigener Online-Shop, Add-on) 🛒

**Webshop einrichten:** App „Shop“ →
1. „Allgemein“: Name, Banner, Öffnungszeiten, Anfahrt, Versand/Abholung, Bestand als Ampel oder Zahl.
2. „Rechtliches“: Impressum, AGB, Widerruf, Datenschutz, Versand & Zahlung (Pflicht – Texte vom Anwalt/Rechtstexte-Dienst).
3. „Zahlung“: Vorkasse, Zahlung bei Abholung, Online (Stripe/Mollie, bis zur Freischaltung Testmodus), Rechnung (nur Kunden mit
   Haken „Shop: Kauf auf Rechnung“), Lastschrift (nur mit SEPA-Mandat).
4. „👁 Vorschau öffnen“ – nur für Mitarbeiter, nicht in Suchmaschinen.
5. „Domain“ (siehe unten), dann „Shop online schalten“.

Artikel erscheinen automatisch (aktiv, mit Preis); beim Artikel „Im Shop sichtbar“ abwählen zum Ausblenden. Geschäftskunden
melden sich mit ihrem Portalzugang an und sehen ihre Preise. Jede Bestellung wird ein **Auftrag mit Quelle „Shop“** (reserviert,
fehlende Ware wird nachbestellt, Kiste wird zugeordnet). Unter „Bestellungen“ Status setzen – „versendet“/„abholbereit“
schickt dem Kunden eine E-Mail. Widerrufe/Rücksendungen kommen unter „Widerruf/Rücksendung“ an und sind schon Reklamationen.

**Eigene Domain verbinden:** Shop → Domain → Domain eintragen (z. B. `www.ihr-teileshop.de`) → beim Domain-Anbieter
(Anleitung für IONOS, Strato, All-Inkl, GoDaddy) einen **CNAME** `www` → `shops.<Autivo-Domain>` setzen (Domain ohne www:
**A-Eintrag** auf die Server-IP) → „Jetzt prüfen“. Status: nicht verbunden → DNS gefunden → Zertifikat wird erstellt →
verbunden. Autivo prüft alle 15 Minuten selbst. Weitere Domains leiten auf die Hauptdomain um.

**Server (einmalig, Betreiber):** `geheim.env`/`einstellungen.env`: `AUTIVO_SHOPS=1`, `AUTIVO_SHOP_DOMAIN=<autivo-domain>`,
`AUTIVO_SERVER_IP=…` (optional `AUTIVO_SERVER_IPV6`), Zahlung `SHOP_STRIPE_SECRET_KEY`/`SHOP_STRIPE_WEBHOOK_SECRET` bzw.
`SHOP_MOLLIE_KEY` (Testschlüssel). DNS der Autivo-Domain: `shops.<domain>` und `*.vorschau.<domain>` auf den Server.
Webserver: seit 10.12.2026 **Caddy statt nginx** (`/etc/caddy/Caddyfile`, Kopie im Repo `server/caddy-shops.Caddyfile`); Zertifikate holt Caddy selbst, für Shop-Domains nur nach Freigabe über `http://127.0.0.1:8000/_shop/tls-freigabe`. nginx und der Certbot-Zeitplan sind abgeschaltet (Konfiguration liegt noch als Rückfall da: `systemctl stop caddy && systemctl start nginx`).
Betreiber-Übersicht: `/betreiber/shops/`.

## Entwickler-Bereich & Fernwartung (Betreiber) 🛠

Im Betreiber-Bereich (`/betreiber/`, eigene Anmeldung mit Zwei-Faktor) unter **„Entwickler“**:
- **System:** Version und Git-Stand, Datenbankgröße, freier Speicher, Shop-Domains, Datensicherungen und die
  Hintergrunddienste **aller Firmen** (Fehler/überfällig zuerst).
- **Fehlerprotokoll:** jeder Programmfehler (Server-Fehler 500) mit Firma, Seite, Anzahl und technischen Details –
  ohne Eingaben der Benutzer. „Erledigt“ abhaken; tritt der Fehler wieder auf, ist er wieder offen.
- **Wartungshinweise:** Text mit Zeitraum, erscheint oben in Autivo bei allen Firmen (z. B. „Heute 22 Uhr Update“).

**Shop für eine Firma einrichten** (wenn sie es nicht selbst machen möchte): Betreiber → Shops → bei der Firma
„Shop einrichten“. Dort Allgemein, Rechtliches (Texte liefert die Firma), Zahlung, Design (Farben + Logo), Domain,
Vorschau und online schalten. **Ändern geht nur, solange die Firma den Support-Zugang freigegeben hat**; jede Änderung
steht im Support-Protokoll der Firma.

**Fernwartung (Support-Zugang):** Der Chef der Firma erlaubt unter *Einstellungen → Abo & Module → Support-Zugang*
den Zugriff für 1–30 Tage. Danach im Betreiber-Bereich bei der Firma „Als Support anmelden“: Du arbeitest in deren
Autivo mit Chef-Rechten, oben steht ein Hinweis-Streifen, jeder Zugriff wird protokolliert, die Freigabe endet
automatisch oder per Widerruf.

**Bildschirm-Fernwartung** (Drucker, TSE, Scanner am PC der Firma): eigener Fernwartungs-Server auf dem Autivo-Server
(RustDesk-Server, Dienste `rustdesk-hbbs`/`rustdesk-hbbr`, Ports TCP 21115–21117 + UDP 21116, Daten in
`/var/lib/rustdesk-server`, tägliche Sicherung `rustdesk_<Datum>.tar.gz` per `/etc/cron.d/rustdesk-sicherung`).
**Den Schlüssel dort nie neu erzeugen** – sonst müssen alle Kunden-Programme neu eingestellt werden.
In `daten/einstellungen.env`: `AUTIVO_FERNWARTUNG_HOST=fernwartung.autivode.online` und `AUTIVO_FERNWARTUNG_KEY=<öffentlicher Key>`.
- Firma: *Einstellungen → Abo & Module → Sicherheit & Support → Bildschirm-Fernwartung* (Anleitung; die heruntergeladene
  Datei wird so umbenannt, dass der Autivo-Server schon eingestellt ist). Der Kunde nennt ID + Einmal-Passwort und nimmt an.
- Betreiber: *Entwickler → Fernwartung* zeigt Server-Status und Key; **jede Sitzung dort eintragen** (der Server führt
  kein Protokoll), sie erscheint im Support-Protokoll der Firma.

## Belegerfassung (Kunden als Tabs, alles per Tastatur) ⌨️

Menü **Belegerfassung** (Theke, Büro). Aufbau: oben die offenen Kunden als Tabs (Kundennummer) und
feste Tabs Artikel (F5), Kalkulation, Pfandteile, Einkauf (F8); darunter Kundenkopf mit Info-Kasten, die Register
Aufträge · Rechnungen · Lieferscheine · Packscheine · Angebote · Positionen (alles, was der Kunde gekauft hat) ·
Reklamationen, die Belegleiste (Beleg wählen, Drucken, E-Mail, Neuer Auftrag F2, Wunschtour, Bemerkung, Besteller,
Bestellnr., Anzahlung) und die Positionstabelle mit mindestens 25 nummerierten Zeilen.

- **Erfassen:** in einer leeren Zeile einfach Art.-Nr., EAN oder Suchwort tippen → Enter. Eindeutiger Treffer wird
  übernommen, bei mehreren erscheint eine Auswahl (Pfeile + Enter). Enter führt weiter: Art.-Nr. → Menge → Rabatt →
  nächste Zeile. Scanner/Handykamera: Scanfeld in der Belegleiste; nochmal derselbe Artikel = Menge +1.
- **Zeilentyp:** in der Spalte „Pos.“ einer leeren Zeile <kbd>A</kbd> Artikel, <kbd>T</kbd> Text, <kbd>L</kbd> Arbeitslohn
  (Stundensatz aus den Werkstatt-Einstellungen).
- **Kein Bestand:** Aktion „Bestellen“, Status „Angefragt“ – die Fehlmenge liegt im Bestellentwurf beim Hauptlieferanten,
  verknüpft mit dem Auftrag. Nach dem Bestellen „Bestellt“, nach Wareneingang „Geliefert“.
- **Farben:** orange = Verkaufspreise brutto, blau = EK. Rot = kein Bestand oder VK unter EK. Spaltenbreiten mit der Maus
  ziehen (werden gemerkt, Doppelklick = Standard).
- **Auge (Kundenansicht):** blendet EK, Marge, Rohertrag, Stammdaten-EK und Lieferant komplett aus – sie werden dann gar
  nicht erst an den Browser geschickt. Die orangen Spalten bleiben.
- **Verarbeiten (F12):** Entwurf abschließen (Nummer) bzw. Angebot → Auftrag → Lieferschein → Rechnung. **Anzahlen…** geht
  beim abgeschlossenen Auftrag; das Feld wird grün, die Schlussrechnung zieht die Anzahlung ab.
- Jede Eingabe wird sofort gespeichert. Abgeschlossene Belege sind nur noch lesbar (GoBD).
- **Einziger Erfassungsbildschirm:** „+ Neue Rechnung“ im Dashboard, die Belegliste, die „Offen“-Leiste und die
  Kundenseite führen alle hierher. Belege ohne Kundenkonto stehen im Tab **Laufkunde** (Name/Telefon im Feld „Laufkunde“),
  Gutschriften im Register **Reklamationen**. Kassenbons bleiben in der Kasse, Anzahlungsrechnungen auf ihrer eigenen Seite.
- **ⓘ Belegdetails:** Fahrzeug, Zahlungsart, Leistungsdatum, Lieferadresse, Textbausteine, Zusatzrabatt, Versandkosten,
  Zahlungen, E-Rechnung, Mahnung – „Speichern“ führt zurück in die Belegerfassung.
- **💡 Dazu passt:** Unter der Tabelle stehen Zubehör-Vorschläge zu den erfassten Artikeln (und Ersatzartikel, wenn ein
  Artikel keinen Bestand hat) – ein Klick übernimmt den Vorschlag als Position. Gepflegt wird das am Artikel unter
  „Ersatz & Zubehör“.
- **Neuer Artikel:** Findet die Eingabe keinen Artikel, fragt die Belegerfassung „Als neuen Artikel anlegen?“ – Enter
  öffnet das Artikelformular im Seitenfenster (Nummer schon eingetragen); nach dem Speichern steht der Artikel sofort im
  Beleg. Auch über „Einfügen → Neuer Artikel anlegen…“. Nur für Lager/Büro/Chef.
- Die frühere Erfassungsseite gibt es nicht mehr.
- **Kreditlimit:** Beim Abschließen über Limit fragt die Belegerfassung Büro/Chef „Trotzdem freigeben?“; die Theke kann
  nicht freigeben.

**Tastenkürzel** (zum Ausdrucken: Seite `/belege/platz/tasten/`, Link „⌨ Tastenkürzel“ unten in der Statusleiste):

| Taste | Wirkung |
| --- | --- |
| ↑ ↓ / ← → / Tab | Zeile bzw. Spalte wechseln |
| losschreiben | Zelle überschreiben – in leerer Zeile neue Position |
| Enter / Shift+Enter | übernehmen und weiter / vorhandenen Wert bearbeiten |
| Esc | Eingabe abbrechen, Markierung aufheben |
| Shift+↑/↓, Strg+A | Positionen markieren |
| Alt+↑/↓ | Position verschieben (Pfand wandert mit) |
| Einfg | leere Zeile hinter der aktiven einschieben |
| Entf / F9 | Position(en) löschen (mit Rückfrage) |
| Bild↑/↓, Pos1/Ende | 10 Zeilen springen, erste Zeile / erste freie Zeile |
| F1 / F2 / F5 / F8 / F12 | Kundenauswahl / neuer Beleg / Artikel / Einkauf / Verarbeiten |
| Strg+S / Strg+P | Speichern-Hinweis / Drucken |
| Strg+Shift+K | Auge (Kundenansicht) an/aus |
| Alt+Bild↓ / Alt+Bild↑ / Alt+W | nächster / vorheriger Kunden-Tab / Tab schließen |
| Alt+1 … 7 | Register Aufträge … Reklamationen |

Strg+Tab, Strg+W und Strg+Bild↑/↓ gehören im Browser zu den Browser-Tabs und lassen sich von keiner Webseite abfangen –
deshalb die Alt-Varianten.

## Demo-Daten (großer Testbestand) 🧪

Zum Ausprobieren mit realistischer Menge – **alles erfunden** (Firmen, Personen, Kennzeichen, FIN), E-Mails nur
`@example.com`, Telefonnummern aus den „Drama Numbers“ der Bundesnetzagentur, IBAN = offizielle Test-IBAN.

```
.venv/Scripts/python.exe manage.py demo_anlegen          # ca. 10–30 s, mehrfach ausführbar (keine Dubletten)
.venv/Scripts/python.exe manage.py demo_loeschen --ja    # alles wieder weg (oder Knopf unter Verwaltung → 🧪 Demo-Daten)
```

Optionen: `--anzahl 2000`, `--ohne-vorgaenge`, `--nur-csv`. Auf dem Server: `cd /opt/autivo/app && sudo -u autivo
.venv/bin/python manage.py demo_anlegen` (Umgebung wie bei den anderen Befehlen laden, siehe „Betrieb auf dem Server“).

Inhalt: 4 Großhändler (Lieferanten-Nr. L-D101…L-D104), 10.000 Artikel in 8 Warengruppen (echte Marken, eigene Art.-Nr.
`DFI-/DBR-/DOE-/DZE-/DWI-/DFA-/DRE-/DZU-…`, interne EAN mit Präfix 28, keine erfundenen Hersteller-Teilenummern, keine
Fahrzeugzuordnung), 20 Kunden (14 privat, 6 Firma; 5 SEPA-Mandate, 3 mit monatlicher Sammelrechnung), 30 Fahrzeuge,
3 offene Kundenaufträge, 2 Lieferantenbestellungen + Lieferschein **DEMO-LS-1001** (Einkauf → 📥 Wareneingang: die
4 Positionen gehen an Kunde, Werkstatt, Laden und Lager), 3 Werkstatttermine mit Teilen, 4 eingelagerte Reifensätze.
CSV-Dateien: Ordner `demo-daten/`.

**Testfälle:** Bestand 0 → automatisch nachbestellt: DFI-00001, DBR-00001, DZE-00001, DFA-00001, DWI-00001 ·
knapp über Mindestbestand: DFI-00002, DBR-00002, DOE-00002 · Marge < 10 %: DFI-00003, DBR-00003 · VK < EK: DZE-00003 ·
ohne Lieferant: DZU-00001, DWI-00002 · ohne EAN: DFI-00004, DBR-00004, DFA-00002 · HU in ≤ 2 Monaten: 3 Fahrzeuge,
HU überfällig: MS-KY 1903 · Elektro: VW ID.3 · Hybrid: Toyota Yaris, Toyota Corolla, Fiat Panda.

Löschen ist GoBD-sicher: echte abgeschlossene Belege bleiben; kommt ein Demo-Artikel/-Kunde darin vor, wird er nur
deaktiviert. Lücken in Kunden-, Auftrags- und Bestellnummern durch gelöschte Demo-Vorgänge sind gewollt.

## Paket E6: Kasse, Nachbestellung, SEPA, Werkstatt-Teile, Tastatur, Wareneingang

- **💶 Barverkauf ohne Betragsgrenze:** Autivo begrenzt Barzahlungen nicht. In den **Firmendaten** einstellbar:
  „Ausweis ab Betrag“ (Hinweis an der Kasse, auf Wunsch **Pflicht** – dann geht bar erst mit Häkchen „Ausweis erfasst“ und
  optionaler Notiz) und eine **Bargeld-Obergrenze mit Startdatum** (vorher nur Hinweis; ab dem Datum ist bar darüber gesperrt,
  Karte/Rechnung gehen weiter). Leer lassen = aus.
- **🔁 Automatische Nachbestellung:** Fällt der Bestand eines Artikels auf 0 oder darunter (Verkauf, Werkstatt, Korrektur,
  Inventur), legt Autivo sofort eine Bestellung beim **Hauptlieferanten** an – Menge = **Standard-Bestellmenge** im Artikel
  (leer = 1) plus Minusbestand, abzüglich dessen, was schon bestellt ist (keine Doppelbestellung), gerundet auf die
  Bestelleinheit. Firmendaten „Automatische Bestellung“: **aus**, **nur vorbereiten** (eine Sammelbestellung je Lieferant
  zum Prüfen – Standard) oder **direkt senden**. Übersicht und **„Lieferant fehlt“**-Liste: Einkauf → 🔁 Nachbestellung.
- **🏦 SEPA mit allen Rechnungsarten:** Einzel- und Sammelrechnungen in einem Lauf; Häkchen **„je Kunde zu einem Einzug
  zusammenfassen“** = eine Abbuchung mit allen Rechnungsnummern. Mandat: Referenz, Datum, IBAN, BIC, **CORE/B2B**, „schon
  genutzt“; Erst-/Folgelastschrift setzt Autivo selbst. Die **Vorabankündigung** steht auf der Rechnung und geht beim Lauf
  per E-Mail/WhatsApp an den Kunden (Frist in den Firmendaten, Standard 1 Tag). **Rücklastschrift** am Lauf erfassen → alle
  Rechnungen dieses Einzugs sind wieder offen. Gläubiger-ID in den Firmendaten.
- **🧾 Sammelrechnung** jetzt auch über **Aufträge** und mit **Zeitraum** (von/bis). Rückstände bleiben draußen.
- **🔧 Teile bei der Terminbuchung:** im Feld „Benötigte Teile“ je Zeile Menge + Nummer/Bezeichnung (z. B. `2x 0986494104`).
  Am Lager → **reserviert**; nicht am Lager → Autivo **bestellt sofort** beim Lieferanten (eigene Bestellung mit
  Auftragsnummer und Kennzeichen). Im Auftrag steht je Teil **reserviert / bestellt / geliefert / verbaut** und der
  voraussichtliche Liefertag; ⚠ wenn das Teil erst nach dem Termin kommt. Auch Online-Buchungen können Teile angeben.
- **⌨️ Tastatur in Rechnung, Auftrag, Lieferschein:** ↑/↓ Zeile, ←/→ bzw. Tab Feld, **Enter** nächste Zeile (in der letzten:
  neue Position), **Einfg** neue Position hinter der aktiven, **Entf** Position löschen (mit Rückfrage), **Alt+↑/↓**
  verschieben (Pfand wandert mit), **Strg+S** speichern, **F1** Hilfe.
- **📥 Wareneingang (Zwei-Knopf):** Einkauf → 📥 Wareneingang. ① Lieferschein fotografieren (KI liest Lieferant, Nummer,
  Datum, Positionen; Foto bleibt gespeichert) oder von Hand. ② Ein Feld für **Barcode, EAN oder Artikelnummer** (eigene,
  Hersteller-, Lieferantennummer); mehrfach scannen zählt hoch; unbekannte Codes einmal zuordnen – Autivo merkt sie sich.
  ③ Ziel: Autivo schlägt **🟢 Kunde (Abholregal) → 🔵 Werkstatt → 🟡 Laden → ⚪ Lager** vor und teilt die Menge auf;
  **Enter** bestätigt, **1–4** ändern. Laden/Lager lernt Autivo aus Korrekturen. **Abschließen** zeigt Abweichungen
  (zu viel/zu wenig/nicht bestellt/falscher Artikel) und bucht mit einem Klick Bestand, Bestellungen und EK-Preise, Kunden
  bekommen „Ware ist da“. Etiketten (62×40 mm) mit Ziel. Optional in den Firmendaten: „Vorschlag immer automatisch bestätigen“.

## Unterschrift an der Theke

- Bei abgeschlossenen **Aufträgen, Lieferscheinen und Rechnungen**: Knopf **✍** in der Belegerfassung bzw. „✍ Unterschreiben
  lassen“ in der Belegansicht. Der Kunde unterschreibt entweder am **Theke-Tablet** (ein Tablet/Handy mit angemeldetem
  Mitarbeiter öffnet einmal `/belege/tablet/` und wartet – die Unterschrift erscheint dort automatisch) oder scannt den
  **QR-Code** mit dem eigenen Handy (Link 30 Minuten gültig, ohne Anmeldung). Am PC geht es auch direkt („Hier an diesem Gerät“).
- Die Unterschrift steht danach auf dem Druck/PDF (Lieferschein statt der Unterschriftslinie) und damit auch im E-Mail-Anhang.
  Sie wird mit Name, Zeit und Wortlaut gespeichert und kann nicht geändert oder gelöscht werden; der Beleg selbst bleibt unverändert.
- **Kunde → Benachrichtigungen → „✍ Einwilligung unterschreiben lassen“:** Der Kunde bestätigt den Datenschutzhinweis und
  wählt selbst E-Mail/WhatsApp/SMS für Werbung und Erinnerungen. Die Einwilligungen werden mit Quelle „Mit Unterschrift“ eingetragen.

## E-Rechnung

- **Ausgehend:** Bei abgeschlossenen Rechnungen und Gutschriften gibt es „E-Rechnung (XML)“ im Format
  **XRechnung 3.0 (UBL)** und auf dem Server das **ZUGFeRD-PDF** (Knopf „PDF“). Voraussetzung: Firmendaten mit E-Mail, Telefon, IBAN und USt-IdNr./Steuernummer;
  beim Kunden Anschrift und E-Mail. Fehlt etwas, sagt das Programm genau was. Für Behörden die Leitweg-ID
  beim Kunden eintragen. **Vor dem Echtbetrieb einige Rechnungen mit dem KoSIT-Validator prüfen lassen.**
- **Zahlungsart in der E-Rechnung:** Bar und Karte werden als *bereits bezahlt* übertragen (offener Betrag 0, ohne
  Bankverbindung) – dafür ist keine IBAN nötig. Lastschrift-Kunden mit aktivem Mandat bekommen Mandatsreferenz und
  Gläubiger-ID (sonst „Überweisung“). Die Bestellnummer des Kunden aus dem Beleg wird mit übertragen.
- **Je Kunde** (Kundenstamm): „E-Rechnung als“ ZUGFeRD-PDF (Standard), PDF + XRechnung getrennt oder nur XRechnung;
  dazu Kostenstelle und – nur wenn der Kunde es verlangt – eine abweichende Kundennummer für die E-Rechnung.
  Der Versanddialog schlägt die Anhänge danach vor. PDF und XML zusammen: das PDF hat dann keine eingebettete E-Rechnung.
- **Prüfliste:** Einstellungen → Verkauf & Belege → „E-Rechnung bereit?“ (`/belege/e-rechnung/`) zeigt, was noch fehlt.
- **Eingehend:** Einkauf → Eingangsrechnungen. XRechnung (UBL), ZUGFeRD/Factur-X (CII, auch im PDF eingebettet)
  werden direkt gelesen, reine PDFs und Fotos von der KI. Das Original wird unverändert unter `daten/dateien`
  aufbewahrt (GoBD – Ordner mitsichern!). Automatische Zuordnung zu Lieferant (USt-IdNr.) und Bestellung
  (Bestellnummer), Abgleich je Position mit Liefermenge und EK-Preis, Hinweis auf Doppelerfassung.

## Werkstattportal

Werkstätten melden sich mit eigenem Zugang unter `/portal/` an (gleiche Anmeldeseite).

| Werkstatt kann | Werkstatt sieht nie |
| --- | --- |
| Teile suchen, Preise mit eigenem Rabatt, Verfügbarkeit (sofort / morgen / auf Anfrage) | Einkaufspreise, Lieferanten, genaue Bestände |
| Warenkorb, verbindlich bestellen (mit Fahrzeug und eigener Referenz) | andere Kunden und deren Belege |
| Bestellstatus (eingegangen → bestätigt → Teile werden besorgt → geliefert → berechnet) | interne Entwürfe, Kasse, Lager, Verwaltung |
| Rechnungen als PDF und E-Rechnung, offene Posten, „Nochmal bestellen“, Passwort ändern | |

- **Zugang anlegen:** Kunde öffnen → Werkstattportal → „Zugang anlegen“ (Büro). Das Start-Passwort wird einmal
  angezeigt und persönlich weitergegeben; „Neues Passwort“ und „Sperren“ ebenda.
- **Webbestellungen** erscheinen auf der Übersicht als Auftragsentwurf. Prüfen und abschließen = bestätigt.
- Die Trennung wird zentral erzwungen: Portal-Benutzer werden von jeder internen Adresse ins Portal umgeleitet.
- **Bevor das Portal aus dem Internet erreichbar ist:** HTTPS (Zertifikat), `AUTIVO_DEBUG=0`, eigener
  `AUTIVO_SECRET_KEY`, Schutz gegen Passwort-Raten (z. B. Paket `django-axes`), regelmäßige Updates. Am besten
  das Portal von einem Profi hosten bzw. absichern lassen – bis dahin nur im Ladennetz nutzen.

## Reifenlager

Menü → **Werkstatt → Reifenlager** (Rollen Theke, Werkstatt, Lager, Büro).

- **Lagerplätze anlegen** (Lager/Büro): „Lagerplätze“ → Halle, Regal von–bis, Ebenen, Plätze → Code z. B. `A-03-2-4`
  (Halle-Regal-Ebene-Platz). Freie Plätze per Klick sperren/entsperren.
- **Einlagern:** „+ Reifen einlagern“ → Kennzeichen/Name suchen → Formular. Der erste freie Platz wird vorgeschlagen,
  „205/55 R16 91V“ ins Feld *Dimension* tippen füllt die Einzelfelder. Danach **Etikett drucken** (100 × 50 mm,
  Etikettendrucker ohne Ränder). Der QR-Code öffnet den Satz im Programm (nur angemeldet).
- Ein Platz kann **nie doppelt belegt** werden. „Zur Abholung bereitstellen“ hält den Platz noch frei, „Ausgelagert“ gibt ihn frei.
- Jede Aktion (ein/aus/umlagern, Profil) steht unveränderbar in der **Historie** mit Benutzer und Profiltiefen.
- Eingelagerte Reifen gehören dem Kunden – sie sind **kein** Warenbestand und tauchen nicht in Inventur oder DATEV auf.

## Termine & Online-Buchung

Menü → **Werkstatt → Termine**: Tageskalender je Hebebühne/Arbeitsplatz, darüber die **Aufgaben** (z. B. „Reifen aus
Lager holen – Platz A-01-1-1“, wird am Vortag eines Reifenwechsels automatisch angelegt; „✓“ stellt den Satz bereit).

- **Einstellungen** (Büro/Chef): Leistungen (Dauer, Preis ab, Hebebühne oder Montageplatz, online buchbar),
  Öffnungszeiten (Mittagspause = zwei Zeilen), Arbeitsplätze, Sperrzeiten (Urlaub, Hebebühne defekt), Bundesland für
  Feiertage, Mitarbeiter gleichzeitig, Vorlauf, Storno-Frist, „sofort fest“.
- **Freie Zeiten** rechnet das Programm selbst: Öffnungszeit, Feiertage, Sperrzeiten, freie Hebebühne, nicht mehr
  Termine gleichzeitig als Mitarbeiter. Doppelbuchungen sind ausgeschlossen (Buchungen laufen nacheinander).
- **Buchungsseite für Kunden:** `https://<eure-adresse>/termin/` – ohne Login, für das Handy gemacht. Link auf die
  Webseite oder in Google-Profil/WhatsApp-Status setzen. Der Kunde bekommt nach der Buchung einen persönlichen Link,
  mit dem er bis 24 h vorher selbst **verschieben oder stornieren** kann (steht auch im Termin unter „Link für den Kunden“).
- Online-Kunden werden über Kennzeichen + E-Mail/Handy wiedererkannt, sonst neu angelegt (Kundennotiz
  „Online-Terminbuchung“). Einwilligungen für Erinnerungen werden mit Zeitstempel gespeichert.
- **Spam-Schutz:** unsichtbares Fangfeld und höchstens 10 Buchungsversuche je Stunde und Adresse. Zusätzlich
  Cloudflare Turnstile, wenn `TURNSTILE_SITE_KEY` und `TURNSTILE_SECRET_KEY` in `daten/geheim.env` stehen
  (kostenlos im Cloudflare-Konto unter „Turnstile“ anlegen, Domain eintragen).
- Für Links in Nachrichten `AUTIVO_OEFFENTLICHE_URL=https://…` in `daten/einstellungen.env` setzen (sonst die Domain).
- Die Buchungsseite ist nur erreichbar, wenn Autivo online läuft (Tunnel/feste Domain).

## Werkstatt (Tafel & Aufträge)

Menü → **Werkstatt**: die Tafel für den Tag mit Spalten *geplant → angenommen → in Arbeit → wartet auf Teile → fertig*.
Gemacht für ein Tablet in der Halle: großer Knopf unten an jeder Karte bringt den Auftrag einen Schritt weiter
(„Fahrzeug angenommen“, „Arbeit beginnen“, „Fertig“, „Abgeholt“). Mit ← / → andere Tage, „nur meine + freie“ filtert.

- Jeder **gebuchte Termin** bekommt automatisch einen Werkstattauftrag (Nummer W…) mit den Leistungen als Positionen.
  Online-Anfragen erst, wenn sie im Termin bestätigt werden. Storniert oder „nicht erschienen“ → noch nicht begonnene
  Aufträge werden mit storniert. „Abgeholt“ setzt den Termin auf erledigt.
- Kunde steht spontan da: **„+ Auftrag ohne Termin“**.
- **Reifenwechsel** im Auftrag: Satz aus dem Lager „✅ Montiert“ (Platz wird frei), dann den abmontierten Satz mit neuer
  Profiltiefe einlagern – Platz wird vorgeschlagen, danach „Etikett drucken“. Die Lagergebühr kommt einmal als Position dazu.
- **Zusatzarbeiten** (z. B. Bremsen verschlissen): Text + Preis eintragen, der Freigabe-Link geht automatisch an den
  Kunden (über seinen Kontaktkanal). Der Kunde tippt „Ja“ oder „Nein“; bei Ja kommt die Position in den Auftrag.
  Telefonische Zusage kann direkt im Auftrag eingetragen werden. Der Link gilt 14 Tage.
- **Teile aus dem Lager:** im Auftrag unter „Positionen“ suchen (Art.-Nr., Bezeichnung, EAN) → „+ Teil“. Preis = VK
  abzüglich Kundenrabatt, EK wird festgehalten. Das Teil wird für den Auftrag **reserviert**: der Bestand bleibt, aber
  „frei“ sinkt. Reicht es nicht, gibt es einen Hinweis (bestellen, Auftrag auf „wartet auf Teile“). Leistungen können
  feste Teile haben (z. B. Ölwechsel → Ölfilter): die kommen beim Termin automatisch mit.
- **Rechnung:** „🧾 Rechnung erstellen“ (Theke/Büro) macht aus dem Auftrag einen Rechnungsentwurf mit Auftragsnummer,
  Kennzeichen und km-Stand. Dort prüfen und abschließen – erst dann wird der Bestand gebucht und die Reservierung endet.
  Danach ist der Auftrag gesperrt (Änderungen über die Rechnung bzw. Gutschrift).

## Bedienung: Kopfleiste, Startseite, Einstellungen (ab Version 1.1)

Es gibt **keine Seitenleiste** mehr. Oben steht eine schmale **Kopfleiste**: Haus/Logo (zur Startseite), die offenen
**Tabs**, **⊞ Schnellwechsel** (alle Apps als Raster mit Filter), **🔍 Suche**, **👁 Kundenansicht** und das
**Benutzermenü** (Profil, Einstellungen, Geräte, Passwort, Tastenkürzel, Hell/Dunkel, Über Autivo, Abmelden). Rechts
steht immer „AUTIVO“.

- **Tabs:** jede geöffnete App wird ein Tab (bis 8). Wechseln mit **Alt+Bild↑/↓**, schließen mit **Alt+W** – im
  PC-Programm zusätzlich **Strg+Tab / Strg+W**. Ein nicht gespeichertes Formular fragt vor dem Wechsel nach.
- **Suche/Palette:** **Strg+K** oder **F3** – findet Apps, Kunden, Artikel, EAN, Kennzeichen und Belegnummern;
  Pfeiltasten + Enter. **Strg+Leertaste** = Schnellwechsel.
- Weiter gültig: F2 (neuer Beleg), F4 Foto, F6 Kasse, F7 Kunden, F8 Einkauf, F9 Belege, F12, Strg+1 … 9 (erste neun
  Icons der Startseite), Strg+Shift+K (Kundenansicht).
- **Handy:** Startseite = Icon-Raster; in einer App nur Haus, Titel und Schnellwechsel. Unten eine Leiste mit den ersten
  vier Icons der Startseite und „Apps“.
- **Alle Apps:** komplette Liste nach Bereichen (Verkauf, Lager & Einkauf, Werkstatt, Finanzen, Übersicht, Verwaltung).
  Jeder sieht nur, was seine Rolle darf; ein gesperrter Direktlink wird abgewiesen. Neue Apps nur in `kern/menue.py` eintragen.

**Startseite** (kundensicher – keine Beträge, Namen oder Entwürfe): Begrüßung, Suchfeld, Icons. Pfeiltasten + Enter,
lostippen = Suche. Kleine rote **Zahl am Icon** = nur Anzahl (Wareneingänge, Termine heute, Rückstände …).

### Startseite anpassen
1. **✎ Startseite bearbeiten** (oder lange auf ein Icon drücken).
2. Icons ziehen (Maus/Finger) oder auswählen und Alt+←/→. **✕** entfernt, **＋ App hinzufügen** holt Apps aus dem Katalog.
3. **📁 Ordner:** fasst Icons zusammen (Name eingeben, Icons über ↘ in einen Ordner legen, im Ordner wieder herausnehmen).
4. **🔗 Verknüpfung:** eigenes Icon für eine Aktion („Neuer Auftrag“, „Neuer Kunde“ …), eine Autivo-Seite oder eine Webadresse.
5. **Größe S/M/L**, dann **Fertig**. **Standard** stellt die Vorlage der eigenen Rolle wieder her.
Gespeichert wird je Benutzer auf dem Server (gilt also auf PC und Handy). Rechte gehen immer vor: eine App ohne Recht
verschwindet. „Alle Apps“ und „Einstellungen“ bleiben immer da. Ob eine Rolle anpassen darf, stellt der Chef unter
**Einstellungen → Benutzer & Rechte** ein (Azubi standardmäßig nicht); die Vorlagen je Rolle unter **Startseiten-Vorlagen**.

### Firmen-Design einrichten (nur Chef)
1. **Einstellungen → Firma → Firmen-Design** öffnen. Rechts siehst du live Startseite, Beleg, Anmeldung und Handy.
2. Optional eine **Vorlage** wählen (Autivo, Werkstatt Rot, Grün, Anthrazit, Petrol).
3. **Logo** hochladen (hell und dunkel; PNG/JPG/WebP/SVG, max. 2 MB – SVG wird bereinigt), dann **Farben aus Logo**.
4. Name, Slogan, Begrüßung, Haupt-/Akzent-/Kopffarbe, Hintergrund (Farbe, Verlauf oder Bild mit Abdunkeln),
   Icon-Form/-Stil und Schrift einstellen. Die **Kontrastprüfung** warnt bei schlecht lesbaren Farben.
5. **Speichern.** „Rückgängig“ holt den Stand vor dem letzten Speichern, „Zurücksetzen“ das Autivo-Standarddesign;
   **Export/Import** als JSON-Datei. Optional: Hauptfarbe auch auf Belegen, „Erstellt mit Autivo“ im Belegfuß.
Signalfarben (Rot/Gelb/Grün, Belegerfassung) bleiben fest. „Autivo“ bleibt immer sichtbar (Kopfleiste, Fußzeile,
„Powered by Autivo“ auf der Anmeldung, Fenstertitel „Firmenname – Autivo“).

### Einstellungen
Eine App mit Suche und Bereichen: **Mein Profil**, **Firma** (Firmendaten, Firmen-Design), **Benutzer & Rechte**
(Benutzer, Rechte-Tabelle mit Sonderrechten „EK sehen“ und „Startseite anpassen“, Startseiten-Vorlagen – der letzte Admin
kann sich nicht aussperren), **Verkauf & Belege**, **Lager & Einkauf**, **Werkstatt & Termine**, **Benachrichtigungen**,
**System** (Version, Datensicherungen, Dienste, Geräte) und **Über Autivo** (Version, Änderungen, Systeminfo kopieren,
Lizenzen). Kontakt für „Über Autivo“: `AUTIVO_SUPPORT_EMAIL` / `AUTIVO_SUPPORT_WEB` in `daten/einstellungen.env`.

**Dashboard** (Icon „Dashboard“): alles, was früher auf der Startseite stand – Umsatz, Rohertrag und Marge (heute/Woche/
Monat; Rohertrag nur Büro), offene Posten (fällig/überfällig, Summe), offene Entwürfe, „Heute in der Werkstatt“ (Termine,
Aufträge, Aufgaben direkt abhaken, Nachrichten), abholbereite Ware und Werkstattaufträge, Webbestellungen aus dem Portal,
Wareneingang/erwartete Lieferungen/Bestellentwürfe, Bestand 0 / unter Mindestbestand, zuletzt abgeschlossene Belege.
- Jede Kachel ist anklickbar und führt zur passenden Liste.
- **⚙ Anpassen:** Kacheln am Griff ⠿ verschieben, per Haken ein-/ausblenden (je Benutzer), „Standard wiederherstellen“.
- **Auge (Kundenansicht)** gilt auch hier: Beträge und Kundennamen werden als „•••“ gezeigt, Rohertrag/Marge entfallen.
- Wer das Dashboard sehen darf, stellt der Chef unter **Einstellungen → Benutzer & Rechte** ein (Standard: Theke, Büro,
  Lager, Werkstatt; Chef immer, Steuerberater nie).

## Fahrer-App & „Fahrer & Fahrten“ (Arbeitszeit, Touren, Kilometer, Stundenzettel)

- **Fahrer-App** (`/touren/fahrer/`): Fahrer melden sich auf der **normalen Anmeldeseite mit Kürzel + PIN** an.
  - Anlegen unter Benutzer & Rechte → „🚚 ＋ Fahrer“; die PIN vergibt der Chef selbst oder Autivo erzeugt eine.
  - Startseite mit „Arbeit beginnen“, Pause und „Arbeit beenden“ (Uhr läuft, funktioniert auch ohne Netz).
  - „Meine Tour heute“: Kilometerstand bei Start und Ende ist Pflicht.
  - Navigation öffnet Google Maps; „Reihenfolge optimieren“; Stopps abhaken mit Uhrzeit, Notiz, Foto oder Unterschrift.
  - Sonderfahrten (Tanken, Großhändler …).
  - Anleitung zum Ausdrucken: [`docs/anleitung-fahrer.md`](docs/anleitung-fahrer.md).
- **Touren & Lieferung** (Planung im Büro, Browser/PC-Programm):
  - „＋ Neue Fahrt“ für einen Tag, auch im Voraus.
  - Fahrer („LW – Lothar Wagner“), Fahrzeug und Datum zuteilen.
  - Offene Aufträge und Lieferscheine per Häkchen einplanen; Kunden und Sonderstopps hinzufügen.
  - Drag & Drop, Optimieren, Kilometer und Fahrzeit.
  - Anleitung: [`docs/anleitung-tourplanung.md`](docs/anleitung-tourplanung.md).
- **Reine Fahrer** (nur Rolle Fahrer):
  - Sehen ausschließlich die Fahrer-App mit eigener Kopfzeile, ohne Startseite, Apps oder Suche.
  - Sehen nur ihre zugeteilten Fahrten, heute und „Demnächst“.
  - Unterwegs können sie nur Zwischenstopps (Tanken …) ergänzen.
- **App „👥 Mitarbeiter“** (`mitarbeiter/`):
  - Zeiterfassung für alle: Mitarbeiter mit eigenem Login stempeln dort (Arbeit beginnen, Pause, beenden).
    Einrichten: Benutzer & Rechte → Benutzer → „⏱ Zeiterfassung einrichten“.
  - Büro/Chef: „Wer ist da“ und „Touren“ je Tag, dazu **Tagesbericht** (Druck/PDF/CSV) für jeden Tag; Chef: „🗺 Strecke“ = GPS-Spur einer Fahrt.
  - „📅 Monat & Steuerberater“: Übersicht und **Paket (ZIP)** mit Monatsübersicht, Stundenzetteln und Fahrtenbüchern (PDF + CSV),
    herunterladen oder per E-Mail. Der Steuerberater-Zugang kann es selbst herunterladen.
- **Stundenzettel, Fahrtenbuch, Korrekturen, Abschluss** (`/touren/fahrten/`, aus der App Mitarbeiter verlinkt; Büro, Chef, Steuerberatung lesen; ändern nur Chef):
  - Stundenzettel je Fahrer: Brutto = Stunden × Lohn, Warnung beim Stundenlimit.
  - Fahrtenbuch je Fahrzeug: Kilometergeld = km × Satz.
  - Ausgabe als Druck/PDF und CSV.
  - Korrekturen nur mit Grund (Protokoll).
  - Monatsabschluss sperrt den Monat, optional E-Mail an die Steuerberatung.
  - Anleitung: [`docs/anleitung-monatsauswertung.md`](docs/anleitung-monatsauswertung.md).
- **Einrichten:**
  - Firmenadresse unter Einstellungen → Firma (Start und Ziel jeder Tour).
  - Mitarbeiter, Fahrer und Fahrzeuge unter Mitarbeiter → Mitarbeiter & Fahrzeuge.
  - In `daten/geheim.env` den Eintrag `GOOGLE_MAPS_API_KEY=…` setzen (in der Google Cloud die **Routes API** aktivieren).
    Alternativ `ORS_API_KEY=…` für OpenRouteService; ist beides gesetzt, wählt `AUTIVO_ROUTEN_ANBIETER=google|ors`.
  - Ohne Schlüssel funktioniert alles außer der km/Fahrzeit-Berechnung und dem Optimieren.
  - **Navigation in der Fahrer-App** (eigene Karte, Abbiegehinweise mit Ansage, Neuberechnung, GPS-km im Fahrtenbuch):
    kostenlosen Schlüssel bei openrouteservice.org holen und als `ORS_API_KEY=…` in `daten/geheim.env` eintragen.
    Google bleibt für Optimieren/km (`AUTIVO_ROUTEN_ANBIETER=google`), die Navigation nutzt immer OpenRouteService.
    Ohne ORS-Schlüssel öffnet „Navigation“ wie bisher Google Maps.
    - Karte: OpenStreetMap-Kacheln (nur geringe Nutzung erlaubt). Bei vielen Fahrern einen Kachel-Anbieter in
      `AUTIVO_KARTEN_KACHELN` (URL mit `{z}/{x}/{y}`) und `AUTIVO_KARTEN_QUELLE` (Namensnennung) eintragen.
    - GPS-Spur nur während der Fahrt, abschaltbar und Löschfrist unter Fahrer & Fahrten → Einstellungen.
      Die Fahrer vorher schriftlich über die Aufzeichnung informieren (DSGVO).
- Vergessene Abmeldung: Zeitplan-Befehl `arbeitszeit_pruefen` (alle 15 Minuten) erinnert per Push und markiert den Tag zur Prüfung.

## Benachrichtigungen (E-Mail, WhatsApp)

Menü → **Benachrichtigungen**: Versandprotokoll aller Nachrichten und die Textvorlagen (Büro kann sie ändern).

- **Automatisch:** Terminbestätigung, Erinnerung 24 h vorher, verschoben/storniert, „Wir arbeiten an Ihrem Fahrzeug“,
  „Fahrzeug fertig“ (mit Betrag), Freigabe-Link für Zusatzarbeiten, Saison-Erinnerung Winter/Sommer für eingelagerte
  Reifen (mit Profilhinweis und persönlichem Buchungslink).
- **Kontaktkanal je Kunde** auf der Kundenseite (Karte „Nachrichten an den Kunden“): E-Mail, WhatsApp, SMS oder keine.
  Service-Nachrichten gehen über diesen Kanal. **Saison-Erinnerungen nur mit Einwilligung** – an der Theke mit
  „Einwilligung erfassen“ (wird mit Datum und Mitarbeiter gespeichert) oder bei der Online-Buchung angehakt.
- **Abmelden:** Jede Nachricht hat einen Abmeldelink. Danach bekommt der Kunde nichts mehr, wartende Nachrichten
  werden gestoppt.
- **Versand** im Hintergrund: auf dem Server alle 5 Minuten (`manage.py nachrichten_senden`), Saison-Erinnerungen
  täglich 06:00 (`manage.py erinnerungen`). Im Protokoll auch „Fällige jetzt senden“. Fehler werden 3× wiederholt.
- **E-Mail** braucht SMTP-Zugangsdaten in `daten/geheim.env` (`AUTIVO_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`,
  `AUTIVO_MAIL_ABSENDER`), z. B. das Postfach von 1blu. Ohne SMTP landen Mails nur als Datei in `daten/mails`.
- **WhatsApp** braucht ein WhatsApp-Business-Konto bei Meta (`WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`) und je
  Anlass eine von Meta freigegebene Vorlage (Name in der Vorlage eintragen). Bis dahin wird auf E-Mail ausgewichen.
  SMS ist noch nicht angebunden (weicht ebenfalls auf E-Mail aus).

## DATEV-Export

Menü „DATEV-Export“ (Büro): Zeitraum wählen (innerhalb eines Wirtschaftsjahres, empfohlen: ein Monat), Vorschau
prüfen, Buchungsstapel herunterladen und dem Steuerberater geben (Import in DATEV Rechnungswesen).

- Format nach der DATEV-Formatbeschreibung: EXTF, Version 700, Buchungsstapel Formatversion 13, 125 Spalten,
  Windows-1252, Sachkontenlänge 4 (Debitoren 10000–69999 = Kundennummer, Kreditoren ab 70000).
- Inhalt: Ausgangsrechnungen/Gutschriften je Steuersatz, Zahlungseingänge (Bank/Kasse/Geldtransit, Ausgleich über
  die Rechnungsnummer), Kasse je Z-Bon (bar/Karte je Steuersatz, Einlagen/Entnahmen, Kassendifferenz),
  geprüfte Eingangsrechnungen.
- Erlös- und Wareneingangskonten sind DATEV-Automatikkonten (SKR 03 oder 04). **Vor dem ersten Export:**
  Berater-/Mandantennummer und Kontenrahmen in den Firmendaten eintragen und die Kontenzuordnung mit dem
  Steuerberater abstimmen (abweichende Konten ebenfalls in den Firmendaten).
- Jeder Export wird protokolliert; überschneidende Zeiträume werden gemeldet.
- Debitoren-/Kreditoren-Stammdaten (Namen, Adressen) werden noch nicht exportiert – die Namen stehen im Buchungstext.
- **📦 Mit Belegen (ZIP):** Buchungsstapel plus die Belege dazu – Ausgangsrechnungen/Gutschriften als PDF (und
  XRechnung-XML, wenn die Angaben vollständig sind) unter `Belege/Ausgang/`, Eingangsrechnungen im Original unter
  `Belege/Eingang/`. Der Dateiname ist das Belegfeld 1 der Buchung, so ordnet der Steuerberater zu. (Kein
  DATEV-Belegbildimport mit Verknüpfung – das Paket ist zum Weitergeben/Hochladen in DATEV Unternehmen online.)
- **Rundungsdifferenzen** bis 5 Cent (Summenbildung einer Rechnung, Cent-Rest einer Lieferantenrechnung) gehen auf
  ein eigenes Konto `rundung` (Standard SKR 03: 4900, SKR 04: 6300 – mit dem Steuerberater abstimmen, änderbar in
  den Firmendaten). Größere Abweichungen werden nicht versteckt.

## Überweisungen (SEPA pain.001)

SEPA-Lastschrift → „💸 Überweisungen“ (auch aus Eingangsrechnungen erreichbar), nur Büro:
- **Lieferanten:** alle Eingangsrechnungen mit Status „Geprüft, zur Zahlung frei“, je Lieferant eine Überweisung
  (Lieferanten-Gutschriften werden abgezogen). IBAN/BIC beim Lieferanten eintragen, sonst wird die IBAN aus der
  E-Rechnung genommen.
- **Erstattungen an Kunden:** Rechnungen mit Guthaben (z. B. Gutschrift nach bereits bezahlter Rechnung). IBAN
  „für Erstattungen“ beim Kunden oder aus dem SEPA-Mandat.
- Auswählen, Ausführungsdatum (Bankarbeitstag) → **Bankdatei (XML)** herunterladen und im Online-Banking hochladen.
  Wenn die Bank ausgeführt hat: „Ausgeführt – als bezahlt buchen“ (Lieferantenrechnungen → bezahlt, beim Kunden eine
  Erstattung als negative Zahlung – geht so auch in den DATEV-Export). Nicht eingereicht? „Verwerfen“.

## Kleinere Helfer (Paket 5)

- **Sendungsnummern:** Bei abgeschlossenen Aufträgen, Lieferscheinen und Rechnungen in den Belegdetails (in der
  Belegerfassung das 📦-Symbol) „+ Sendungsnummer“: Paketdienst wählen, Nummer eintippen oder scannen. Bei DHL, DPD,
  GLS, UPS und Hermes wird die Nummer zum Verfolgungs-Link; der Kunde sieht sie auch im Werkstattportal.
- **Auslaufartikel:** Haken am Artikel. Er wird nicht mehr nachbestellt (weder Bestellvorschlag noch automatische
  Nachbestellung noch Bestandsplanung), der Restbestand wird normal verkauft. Ist er ausverkauft, wird er
  automatisch inaktiv. In der Belegerfassung steht „Auslaufartikel“ hinter der Bezeichnung.
- **Mehrere EANs:** Am Artikel „Weitere EANs“ (z. B. andere Verpackung) – Scannen findet ihn über jede davon. Beim
  Artikel-Import mehrere EANs in einer Zelle mit Komma oder | trennen (die erste ist die Haupt-EAN) oder Spalte
  `weitere_eans`; OE-Nummern in der Spalte `oe_nummern`, gern mit Marke davor. Scannt jemand im Wareneingang eine
  zweite EAN und ordnet sie zu, merkt Autivo sie ebenfalls.
- **Rechte kopieren:** Benutzer & Rechte → Benutzer → „Rollen & Rechte“: Rollen ankreuzen oder „Rechte übernehmen
  von“ einem anderen Benutzer (Rollen, Startseite, Dashboard). Geht auch beim Anlegen. Wird protokolliert;
  Administrator-Status und Passwort werden nie übernommen.
- **Mehrjahresvergleich:** Auswertungen → Jahresvergleich: Umsatz netto je Monat über 2–6 Jahre, gesamt, je
  Warengruppe oder je Kunde (Knopf „📅 Jahresvergleich“ beim Kunden), mit Veränderung zum Vorjahr und „bis zum
  gleichen Tag“. Druck und CSV.
- **Nachtrag zum Lieferschein:** Etwas vergessen? Am abgeschlossenen Lieferschein „＋ Nachtrag“ – ein neuer
  Lieferschein zum selben Kunden und Lieferort, verknüpft mit dem ersten. Der erste bleibt unverändert (GoBD);
  beide kommen in die (Sammel-)Rechnung.

## USt-IdNr. beim BZSt prüfen

Kunde (bei der USt-IdNr.) bzw. Lieferant bearbeiten → „🧾 USt-IdNr. beim BZSt prüfen“ (Büro). Autivo fragt kostenlos
beim Bundeszentralamt für Steuern an – mit Name und Ort **qualifiziert** (Nachweis für steuerfreie
innergemeinschaftliche Lieferungen). Jede Abfrage wird mit Zeitpunkt, Ergebnis und Abgleich (Name/Ort/PLZ/Straße
✓/✗) **unveränderbar** gespeichert. Nur USt-IdNrn. aus anderen EU-Ländern sind abfragbar; dafür muss die eigene
deutsche USt-IdNr. in den Firmendaten stehen.

## Preiskalkulation & Rohertrag

Am Artikel gespeichert werden nur **EK netto, VK netto und MwSt-Satz** (wie bisher – vorhandene Preise sind
unverändert). EK brutto, VK brutto, Rohertrag (VK netto − EK netto), Marge (Rohertrag ÷ VK netto) und Aufschlag
(Rohertrag ÷ EK netto) werden berechnet, kaufmännisch auf Cent gerundet.

- **Artikel bearbeiten:** Oben „Preise & Kalkulation“. Eingabe wahlweise EK netto/brutto, VK netto/brutto,
  gewünschter Aufschlag % oder Marge % – der Rest rechnet sich beim Tippen mit. Rot: VK unter EK oder Marge unter
  der **Mindestmarge** (Firmendaten, Standard 10 %).
- **Anzeige:** Artikelliste und -detail, Schnellsuche, Belegliste (Rohertrag je Beleg), Beleg (EK und Rohertrag je
  Position + Summe), Werkstattauftrag (EK-Feld bei Teilen, Rohertrag), Menü **Finanzen → Rohertrag**
  (je Tag und Monat).
- Jede neue Belegposition merkt sich den EK zum Verkaufszeitpunkt. Positionen von vor dieser Funktion haben keinen
  EK – sie zählen nicht zum Rohertrag und werden in der Auswertung als Hinweis ausgewiesen (abgeschlossene Belege
  bleiben GoBD-gemäß unverändert). Freie Positionen: EK-Feld leer = kein Wareneinsatz (z. B. Arbeitslohn).
- Ausdrucke, PDFs, E-Rechnungen und das Werkstattportal enthalten **nie** EK, Rohertrag oder Marge.

### Margenschutz 🛡️

**Artikel → 🛡️ Margenschutz** (Büro/Chef) listet alle aktiven Artikel, deren VK **unter dem EK** oder **unter der
Mindestmarge** liegt – gerechnet mit dem höheren Einkaufspreis: eigener EK oder der günstigste lieferbare Preis aus
den Großhändler-Preislisten („Großhandel teurer geworden“).

1. Artikel ankreuzen, Regel wählen: **Mindestmarge**, **Marge X %** oder **Aufschlag X %** auf den EK;
   wahlweise „Brutto auf ,90 aufrunden“.
2. **Vorschau berechnen** zeigt alten und neuen VK brutto mit neuer Marge – es wird noch nichts gespeichert.
3. **Preise übernehmen** speichert. Preise werden nur **angehoben, nie gesenkt**; jede Änderung steht mit Benutzer
   im Änderungsprotokoll.

Nach einem Artikel-CSV-Import oder Preislisten-Import springt Autivo automatisch hierher, wenn danach Artikel zu
billig sind. In der Kundenansicht ist die Seite gesperrt (sie zeigt Einkaufspreise).

## Preise, Rabatte & Kalkulation (Etappe E2)

**Wer bekommt welchen Preis?** Autivo sucht in dieser Reihenfolge – der erste Treffer gilt, eine laufende Aktion
gewinnt, wenn sie günstiger ist:

1. **Festpreis** für den Kunden, dann für seine Kundengruppe (Kunde → 🏷️ Konditionen bzw. Kunden → Kundengruppen).
2. **Regeln des Kunden** (z. B. „Bosch −15 %“, „Filter: EK + 25 %“, „−10 % auf den Listenpreis“).
3. Regeln der Kundengruppe für Hersteller/Warengruppe, dann der **Rabatt % des Kunden**, dann der Grundrabatt der Gruppe.
4. Sonst der normale VK.

Im Beleg steht bei jeder Position klein, woher der Preis kam (nur intern). Unten im Beleg gibt es den **Zusatzrabatt**
auf den ganzen Beleg. **Aktionspreise** (von/bis) pflegt man am Artikel unter „Sonderpreise“, alle laufenden unter
Artikel → Aktionen. In der Kasse gilt kein Kundenrabatt, Aktionen schon.

**Kalkulation (Artikel → Kalkulation, Büro/Chef):**

- **Staffel:** Aufschlag nach EK-Betrag („bis 5 € EK: +120 %“) oder nach EK-Rabatt auf den Listenpreis, wahlweise je
  Warengruppe. Ohne passende Stufe gilt der Standard-Aufschlag aus den Firmendaten.
- **Lieferant:** Bezugskosten-% (Fracht/Zoll, landen im EK) und Teuerungs-% (zusätzlich auf den VK).
- **Preisrundung** (Firmendaten): je Zeile „bis brutto: Raster: Abzug“, z. B. `10: 0,50: 0,01` → 4,49 / 4,99 und
  `100: 1: 0,10` → 24,90.
- **EK beim Wareneingang** (Firmendaten): letzter Preis oder gleitender Durchschnitt.
- Am Artikel zeigt die Karte **Kalkulation & Preise**, wie der VK-Vorschlag zustande kommt. „Vorschlag übernehmen“,
  Preis für einen **Stichtag planen** (wird nachts um 0:05 Uhr gesetzt) und der **Preisverlauf** mit Benutzer.
- **Marktpreise suchen (KI):** Claude sucht im Internet Preise für genau dieses Teil und schlägt einen VK vor. Das ist
  nur eine Information, übernommen wird nur per Klick (ca. 5–40 Cent je Suche).

## Artikel: Sets, Zubehör, Zusatzpositionen, Etiketten

- **Set / Stückliste:** Am Artikel Bestandteile eintragen (z. B. 2× Bremsscheibe + 1× Belagsatz). Verkauft wird das Set
  zum Set-Preis, vom Lager gehen die Bestandteile ab, der Set-Bestand ergibt sich daraus. Ein Artikel mit eigenem
  Bestand kann kein Set werden.
- **Ersatz & Zubehör:** Zubehör erscheint im Beleg als „💡 Dazu passt“ (ein Klick übernimmt es), ein Ersatzartikel
  erscheint, wenn der Artikel keinen Bestand hat.
- **Verkaufstext:** Steht im Beleg und im Ausdruck unter der Bezeichnung. „Text vorschlagen (KI)“ liefert einen
  Entwurf, gespeichert wird erst mit „Übernehmen“.
- **Umweltbeitrag** (z. B. Altöl, Batterie) und **Altteilpfand** werden automatisch als eigene Position berechnet.
- **Austauschteil (Altteilsteuer):** Autivo berechnet Umsatzsteuer auf den Altteilwert (Firmendaten, Standard 10 % des
  Preises): eine Position „Altteilwert“ mit MwSt. und „Rückgabe Altteil“ ohne MwSt. Der Kunde zahlt so genau die
  Steuer auf das Altteil. **Bitte vor der ersten Nutzung mit dem Steuerberater abstimmen.**
- **Bestelleinheit (VPE):** Bestellvorschläge werden auf Vielfache aufgerundet. **Preiseinheit:** Für Kleinteile
  zeigt die Artikelseite und das Etikett den Preis je 10/100/1000 Stück.
- **Ideal- und Saisonbestand:** Unter den Mindestbestand gefallen → nachbestellt wird bis zum Idealbestand. In den
  Saisonmonaten (z. B. `10-3`) gelten beide × Saisonfaktor. **Artikel → 📦 Bestandsplanung** schlägt die Werte aus
  dem Absatz der letzten 90/180/365 Tage vor (Lieferzeit des Lieferanten + Reichweite aus den Firmendaten).
- **Etiketten 🏷️:** Am Artikel, für die ganze Artikelliste oder nach dem Wareneingang (je gelieferte Einheit). A4-Bogen
  3 × 8 (70 × 37 mm) oder Etikettendrucker 62 × 29 mm, mit Strichcode (Code 128, für Hand- und Kamerascanner),
  wahlweise QR-Code und ohne Preis.
- **Belege:** Jeder abgeschlossene Beleg trägt oben rechts einen QR-Code mit der Belegnummer. In der Schnellsuche
  gescannt, öffnet er den Beleg. Rechnungen per Überweisung tragen zusätzlich einen **GiroCode**: Die Banking-App des
  Kunden übernimmt Empfänger, IBAN, Betrag und Verwendungszweck. Dafür muss die IBAN in den Firmendaten stehen.
- **Artikelsuche:** Filter nach Hersteller, Warengruppe, Lieferant und Bestand. Nummern werden auch mit Leerzeichen und
  Trennzeichen gefunden („0 986 494 104“), Umlaute auch ausgeschrieben („Oelfilter“).

## Barcode-Scan mit der Handykamera 📷

Neben Suchfeldern erscheint ein **📷-Knopf**: antippen, Barcode (EAN, Code 128, QR …) vor die Kamera halten – Autivo
füllt das Feld und sucht sofort. Gefunden wird über Artikelnummer, EAN oder Herstellernummer.

- **Wo:** Schnellsuche oben, Suche, Artikelliste, **Kasse**, Beleg bearbeiten, Teileanfrage, **Teilesuche im
  Werkstattauftrag**, **Inventur** und **Lagerbuchung** (Artikel wird vorgewählt, Buchbestand angezeigt).
- **Wareneingang** (Bestellung → „Ware scannen“): jeder Scan zählt 1 Stück; beim ersten Scan werden die Mengen auf 0
  gesetzt. Die Kamera bleibt offen, Teil für Teil scannen – ein Teil, das im Bild liegen bleibt, zählt nur einmal;
  bei mehreren gleichen Teilen jedes kurz aus dem Bild nehmen. Warnung bei Übermenge oder Teil, das nicht bestellt ist.
  Gebucht wird erst mit „Wareneingang buchen“.
- **Hand-Scanner** (USB/Bluetooth) funktionieren überall ohne Knopf – sie „tippen“ den Code plus Enter.
- Die Kamera geht nur über **https** (Server) oder am PC über localhost. Beim ersten Mal fragt der Browser nach
  der Kamera-Erlaubnis.
- **Android (Chrome)** liest Barcodes direkt über den Browser. **iPhone/iPad (Safari)**, Firefox und Windows nutzen
  die mitgelieferte Bibliothek ZXing (`static/js/vendor/`, MIT-Lizenz, wird erst beim ersten Scan geladen).
  iPhone: Kamera-Erlaubnis ggf. unter Einstellungen › Safari › Kamera erteilen.

## Teil per Foto finden 📸 & Vergleichsnummern

**Menü Verkauf → 📸 Teil per Foto** (auch über „📸 Per Foto“ in Suche und Teileanfrage; Theke, Lager, Büro, Werkstatt).
Gedacht auch für Anfänger: Teil, Etikett oder Karton fotografieren, optional dazuschreiben, was man weiß
(„Golf 7, vorne“ oder „das runde Ding hinter dem Rad“) – dann **Teil erkennen & suchen**.

- **Die KI liest ab:** Herstellernummer, **OE-Nummer** (Originalnummer des Autoherstellers, z. B. VW 1K0 615 301 AA),
  EAN, Teilehersteller, Merkmale. Schlecht lesbare Nummern sind gelb markiert. Sie erfindet keine Nummern.
- **Für Anfänger:** Was ist das für ein Teil (in einfachen Worten) und welche **Fragen an den Kunden** nötig sind.
- **Gesucht wird ohne KI** im eigenen Lager (Artikelnummer, Herstellernummer, EAN, Vergleichsnummern) und in allen
  Großhändler-Preislisten – mit Preis, Verfügbarkeit, Lieferzeit und „Bestellen“. Ein Tipp auf eine gelesene Nummer
  sucht nur nach dieser.
- **Nichts über die Nummer gefunden?** Dann zeigt Autivo Teile, die nach der Bezeichnung passen könnten (genau
  prüfen!). Passt eins sicher, mit **„＋ … hier merken“** die Nummer am Artikel speichern (Lager/Büro) – beim
  nächsten Mal wird es direkt gefunden. Autivo lernt so mit, aber nur mit Bestätigung durch einen Menschen.
- Das Foto wird am Handy vorher verkleinert, nur zur Auswertung an Anthropic geschickt und **nicht gespeichert**.
  Kosten: ca. 1–3 Cent je Foto (Übersicht unter Verwaltung → KI-Verbrauch).
- **🌐 Internet-Recherche** (Knopf „Erkennen + Internet-Recherche“ oder danach „Im Internet recherchieren“):
  Die KI sucht selbst im Internet, was das Teil genau ist, für welche Fahrzeuge es passt und welche
  **OE- und Vergleichsnummern** anderer Hersteller es gibt. Alles erscheint direkt auf der Seite, mit Quellen
  zum Nachlesen. Die gefundenen Nummern werden sofort im eigenen Lager und in den Großhändler-Preislisten gesucht
  (blau markiert). Bei einem passenden Artikel kann man unter „＋ Nummern hinterlegen“ die richtigen
  ankreuzen und speichern.
  Wichtig: Internet-Angaben sind **unbestätigt**, Hinweise (z. B. „je nach Bremsanlage 288 oder 312 mm“) beachten
  und vor dem Verkauf mit Fahrzeugschein/Katalog prüfen. Dauer bis ca. 1 Minute, Kosten ca. 10–40 Cent je
  Recherche. Ins Internet gehen nur Teiledaten (Nummern, Teileart, Fahrzeugangabe), nie das Foto oder Kundendaten.

**Vergleichsnummern** (Artikelseite → Karte „Vergleichsnummern“): OE-Nummern und Nummern anderer Teilehersteller,
unter denen ein Artikel zusätzlich gefunden wird – in Schnellsuche, Kasse, Belegen, Teileanfrage, Werkstattauftrag
und im Werkstattportal. Quellen: von Hand, Preisliste/Artikel-Import (Spalte `vergleichsnummern`, z. B.
`VW 1K0615301AA, ATE 24.0125-0123`), Foto-/Internet-Recherche (bestätigt) und später TecDoc.

**Alle Alternativen aller Hersteller** zu einer OE-Nummer oder Teile passend zum Fahrzeug liefert erst TecDoc
(Lizenz bei TecAlliance, Etappe 3). Der Anschluss ist vorbereitet (`einkauf/katalog.py`); danach sucht die
Fotosuche automatisch auch mit diesen Nummern.

## Kundenansicht (Auge 👁)

Oben rechts auf jeder Seite: das **Auge** (oder **Strg + Shift + K**). In der Kundenansicht verschwinden EK,
Rohertrag, Marge, Aufschlag, Margen-Warnungen, interne Notizen und der Menüpunkt „Rohertrag“ komplett – sie werden
gar nicht erst an den Browser geschickt (auch nicht im Quelltext). Sichtbar bleiben VK netto, VK brutto und MwSt.
Der lila Knopf und das Band „Kundenansicht aktiv“ zeigen den Modus. Die Einstellung gilt je Benutzer und bleibt
beim Seitenwechsel, Neuladen und nach erneuter Anmeldung erhalten. In der Kundenansicht kann man Artikel und
Kunden bearbeiten, ohne EK oder Notizen zu verändern.

## KI (Claude von Anthropic)

Einrichten: Schlüssel aus der Anthropic-Konsole (beginnt mit `sk-ant-`) als `ANTHROPIC_API_KEY` in `daten/geheim.env`
eintragen (die Datei mit Platzhalter liegt bereit), Programm neu starten. Prüfen mit einem echten Probeaufruf
(Beispiel-Bestellung, kostet Bruchteile eines Cents):

```
.venv/Scripts/python.exe manage.py ki_test
```

Steht noch der Platzhalter drin, meldet das Programm „noch kein gültiger Schlüssel“ statt eines unklaren Fehlers.

| Funktion | Wo |
| --- | --- |
| Fahrzeugschein fotografieren → Fahrzeugdaten | Kunde → Fahrzeuge |
| Bestellung aus E-Mail/WhatsApp → Auftragsentwurf | Belege → „Aus Nachricht (KI)“ |
| Eingangsrechnung als PDF/Foto auslesen | Einkauf → Eingangsrechnungen |
| Verbrauch und Kosten | Verwaltung → KI-Verbrauch |

- Grundregel: **Die KI schlägt vor, ein Mensch bestätigt.** Kasse, TSE und Buchungen laufen nie über die KI.
- Modell: Claude Opus 5.5 (änderbar mit `AUTIVO_KI_MODELL`). Lehnt das Modell eine Anfrage aus Sicherheitsgründen
  ab, springt serverseitig automatisch ein anderes ein (abschaltbar mit `AUTIVO_KI_FALLBACK=0`).
- Datenschutz: Die Inhalte gehen an Anthropic. Halterdaten im Fahrzeugschein werden nicht ausgelesen, Fotos
  nicht gespeichert. Für den Echtbetrieb Auftragsverarbeitung mit Anthropic klären.
- Ohne Schlüssel funktioniert alles andere normal weiter.

### Vor dem Echtbetrieb

- Simulation ausschalten. Bons der Simulation tragen „TSE-SIMULATION – NUR TEST“.
- DSFinV-K-Export mit der offiziellen index.xml des BMF ergänzen und vom Steuerberater bzw. per Prüfsoftware validieren lassen.
- Kasse und TSE über ELSTER melden (Daten unter „Kassen & ELSTER“).
- Verfahrensdokumentation erstellen (Steuerberater).
- Bondrucker: 80-mm-Drucker als Windows-Drucker einrichten. Damit die Schublade aufgeht, im Druckertreiber „Schublade bei Druck öffnen“ aktivieren.
