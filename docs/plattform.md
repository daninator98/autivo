# Autivo als Mietsoftware (SaaS): Firmen, Module, Abos, Webseite

Stand 09.12.2026. Unser eigener Betrieb (ATW-Handel) ist **Firma Nr. 1**. Er nutzt die bisherige Datenbank
unverändert, hat alle Module und zahlt kein Abo.

## Aufbau in einem Satz

Jede Firma hat ihre **eigene Datenbank**: eine SQLite-Datei `daten/mandanten/m<Nr>.sqlite3` bzw. ein PostgreSQL-Schema `m<Nr>`.
Die zentrale Plattform-Datenbank (`daten/zentrale.sqlite3` bzw. Schema `plattform`) enthält Firmen, Module, Buchungen,
Abo-Rechnungen und Betreiber. Pro Anfrage schaltet die `MandantMiddleware` die Verbindung `default` auf die Datenbank der Firma
um (`plattform/mandant.py`). Daten einer anderen Firma sind dadurch technisch nicht erreichbar.

| Was | Wo |
| --- | --- |
| Firma der Anfrage | signiertes Cookie `autivo_firma`, öffentliche Links `/f/<kennung>/…`, Geräte-Token `m<Nr>.atv_…` |
| Anmeldung | Benutzername → Firma über das zentrale Verzeichnis `Anmeldename` (Namen sind plattformweit eindeutig); Fahrer: Feld „Firmenkennung“ |
| Nummernkreise, Sitzungen, Protokoll | je Firma in deren Datenbank (unverändert) |
| Uploads | Firma 1: `daten/dateien/`; weitere Firmen: `daten/dateien/mandanten/m<Nr>/` |
| Cache (Anmeldesperre, Spam) | Schlüssel mit Firmen-Nummer davor |
| Zeitplan-Befehle | laufen nacheinander für jede Firma (je ein Laufprotokoll), `abos_pruefen` nur zentral |
| Sicherung | `backup`: `daten/backups/autivo-*.sqlite3` (Firma 1), `daten/backups/firma-<Nr>/m<Nr>-*.sqlite3`, `zentrale-*.sqlite3`; Server: `pg_dump` sichert alle Schemas |
| Wiederherstellen einer Firma | `manage.py firma_wiederherstellen <Nr> <Datei>`; PostgreSQL: `pg_restore --clean -n m<Nr> -d autivo <dump>` |

## Module und Preise (Vorschlag, im Betreiber-Bereich änderbar)

Alle Preise netto zzgl. 19 % MwSt. Jahrespreis = 10 Monatspreise (2 Monate gratis).

| Modul | Art | €/Monat | €/Jahr | Inhalt / Bedingung |
| --- | --- | ---: | ---: | --- |
| Autivo Handel | Grundpaket | 89 | 890 | Kunden, Artikel, Kalkulation, Angebote–Rechnungen, Sammelrechnungen, Kasse, Lager, Einkauf, Wareneingang, Lieferanten, OP, SEPA, Dashboard; 3 Benutzer |
| Autivo Werkstatt | Grundpaket | 69 | 690 | Kunden, Fahrzeuge, Werkstattaufträge, interne Termine, Angebote, Rechnungen, einfache Teileverwaltung, OP, Dashboard; 3 Benutzer |
| Autivo Komplett | Komplettpaket | 199 | 1.990 | alles inklusive (alle Add-ons außer Mengen), 10 Benutzer |
| Werkstatt | Add-on | 29 | 290 | nur zu Handel |
| Teilehandel | Add-on | 39 | 390 | nur zu Werkstatt |
| Reifeneinlagerung | Add-on | 15 | 150 | |
| Online-Terminbuchung | Add-on | 15 | 150 | öffentliche Buchungsseite `/f/<kennung>/termin/` |
| Fahrer & Touren | Add-on | 25 | 250 | Tourplanung, Fahrer-App mit Navigation, Lieferung mit Unterschrift |
| Zeiterfassung & Fahrtenbuch | Add-on | 19 | 190 | App „Mitarbeiter“ (Stempeluhr, Stundenzettel, Tagesbericht, Monatsabschluss, Steuerberater-Paket) und Fahrtenbuch (km, Zweck, GPS); Fahrten kommen aus der Fahrer-App |
| WhatsApp-Benachrichtigungen | Add-on | 15 | 150 | Versand nur, wenn gebucht |
| KI-Paket | Add-on | 29 | 290 | alle KI-Funktionen (Bestellung aus Nachricht, Foto, Fahrzeugschein …) |
| Zusätzlicher Benutzer | Add-on, Menge | 9 | 90 | je Benutzer |
| Zusätzliche Filiale | Add-on, Menge | 29 | 290 | je Standort (Freischaltung vorbereitet, Filial-Funktion selbst kommt später) |

Beispiel: Handel und alle sieben Funktions-Add-ons kosten einzeln 89 + 29 + 15 + 15 + 25 + 19 + 15 + 29 = 236 € im Monat;
das Komplettpaket kostet 199 € und enthält zusätzlich Teilehandel und 7 weitere Benutzer.

Technisch schalten Module **Bausteine** frei (`plattform/module.py: BAUSTEINE`). Jeder Baustein ordnet Apps aus `kern/menue.py` zu.
Die `ModulMiddleware` sperrt Seiten und API eines nicht gebuchten Bausteins (Hinweis mit „Jetzt dazubuchen“, API: JSON 403).
Gekündigte Bausteine und Firmen mit abgelaufener Testphase sind nur noch lesbar: GET ja, Änderungen nein.

## Abläufe

- **Registrierung** (`/registrieren/`): Formular → Bestätigungs-Mail → Knopf „Zugang einrichten“. Dabei entstehen die eigene
  Datenbank, die Grundeinrichtung und der Admin mit Rolle Chef. Das Startpasswort wird einmal angezeigt und muss geändert werden.
  Danach folgt der Einrichtungsassistent. Die Testphase dauert 30 Tage, ohne Zahlungsdaten.
- **Erinnerungen**: `abos_pruefen` (täglich 06:30) schreibt 7 Tage und 1 Tag vor Ende eine Mail. Danach wird die Firma
  „abgelaufen“ und ist nur noch lesbar. Die Daten bleiben 60 Tage, danach kann der Betreiber sie löschen (mit Bestätigung).
- **Buchen**: Einstellungen → Abo & Module → „Jetzt buchen“ führt zum Zahlungsanbieter (Karte oder SEPA). Ein Add-on ist sofort frei.
  Bei laufendem Abo wird der Rest des Zeitraums anteilig berechnet.
- **Kündigen**: Add-ons oder das ganze Abo zum Ende des bezahlten Zeitraums; in der Testphase sofort. Der Datenexport (ZIP mit CSV)
  geht jederzeit.
- **Support-Zugang**: Der Chef der Firma erlaubt ihn für 1 oder 7 Tage. Erst dann kann der Betreiber „Als Support anmelden“.
  Jeder Zugriff wird protokolliert und ist für den Kunden sichtbar. Nach Ablauf der Freigabe wird die Sitzung beendet.

## Zahlung

Ohne Schlüssel läuft die **Simulation** (Testmodus, es wird nichts abgebucht, Autivo schreibt eigene Rechnungen AV-JJJJ-00001).
Für Stripe trägst du in `daten/geheim.env` ein:

```
STRIPE_SECRET_KEY=sk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...
```

Webhook im Stripe-Dashboard: `https://<app-adresse>/zahlung/stripe/webhook/` mit den Ereignissen
`checkout.session.completed`, `invoice.paid`, `invoice.payment_failed`, `customer.subscription.deleted`.
Live-Schlüssel (`sk_live_…`) werden abgewiesen, bis `AUTIVO_ZAHLUNG_LIVE=1` gesetzt ist.
Rechnungssteller auf den eigenen Abo-Rechnungen: `AUTIVO_ANBIETER_NAME`, `AUTIVO_ANBIETER_ADRESSE` (Zeilen mit `|`),
`AUTIVO_ANBIETER_USTID` in `daten/einstellungen.env`.

## Betreiber-Bereich `/betreiber/`

Er ist vom normalen Login getrennt: eigene Zugänge, eigenes Cookie und Pflicht-2FA (Authenticator-App).
Anlegen auf dem Server:

```
sudo -u autivo /opt/autivo/venv/bin/python manage.py betreiber_anlegen daniel
```

Das Passwort wird verdeckt abgefragt und braucht mindestens 14 Zeichen. Bei der ersten Anmeldung scannst du den QR-Code.
Bei einem neuen Handy: `betreiber_anlegen daniel --2fa-zuruecksetzen`.
Im Bereich gibt es: Firmenübersicht (Status, Paket, Preis, Umsatz, letzte Anmeldung), Kennzahlen (Kunden, MRR, Testphasen,
Kündigungen), Firma bearbeiten (Konditionen, Rabatt, Testphase verlängern, sperren, freischalten, Add-ons, Support),
Module und Preise, Gutscheine sowie Anfragen von der Webseite.

## Firma von Hand anlegen (Anleitung)

**Variante A – im Betreiber-Bereich:** `/betreiber/` → „Neue Firma“: Name, E-Mail des Admins, Paket und bei Bedarf
„Sofort aktiv“ angeben. Danach erscheinen Benutzername, Startpasswort und Firmenkennung, und zwar nur einmal. Gib sie dem
Kunden sicher weiter, zum Beispiel per Telefon.

**Variante B – per Befehl auf dem Server:**

```
cd /opt/autivo/app
sudo -u autivo /opt/autivo/venv/bin/python manage.py firma_anlegen "Autohaus Beispiel GmbH" --email chef@beispiel.de --paket handel --addons reifen,touren
```

Optional `--aktiv` (ohne Testphase), `--testtage 45`, `--ansprechpartner "Max Muster"`, `--telefon …`.

Danach meldet sich der Kunde unter `/anmelden/` mit der E-Mail-Adresse an und legt sein Passwort fest; der Assistent führt
durch die Einrichtung. Seine Fahrer melden sich mit Kürzel, PIN und der Firmenkennung an (nur beim ersten Mal je Gerät).

## Webseite

**Aktueller Stand (09.12.2026): Testbetrieb.** Die Webseite läuft auf `https://autivode.online` (www ebenso), die App auf
`https://app.autivode.online`. In `daten/einstellungen.env` stehen dafür `AUTIVO_WEBSEITE_HOSTS=autivode.online,www.autivode.online`,
`AUTIVO_APP_URL=https://app.autivode.online` und `AUTIVO_TESTBETRIEB=1`. Im Testbetrieb erscheint eine gelbe Hinweisleiste,
Suchmaschinen sind ausgesperrt (`robots.txt`, `noindex`), und ohne Mailserver zeigt die Registrierung den Bestätigungslink direkt an.
Zahlungen laufen in der Simulation. Für den echten Start: SMTP eintragen, Rechtstexte einsetzen, Stripe-Schlüssel eintragen und
`AUTIVO_TESTBETRIEB` entfernen. Die vorherige nginx-Weiterleitung liegt als Sicherung in `/root/nginx-autivo-weiterleitung.bak`.
Auf der Webseiten-Domain leiten `/anmelden/`, `/registrieren/`, `/betreiber/` und `/app/` zur App weiter.

App `webseite/`. Auf der App-Adresse ist sie zur Vorschau unter `/web/` zu sehen (dort `noindex`). Auf eigener Domain:
`AUTIVO_WEBSEITE_HOSTS=autivo.de,www.autivo.de` und `AUTIVO_APP_URL=https://app.autivo.de` in `daten/einstellungen.env`,
dazu nginx-Server-Block und Zertifikat für beide Namen. Es gibt keine Cookies außer dem CSRF-Cookie bei Formularen und kein
Tracking. Die Preise kommen live aus den Modulen. Kontakt- und Demo-Anfragen landen im Betreiber-Bereich und gehen per Mail
an `AUTIVO_SUPPORT_EMAIL`. Impressum, Datenschutz, AGB und AVV sind deutlich markierte **Platzhalter**. Die Screenshots in
`static/webseite/` stammen aus der echten Oberfläche mit Demodaten.

## Sicherheit und Betrieb

- Optionale 2FA für alle Benutzer einer Firma: Einstellungen → Zwei-Faktor-Anmeldung. Sie wird auf der Abo-Seite empfohlen.
- `/status/` liefert JSON für einen Uptime-Monitor. Fehler-Mails gehen an `AUTIVO_FEHLER_EMAIL`.
- Ratenbegrenzung für Registrierung, Kontaktformular, Betreiber-Login und 2FA-Codes. Die Passwortregeln und die
  Anmeldesperre gelten wie bisher.
- Bekannte Grenzen: WhatsApp-, fiskaly- und SMTP-Zugangsdaten sind noch serverweit (`geheim.env`). Für fremde Firmen müssen
  diese Daten künftig je Firma hinterlegt werden; bis dahin sollen sie bei Kundenfirmen leer bleiben. Die Kasse nutzt dort
  die TSE-Simulation, bis die fiskaly-Daten je Firma kommen.
