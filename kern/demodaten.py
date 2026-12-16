"""Demo-Daten anlegen, als CSV ausgeben und mit einem Befehl/Knopf wieder löschen.

Kennzeichen: jeder angelegte Datensatz steht in `kern.DemoDatensatz` (Schlüssel -> Tabelle + ID). Das Seed-Skript ist
mehrfach ausführbar: Was schon da ist (gleicher Schlüssel), wird übersprungen.

Löschen hält die GoBD ein: Demo-Belege, die nur zum Vorführen dienen (Entwürfe, Angebote, Aufträge, vom Skript angelegte
Belege), werden entfernt. Wurde ein Demo-Artikel oder -Kunde inzwischen in einem echten abgeschlossenen Beleg verwendet
(Lieferschein, Rechnung, Gutschrift, Kassenbon), bleibt er erhalten und wird nur deaktiviert – mit Hinweis.
"""
import csv
import random
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from . import demokatalog as kat
from .models import DemoDatensatz, Protokoll

CSV_ORDNER = Path(settings.BASE_DIR) / "demo-daten"
LS_NUMMER = "DEMO-LS-1001"
MIN_FUER_VORGAENGE = 2000


class DemoFehler(Exception):
    pass


# --- Kennzeichen ---------------------------------------------------------------------------------------------------

def _ct(modell):
    return ContentType.objects.get_for_model(modell)


def merken(obj, schluessel):
    DemoDatensatz.objects.get_or_create(schluessel=schluessel[:80],
                                        defaults={"content_type": _ct(type(obj)), "objekt_id": obj.pk})
    return obj


def gemerkt(schluessel, modell):
    zeile = DemoDatensatz.objects.filter(schluessel=schluessel).first()
    return modell.objects.filter(pk=zeile.objekt_id).first() if zeile else None


def demo_ids(modell):
    return set(DemoDatensatz.objects.filter(content_type=_ct(modell)).values_list("objekt_id", flat=True))


def ist_demo(obj):
    return obj is not None and DemoDatensatz.objects.filter(content_type=_ct(type(obj)), objekt_id=obj.pk).exists()


def zaehlen():
    """-> {Tabellenname: Anzahl} der gemerkten Demo-Datensätze."""
    namen = {ct.pk: str(ct.model_class()._meta.verbose_name_plural) for ct in ContentType.objects.filter(
        pk__in=DemoDatensatz.objects.values("content_type"))}
    zahl = Counter(ct for ct, _ in set(DemoDatensatz.objects.values_list("content_type", "objekt_id")))
    return {namen[k]: v for k, v in sorted(zahl.items(), key=lambda x: -x[1]) if k in namen}


def _benutzer():
    return User.objects.filter(is_active=True, is_superuser=True).order_by("pk").first()


def _weg(qs):
    """Löscht und zählt nur die Datensätze der Tabelle selbst (ohne mitgelöschte Unterdatensätze)."""
    return qs.delete()[1].get(qs.model._meta.label, 0)


def _log(ausgabe, text):
    if ausgabe:
        ausgabe(text)


# --- Anlegen -------------------------------------------------------------------------------------------------------

@transaction.atomic
def anlegen(anzahl=10000, vorgaenge=True, csv_schreiben=True, ausgabe=None):
    """Seed-Skript. -> dict mit Anzahl je Bereich (nur neu angelegte)."""
    if vorgaenge and anzahl < MIN_FUER_VORGAENGE:
        raise DemoFehler(f"Für die Vorgänge braucht es mindestens {MIN_FUER_VORGAENGE} Artikel (oder --ohne-vorgaenge).")
    benutzer = _benutzer()
    erg = Counter()
    lieferanten = _lieferanten(erg)
    _log(ausgabe, f"Lieferanten: {len(lieferanten)}")
    katalog = kat.artikel_katalog(anzahl)
    artikel = _artikel(katalog, lieferanten, erg)
    _log(ausgabe, f"Artikel: {len(artikel)} (neu {erg['artikel']})")
    kunden = _kunden(erg)
    fahrzeuge = _fahrzeuge(kunden, erg)
    _log(ausgabe, f"Kunden: {len(kunden)}, Fahrzeuge: {len(fahrzeuge)}")
    if vorgaenge:
        _vorgaenge(katalog, artikel, lieferanten, kunden, fahrzeuge, benutzer, erg)
        _log(ausgabe, "Vorgänge: Aufträge, Lieferantenbestellungen, Lieferschein, Termine, Reifensätze, Nachbestellung")
    if sum(erg.values()):
        Protokoll.objects.create(benutzer=benutzer, aktion="angelegt", modell="Demo-Daten", objekt_id="demo",
                                 objekt_text="Demo-Daten angelegt (manage.py demo_anlegen)", aenderungen=dict(erg))
    if csv_schreiben:
        dateien = csv_export()
        _log(ausgabe, "CSV: " + ", ".join(p.name for p in dateien))
    return {k: v for k, v in erg.items() if v}


def _lieferanten(erg):
    from einkauf.models import Lieferant

    ergebnis = {}
    for i, (s, name, nr, strasse, plz, ort, email, tage, prefix) in enumerate(kat.LIEFERANTEN):
        l = gemerkt(f"lieferant:{s}", Lieferant)
        if l is None:
            l, neu = Lieferant.objects.get_or_create(name=name, defaults=dict(
                typ=Lieferant.GROSSHAENDLER, lieferantennummer=nr, strasse=strasse, plz=plz, ort=ort,
                email_bestellung=email, anbindung=Lieferant.EMAIL, lieferzeit_tage=tage, prioritaet=i + 1,
                telefon=kat.FESTNETZ[i % 5].format(900 + i), kundennummer=f"AUT-{4711 + i}",
                ansprechpartner="Innendienst (Demo)", notiz="Demo-Lieferant – fiktive Firma, Adresse und E-Mail."))
            if neu:
                merken(l, f"lieferant:{s}")
                erg["lieferanten"] += 1
        ergebnis[s] = l
    return ergebnis


def _plaetze(katalog, erg):
    """Ladenregal (LADEN) und Lagerplätze je Warengruppe: Regal-Fach, z. B. F03-07."""
    from einkauf.annahme import laden_platz
    from lager.models import Lagerplatz

    laden_vorher = Lagerplatz.objects.filter(bezeichnung="LADEN").exists()
    laden = laden_platz()
    if not laden_vorher:
        merken(laden, "lagerplatz:LADEN")
    zaehler, je_artikel = Counter(), {}
    for a in katalog:
        if a["laden"]:
            je_artikel[a["artikelnummer"]] = "LADEN"
            continue
        n = zaehler[a["regal"]]
        zaehler[a["regal"]] += 1
        fach = n // 25
        je_artikel[a["artikelnummer"]] = f"{a['regal']}{fach // 10 + 1:02d}-{fach % 10 + 1:02d}"
    namen = set(je_artikel.values()) - {"LADEN"}
    vorhanden = set(Lagerplatz.objects.filter(bezeichnung__in=namen).values_list("bezeichnung", flat=True))
    Lagerplatz.objects.bulk_create([Lagerplatz(bezeichnung=n, beschreibung="Demo-Lagerplatz") for n in sorted(namen - vorhanden)])
    plaetze = {p.bezeichnung: p for p in Lagerplatz.objects.filter(bezeichnung__in=namen | {"LADEN"})}
    for n in namen - vorhanden:
        merken(plaetze[n], f"lagerplatz:{n}")
        erg["lagerplaetze"] += 1
    return {nr: plaetze[name] for nr, name in je_artikel.items()}


def _artikel(katalog, lieferanten, erg):
    from artikel.marken import marke_normal
    from artikel.models import Artikel
    from einkauf.models import Lieferantenartikel
    from lager.models import Lagerbewegung

    platz = _plaetze(katalog, erg)
    schon = set(DemoDatensatz.objects.filter(schluessel__startswith="artikel:").values_list("schluessel", flat=True))
    belegt = set(Artikel.objects.filter(artikelnummer__in=[a["artikelnummer"] for a in katalog])
                 .values_list("artikelnummer", flat=True))
    neu = [a for a in katalog if f"artikel:{a['artikelnummer']}" not in schon and a["artikelnummer"] not in belegt]
    objekte = []
    for a in neu:
        notiz = "Demo-Artikel (fiktiv, keine Fahrzeugzuordnung)." + (f" TESTFALL: {a['testfall']}" if a["testfall"] else "")
        obj = Artikel(
            artikelnummer=a["artikelnummer"], bezeichnung=a["bezeichnung"], hersteller=marke_normal(a["hersteller"])[:100],
            ean=a["ean"], warengruppe=a["warengruppe"], einheit=a["einheit"], ek_netto=a["ek"], vk_netto=a["vk"],
            steuersatz=Decimal("19.00"), pfand_netto=a["pfand"], mindestbestand=a["mindest"],
            idealbestand=a["mindest"] * 2, auto_bestellmenge=a["bestellmenge"],
            hauptlieferant=lieferanten.get(a["lieferant"]) if a["lieferant"] else None,
            standard_lagerplatz=platz[a["artikelnummer"]], notiz=notiz)
        obj.suchindex = obj.suchindex_bauen()
        objekte.append(obj)
    Artikel.objects.bulk_create(objekte, batch_size=500)
    alle = dict(Artikel.objects.filter(artikelnummer__in=[a["artikelnummer"] for a in katalog])
                .values_list("artikelnummer", "pk"))
    ct = _ct(Artikel)
    DemoDatensatz.objects.bulk_create([DemoDatensatz(schluessel=f"artikel:{a['artikelnummer']}", content_type=ct,
                                                     objekt_id=alle[a["artikelnummer"]]) for a in neu], batch_size=1000)
    erg["artikel"] += len(neu)
    neu_pk = {alle[a["artikelnummer"]]: a for a in neu}
    if neu_pk:
        r = random.Random(kat.SEED + 1)
        angebote, bewegungen = [], []
        for pk, a in neu_pk.items():
            for schl, faktor in ((a["lieferant"], 1), (a["zweitlieferant"], r.uniform(0.97, 1.06))):
                if not schl:
                    continue
                l = lieferanten[schl]
                angebote.append(Lieferantenartikel(
                    lieferant=l, artikel_id=pk, lieferanten_artnr=f"{kat.LIEFERANTEN[[x[0] for x in kat.LIEFERANTEN].index(schl)][8]}-"
                                                                  f"{a['artikelnummer'].replace('-', '')}",
                    bezeichnung=a["bezeichnung"][:300], hersteller=marke_normal(a["hersteller"])[:100], ean=a["ean"],
                    ek_netto=kat._d(a["ek"] * Decimal(str(faktor))), verfuegbar=Decimal(r.randint(0, 80))))
            if a["bestand"] > 0:
                bewegungen.append(Lagerbewegung(artikel_id=pk, lagerplatz=platz[a["artikelnummer"]], menge=Decimal(a["bestand"]),
                                                art=Lagerbewegung.ZUGANG, text="Demo-Anfangsbestand"))
        Lieferantenartikel.objects.bulk_create(angebote, batch_size=1000, ignore_conflicts=True)
        Lagerbewegung.objects.bulk_create(bewegungen, batch_size=1000)
        erg["lieferantenartikel"] += len(angebote)
        erg["lagerbewegungen"] += len(bewegungen)
    return {nr: pk for nr, pk in alle.items()}


def _kunden(erg):
    from kunden.models import Kunde
    from sepa.models import SepaMandat

    ergebnis = {}
    heute = timezone.localdate()
    for i, (s, typ, name, zusatz, strasse, plz, ort, kanal, zahlungsart, sepa, sammel) in enumerate(kat.KUNDEN):
        k = gemerkt(f"kunde:{s}", Kunde)
        if k is None:
            mail_name = name.lower().replace(" demo", "").split(" gmbh")[0]
            for alt, neu in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), (" ", "."), ("-", "."), (",", "")):
                mail_name = mail_name.replace(alt, neu)
            mail_name = "".join(c for c in mail_name if c.isalnum() or c == ".").strip(".")[:40]
            k = Kunde.objects.create(
                typ=Kunde.FIRMA if typ == "firma" else Kunde.PRIVAT, name=name, zusatz=zusatz, strasse=strasse, plz=plz,
                ort=ort, telefon=kat.FESTNETZ[i % 5].format(100 + i), mobil=kat.MOBIL[i % 2].format(10 + i),
                email=f"{mail_name}@example.com", zahlungsart=zahlungsart, sammelrechnung=sammel, kontaktkanal=kanal,
                zahlungsziel_tage=14 if typ == "firma" else None,
                notiz="Demo-Kunde – Person/Firma, Adresse und Telefon sind erfunden (Telefon: Drama Numbers der BNetzA).")
            merken(k, f"kunde:{s}")
            erg["kunden"] += 1
            if kanal in ("email", "whatsapp"):
                e = k.einwilligung_erteilen(kanal, "theke", hinweis="Demo-Einwilligung")
                type(e).objects.filter(pk=e.pk).update(erteilt_am=timezone.make_aware(
                    datetime.combine(kat.einwilligung_datum(i, heute), time(10, 0))))
            if sepa:
                m = SepaMandat.objects.create(kunde=k, kontoinhaber=name, iban=kat.TEST_IBAN, bic="COBADEFFXXX",
                                              art=SepaMandat.B2B if s == "k17" else SepaMandat.CORE,
                                              unterschrieben_am=heute - timedelta(days=60 + i * 7))
                merken(m, f"mandat:{s}")
                erg["sepa_mandate"] += 1
        ergebnis[s] = k
    return ergebnis


def _fahrzeuge(kunden, erg):
    from kunden.models import Fahrzeug

    ergebnis = {}
    heute = timezone.localdate()
    for i, (s, kz, hersteller, modell, kraftstoff, kw, ccm, ez, km, reifen, hu) in enumerate(kat.FAHRZEUGE, 1):
        f = gemerkt(f"fahrzeug:{kz}", Fahrzeug)
        if f is None:
            jahr, monat = (int(x) for x in ez.split("-"))
            f = Fahrzeug.objects.create(
                kunde=kunden[s], kennzeichen=kz, fin=kat.fin(i, hersteller), hersteller=hersteller, modell=modell,
                erstzulassung=date(jahr, monat, 1), leistung_kw=kw, hubraum_ccm=ccm, kraftstoff=kraftstoff, km_stand=km,
                km_datum=heute - timedelta(days=20 + i), hu_faellig=kat.hu_datum(hu, heute),
                notiz=f"Reifengröße {reifen} · Demo-Fahrzeug (Kennzeichen und FIN erfunden)")
            merken(f, f"fahrzeug:{kz}")
            erg["fahrzeuge"] += 1
        ergebnis[kz] = f
    return ergebnis


# --- Vorgänge ------------------------------------------------------------------------------------------------------

def _waehle(katalog, gruppe, lieferant, bedingung=lambda a: True):
    return next(a for a in katalog if a["warengruppe"] == gruppe and a["lieferant"] == lieferant and not a["testfall"]
                and bedingung(a))


def _vorgaenge(katalog, artikel_pk, lieferanten, kunden, fahrzeuge, benutzer, erg):
    from artikel.models import Artikel

    def art(a):
        return Artikel.objects.get(pk=artikel_pk[a["artikelnummer"]])

    rolle = {
        "kunde": _waehle(katalog, "Filter", "sued", lambda a: "Innenraum" in a["bezeichnung"]),
        "laden": _waehle(katalog, "Bremsen", "sued", lambda a: a["laden"]),
        "lager": _waehle(katalog, "Filter", "sued", lambda a: "Ölfilter" in a["bezeichnung"] and a["bestand"] > 3),
        "werkstatt": _waehle(katalog, "Bremsen", "sued", lambda a: "Bremsbelag" in a["bezeichnung"] and a["bestand"] == 1),
        "werkstatt_nord": _waehle(katalog, "Fahrwerk & Antrieb", "nord", lambda a: "Keilrippen" in a["bezeichnung"]
                                  and a["bestand"] == 1),
        "oel": _waehle(katalog, "Öle & Flüssigkeiten", "ost", lambda a: "Motoröl" in a["bezeichnung"] and "5 l" in a["bezeichnung"]
                       and a["bestand"] > 4),
        "oelfilter": _waehle(katalog, "Filter", "sued", lambda a: "Ölfilter" in a["bezeichnung"] and a["bestand"] > 4
                             and a["artikelnummer"] != ""),
        "luftfilter": _waehle(katalog, "Filter", "sued", lambda a: "Luftfilter" in a["bezeichnung"] and a["bestand"] > 3),
        "wischer": _waehle(katalog, "Wischer", "nord", lambda a: "Set" in a["bezeichnung"] and a["bestand"] > 2),
        "reifen": _waehle(katalog, "Reifen", "west", lambda a: "Winter" in a["bezeichnung"] and a["bestand"] >= 4),
        "belag": _waehle(katalog, "Bremsen", "sued", lambda a: "Bremsbelag" in a["bezeichnung"] and a["bestand"] > 3),
        "nord1": _waehle(katalog, "Fahrwerk & Antrieb", "nord", lambda a: "Koppelstange" in a["bezeichnung"]),
        "nord2": _waehle(katalog, "Fahrwerk & Antrieb", "nord", lambda a: "Stoßdämpfer" in a["bezeichnung"]),
        "nord3": _waehle(katalog, "Zubehör & Kleinteile", "nord", lambda a: "Radschraube" in a["bezeichnung"]),
    }
    a = {k: art(v) for k, v in rolle.items()}
    auftraege = _auftraege(a, kunden, benutzer, erg)
    _lieferantenbestellungen(a, lieferanten, auftraege, benutzer, erg)
    _termine(a, kunden, fahrzeuge, benutzer, erg)
    _lieferschein(a, lieferanten, benutzer, erg)
    _reifensaetze(kunden, fahrzeuge, benutzer, erg)
    _nachbestellung(katalog, artikel_pk, benutzer, erg)


def _auftraege(a, kunden, benutzer, erg):
    from belege import logik
    from belege.models import Beleg, Position

    plan = [("AU-A", "k01", [(a["oel"], 1, ""), (a["oelfilter"], 1, "")]),
            ("AU-B", "k15", [(a["wischer"], 2, ""), (a["kunde"], 2, Position.RUECKSTAND)]),
            ("AU-C", "k18", [(a["reifen"], 4, ""), (a["belag"], 1, "")])]
    ergebnis = {}
    for schl, kunde, positionen in plan:
        b = gemerkt(f"beleg:{schl}", Beleg)
        if b is None:
            b = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=kunden[kunde], bemerkung="Demo-Kundenbestellung")
            merken(b, f"beleg:{schl}")
            for artikel, menge, status in positionen:
                p = logik.artikel_hinzufuegen(b, artikel, Decimal(menge))
                if status:
                    p.status = status
                    p.save()
            b = logik.abschliessen(b, benutzer)
            erg["auftraege"] += 1
        ergebnis[schl] = b
    return ergebnis


def _lieferantenbestellungen(a, lieferanten, auftraege, benutzer, erg):
    from einkauf import logik
    from einkauf.models import Bestellposition, Bestellung, Lieferantenartikel

    def angebot(artikel, lieferant):
        return Lieferantenartikel.objects.filter(artikel=artikel, lieferant=lieferant).first()

    plan = [("best:sued", "sued", [(a["kunde"], 2, auftraege["AU-B"]), (a["laden"], 6, None), (a["lager"], 10, None)]),
            ("best:nord", "nord", [(a["nord1"], 4, None), (a["nord2"], 2, None), (a["nord3"], 20, None)])]
    for schl, l, positionen in plan:
        if gemerkt(schl, Bestellung):
            continue
        lieferant = lieferanten[l]
        b = Bestellung.objects.create(lieferant=lieferant, erstellt_von=benutzer, bemerkung="Demo-Bestellung")
        merken(b, schl)
        for artikel, menge, kundenbeleg in positionen:
            la = angebot(artikel, lieferant)
            Bestellposition.objects.create(bestellung=b, artikel=artikel, menge=Decimal(menge), kundenbeleg=kundenbeleg,
                                           lieferanten_artnr=la.lieferanten_artnr if la else "",
                                           bezeichnung=(la.bezeichnung if la else artikel.bezeichnung)[:300],
                                           ek_netto=la.ek_netto if la else artikel.ek_netto)
        logik.versenden(b, benutzer, weg="manuell")
        erg["lieferantenbestellungen"] += 1


def _freier_termin(leistung, ab_tagen):
    from werkstatt import termine

    heute = timezone.localdate()
    for plus in range(ab_tagen, ab_tagen + 30):
        zeiten = termine.freie_zeiten(heute + timedelta(days=plus), [leistung])
        if zeiten:
            return zeiten[min(2, len(zeiten) - 1)][0]
    return None


def _termine(a, kunden, fahrzeuge, benutzer, erg):
    from werkstatt import auftraege, teile, termine
    from werkstatt.models import Leistung, Termin

    plan = [("termin:1", "k04", "MS-TW 820", "Bremsen", 2, "Bremsen vorne quietschen, Beläge prüfen/erneuern",
             f"1x {a['belag'].artikelnummer}\n2x {a['werkstatt'].artikelnummer}"),
            ("termin:2", "k12", "MS-DO 404", "Inspektion", 3, "Inspektion nach Herstellervorgabe",
             f"1x {a['oelfilter'].artikelnummer}\n1x {a['luftfilter'].artikelnummer}\n1x {a['oel'].artikelnummer}"),
            ("termin:3", "k16", "MS-TX 1", "Ölwechsel", 5, "Ölwechsel + Keilrippenriemen tauschen (Taxi, Stand 286.400 km)",
             f"1x {a['oel'].artikelnummer}\n2x {a['werkstatt_nord'].artikelnummer}\n1 Spezialschraube Riemenspanner")]
    for schl, kunde, kz, leistung_name, ab, anliegen, teile_text in plan:
        if gemerkt(schl, Termin):
            continue
        leistung = Leistung.objects.filter(name=leistung_name, aktiv=True).first() or Leistung.objects.filter(aktiv=True).first()
        if leistung is None:
            continue
        beginn = _freier_termin(leistung, ab)
        if beginn is None:
            continue
        t = termine.buchen(kunden[kunde], [leistung], beginn, fahrzeug=fahrzeuge[kz], anliegen=anliegen, benutzer=benutzer)
        merken(t, schl)
        teile.termin_teile_speichern(t, teile_text)
        auftrag = auftraege.aus_termin(t)
        merken(auftrag, schl.replace("termin", "werkstattauftrag"))
        erg["werkstatttermine"] += 1


def _lieferschein(a, lieferanten, benutzer, erg):
    from einkauf import annahme
    from einkauf.models import Annahme, Lieferantenartikel

    if gemerkt("annahme:lieferschein", Annahme):
        return
    sued = lieferanten["sued"]
    zeilen = []
    for artikel, menge in ((a["kunde"], 2), (a["werkstatt"], 1), (a["laden"], 6), (a["lager"], 10)):
        la = Lieferantenartikel.objects.filter(artikel=artikel, lieferant=sued).first()
        zeilen.append({"artnr": la.lieferanten_artnr if la else artikel.artikelnummer, "ean": artikel.ean, "hnr": "",
                       "bezeichnung": artikel.bezeichnung, "menge": Decimal(menge)})
    an = Annahme.objects.create(lieferant=sued, lieferschein_nr=LS_NUMMER, lieferschein_datum=timezone.localdate(),
                                soll=annahme.soll_aus_zeilen(zeilen), benutzer=benutzer)
    merken(an, "annahme:lieferschein")
    erg["lieferscheine"] += 1
    CSV_ORDNER.mkdir(exist_ok=True)
    with open(CSV_ORDNER / f"lieferschein-{LS_NUMMER}.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["lieferschein_nr", "lieferant", "datum", "lieferanten_artnr", "ean", "bezeichnung", "menge", "erwartetes_ziel"])
        for z, ziel in zip(zeilen, ("Kunde (Auftrag AU-B, Rückstand)", "Werkstatt (Termin 1)", "Laden", "Lager")):
            w.writerow([LS_NUMMER, sued.name, timezone.localdate().isoformat(), z["artnr"], z["ean"], z["bezeichnung"],
                        z["menge"], ziel])


def _reifensaetze(kunden, fahrzeuge, benutzer, erg):
    from werkstatt import reifen
    from werkstatt.models import Reifenlagerort, Reifensatz

    plan = [("k01", "MS-LH 214", Reifensatz.WINTER, "Continental", "WinterContact TS 870", (205, 55, "16"), "91H", "2322",
             ("6.5", "6.4", "6.8", "6.9"), False, ""),
            ("k05", "WAF-SO 55", Reifensatz.SOMMER, "Hankook", "Kinergy Eco 2", (195, 65, "15"), "91H", "1823",
             ("5.1", "5.0", "5.6", "5.5"), True, "stahl"),
            ("k12", "MS-DO 404", Reifensatz.WINTER, "Michelin", "Alpin 6", (225, 45, "17"), "94V", "3921",
             ("4.2", "4.0", "4.6", "4.4"), True, "alu"),
            ("k15", "MS-PL 101", Reifensatz.SOMMER, "Continental", "EcoContact 6", (205, 55, "16"), "91V", "0924",
             ("7.0", "7.1", "7.3", "7.2"), True, "stahl")]
    for i, (k, kz, saison, hersteller, modell, (b, q, z), idx, dot, profil, felgen, felgenart) in enumerate(plan, 1):
        if gemerkt(f"reifensatz:{i}", Reifensatz):
            continue
        if Reifenlagerort.vorschlag() is None:
            vorher = set(Reifenlagerort.objects.values_list("pk", flat=True))
            reifen.lagerorte_anlegen("D", 1, 1, 2, 4)
            for ort in Reifenlagerort.objects.exclude(pk__in=vorher):
                merken(ort, f"reifenlagerort:{ort.pk}")
        satz = Reifensatz(kunde=kunden[k], fahrzeug=fahrzeuge[kz], saison=saison, hersteller=hersteller, modell=modell,
                          breite=b, querschnitt=q, zoll=Decimal(z), lastindex=idx[:-1], speedindex=idx[-1], dot=dot,
                          profil_vl=Decimal(profil[0]), profil_vr=Decimal(profil[1]), profil_hl=Decimal(profil[2]),
                          profil_hr=Decimal(profil[3]), mit_felgen=felgen, felgenart=felgenart, rdks=felgenart == "alu",
                          zustand="Demo-Reifensatz")
        reifen.einlagern(satz, benutzer=benutzer, notiz="Demo")
        merken(satz, f"reifensatz:{i}")
        erg["reifensaetze"] += 1


def _nachbestellung(katalog, artikel_pk, benutzer, erg):
    """Die 5 Artikel mit Bestand 0 laufen durch die automatische Nachbestellung (Sammelentwurf je Lieferant)."""
    from artikel.models import Artikel
    from einkauf import automatik
    from kern.models import Firma

    for a in katalog:
        if a["bestand"] == 0 and a["testfall"].startswith("Bestand 0") and not gemerkt(f"auto:{a['artikelnummer']}", Artikel):
            artikel = Artikel.objects.get(pk=artikel_pk[a["artikelnummer"]])
            automatik.ausloesen(artikel, modus=Firma.AUTO_VORBEREITEN, anlass="Demo: Bestand 0", benutzer=benutzer)
            merken(artikel, f"auto:{a['artikelnummer']}")
            erg["nachbestellungen"] += 1


# --- CSV -----------------------------------------------------------------------------------------------------------

def _schreibe(name, kopf, zeilen):
    CSV_ORDNER.mkdir(exist_ok=True)
    pfad = CSV_ORDNER / name
    with open(pfad, "w", newline="", encoding="utf-8-sig") as f:  # BOM: Excel öffnet Umlaute richtig
        w = csv.writer(f, delimiter=";")
        w.writerow(kopf)
        w.writerows(zeilen)
    return pfad


def _z(wert):
    return "" if wert is None else f"{wert}".replace(".", ",") if isinstance(wert, Decimal) else wert


def csv_export():
    from artikel.models import Artikel
    from einkauf.models import Lieferant
    from kunden.models import Fahrzeug, Kunde

    dateien = []
    ids = demo_ids(Lieferant)
    dateien.append(_schreibe("lieferanten.csv", ["lieferanten_nr", "name", "strasse", "plz", "ort", "telefon", "bestell_email",
                                                 "lieferzeit_tage", "anbindung"],
                             [[l.lieferantennummer, l.name, l.strasse, l.plz, l.ort, l.telefon, l.email_bestellung,
                               l.lieferzeit_tage, l.get_anbindung_display()]
                              for l in Lieferant.objects.filter(pk__in=ids).order_by("lieferantennummer")]))
    ids = demo_ids(Artikel)
    bestand = dict(Artikel.objects.filter(pk__in=ids).annotate(b=Sum("lagerbewegungen__menge")).values_list("pk", "b"))
    zeilen = []
    for a in Artikel.objects.filter(pk__in=ids).select_related("hauptlieferant", "standard_lagerplatz").order_by("artikelnummer"):
        marge = ((a.vk_netto - a.ek_netto) / a.vk_netto * 100).quantize(Decimal("0.1")) if a.vk_netto else None
        platz = a.standard_lagerplatz.bezeichnung if a.standard_lagerplatz else ""
        testfall = a.notiz.split("TESTFALL: ", 1)[1] if "TESTFALL: " in a.notiz else ""
        zeilen.append([a.artikelnummer, a.ean, a.bezeichnung, a.hersteller, a.warengruppe, a.einheit, _z(a.ek_netto),
                       _z(a.vk_netto), _z(a.steuersatz), _z(marge), _z(bestand.get(a.pk) or Decimal("0")),
                       _z(a.mindestbestand), _z(a.auto_bestellmenge), "Laden" if platz == "LADEN" else "Lager", platz,
                       a.hauptlieferant.name if a.hauptlieferant else "", testfall])
    dateien.append(_schreibe("artikel.csv", ["artikelnummer", "ean", "bezeichnung", "hersteller", "warengruppe", "einheit",
                                             "ek_netto", "vk_netto", "mwst_prozent", "marge_prozent", "bestand",
                                             "mindestbestand", "bestellmenge", "lagerort", "lagerplatz", "lieferant", "testfall"],
                             zeilen))
    ids = demo_ids(Kunde)
    zeilen = []
    for k in Kunde.objects.filter(pk__in=ids).prefetch_related("einwilligungen", "sepa_mandate").order_by("kundennummer"):
        e = k.einwilligung(k.kontaktkanal) if k.kontaktkanal != "keiner" else None
        m = k.sepa_mandate.filter(aktiv=True).first()
        zeilen.append([k.kundennummer, k.get_typ_display(), k.name, k.zusatz, k.strasse, k.plz, k.ort, k.telefon, k.mobil, k.email,
                       k.get_kontaktkanal_display(), timezone.localtime(e.erteilt_am).date().isoformat() if e else "",
                       k.get_zahlungsart_display(), k.get_sammelrechnung_display() if k.sammelrechnung else "",
                       m.referenz if m else "", m.unterschrieben_am.isoformat() if m else "", m.iban if m else "",
                       m.art if m else ""])
    dateien.append(_schreibe("kunden.csv", ["kundennummer", "typ", "name", "ansprechpartner", "strasse", "plz", "ort", "telefon",
                                            "mobil", "email", "kontaktkanal", "einwilligung_am", "zahlungsart", "sammelrechnung",
                                            "mandatsreferenz", "mandat_datum", "iban", "lastschriftart"], zeilen))
    ids = demo_ids(Fahrzeug)
    zeilen = [[f.kunde.kundennummer if f.kunde else "", f.kunde.name if f.kunde else "", f.kennzeichen, f.hersteller, f.modell,
               f.kraftstoff, f.leistung_kw or "", f.hubraum_ccm or "", f.erstzulassung.isoformat() if f.erstzulassung else "",
               f.fin, f.km_stand or "", f.notiz.split(" · ")[0].replace("Reifengröße ", ""),
               f.hu_faellig.strftime("%m/%Y") if f.hu_faellig else "", "überfällig" if f.hu_ueberfaellig else ""]
              for f in Fahrzeug.objects.filter(pk__in=ids).select_related("kunde").order_by("kunde__kundennummer", "kennzeichen")]
    dateien.append(_schreibe("fahrzeuge.csv", ["kundennummer", "kunde", "kennzeichen", "marke", "modell_motor", "kraftstoff", "kw",
                                               "hubraum_ccm", "erstzulassung", "fin", "km_stand", "reifengroesse", "hu_faellig",
                                               "hinweis"], zeilen))
    return dateien


# --- Löschen -------------------------------------------------------------------------------------------------------

@transaction.atomic
def loeschen(benutzer=None, ausgabe=None):
    """Alle Demo-Daten entfernen. -> dict mit gelöschten/behaltenen Anzahlen (behalten = in echten Belegen verwendet)."""
    from artikel.models import Artikel
    from belege.models import Beleg, Mahnung, Position, Zahlung
    from einkauf.models import (
        Annahme,
        AnnahmeZeile,
        Bestellposition,
        Bestellung,
        Eingangsrechnung,
        Lieferant,
        Lieferantenartikel,
        Retoure,
        Wareneingang,
        WareneingangPosition,
    )
    from kasse.models import Kassenvorgang
    from kunden.models import Fahrzeug, Kunde
    from lager.models import Lagerbewegung, Lagerplatz
    from sepa.models import Lastschriftlauf, LastschriftPosten, SepaMandat
    from touren.models import Stopp
    from werkstatt.models import Auftrag, Nachricht, Reifenlagerort, Reifensatz, Termin

    A, K, L = demo_ids(Artikel), demo_ids(Kunde), demo_ids(Lieferant)
    if not DemoDatensatz.objects.exists():
        return {}

    # 1. Welche Belege sind Demo, welche echt (dann bleiben Kunde/Artikel erhalten)?
    reg_belege = demo_ids(Beleg)
    kandidaten = Beleg.objects.filter(Q(pk__in=reg_belege) | Q(kunde__in=K) | Q(positionen__artikel__in=A)).distinct()
    demo_b, fremd_b, fremd_entwurf = set(), set(), set()
    for pk, status, typ, kunde_id in kandidaten.values_list("pk", "status", "typ", "kunde_id"):
        if pk in reg_belege or (kunde_id in K and (status == Beleg.ENTWURF or typ in (Beleg.ANGEBOT, Beleg.AUFTRAG))):
            demo_b.add(pk)
        elif status == Beleg.ENTWURF:
            fremd_entwurf.add(pk)
        else:
            fremd_b.add(pk)
    geaendert = True
    while geaendert:  # Ketten: was ein echter Beleg als Vorgänger/Quelle braucht, bleibt
        geaendert = False
        brauchen = set(Beleg.objects.filter(pk__in=fremd_b | fremd_entwurf, vorgaenger__in=demo_b).values_list("vorgaenger", flat=True))
        brauchen |= set(Position.objects.filter(beleg__in=fremd_b | fremd_entwurf, quelle__beleg__in=demo_b)
                        .values_list("quelle__beleg", flat=True))
        brauchen |= set(Kassenvorgang.objects.filter(beleg__in=demo_b).values_list("beleg", flat=True))
        brauchen |= set(Auftrag.objects.filter(beleg__in=demo_b).exclude(kunde__in=K).values_list("beleg", flat=True))
        if brauchen:
            demo_b -= brauchen
            fremd_b |= brauchen
            geaendert = True
    k_behalten = set(Beleg.objects.filter(pk__in=fremd_b, kunde__in=K).values_list("kunde", flat=True))
    k_behalten |= set(LastschriftPosten.objects.filter(mandat__kunde__in=K, rechnung__in=fremd_b).values_list("mandat__kunde", flat=True))
    a_behalten = set(Position.objects.filter(beleg__in=fremd_b, artikel__in=A).values_list("artikel", flat=True))
    a_behalten |= set(Lagerbewegung.objects.filter(beleg__in=fremd_b, artikel__in=A).values_list("artikel", flat=True))
    a_behalten |= set(Bestellposition.objects.filter(artikel__in=A).exclude(bestellung__lieferant__in=L)
                      .exclude(bestellung__status=Bestellung.ENTWURF).values_list("artikel", flat=True))
    from artikel.models import Setbestandteil
    a_behalten |= set(Setbestandteil.objects.filter(bestandteil__in=A).exclude(set__in=A).values_list("bestandteil", flat=True))
    l_behalten = set(Eingangsrechnung.objects.filter(lieferant__in=L).values_list("lieferant", flat=True))
    l_behalten |= set(Retoure.objects.filter(lieferant__in=L).values_list("lieferant", flat=True))
    Kd, Ad, Ld = K - k_behalten, A - a_behalten, L - l_behalten
    erg = Counter()

    # 2. Werkstatt (Termine, Aufträge, Reifensätze, Nachrichten der Demo-Kunden)
    erg["nachrichten"] = _weg(Nachricht.objects.filter(kunde__in=Kd))
    erg["werkstatttermine"] = _weg(Termin.objects.filter(kunde__in=Kd))
    erg["werkstattauftraege"] = _weg(Auftrag.objects.filter(kunde__in=Kd))
    erg["reifensaetze"] = _weg(Reifensatz.objects.filter(kunde__in=Kd))

    # 3. SEPA
    LastschriftPosten.objects.filter(Q(mandat__kunde__in=Kd) | Q(rechnung__in=demo_b)).delete()
    Lastschriftlauf.objects.filter(posten__isnull=True).filter(pk__in=demo_ids(Lastschriftlauf)).delete()
    erg["sepa_mandate"] = _weg(SepaMandat.objects.filter(kunde__in=Kd))

    # 4. Demo-Belege samt Buchungen
    Stopp.objects.filter(beleg__in=demo_b).delete()
    Zahlung.objects.filter(rechnung__in=demo_b).delete()
    Mahnung.objects.filter(rechnung__in=demo_b).delete()
    Lagerbewegung.objects.filter(beleg__in=demo_b).delete()
    Position.objects.filter(beleg__in=demo_b).update(quelle=None)
    Position.objects.filter(beleg__in=demo_b).delete()
    Position.objects.filter(beleg__in=fremd_entwurf, artikel__in=Ad).delete()
    Beleg.objects.filter(pk__in=demo_b).update(vorgaenger=None)
    erg["belege"] = _weg(Beleg.objects.filter(pk__in=demo_b))

    # 5. Einkauf
    AnnahmeZeile.objects.filter(artikel__in=Ad).delete()
    erg["wareneingaenge_scan"] = _weg(Annahme.objects.filter(lieferant__in=Ld))
    WareneingangPosition.objects.filter(Q(bestellposition__bestellung__lieferant__in=Ld) | Q(bestellposition__artikel__in=Ad)).delete()
    Wareneingang.objects.filter(bestellung__lieferant__in=Ld, positionen__isnull=True).delete()
    Bestellposition.objects.filter(artikel__in=Ad).delete()
    erg["lieferantenbestellungen"] = _weg(Bestellung.objects.filter(lieferant__in=Ld))
    Lieferantenartikel.objects.filter(Q(lieferant__in=Ld) | Q(artikel__in=Ad)).delete()

    # 6. Artikel, Kunden, Fahrzeuge, Lieferanten, Plätze
    erg["lagerbewegungen"] = _weg(Lagerbewegung.objects.filter(artikel__in=Ad))
    erg["artikel"] = _weg(Artikel.objects.filter(pk__in=Ad))
    Artikel.objects.filter(pk__in=a_behalten).update(aktiv=False)
    erg["fahrzeuge"] = _weg(Fahrzeug.objects.filter(kunde__in=Kd)) + _weg(Fahrzeug.objects.filter(
        pk__in=demo_ids(Fahrzeug)).exclude(kunde__in=k_behalten))
    erg["kunden"] = _weg(Kunde.objects.filter(pk__in=Kd))
    Kunde.objects.filter(pk__in=k_behalten).update(aktiv=False)
    erg["lieferanten"] = _weg(Lieferant.objects.filter(pk__in=Ld))
    Lieferant.objects.filter(pk__in=l_behalten).update(aktiv=False)
    erg["lagerplaetze"] = _weg(Lagerplatz.objects.filter(pk__in=demo_ids(Lagerplatz), bewegungen__isnull=True))
    Reifenlagerort.objects.filter(pk__in=demo_ids(Reifenlagerort), reifensaetze__isnull=True).delete()

    # 7. Kennzeichen aufräumen: nur was es nicht mehr gibt (behaltene Datensätze bleiben markiert)
    for ct_id in set(DemoDatensatz.objects.values_list("content_type", flat=True)):
        modell = ContentType.objects.get_for_id(ct_id).model_class()
        vorhanden = set(modell.objects.filter(pk__in=DemoDatensatz.objects.filter(content_type_id=ct_id)
                                              .values("objekt_id")).values_list("pk", flat=True)) if modell else set()
        DemoDatensatz.objects.filter(content_type_id=ct_id).exclude(objekt_id__in=vorhanden).delete()
    erg = {k: v for k, v in erg.items() if v}
    behalten = {"kunden": len(k_behalten), "artikel": len(a_behalten), "lieferanten": len(l_behalten)}
    erg["behalten"] = {k: v for k, v in behalten.items() if v}
    Protokoll.objects.create(benutzer=benutzer, aktion="gelöscht", modell="Demo-Daten", objekt_id="demo",
                             objekt_text="Demo-Daten gelöscht", aenderungen=erg)
    _log(ausgabe, f"Gelöscht: {erg}")
    return erg
