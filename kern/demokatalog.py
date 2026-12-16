"""Inhalt der Demo-Daten: Lieferanten, Artikelgenerator (ca. 10.000 Kfz-Teile), Kunden, Fahrzeuge.

Alles ist erfunden und deterministisch (fester Zufallsstartwert) – jeder Lauf erzeugt dieselben Datensätze.
- Marken sind echt, Teilenummern der Hersteller werden bewusst NICHT eingetragen (nicht sicher richtig).
- EAN nur aus dem internen Bereich (Präfix 28, gültige Prüfziffer) – kollidiert nie mit echten Produkten.
- Keine Fahrzeugzuordnung: Maße/Typen beschreiben das Teil, nicht „passt für …“.
- Telefonnummern aus den „Drama Numbers“ der Bundesnetzagentur (für Medien reserviert, nicht vergeben).
- E-Mail-Adressen nur @example.com, IBAN nur die bekannte Test-IBAN.
"""
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

SEED = 4711
TEST_IBAN = "DE89370400440532013000"

LIEFERANTEN = [
    # schluessel, name, nr, strasse, plz, ort, email, lieferzeit, prefix
    ("sued", "Demo Teilegroßhandel Süd", "L-D101", "Industriering 12", "70565", "Stuttgart", "bestellung@sued.example.com", 1, "SUED"),
    ("nord", "Demo Autoteile Nord GmbH", "L-D102", "Hafenstraße 88", "28197", "Bremen", "order@nord.example.com", 1, "NORD"),
    ("west", "Demo Reifen- und Räderdienst West", "L-D103", "Gewerbepark 5", "44147", "Dortmund", "reifen@west.example.com", 2, "WEST"),
    ("ost", "Demo Öl- und Chemievertrieb Ost", "L-D104", "Chemiestraße 3", "04129", "Leipzig", "chemie@ost.example.com", 3, "OST"),
]

# Warengruppe -> (Kürzel Art.-Nr., Hauptlieferant, zweite Bezugsquelle, Regalbuchstabe)
GRUPPEN = {
    "Filter": ("DFI", "sued", "nord", "F"),
    "Bremsen": ("DBR", "sued", "nord", "B"),
    "Öle & Flüssigkeiten": ("DOE", "ost", "sued", "O"),
    "Zündung & Elektrik": ("DZE", "sued", "nord", "E"),
    "Wischer": ("DWI", "nord", "sued", "W"),
    "Fahrwerk & Antrieb": ("DFA", "nord", "sued", "A"),
    "Reifen": ("DRE", "west", None, "R"),
    "Zubehör & Kleinteile": ("DZU", "nord", "ost", "Z"),
}

QUOTEN = {"Filter": 1900, "Bremsen": 2200, "Öle & Flüssigkeiten": 400, "Zündung & Elektrik": 1900, "Wischer": 450,
          "Fahrwerk & Antrieb": 2400, "Reifen": 60, "Zubehör & Kleinteile": 690}


def ean13(zahl12):
    s = str(zahl12)
    summe = sum(int(z) * (3 if i % 2 else 1) for i, z in enumerate(s))
    return s + str((10 - summe % 10) % 10)


def demo_ean(i):
    """Interner EAN-Bereich (GS1: Präfix 20–29 = nur betriebsintern) mit gültiger Prüfziffer."""
    return ean13(f"28{i:010d}")


def _d(wert):
    return Decimal(str(wert)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _komma(x):
    return f"{x}".replace(".", ",")


# ---------------------------------------------------------------------------------------------------------------
# Artikel-Kandidaten je Warengruppe: (hersteller, bezeichnung, einheit, ek, laden, pfand)

def _filter(r):
    marken = ["MANN-FILTER", "MAHLE", "Bosch"]
    for m in marken:
        for gew in ["3/4\"-16 UNF", "M20x1,5", "M22x1,5", "M18x1,5", "13/16\"-16 UNF", "M24x1,5"]:
            for h in range(62, 146, 4):
                for dm in (76, 80, 93):
                    yield m, f"Ölfilter Anschraubfilter, Gewinde {gew}, Höhe {h} mm, Ø {dm} mm", "Stk", 3.2 + h * 0.04, False, 0
        for h in range(64, 172, 4):
            for innen in (22, 26, 32, 40, 46, 52, 64):
                yield m, f"Ölfilter Filtereinsatz mit Dichtung, Höhe {h} mm, Innen-Ø {innen} mm", "Stk", 3.8 + h * 0.05, False, 0
        for form in ("rechteckig", "trapezförmig"):
            for l in range(180, 372, 8):
                for b in (120, 140, 160, 180, 200, 230):
                    yield m, f"Luftfilter Filtereinsatz {form}, {l} × {b} mm", "Stk", 5.5 + l * 0.035, False, 0
        for h in range(120, 330, 10):
            for dm in (110, 130, 150, 170):
                yield m, f"Luftfilter Filtereinsatz rund, Höhe {h} mm, Ø {dm} mm", "Stk", 8 + h * 0.04, False, 0
        for art, aufpreis in (("Innenraumfilter (Pollenfilter)", 0), ("Innenraumfilter mit Aktivkohle", 6),
                              ("Innenraumfilter mit Aktivkohle, antibakteriell", 10)):
            for l in range(180, 330, 6):
                for b in (180, 200, 215, 235, 250):
                    yield m, f"{art}, {l} × {b} mm", "Stk", 5 + aufpreis + l * 0.02, False, 0
        for art, basis in (("Kraftstofffilter Leitungsfilter Benzin", 7), ("Kraftstofffilter Filtereinsatz Diesel", 9),
                           ("Kraftstofffilter Leitungsfilter Diesel mit Wasserabscheider", 18)):
            for anschluss in (8, 10, 12):
                for h in range(90, 210, 6):
                    yield m, f"{art}, Anschluss Ø {anschluss} mm, Höhe {h} mm", "Stk", basis + h * 0.06, False, 0


def _bremsen(r):
    marken = ["ATE", "Brembo", "TRW"]
    for m in marken:
        fl = {"ATE": ["Bremsflüssigkeit SL.6 DOT 4", "Bremsflüssigkeit SL DOT 4", "Bremsflüssigkeit Super DOT 5.1"],
              "Brembo": ["Bremsflüssigkeit DOT 4", "Bremsflüssigkeit DOT 5.1"],
              "TRW": ["Bremsflüssigkeit DOT 4", "Bremsflüssigkeit DOT 4 LV"]}[m]
        for name in fl:
            for menge, faktor in (("0,5 l", 1), ("1 l", 1.8), ("5 l", 7.5)):
                yield m, f"{name}, {menge}", "Stk", 3.9 * faktor, True, 0
        for achse in ("Vorderachse", "Hinterachse"):
            for art in (("belüftet", "voll") if achse == "Vorderachse" else ("voll", "belüftet")):
                for dm in range(239, 346, 3):
                    for dicke in ((22, 25, 28, 30) if art == "belüftet" else (9, 10, 12)):
                        for loch in (4, 5):
                            yield (m, f"Bremsscheibe {achse} {art}, Ø {dm} mm, Dicke {dicke} mm, {loch}-Loch", "Stk",
                                   10 + dm * 0.09 + dicke * 0.4, False, 0)
            for warn in ("mit Verschleißwarnkontakt", "ohne Verschleißwarnkontakt", "vorbereitet für Verschleißwarnanzeige"):
                for breite in range(95, 168, 3):
                    for dicke in (17, 18, 19, 20):
                        yield (m, f"Bremsbelagsatz Scheibenbremse {achse}, {warn}, Breite {breite} mm, Dicke {dicke} mm",
                               "Satz", 12 + breite * 0.14, False, 0)


def _oele(r):
    linien = [("Castrol", "EDGE", ["0W-20", "0W-30", "0W-40", "5W-30", "5W-40"], 9.5),
              ("Castrol", "MAGNATEC", ["5W-30", "5W-40", "10W-40"], 7.2),
              ("Castrol", "GTX", ["5W-30", "10W-40", "15W-40"], 5.9),
              ("Liqui Moly", "Top Tec 4200", ["5W-30", "0W-30"], 9.8),
              ("Liqui Moly", "Special Tec AA", ["0W-20", "5W-20", "5W-30"], 9.4),
              ("Liqui Moly", "Leichtlauf HC7", ["5W-30", "5W-40"], 8.1),
              ("Liqui Moly", "MoS2 Leichtlauf", ["10W-40", "15W-40"], 6.4),
              ("Mobil", "Mobil 1 ESP", ["0W-30", "5W-30"], 10.5),
              ("Mobil", "Mobil 1 FS", ["0W-40", "5W-40"], 10.1),
              ("Mobil", "Mobil Super 3000", ["5W-30", "5W-40"], 6.6),
              ("Mobil", "Mobil Super 2000", ["10W-40"], 4.9)]
    for m, linie, visk, preis in linien:
        for v in visk:
            for gebinde, faktor in (("1 l", 1), ("4 l", 3.6), ("5 l", 4.3), ("20 l", 15.5), ("60 l Fass", 44)):
                yield m, f"Motoröl {linie} {v}, {gebinde}", "Stk", preis * faktor, gebinde in ("1 l", "5 l"), 0
    for m in ("Castrol", "Liqui Moly", "Mobil"):
        for v in ("75W-80", "75W-90", "80W-90", "ATF Dexron VI", "ATF DSG"):
            for gebinde, faktor in (("1 l", 1), ("5 l", 4.4), ("20 l", 16)):
                yield m, f"Getriebeöl {v}, {gebinde}", "Stk", 8.5 * faktor, gebinde == "1 l", 0
    for m in ("Liqui Moly", "Castrol", "Mobil"):
        for typ in ("G11 blau", "G12++ violett", "G12evo violett", "G13 lila", "G48"):
            for art, gebinde, preis in (("Konzentrat", "1,5 l", 6.2), ("Konzentrat", "5 l", 17.5), ("gebrauchsfertig -38 °C", "5 l", 11.9),
                                        ("Konzentrat", "20 l", 58)):
                yield m, f"Kühlerfrostschutz {typ}, {art}, {gebinde}", "Stk", preis, gebinde != "20 l", 0
        for art, gebinde, preis in (("Sommer Konzentrat 1:100", "250 ml", 2.1), ("Sommer gebrauchsfertig", "5 l", 3.4),
                                    ("Winter bis -20 °C gebrauchsfertig", "5 l", 4.9), ("Winter bis -60 °C Konzentrat", "1 l", 3.8),
                                    ("Winter bis -60 °C Konzentrat", "5 l", 13.5), ("Ganzjahr gebrauchsfertig", "3 l", 3.2)):
            yield m, f"Scheibenreiniger {art}, {gebinde}", "Stk", preis, True, 0


def _elektrik(r):
    for m in ("NGK", "Bosch"):
        for typ, preis in (("Nickel", 2.4), ("Platin", 5.2), ("Doppel-Platin", 7.1), ("Iridium", 8.9), ("Laser Iridium", 11.5)):
            for gew, sw in (("M14x1,25", 16), ("M12x1,25", 14), ("M14x1,25", 14), ("M10x1,0", 16)):
                for laenge in ("19 mm", "26,5 mm"):
                    for ww in range(5, 9):
                        for elek in ("1 Masseelektrode", "2 Masseelektroden", "4 Masseelektroden"):
                            yield (m, f"Zündkerze {typ}, Gewinde {gew}, SW {sw}, Gewindelänge {laenge}, Wärmewert {ww}, {elek}",
                                   "Stk", preis + (0.8 if "4" in elek else 0), False, 0)
        for v, preis in (("4,4 V", 7.5), ("11 V", 8.9)):
            for gew in ("M8x1,0", "M10x1,0", "M10x1,25", "M12x1,25"):
                for l in range(90, 150, 4):
                    yield m if m == "Bosch" else "NGK", f"Glühkerze Duraterm {v}, Gewinde {gew}, Länge {l} mm", "Stk", preis + l * 0.02, False, 0
    batterien = [("VARTA", "Blue Dynamic", 1.0), ("VARTA", "Silver Dynamic", 1.25), ("VARTA", "Blue Dynamic EFB", 1.35),
                 ("VARTA", "Silver Dynamic AGM", 1.8), ("Bosch", "S4", 1.0), ("Bosch", "S5", 1.25), ("Bosch", "S4 EFB", 1.35),
                 ("Bosch", "S5 AGM", 1.85)]
    for m, linie, faktor in batterien:
        for ah, cca in ((44, 440), (52, 470), (60, 540), (63, 610), (70, 630), (72, 680), (74, 680), (77, 780), (80, 740),
                        (95, 800), (100, 830), (105, 950)):
            for pol in ("Pluspol rechts", "Pluspol links"):
                yield m, f"Starterbatterie {linie} 12 V {ah} Ah {cca} A (EN), {pol}", "Stk", (38 + ah * 0.8) * faktor, False, Decimal("6.30")
    lampen = {"OSRAM": [("ORIGINAL LINE", 1.0), ("NIGHT BREAKER LASER", 3.4), ("COOL BLUE INTENSE", 2.9), ("ULTRA LIFE", 1.9)],
              "Philips": [("Vision", 1.0), ("X-tremeVision Pro150", 3.6), ("WhiteVision ultra", 3.0), ("LongLife EcoVision", 1.8)]}
    sockel = [("H1", 3.2), ("H3", 3.0), ("H4", 3.6), ("H7", 3.8), ("H8", 6.5), ("H11", 5.9), ("HB3", 6.2), ("HB4", 6.2),
              ("H15", 9.9), ("D1S", 52), ("D3S", 48), ("W5W", 0.6), ("P21W", 0.7), ("PY21W", 0.9), ("P21/5W", 0.8),
              ("R5W", 0.6), ("C5W", 0.7), ("H6W", 0.9), ("W21W", 0.9), ("W16W", 0.8)]
    for m, linien in lampen.items():
        for linie, faktor in linien:
            for s, preis in sockel:
                for pack, menge in (("Einzelblister", 1), ("Duobox", 1.9), ("10er-Faltschachtel", 8.5)):
                    if pack == "10er-Faltschachtel" and s not in ("W5W", "P21W", "PY21W", "P21/5W", "R5W", "C5W", "H6W", "W21W", "W16W"):
                        continue
                    yield m, f"Glühlampe {s} {linie} 12 V, {pack}", "Stk", preis * faktor * menge, True, 0


def _wischer(r):
    for laenge in range(280, 801, 25):
        for art, preis in (("Aerotwin Scheibenwischer Einzelblatt", 9.5), ("Aerotwin Plus Scheibenwischer Einzelblatt", 7.9),
                           ("Twin Scheibenwischer Einzelblatt", 6.1), ("Rear Heckwischer", 4.8)):
            if art.startswith("Rear") and laenge > 450:
                continue
            yield "Bosch", f"{art}, {laenge} mm", "Stk", preis + laenge * 0.012, True, 0
        for art, preis in (("Silencio Flat Blade Einzelblatt", 8.9), ("Silencio X.TRM Einzelblatt", 9.8),
                           ("Silencio Conventional Einzelblatt", 5.6), ("Heckwischer", 4.5)):
            if art.startswith("Heck") and laenge > 450:
                continue
            yield "Valeo", f"{art}, {laenge} mm", "Stk", preis + laenge * 0.011, True, 0
    for fahrer in range(500, 751, 25):
        for beifahrer in range(340, 701, 25):
            if beifahrer > fahrer:
                continue
            yield "Bosch", f"Aerotwin Scheibenwischer-Set {fahrer}/{beifahrer} mm", "Satz", 15 + fahrer * 0.02, True, 0
            yield "Valeo", f"Silencio Flat Blade Scheibenwischer-Set {fahrer}/{beifahrer} mm", "Satz", 14 + fahrer * 0.02, True, 0


def _fahrwerk(r):
    for m, linien in (("SACHS", ["Super Touring", "Advantage"]), ("BILSTEIN", ["B4 Gasdruck", "B6 Sport"])):
        for linie in linien:
            for achse in ("Vorderachse", "Hinterachse"):
                for seite in ("links", "rechts", "beidseitig"):
                    for bau in ("Stoßdämpfer Zweirohr-Gasdruck", "Federbein") if achse == "Vorderachse" else ("Stoßdämpfer Zweirohr-Gasdruck",):
                        for l in range(300, 620, 10):
                            yield (m, f"{bau} {linie}, {achse} {seite}, Einbaulänge {l} mm", "Stk",
                                   (28 if "Sport" not in linie else 62) + l * 0.09, False, 0)
    for m in ("LEMFÖRDER", "febi bilstein"):
        for achse in ("Vorderachse", "Hinterachse"):
            for seite in ("links", "rechts", "beidseitig"):
                for l in range(90, 425, 5):
                    yield m, f"Koppelstange {achse} {seite}, Länge {l} mm", "Stk", 5.5 + l * 0.04, False, 0
    for m in ("ContiTech", "Gates"):
        for wp in ("Zahnriemensatz", "Zahnriemensatz mit Wasserpumpe"):
            for zaehne in range(100, 182, 2):
                for breite in (20, 23, 25, 30):
                    yield (m, f"{wp}, {zaehne} Zähne, Breite {breite} mm", "Satz",
                           (38 if "Wasser" not in wp else 85) + zaehne * 0.45, False, 0)
        for profil in ("4PK", "5PK", "6PK", "7PK", "8PK"):
            for l in range(700, 2620, 10):
                yield m, f"Keilrippenriemen {profil} {l}", "Stk", 4.5 + l * 0.006 + int(profil[0]) * 0.6, False, 0


def _reifen(r):
    groessen = [("195/65 R15", ["91H", "95H XL"], 58), ("205/55 R16", ["91V", "94V XL"], 66), ("225/45 R17", ["91Y", "94Y XL"], 82)]
    modelle = [("Continental", "PremiumContact 7", "Sommerreifen", 1.18), ("Continental", "EcoContact 6", "Sommerreifen", 1.12),
               ("Continental", "WinterContact TS 870", "Winterreifen", 1.2), ("Michelin", "Primacy 4+", "Sommerreifen", 1.22),
               ("Michelin", "Alpin 6", "Winterreifen", 1.25), ("Hankook", "Ventus Prime 4", "Sommerreifen", 0.9),
               ("Hankook", "Kinergy Eco 2", "Sommerreifen", 0.82), ("Hankook", "Winter i*cept RS3", "Winterreifen", 0.92),
               ("Michelin", "Pilot Sport 5", "Sommerreifen", 1.35), ("Continental", "WinterContact TS 860 S", "Winterreifen", 1.3)]
    for m, modell, art, faktor in modelle:
        for groesse, indizes, preis in groessen:
            for idx in indizes:
                if idx.startswith("91H") and "Winter" in art:
                    idx = "91T"
                yield m, f"{art} {modell} {groesse} {idx}", "Stk", preis * faktor, False, 0


def _zubehoer(r):
    for ventil, preis in (("Gummiventil TR413", 0.35), ("Gummiventil TR414", 0.4), ("Gummiventil TR414 verchromte Kappe", 0.6),
                          ("Metallventil Klemmventil 11,3 mm", 2.1), ("Metallventil Klemmventil 16 mm", 2.4)):
        for pack, menge in (("Stück", 1), ("100er-Pack", 85)):
            yield "Schrader", f"Reifenventil {ventil}, {pack}", "Stk" if menge == 1 else "Pack", preis * menge, True, 0
    for gew in ("M12x1,25", "M12x1,5", "M14x1,5", "M14x1,25"):
        for bund in ("Kegelbund 60°", "Kugelbund R12", "Kugelbund R13", "Kugelbund R14", "Flachbund mit Scheibe"):
            for l in range(22, 62, 2):
                for sw in (17, 19):
                    for farbe, aufpreis in (("verzinkt", 0), ("schwarz", 0.35)):
                        yield ("febi bilstein", f"Radschraube {gew} × {l} mm, {bund}, SW {sw}, {farbe}", "Stk",
                               0.9 + l * 0.02 + aufpreis, l < 32, 0)
        for bund in ("Kegelbund 60°", "Kugelbund R12"):
            for sw in (17, 19):
                yield "febi bilstein", f"Radmutter {gew}, {bund}, SW {sw}", "Stk", 0.8, True, 0
    for gebinde, preis, laden in (("5 l mit Ausgießer", 4.9, True), ("10 l mit Ausgießer", 7.9, True), ("20 l Kanister", 12.9, False),
                                  ("210 l Fass", 89, False), ("1.000 l IBC-Container", 290, False)):
        for m in ("Liqui Moly", "Castrol"):
            yield m, f"AdBlue Harnstofflösung (ISO 22241), {gebinde}", "Stk", preis, laden, 0
    for art in ("Mini", "Standard", "Maxi"):
        for a in (5, 7.5, 10, 15, 20, 25, 30, 40):
            for pack, menge in (("Einzeln", 1), ("10er-Pack", 8)):
                yield "Bosch", f"Flachstecksicherung {art} {_komma(a)} A, {pack}", "Stk", 0.18 * menge, True, 0


GENERATOREN = {"Filter": _filter, "Bremsen": _bremsen, "Öle & Flüssigkeiten": _oele, "Zündung & Elektrik": _elektrik,
               "Wischer": _wischer, "Fahrwerk & Antrieb": _fahrwerk, "Reifen": _reifen, "Zubehör & Kleinteile": _zubehoer}


def artikel_katalog(anzahl=10000):
    """-> Liste von Dicts (deterministisch). Quoten je Warengruppe, Rest wird mit Fahrwerk/Filter aufgefüllt."""
    r = random.Random(SEED)
    pools = {}
    for gruppe, gen in GENERATOREN.items():
        kandidaten = list(dict.fromkeys(gen(r)))  # Dubletten raus, Reihenfolge stabil
        r.shuffle(kandidaten)
        pools[gruppe] = kandidaten
    faktor = anzahl / sum(QUOTEN.values())
    auswahl = {g: pools[g][:max(1, round(QUOTEN[g] * faktor))] for g in GENERATOREN}
    rest = anzahl - sum(len(v) for v in auswahl.values())
    for g in ("Fahrwerk & Antrieb", "Filter", "Bremsen", "Zündung & Elektrik"):
        if rest <= 0:
            break
        dazu = pools[g][len(auswahl[g]):len(auswahl[g]) + rest]
        auswahl[g] += dazu
        rest -= len(dazu)
    while rest < 0:  # Rundung über der Zielzahl: in der größten Gruppe kürzen
        groesste = max(auswahl, key=lambda g: len(auswahl[g]))
        auswahl[groesste].pop()
        rest += 1
    ergebnis, nr = [], 0
    for gruppe, liste in auswahl.items():
        kuerzel, haupt, zweit, regal = GRUPPEN[gruppe]
        liste.sort(key=lambda k: (k[0], k[1]))
        for i, (hersteller, bezeichnung, einheit, ek, laden, pfand) in enumerate(liste, 1):
            nr += 1
            ek = _d(ek * r.uniform(0.92, 1.08))
            marge = Decimal(str(r.uniform(0.25, 0.45)))
            vk = _d(ek / (1 - marge))
            mindest = r.choice([1, 2, 2, 3, 4, 5, 6, 8, 10]) if ek < 60 else r.choice([1, 1, 2, 2, 3])
            bestand = r.randint(mindest + 2, mindest + 30) if r.random() > 0.12 else r.randint(1, mindest + 1)
            bestellmenge = r.choice([1, 2, 5, 10]) if ek < 30 else r.choice([1, 2])
            ergebnis.append({
                "artikelnummer": f"{kuerzel}-{i:05d}", "ean": demo_ean(nr), "bezeichnung": bezeichnung[:200],
                "hersteller": hersteller, "warengruppe": gruppe, "einheit": einheit, "ek": ek, "vk": vk,
                "pfand": Decimal(pfand or 0), "bestand": bestand, "mindest": mindest, "bestellmenge": bestellmenge,
                "laden": laden, "regal": regal, "lieferant": haupt,
                "zweitlieferant": zweit if zweit and r.random() < 0.2 else None, "testfall": "",
            })
    _testfaelle(ergebnis)
    return ergebnis


def _testfaelle(liste):
    """Feste Testfälle auf gut auffindbare Artikel legen (Art.-Nr. stehen auch in der Notiz und in artikel.csv)."""
    def nimm(gruppe, nummer):
        kuerzel = GRUPPEN[gruppe][0]
        return next((a for a in liste if a["artikelnummer"] == f"{kuerzel}-{nummer:05d}"), None)

    def setze(a, text, **werte):
        if a is None:
            return
        a.update(werte)
        a["testfall"] = (a["testfall"] + "; " if a["testfall"] else "") + text

    for g, n in (("Filter", 1), ("Bremsen", 1), ("Zündung & Elektrik", 1), ("Fahrwerk & Antrieb", 1), ("Wischer", 1)):
        setze(nimm(g, n), "Bestand 0 -> automatische Nachbestellung", bestand=0)
    for g, n in (("Filter", 2), ("Bremsen", 2), ("Öle & Flüssigkeiten", 2)):
        a = nimm(g, n)
        if a:
            setze(a, "knapp über Mindestbestand", mindest=5, bestand=6)
    for g, n, aufschlag in (("Filter", 3, "1.08"), ("Bremsen", 3, "1.10")):
        a = nimm(g, n)
        if a:
            setze(a, "Marge unter 10 %", vk=_d(a["ek"] * Decimal(aufschlag)))
    a = nimm("Zündung & Elektrik", 3)
    if a:
        setze(a, "VK unter EK", vk=_d(a["ek"] * Decimal("0.92")))
    for g, n in (("Zubehör & Kleinteile", 1), ("Wischer", 2)):
        setze(nimm(g, n), "ohne Lieferant", lieferant=None, zweitlieferant=None)
    for g, n in (("Filter", 4), ("Bremsen", 4), ("Fahrwerk & Antrieb", 2)):
        setze(nimm(g, n), "ohne EAN (Art.-Nr. per Hand)", ean="")


# ---------------------------------------------------------------------------------------------------------------
# Kunden: komplett erfunden. Telefon = „Drama Numbers“ der Bundesnetzagentur.

FESTNETZ = ["030 23125{:03d}", "069 90009{:03d}", "040 66969{:03d}", "0221 4710{:03d}", "089 99998{:03d}"]
MOBIL = ["0171 39200{:02d}", "0176 040690{:02d}"]

KUNDEN = [
    # schluessel, typ, name, zusatz, strasse, plz, ort, kanal, zahlungsart, sepa, sammel
    ("k01", "privat", "Lena Hoffbauer", "", "Lindenweg 14", "48143", "Münster", "email", "bar", False, ""),
    ("k02", "privat", "Jonas Brettschneider", "", "Am Kastanienhain 3", "48155", "Münster", "whatsapp", "karte", False, ""),
    ("k03", "privat", "Mira Feldkamp", "", "Brunnenstraße 27", "48147", "Münster", "keiner", "bar", False, ""),
    ("k04", "privat", "Tobias Wennemann", "", "Ahornallee 8", "48149", "Münster", "email", "rechnung", False, ""),
    ("k05", "privat", "Sabine Overkamp", "", "Mühlenbach 41", "48291", "Telgte", "whatsapp", "lastschrift", True, ""),
    ("k06", "privat", "Kemal Aydemir", "", "Gartenstraße 5", "48165", "Münster", "email", "karte", False, ""),
    ("k07", "privat", "Anna-Lena Rosendahl", "", "Bergstraße 19", "48268", "Greven", "keiner", "bar", False, ""),
    ("k08", "privat", "Peter Hülsbusch", "", "Wiesengrund 2", "48231", "Warendorf", "email", "lastschrift", True, ""),
    ("k09", "privat", "Julia Terhorst", "", "Eichenkamp 11", "48163", "Münster", "whatsapp", "karte", False, ""),
    ("k10", "privat", "Michael Kortenbrede", "", "Sonnenhang 6", "48308", "Senden", "keiner", "rechnung", False, ""),
    ("k11", "privat", "Svenja Lammersmann", "", "Kirchplatz 1a", "48159", "Münster", "email", "bar", False, ""),
    ("k12", "privat", "Daniel Ostendorp", "", "Feldweg 23", "48161", "Münster", "whatsapp", "karte", False, ""),
    ("k13", "privat", "Ingrid Schulze-Beckum", "", "Parkallee 30", "48151", "Münster", "keiner", "bar", False, ""),
    ("k14", "privat", "Marco Venhaus", "", "Hohe Geest 52", "48165", "Münster", "email", "rechnung", False, ""),
    ("k15", "firma", "Pflegedienst Lindenhof Demo GmbH", "Frau Bergmann (Fuhrpark)", "Lindenhofstraße 4", "48145", "Münster",
     "email", "lastschrift", True, "monat"),
    ("k16", "firma", "Taxi-Zentrale Aasee Demo", "Herr Okafor", "Bahnhofsplatz 9", "48143", "Münster", "whatsapp", "lastschrift", True, "monat"),
    ("k17", "firma", "Haustechnik Brinkhaus Demo e.K.", "Herr Brinkhaus", "Handwerkerhof 12", "48157", "Münster", "email",
     "lastschrift", True, "monat"),
    ("k18", "firma", "Autovermietung Prinzipalmarkt Demo GmbH", "Frau Nguyen (Disposition)", "Ludgeristraße 80", "48143",
     "Münster", "email", "rechnung", False, ""),
    ("k19", "firma", "Kurierdienst Westfalen Express Demo", "Herr Wolters", "Gewerbestraße 17", "48249", "Dülmen", "keiner",
     "rechnung", False, ""),
    ("k20", "firma", "Gartenbau Grünwerk Demo GbR", "Frau Pieper", "Gärtnerweg 3", "48346", "Ostbevern", "whatsapp", "karte",
     False, ""),
]

# Fahrzeuge: (kunde, kennzeichen, hersteller, modell+motor, kraftstoff, kw, ccm, erstzulassung, km, reifen, hu-offset-Monate)
# hu-offset: Monate ab heute; negativ = überfällig. Klar erfundene FIN (Präfix „DEM“, keine echte Herstellerkennung).
FAHRZEUGE = [
    ("k01", "MS-LH 214", "VW", "Golf VIII 1.5 eTSI", "Benzin", 110, 1498, "2021-03", 38400, "205/55 R16", 15),
    ("k02", "MS-JB 77", "Opel", "Corsa F 1.2", "Benzin", 55, 1199, "2020-06", 51200, "195/65 R15", 1),
    ("k03", "MS-MF 3091", "Renault", "Clio V TCe 90", "Benzin", 67, 999, "2022-01", 22800, "195/65 R15", 13),
    ("k04", "MS-TW 820", "Skoda", "Octavia IV Combi 2.0 TDI", "Diesel", 110, 1968, "2020-11", 112300, "205/55 R16", 2),
    ("k05", "WAF-SO 55", "Toyota", "Yaris Hybrid 1.5", "Hybrid (Benzin/Elektro)", 68, 1490, "2021-09", 29700, "195/65 R15", 9),
    ("k06", "MS-KY 1903", "Hyundai", "i30 1.0 T-GDI", "Benzin", 88, 998, "2019-05", 74100, "205/55 R16", -1),
    ("k07", "ST-AR 412", "Fiat", "Panda 1.0 Hybrid", "Hybrid (Benzin/Elektro)", 51, 999, "2022-07", 18200, "175/65 R14", 19),
    ("k08", "WAF-PH 66", "Mercedes-Benz", "C 220 d T-Modell", "Diesel", 147, 1993, "2019-02", 128900, "225/45 R17", 6),
    ("k09", "MS-JT 5", "VW", "Polo VI 1.0 TSI", "Benzin", 70, 999, "2018-08", 86400, "195/65 R15", 1),
    ("k10", "COE-MK 731", "Ford", "Focus IV 1.0 EcoBoost", "Benzin", 92, 999, "2019-10", 67300, "205/55 R16", 11),
    ("k11", "MS-SL 2207", "Seat", "Leon IV 1.5 TSI", "Benzin", 96, 1498, "2021-05", 33100, "225/45 R17", 17),
    ("k12", "MS-DO 404", "BMW", "320d Touring (G21)", "Diesel", 140, 1995, "2020-02", 96500, "225/45 R17", 4),
    ("k13", "MS-IS 1960", "Audi", "A3 Sportback 30 TFSI", "Benzin", 81, 999, "2021-12", 21400, "205/55 R16", 24),
    ("k14", "MS-MV 88", "VW", "ID.3 Pro (58 kWh)", "Elektro", 150, None, "2022-04", 41800, "215/55 R18", 16),
    ("k14", "MS-MV 89", "Ford", "Fiesta 1.1", "Benzin", 55, 1084, "2018-03", 92700, "195/65 R15", 7),
    ("k15", "MS-PL 101", "VW", "Caddy 2.0 TDI", "Diesel", 90, 1968, "2021-06", 68200, "205/55 R16", 8),
    ("k15", "MS-PL 102", "VW", "Polo VI 1.0", "Benzin", 59, 999, "2020-09", 82100, "195/65 R15", 10),
    ("k15", "MS-PL 103", "Toyota", "Yaris 1.0 VVT-i", "Benzin", 53, 998, "2019-04", 104900, "195/65 R15", 3),
    ("k15", "MS-PL 104", "Opel", "Corsa F 1.2", "Benzin", 55, 1199, "2022-02", 39800, "195/65 R15", 14),
    ("k16", "MS-TX 1", "Mercedes-Benz", "E 220 d", "Diesel", 143, 1950, "2019-07", 286400, "225/45 R17", 5),
    ("k16", "MS-TX 2", "Skoda", "Octavia IV Combi 2.0 TDI", "Diesel", 110, 1968, "2020-08", 241300, "205/55 R16", 12),
    ("k16", "MS-TX 3", "Toyota", "Corolla Touring Sports 1.8 Hybrid", "Hybrid (Benzin/Elektro)", 90, 1798, "2021-01",
     198700, "205/55 R16", 20),
    ("k17", "MS-HB 310", "Ford", "Transit Custom 2.0 EcoBlue", "Diesel", 96, 1995, "2019-11", 143200, "215/65 R16 C", 6),
    ("k17", "MS-HB 311", "Mercedes-Benz", "Sprinter 314 CDI", "Diesel", 105, 2143, "2018-05", 178500, "235/65 R16 C", 4),
    ("k17", "MS-HB 312", "Fiat", "Ducato 2.3 MultiJet", "Diesel", 103, 2287, "2020-03", 121900, "215/70 R15 C", 18),
    ("k18", "MS-AV 501", "VW", "Passat Variant 2.0 TDI", "Diesel", 110, 1968, "2022-03", 48600, "215/55 R17", 21),
    ("k18", "MS-AV 502", "Audi", "A4 Avant 35 TDI", "Diesel", 120, 1968, "2021-10", 61300, "225/50 R17", 13),
    ("k18", "MS-AV 503", "Opel", "Astra L 1.2 Turbo", "Benzin", 96, 1199, "2023-01", 24900, "205/55 R16", 22),
    ("k19", "COE-WE 77", "Ford", "Transit 2.0 EcoBlue", "Diesel", 96, 1995, "2020-05", 209800, "235/65 R16 C", 9),
    ("k20", "WAF-GW 12", "VW", "Caddy 2.0 TDI", "Diesel", 75, 1968, "2018-09", 151200, "205/55 R16", 4),
]


def fin(i, hersteller):
    """17 Zeichen, offensichtlich erfunden: „DEM“ + Kürzel + laufende Nummer (ohne I, O, Q)."""
    kurz = "".join(c for c in hersteller.upper() if c.isalpha() and c not in "IOQ")[:3].ljust(3, "X")
    return f"DEM{kurz}ZZZ{i:08d}"[:17]


def hu_datum(monate, heute=None):
    heute = heute or date.today()
    m = heute.month - 1 + monate
    return date(heute.year + m // 12, m % 12 + 1, 1)


def einwilligung_datum(i, heute=None):
    return (heute or date.today()) - timedelta(days=40 + i * 23)
