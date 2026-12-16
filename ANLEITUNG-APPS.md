# Autivo als PC-Programm und Handy-App – Anleitung

Autivo gibt es jetzt in vier Formen. **Alle nutzen denselben Server und dieselbe Datenbank** – was am PC gebucht wird,
sieht das Handy sofort. Es gibt nur eine Codebasis: Die Apps sind schlanke Hüllen, die die Autivo-Oberfläche vom Server
laden und ein paar Geräte-Funktionen ergänzen.

| Form | Für wen | Technik | Besonderheiten |
| --- | --- | --- | --- |
| **Web-Version** | alle, im Browser | Django (wie bisher) | unverändert |
| **Web-App (PWA)** | schnell „installieren“ ohne Store | Manifest + Service Worker | Symbol auf Startbildschirm/Desktop, eigene „Keine Verbindung“-Seite |
| **PC-Programm** (Windows, optional Mac) | Theke, Kasse, Büro | Tauri 2 | Bon ohne Druckdialog, Hand-Scanner, F-Tasten ohne Browser-Konflikte, Fenstergröße gemerkt, automatische Updates |
| **Handy-/Tablet-App** (Android, iPhone) | Lager, Werkstatt, Fahrer, Außendienst | Capacitor 8 | Kamera-Scanner des Systems, Fotos, Push, Fingerabdruck/Face ID, vereinfachte Belegerfassung |

**Warum Tauri für den PC?** Tauri nutzt den in Windows eingebauten Edge-WebView2 statt eines mitgelieferten Chrome
(wie Electron). Ergebnis: Installer ca. 3 MB statt 100 MB, wenig Arbeitsspeicher, signierte Updates eingebaut,
Browser-Tastenkürzel abschaltbar. **Warum Capacitor fürs Handy?** Es macht aus der bestehenden Web-Oberfläche echte
Store-Apps und bietet fertige, gepflegte Bausteine für Scanner (Google ML Kit), Push (Firebase) und Biometrie.

---

## 1. Was auf dem Server passiert (einmalig)

1. **Einspielen** wie gewohnt (`git push`, dann `server/aktualisieren.sh`). Neu ist die Migration `kern 0017` (Tabelle
   „Geräte“) – das Skript führt `migrate` selbst aus.
2. **Server-Adresse:** steht zentral in `apps/autivo.config.json` (`server`, `updateUrl`). Bei eigener Domain dort
   ändern und die Apps neu bauen. Es sind nur `https://`-Adressen erlaubt.
3. **Downloads-Ordner:** `daten/downloads/pc/` und `daten/downloads/android/` auf dem Server anlegen. Was dort liegt, ist
   öffentlich unter `https://<server>/downloads/pc/<datei>` erreichbar (nur diese beiden Ordner, keine Unterordner).
4. **Push (optional, siehe Abschnitt 6):** Firebase-Dienstkonto nach `daten/firebase-dienstkonto.json` und
   `.venv/bin/pip install google-auth` auf dem Server.
5. Optional in `daten/einstellungen.env`:
   - `AUTIVO_GERAET_TAGE=30` – so lange gilt die Anmeldung per Fingerabdruck/Face ID, bevor wieder das Passwort nötig ist
   - `AUTIVO_APP_MIN_VERSION=1.0.0` – ältere Apps zeigen „Bitte Autivo aktualisieren“
   - `AUTIVO_HSTS_SEKUNDEN=31536000` – Browser merken sich „nur HTTPS“ (Standard: 1 Jahr)

**Sicherheit:** Die Apps melden sich mit Benutzername und Passwort an wie im Browser – Rollen, Kundenansicht (Auge) und
die Pflicht zur Passwortänderung gelten genauso. Zusätzlich bekommt jedes Gerät einen eigenen Schlüssel (nur als Hash
gespeichert, läuft ab). Unter **„Meine Geräte“** (Menü unten) sieht jeder seine Geräte und kann eines oder **alle
abmelden** – das beendet auch alle Browser-Sitzungen. Der Chef kann das unter *Benutzer → Benutzer öffnen → Geräte* für
jeden Mitarbeiter tun (z. B. bei verlorenem Handy). Zugriffe von fremden Webseiten auf die App-Schnittstelle (CORS) sind
gesperrt; erlaubt sind nur die eigene Web-Version und die eigenen Apps.

---

## 2. Bauen – Befehle

Einmalig auf dem Build-PC: **Node.js 22+**, **Rust** (rustup), **Visual Studio Build Tools** (C++), für Android
**Android Studio** (bringt SDK und Java mit). Dann im Ordner `apps/`:

```
npm install
```

| Befehl (in `apps/`) | Ergebnis |
| --- | --- |
| `npm run build:web` | prüft die Web-Version (`manage.py check`) und sammelt CSS/JS – Einspielen danach wie bisher |
| `npm run build:windows` | `daten/downloads/pc/Autivo_<Version>_x64-setup.exe` + `.msi` + `latest.json` (Update) |
| `npm run build:mac` | `.dmg` – nur auf einem Mac |
| `npm run build:android` | `daten/downloads/android/Autivo-<Version>-test.apk`, mit Signatur zusätzlich `.aab` für Google Play |
| `npm run build:ios` | aktualisiert das Xcode-Projekt `apps/ios/` – bauen und hochladen dann auf dem Mac in Xcode |
| `npm run open:android` / `open:ios` | öffnet das Projekt in Android Studio bzw. Xcode |
| `npm run icons` | erzeugt alle Symbole und Startbilder neu (aus `apps/scripts/bilder.py`) |

**Eine Versionsnummer für alles:** Datei `VERSION` im Projektordner (z. B. `1.0.0`). Jeder `build:*` überträgt sie
automatisch in PC-Programm, Android (`versionName`, `versionCode` = 10000) und iOS. Vor jeder Veröffentlichung erhöhen.

**Testen gegen den eigenen PC** (ohne den echten Server):
`AUTIVO_SERVER=http://127.0.0.1:8000 npm run build:windows` bzw. für den Android-Emulator
`AUTIVO_SERVER=http://10.0.2.2:8000 npm run build:android`. Danach unbedingt **ohne** `AUTIVO_SERVER` neu bauen, bevor
etwas verteilt wird (das Skript warnt).

---

## 3. PC-Programm (Windows)

### Installieren
`Autivo_<Version>_x64-setup.exe` ausführen → legt **Startmenü-Eintrag** und **Desktop-Symbol** an, auf Wunsch für alle
Benutzer des PCs. Für die zentrale Verteilung (IT, mehrere Kassen-PCs) gibt es die `.msi`. Fehlt der Edge-WebView2
(nur sehr alte Windows-10-Installationen), lädt der Installer ihn selbst.

### Was das Programm kann
- **Bondruck ohne Druckdialog:** Beim ersten Bon fragt Autivo einmal nach dem Bondrucker (wird auf diesem PC gemerkt,
  änderbar über den Knopf „Bondrucker …“ auf dem Bon). Danach geht jeder Kassenbon, Z-Bon und Gutschein direkt raus.
  A4-Belege drucken weiter mit Dialog (Strg+P).
- **Hand-Scanner (USB/Bluetooth):** funktionieren wie im Browser (sie „tippen“ den Code) – ohne Einrichtung.
- **Tastenkürzel:** F2–F12, Strg+W, Strg+F usw. gehören Autivo; die Browser-Kürzel (Neu laden, Tab schließen …) sind
  abgeschaltet. **Strg+P** druckt, **Strg+Shift+R** lädt neu (falls einmal nötig).
- **Fenster:** Größe, Position und Vollbild werden gemerkt. Ein zweiter Start holt das offene Fenster nach vorn.
- **Keine Verbindung:** verständliche Meldung, automatischer neuer Versuch alle 5 Sekunden.

### Update verteilen (automatisch beim Programmstart)
1. `VERSION` erhöhen, `npm run build:windows`.
2. Den Inhalt von `daten/downloads/pc/` auf den Server kopieren:
   ```
   scp -i ~/.ssh/autivo_server daten/downloads/pc/* root@<server-ip>:/opt/autivo/app/daten/downloads/pc/
   ```
3. Beim nächsten Start fragt jedes PC-Programm „Jetzt aktualisieren?“ → lädt, installiert, startet neu.

Updates sind mit einem eigenen Schlüssel signiert: privat in `daten/tauri-update.key` (**sichern! ohne ihn keine
Updates mehr**), öffentlich in `apps/src-tauri/update-schluessel.pub`. Neuer Schlüssel nur mit `npm run schluessel`
(dann müssen alle PCs einmal von Hand neu installieren).

### Windows-Warnung „Unbekannter Herausgeber“ (SmartScreen)
Ohne Code-Signatur-Zertifikat zeigt Windows beim ersten Installieren „Der Computer wurde durch Windows geschützt“ →
*Weitere Informationen → Trotzdem ausführen*. Für den Betrieb im eigenen Laden reicht das. Wer es los werden will:
Code-Signing-Zertifikat (z. B. Microsoft „Trusted Signing“ ca. 10 $/Monat oder OV-Zertifikat ca. 200–400 €/Jahr) und
in `apps/src-tauri/tauri.conf.json` unter `bundle.windows` eintragen.

### Mac (optional)
Auf einem Mac: Node + Rust installieren, `npm install`, `npm run build:mac` → `.dmg`. Für Weitergabe ohne Warnung ist ein
Apple-Developer-Konto (siehe 5.) mit „Developer ID“-Zertifikat nötig.

---

## 4. Android-App

### Testen (ohne Store)
1. `npm run build:android` → `daten/downloads/android/Autivo-<Version>-test.apk`.
2. Datei aufs Handy (z. B. über `https://<server>/downloads/android/Autivo-<Version>-test.apk` – dazu die Datei wie beim
   PC-Programm nach `daten/downloads/android/` auf den Server kopieren), antippen, „Installation aus unbekannten Quellen“
   einmalig erlauben.
3. Im Emulator: Android Studio → *Device Manager* → Gerät starten, APK auf das Fenster ziehen.

### Was die App kann
- **Barcode-Scanner:** 📷-Knopf neben jedem Scan-Feld öffnet den Scanner des Systems (Google ML Kit) – schnell, auch bei
  schlechtem Licht. Im Wareneingang/Inventur scannt er fortlaufend, bis „✕“.
- **Fotos:** „Lieferschein fotografieren“, Zustellnachweis, Reklamation öffnen direkt die Kamera.
- **Push:** „Teil eingetroffen“ (Werkstatt), „Neuer Online-Termin“ (Werkstatt, Theke), „Ware für Kunden eingetroffen“
  (Theke). Tippen öffnet die passende Seite. Nur wenn Firebase eingerichtet ist (Abschnitt 6).
- **Fingerabdruck:** Nach der ersten Anmeldung fragt die App, ob künftig per Fingerabdruck angemeldet werden soll. Gilt
  `AUTIVO_GERAET_TAGE` Tage, endet sofort mit „Auf allen Geräten abmelden“ oder einer Passwort-Zurücksetzung.
- **Belegerfassung am Handy:** Positionen als Karten, große +/−-Knöpfe, Artikel per Scanner hinzufügen, unten Summe und
  „Verarbeiten“. „Volle Ansicht (Tabelle)“ schaltet zur PC-Ansicht. Am PC bleibt die Belegerfassung unverändert.
- **Zurück-Taste** geht eine Seite zurück; ohne Netz erscheint die Autivo-Meldung „Keine Verbindung“.

### Google Play
1. **Konto:** Google-Play-Developer-Konto, einmalig **25 $** (play.google.com/console). Für Firmen D-U-N-S-Nummer
   (kostenlos, ein paar Tage Wartezeit).
2. **Signatur-Schlüssel** einmalig erzeugen (in Android Studio: *Build → Generate Signed Bundle → Create new*, oder
   `keytool -genkey -v -keystore daten/autivo-upload.jks -alias autivo -keyalg RSA -keysize 2048 -validity 10000`).
   Dann `daten/android-signatur.properties` anlegen:
   ```
   storeFile=C:/Pfad/zum/projekt/daten/autivo-upload.jks
   storePassword=…
   keyAlias=autivo
   keyPassword=…
   ```
   **Beides sichern** – ohne den Schlüssel keine Updates im Play Store. Nie ins Repo (liegt in `daten/`).
3. `npm run build:android` → zusätzlich `Autivo-<Version>.aab`.
4. Play Console: App anlegen → *Interner Test* (bis 100 Tester, sofort verfügbar) → AAB hochladen → Tester per E-Mail
   einladen. Für die öffentliche Veröffentlichung verlangt Google bei neuen Privat-Konten einen geschlossenen Test
   (12 Tester, 14 Tage). Für eine reine Firmen-App reicht der interne Test dauerhaft.
5. Pflichtangaben: Datenschutzerklärung (URL), Datensicherheits-Formular (Kamera, Benachrichtigungen; keine Werbung),
   Screenshots, Symbol 512×512 (`static/app/icon-512.png`).

---

## 5. iPhone/iPad-App

iPhone-Apps lassen sich **nur auf einem Mac** bauen (Xcode). Das Xcode-Projekt liegt fertig in `apps/ios/`.

1. **Konto:** Apple Developer Program **99 $/Jahr** (developer.apple.com, für Firmen D-U-N-S-Nummer nötig).
2. **Mac** (ab macOS 14, Xcode aus dem App Store). Alternativ ein Miet-Mac in der Cloud (z. B. MacinCloud, ca. 30 €/Monat).
3. Auf dem Mac: Projekt holen, `cd apps && npm install && npm run build:ios && npm run open:ios`.
4. In Xcode: *Signing & Capabilities* → Team wählen, Bundle-ID `de.autivo.app`; **Push Notifications** und
   **Background Modes → Remote notifications** hinzufügen (für Push).
5. **TestFlight:** *Product → Archive → Distribute App → App Store Connect*. In App Store Connect unter *TestFlight* Tester
   einladen – sie installieren über die TestFlight-App. Bis 100 interne Tester ohne Prüfung.
6. **App Store:** in App Store Connect Beschreibung, Screenshots, Datenschutz-Angaben ausfüllen, „Zur Prüfung einreichen“
   (meist 1–3 Tage). Hinweis: Apple lehnt Apps ab, die „nur eine Webseite“ sind – Autivo bringt Scanner, Push und Face ID
   mit; im Prüfungsfeld einen **Demo-Zugang** angeben (eigener Benutzer mit Rolle Theke/Lager).
   Für eine reine Firmen-App ohne öffentlichen Store-Eintrag: *Unlisted App* bei Apple beantragen.

Kamera-, Fotos- und Face-ID-Texte (Info.plist) sind schon auf Deutsch eingetragen.

---

## 6. Push-Benachrichtigungen einrichten (Firebase, kostenlos)

1. console.firebase.google.com → Projekt „Autivo“ anlegen (Google Analytics nicht nötig).
2. **Android-App** hinzufügen, Paketname `de.autivo.app` → `google-services.json` nach `apps/android/app/` legen.
3. **iOS-App** hinzufügen, Bundle-ID `de.autivo.app` → `GoogleService-Info.plist` in Xcode in den Ordner `App` ziehen.
   Bei Apple einen **APNs-Schlüssel** (.p8) erstellen (developer.apple.com → Keys) und in Firebase unter
   *Projekteinstellungen → Cloud Messaging* hochladen.
4. **Server:** *Projekteinstellungen → Dienstkonten → Neuen privaten Schlüssel generieren* → Datei als
   `daten/firebase-dienstkonto.json` auf den Server legen, dann `/opt/autivo/app/.venv/bin/pip install google-auth` und
   Autivo neu starten.
5. Apps neu bauen. Beim ersten Öffnen fragt die App nach der Erlaubnis für Mitteilungen.

Die Firebase-Dateien gehören **nicht ins Repo** (stehen in `apps/.gitignore`). Ohne Firebase läuft alles andere normal.

---

## 7. Kosten im Überblick

| Was | Kosten | nötig für |
| --- | --- | --- |
| Web-Version, PWA, PC-Programm | 0 € | – |
| Windows-Code-Signatur | optional, ca. 10 $/Monat bis 400 €/Jahr | ohne SmartScreen-Warnung |
| Google Play Developer | einmalig 25 $ | Android im Play Store (Test-APK geht ohne) |
| Apple Developer Program | 99 $/Jahr | jede iPhone-Installation (auch TestFlight) |
| Mac | vorhanden oder Miet-Mac ca. 30 €/Monat | iPhone-App bauen |
| Firebase (Push) | 0 € | Push |

## 8. Geräte (empfohlen)

- **PC/Kasse:** Windows 10/11, Bondrucker mit Windows-Treiber (80 mm), USB-Hand-Scanner (Tastatur-Modus).
- **Handy/Tablet:** Android ab 8 (Scanner braucht Google-Play-Dienste) oder iPhone ab iOS 15. Für Lager/Werkstatt
  robuste Geräte mit guter Kamera; Tablets nutzen automatisch die PC-Ansicht der Belegerfassung (ab 700 px Breite).

## 9. Häufige Fragen

- **App zeigt „Keine Verbindung“** – Internet prüfen; Server erreichbar? (`https://<server>/api/app/konfig.json` im Browser)
- **„Bitte Autivo aktualisieren“** – Server verlangt eine neuere App (`AUTIVO_APP_MIN_VERSION`).
- **Fingerabdruck geht nicht mehr** – Gerät wurde abgemeldet oder die Frist ist abgelaufen: einmal mit Passwort anmelden.
- **Handy verloren** – Chef: *Benutzer → Mitarbeiter → Auf allen Geräten abmelden*.
- **Bon kommt auf dem falschen Drucker** – auf dem Bon „Bondrucker …“ wählen.
