<p align="center">
  <img src="docs/github/banner.svg" alt="Autivo – Warenwirtschaft & Kasse für den Kfz-Teilehandel" width="100%">
</p>

<p align="center">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="Django 5.2" src="https://img.shields.io/badge/Django-5.2-092E20?logo=django&logoColor=white">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-Betrieb-4169E1?logo=postgresql&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/Tests-789%20gr%C3%BCn-2ea44f">
  <img alt="Lint: ruff" src="https://img.shields.io/badge/Lint-ruff-D7FF64?logo=ruff&logoColor=black">
  <img alt="Sprache: Deutsch" src="https://img.shields.io/badge/Sprache-Deutsch-1f5fae">
</p>

<p align="center">
  <a href="https://autivode.online">Webseite</a> ·
  <a href="LIESMICH.md">Bedienung &amp; Betrieb</a> ·
  <a href="CLAUDE.md">Aufbau &amp; Regeln</a>
</p>

---

**Autivo** ist eine Web-Anwendung für kleine Kfz-Teilehändler mit Werkstatt: von der Theke über Lager und Einkauf bis zur
Buchhaltung – im Browser, als PC-Programm und als App auf Tablet und Handy. Mehrere Firmen nutzen dieselbe Installation
(SaaS), jede mit eigener, strikt getrennter Datenbank.

## Einblicke

| Startseite | Kasse |
| --- | --- |
| <img src="static/webseite/start.png" alt="Startseite mit allen Apps" width="420"> | <img src="static/webseite/kasse.png" alt="Kasse" width="420"> |
| **Artikel** | **Werkstatt** |
| <img src="static/webseite/artikel.png" alt="Artikel" width="420"> | <img src="static/webseite/werkstatt.png" alt="Werkstatt" width="420"> |

<sub>Alle Bildschirmfotos zeigen erfundene Demo-Daten.</sub>

## Funktionen

| Bereich | Was drin ist |
| --- | --- |
| 🧾 **Belege** | Angebot → Auftrag → Lieferschein → Rechnung → Gutschrift, Belegerfassung per Tastatur, Mahnungen, Unterschrift am Tablet |
| 💶 **Kasse** | Bon (80/58 mm), Storno, Tagesabschluss, TSE (fiskaly), DSFinV-K, Gutscheine – Notfallbetrieb bei TSE-Ausfall |
| 📦 **Artikel & Lager** | Artikelstamm, Vergleichsnummern, Kalkulation mit Margenschutz, Lagerplätze, Inventur, Etiketten |
| 🚚 **Einkauf** | Preislisten (CSV/Excel/Datanorm), Bestpreis-Vergleich (F6), Bestellungen, Wareneingang, Rückstände, Reklamationen |
| 📑 **Rechnungswesen** | XRechnung & ZUGFeRD, DATEV-Export, SEPA-Lastschrift & -Überweisung, USt-IdNr.-Prüfung |
| 🔧 **Werkstatt** | Reifenlager mit QR-Etikett, Online-Terminbuchung, Werkstattaufträge, Werkstattportal |
| 🗺️ **Touren** | Tourplanung, Fahrer-App mit Navigation, Kistenkommissionierung, Arbeitszeit & Fahrtenbuch |
| 🛒 **Autivo Shop** | eigener Online-Shop je Firma mit eigener Domain, Bestellungen landen als Auftrag |
| 🤖 **KI (Claude)** | Fahrzeugschein lesen, Bestellung aus Kundennachricht, Teil per Foto, Preisvorschläge – **KI schlägt vor, ein Mensch bestätigt** |
| 🛠️ **Plattform** | Firmen & Abos, Module, Zwei-Faktor-Anmeldung, Betreiber- und Entwickler-Bereich, Support-Zugang, Fernwartung |

## Technik

```mermaid
flowchart TD
    G["Browser · PC-Programm (Tauri) · Handy-Apps (Capacitor) · Shops"] -->|HTTPS| C["Caddy – Webserver, Zertifikate"]
    C --> W["Waitress – WSGI-Server"]
    W --> D["Django 5.2 – 18 Apps, Middleware, Templates"]
    D --> P[("PostgreSQL – zentrale DB + Schema je Firma")]
    D -.-> E["fiskaly TSE · Claude-API · BZSt · Großhändler · Stripe"]
```

| | |
| --- | --- |
| **Sprachen** | Python, HTML/Django-Templates, CSS, JavaScript (ohne Framework), Bash, etwas Rust (Tauri) |
| **Daten** | SQLite in der Entwicklung, PostgreSQL im Betrieb (ein Schema je Firma) |
| **Server** | Ubuntu, Caddy, Waitress, nächtliche Datensicherung, Update per Skript |
| **Qualität** | 789 automatische Tests (Django-Testframework), Linter ruff |

### Regeln, die nie gebrochen werden

- **GoBD:** Abgeschlossene Belege, Lagerbewegungen und Kassenvorgänge sind unveränderbar; Korrektur nur per Gutschrift oder Storno.
- **Kasse:** keine KI in Kasse, TSE oder Buchungen – und ein TSE-Ausfall blockiert nie den Verkauf.
- **Sicherheit:** Rollen & Rechte auf jeder Seite, Schlüssel nur in `daten/geheim.env`, Geldbeträge immer als `Decimal`.

## Schnellstart (Windows)

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py einrichten
.venv\Scripts\python manage.py beispieldaten     # optional: Demo-Daten
start.bat
```

Schlüssel (Anthropic, fiskaly …) gehören nur in `daten/geheim.env` – Vorlage: `geheim.env.beispiel`.
Der Ordner `daten/` (Datenbank, Schlüssel, Backups) wird nie eingecheckt.

## Tests

```
.venv\Scripts\python manage.py test
.venv\Scripts\ruff check .
```

## Dokumentation

- [LIESMICH.md](LIESMICH.md) – Bedienung und Betrieb
- [CLAUDE.md](CLAUDE.md) – Aufbau und Regeln für die Entwicklung
- [docs/](docs/) – Anleitungen (Fahrer, Tourplanung, Monatsauswertung) und Ausbaupläne

---

<p align="center"><sub>Autivo · entwickelt mit Unterstützung von Claude Code · © 2026 Daniel Winkler – Alle Rechte vorbehalten.<br>Der Quellcode ist zum Ansehen veröffentlicht; Nutzung, Kopie oder Weitergabe nur mit schriftlicher Erlaubnis.</sub></p>
