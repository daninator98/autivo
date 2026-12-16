"""Legt Demo-Benutzer, Beispielartikel, Kunden und Lagerbestand an – nur für Test und Vorführung."""
import secrets
from decimal import Decimal as D

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from artikel.models import Artikel
from kern.models import Firma
from kern.rollen import BUERO, CHEF, LAGER, THEKE, WERKSTATT
from kunden.models import Kunde
from lager.models import Lagerbewegung, Lagerplatz, buchen

ARTIKEL = [
    # nummer, bezeichnung, hersteller, herst.-nr., warengruppe, ek, vk, pfand, mindest, bestand, platz
    ("BR-1001", "Bremsbelagsatz Vorderachse", "Musterbrems", "MB-4471", "Bremse", "24.10", "46.90", "0", "4", "12", "A-01-01"),
    ("BR-1002", "Bremsscheibe vorne belüftet 288 mm", "Musterbrems", "MB-2880", "Bremse", "31.50", "59.90", "0", "4", "6", "A-01-02"),
    ("BR-1003", "Bremsflüssigkeit DOT 4, 1 l", "Fluidwerk", "FW-DOT4-1", "Bremse", "5.20", "11.90", "0", "10", "24", "A-01-03"),
    ("FI-2001", "Ölfilter", "Filterhaus", "FH-OF115", "Filter", "4.30", "9.90", "0", "10", "35", "B-02-01"),
    ("FI-2002", "Luftfilter", "Filterhaus", "FH-LF220", "Filter", "7.80", "16.90", "0", "6", "3", "B-02-02"),
    ("FI-2003", "Innenraumfilter mit Aktivkohle", "Filterhaus", "FH-IK310", "Filter", "9.60", "21.90", "0", "6", "8", "B-02-03"),
    ("OE-3001", "Motoröl 5W-30 longlife, 5 l", "Ölmeister", "OM-530LL-5", "Öle", "21.00", "39.90", "0", "8", "14", "C-01-01"),
    ("BA-4001", "Starterbatterie 12 V 70 Ah", "Voltastart", "VS-70AGM", "Elektrik", "68.00", "119.00", "7.50", "3", "5", "D-01-01"),
    ("BA-4002", "Starterbatterie 12 V 95 Ah", "Voltastart", "VS-95AGM", "Elektrik", "92.00", "159.00", "7.50", "2", "1", "D-01-02"),
    ("ZK-5001", "Zündkerze Iridium", "Funkentech", "FT-IR7", "Zündung", "6.90", "14.50", "0", "16", "40", "E-01-01"),
    ("AN-6001", "Lichtmaschine 140 A (Austauschteil)", "Voltastart", "VS-LM140", "Elektrik", "189.00", "289.00", "60.00", "1", "2", "D-02-01"),
    ("WI-7001", "Scheibenwischer-Set 600/400 mm", "Klarsicht", "KS-6040", "Zubehör", "11.20", "24.90", "0", "6", "4", "F-01-01"),
]

KUNDEN = [
    (Kunde.WERKSTATT, "Kfz-Werkstatt Beispiel GmbH", "Herr Muster", "Industriestraße 12", "12345", "Musterstadt", "10", 30),
    (Kunde.WERKSTATT, "Autoservice Probe", "Frau Test", "Ringweg 3", "12346", "Beispielhausen", "8", 14),
    (Kunde.PRIVAT, "Max Mustermann", "", "Hauptstraße 1", "12345", "Musterstadt", "0", None),
]


PREISLISTEN = {
    # Fiktive Demo-Großhändler: (lief.-artnr, bezeichnung, hersteller, herstellernr, ek, verfügbar, lieferzeit)
    "Großhandel Nord (Demo)": [
        ("N-88201", "Bremsbelagsatz VA", "Musterbrems", "MB 4471", "23.40", "12", ""),
        ("N-88202", "Bremsscheibe belüftet 288mm", "Musterbrems", "MB-2880", "30.90", "4", ""),
        ("N-11873", "Luftfilter", "Filterhaus", "FH-LF220", "7.40", "30", ""),
        ("N-55120", "Batterie 70Ah AGM", "Voltastart", "VS-70AGM", "66.50", "0", ""),
        ("N-55121", "Batterie 95Ah AGM", "Voltastart", "VS-95AGM", "90.10", "3", ""),
        ("N-71002", "Wischerblatt-Set 600/400", "Klarsicht", "KS-6040", "10.80", "25", ""),
        ("N-30440", "Kraftstofffilter Diesel", "Filterhaus", "FH-KF410", "12.20", "8", ""),
    ],
    "Teile-Express (Demo)": [
        ("TX-4471", "Bremsbeläge vorne", "Musterbrems", "MB4471", "24.90", "40", "0"),
        ("TX-0220", "Luftfilter", "Filterhaus", "FH LF 220", "7.95", "12", "0"),
        ("TX-7070", "Starterbatterie 70Ah", "Voltastart", "VS-70AGM", "67.80", "6", "0"),
        ("TX-9595", "Starterbatterie 95Ah", "Voltastart", "VS-95AGM", "93.00", "2", "0"),
        ("TX-6040", "Scheibenwischer 600+400", "Klarsicht", "KS-6040", "11.60", "9", "0"),
        ("TX-3044", "Kraftstofffilter", "Filterhaus", "FH-KF410", "11.70", "0", "0"),
    ],
}


class Command(BaseCommand):
    help = "Füllt die Datenbank mit Demo-Daten (Benutzer, Artikel, Kunden, Lagerbestand, Lieferanten)."

    def _einkauf(self):
        from einkauf.logik import preisliste_importieren
        from einkauf.models import Lieferant

        for i, (name, zeilen) in enumerate(PREISLISTEN.items()):
            l, neu = Lieferant.objects.get_or_create(name=name, defaults={
                "email_bestellung": f"bestellung@{'nord' if i == 0 else 'express'}.example",
                "anbindung": Lieferant.EMAIL, "lieferzeit_tage": 1 if i == 0 else 0, "prioritaet": 1 if i == 0 else 2,
                "kundennummer": "D-4711" if i == 0 else "TX-0815", "ansprechpartner": "Demo-Außendienst",
            })
            if not neu:
                continue
            csv = "lieferanten_artnr;bezeichnung;hersteller;herstellernummer;ek_netto;verfuegbar;lieferzeit_tage\n"
            csv += "\n".join(";".join(z) for z in zeilen)
            preisliste_importieren(l, csv.encode("utf-8"))

    @transaction.atomic
    def handle(self, *args, **options):
        call_command("einrichten")
        firma = Firma.laden()
        if firma.name == "Mein Teilehandel":
            firma.name, firma.strasse, firma.plz, firma.ort = "Autoteile Demo", "Werkstattweg 5", "12345", "Musterstadt"
            firma.telefon, firma.steuernummer = "01234 56789", "123/456/78901"
            firma.bank, firma.iban = "Musterbank", "DE00 0000 0000 0000 0000 00"
            firma.save()

        zugaenge = []
        for name, rolle, vorname in [("chef", CHEF, "Chef"), ("theke", THEKE, "Theke"), ("lager", LAGER, "Lager"), ("buero", BUERO, "Büro"),
                                     ("werkstatt", WERKSTATT, "Werkstatt")]:
            if User.objects.filter(username=name).exists():
                continue
            passwort = secrets.token_urlsafe(9)
            user = User.objects.create_user(name, password=passwort, first_name=vorname)
            if rolle == CHEF:
                user.is_staff = True
                user.is_superuser = True
                user.save()
            user.groups.add(Group.objects.get(name=rolle))
            zugaenge.append(f"{name:<8} Rolle {rolle:<6} Passwort: {passwort}")

        for nr, bez, herst, hnr, wg, ek, vk, pfand, mind, bestand, platz in ARTIKEL:
            if Artikel.objects.filter(artikelnummer=nr).exists():
                continue
            lp, _ = Lagerplatz.objects.get_or_create(bezeichnung=platz)
            a = Artikel.objects.create(
                artikelnummer=nr, bezeichnung=bez, hersteller=herst, herstellernummer=hnr, warengruppe=wg,
                ek_netto=D(ek), vk_netto=D(vk), pfand_netto=D(pfand), mindestbestand=D(mind), standard_lagerplatz=lp,
            )
            buchen(a, D(bestand), Lagerbewegung.ZUGANG, "Anfangsbestand (Demo)", lp)

        for typ, name, zusatz, strasse, plz, ort, rabatt, ziel in KUNDEN:
            if not Kunde.objects.filter(name=name).exists():
                Kunde.objects.create(typ=typ, name=name, zusatz=zusatz, strasse=strasse, plz=plz, ort=ort,
                                     rabatt_prozent=D(rabatt), zahlungsziel_tage=ziel)

        self._einkauf()
        self._werkstatt()

        if zugaenge:
            datei = settings.BASE_DIR / "daten" / "demo-zugaenge.txt"
            datei.parent.mkdir(exist_ok=True)
            with open(datei, "a", encoding="utf-8") as f:
                f.write("Demo-Zugänge (nur zum Testen, vor dem Echtbetrieb löschen!)\n")
                f.write("\n".join(zugaenge) + "\n\n")
            self.stdout.write(self.style.SUCCESS(f"Demo-Benutzer angelegt, Zugangsdaten in {datei}"))
        self.stdout.write(self.style.SUCCESS("Beispieldaten angelegt."))

    def _werkstatt(self):
        """Demo-Reifenlager: 2 Regale mit Plätzen und einige eingelagerte Sätze."""
        from kunden.models import Fahrzeug
        from werkstatt import reifen
        from werkstatt.models import Reifensatz, lies_dimension

        reifen.lagerorte_anlegen("A", 1, 2, 3, 4)
        if Reifensatz.objects.exists():
            return
        demo = [("Max Mustermann", "MS-AB 123", "VW", "Golf 7", Reifensatz.SOMMER, "205/55 R16 91V", "Continental", "6.5"),
                ("Max Mustermann", "MS-CD 456", "Opel", "Corsa E", Reifensatz.WINTER, "185/65 R15 88T", "Michelin", "3.4")]
        kunden = list(Kunde.objects.order_by("pk"))
        for i, (name, kz, herst, modell, saison, dim, rh, profil) in enumerate(demo):
            kunde = Kunde.objects.filter(name=name).first() or (kunden[i % len(kunden)] if kunden else None)
            if kunde is None:
                return
            fz, _ = Fahrzeug.objects.get_or_create(kunde=kunde, kennzeichen=kz, defaults={"hersteller": herst, "modell": modell})
            satz = Reifensatz(kunde=kunde, fahrzeug=fz, saison=saison, hersteller=rh, dot="2322",
                              mit_felgen=True, felgenart="alu" if i == 0 else "stahl",
                              **{f: D(profil) for f in reifen.PROFILFELDER})
            for feld, wert in lies_dimension(dim).items():
                setattr(satz, feld, wert)
            reifen.einlagern(satz, benutzer=None, notiz="Demo")
