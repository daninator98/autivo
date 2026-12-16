# App „Mitarbeiter“ – Anleitung für Büro und Chef

**Öffnen:** Startseite → App **👥 Mitarbeiter**.

| Wer | sieht |
| --- | --- |
| Alle mit Zeiterfassung (Theke, Lager, Werkstatt …) | **⏱ Meine Arbeitszeit**: Arbeit beginnen, Pause, Arbeit beenden |
| Büro, Chef | zusätzlich **Wer ist da** und **Touren** des Tages (◀ ▶ für frühere Tage), **📅 Monat & Steuerberater** |
| Chef | zusätzlich **🗺 Strecke** je Fahrt (aufgezeichnete GPS-Spur mit Stopps und Uhrzeiten, 30 Tage lang) und alle Korrekturen |
| Steuerberatung | nur **📅 Monat & Steuerberater**: Stundenzettel, Fahrtenbücher, Paket herunterladen |

## Am Ende des Tages
App **👥 Mitarbeiter** öffnen:
- **Wer ist da**: alle Mitarbeiter mit Stand (arbeitet, Pause, Feierabend), Beginn, Ende, Pausen und Arbeitszeit. ⚠ = vergessene Abmeldung.
- **Touren**: jede Fahrt mit Fahrer, Fahrzeug, erledigten Stopps, Uhrzeiten, km laut Tacho und GPS.
  **🗺 Strecke** (nur Chef) zeigt, wo das Fahrzeug gefahren ist.
- **🖨 Tagesbericht / ⬇ PDF / CSV** oben: Stunden aller Mitarbeiter an diesem Tag (Beginn, Ende, Pausen, Arbeitszeit, Summe)
  plus Touren. Mit ◀ jeden früheren Tag. Alle Tagesberichte eines Monats stehen auch unter „Monat & Steuerberater“ und im Paket.
- Druckansichten öffnen im selben Fenster: oben **← Zurück**, **🖨 Drucken**, **⬇ PDF herunterladen**.

## Paket für den Steuerberater
**📅 Monat & Steuerberater** → Monat wählen →
- **⬇ Paket herunterladen (ZIP)**: Monatsübersicht + alle Stundenzettel + alle Fahrtenbücher, je als PDF und CSV.
- **✉ An … senden**: dasselbe Paket per E-Mail (Adresse unter Einstellungen hinterlegen).
- Vorher den Monat **abschließen** (siehe unten), dann ändert sich nichts mehr.

## Einmalig einrichten (Chef)
1. **Zeiterfassung einrichten** unter Mitarbeiter → **Mitarbeiter & Fahrzeuge** → **＋ Mitarbeiter / Fahrer**:
   - **Mitarbeiter mit eigenem Login** (Theke, Lager, Werkstatt …): Benutzer wählen, Kürzel, Name, Lohn. Er stempelt in der App „Mitarbeiter“.
     Schneller: Benutzer & Rechte → Benutzer öffnen → **⏱ Zeiterfassung einrichten**.
   - **Fahrer** (Handy-App, Kürzel + PIN) – wie folgt:
   - Kürzel, Name, Beschäftigung, Stundenlohn und optional ein Stundenlimit pro Monat (bei Minijob empfohlen).
   - **PIN selbst vergeben** (4–6 Ziffern), oder das Feld leer lassen: Dann erzeugt Autivo eine Start-PIN und zeigt sie **einmal** an.
   - Den Haken „muss PIN ändern“ nach Wunsch setzen.
   - Einen vorhandenen Benutzer machst du in seiner Detailseite mit „Als Fahrer einrichten“ zum Fahrer.
   - Der Fahrer meldet sich auf der normalen Anmeldeseite mit Kürzel + PIN an.
2. **＋ Fahrzeug** anlegen: Name, Kennzeichen, aktueller **Kilometerstand** und Kilometersatz (Standard 0,30 €).
3. Unter **Einstellungen** festlegen:
   - Erinnerung nach X Stunden (Standard 10).
   - Erlaubte km-Abweichung in Prozent (Standard 15 %).
   - Ob beim Abhaken einmalig der Standort gespeichert wird.
   - Aufbewahrung (10 Jahre).
   - Optional die E-Mail der Steuerberatung und den automatischen Versand.

## Jeden Monat (am besten in den ersten Tagen des Folgemonats)
1. **Monat wählen** (◀ ▶ oder Monatsfeld).
2. Den roten Kasten **„Zu klären“** abarbeiten. Dort stehen Tage, die noch laufen oder geprüft werden müssen (vergessene Abmeldung).
   - Auf **korrigieren** klicken, das richtige Ende eintragen und einen **Grund angeben (Pflicht)**.
   - Jede Änderung landet im **Änderungsprotokoll** (alt, neu, wer, wann, Grund).
   - Ganz vergessene Tage über **„Vergessenen Arbeitstag nachtragen“** erfassen.
3. **Stundenzettel** je Fahrer prüfen:
   - Pro Tag: Beginn, Ende, Pausen und Arbeitszeit.
   - Unten: Summe und **Brutto = Stunden × Stundenlohn**.
   - ✎ = nachträglich geändert, 📶 = ohne Netz erfasst, ⚠ = Stundenlimit überschritten.
4. **Fahrtenbuch** je Fahrzeug prüfen:
   - Pro Fahrt: Datum, Fahrer, Zeiten, km Start/Ende, gefahrene und berechnete km, angefahrene Kunden mit Adresse und Uhrzeit, Zweck.
   - Unten: **Kilometergeld = km × Satz**.
   - ⚠-Hinweise zeigen eine Abweichung über der eingestellten Grenze oder eine Tacho-Lücke.
5. **Ausgabe:**
   - **Druck / PDF**: Logo, Monat, Seitenzahlen und Unterschriftsfelder. Im Browser mit „Drucken → Als PDF speichern“.
   - **CSV / Excel** öffnet direkt in Excel.
6. **🔒 Monat abschließen**:
   - Danach sind alle Zeiten und Fahrten des Monats gesperrt.
   - Ist der automatische Versand an die Steuerberatung eingeschaltet, geht das Paket (ZIP mit PDF + CSV) sofort per E-Mail raus.
7. Fehler nach dem Abschluss? **🔓 Monat entsperren** (nur Chef, Grund ist Pflicht, wird protokolliert), korrigieren, dann wieder abschließen.

## Gut zu wissen
- Zeiten zählen immer nach der Serverzeit. Die Uhr am Handy spielt keine Rolle.
- Daten werden während der Aufbewahrungsfrist (Standard 10 Jahre) nicht gelöscht. Sie sind Teil der täglichen Datensicherung.
