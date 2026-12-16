"""Auswertungen (Etappe E4). Interne Zahlen (EK, Rohertrag, Marge) nur ohne Kundenansicht; Druck und CSV über
eine gemeinsame Tabellenform (Kopf + Zeilen)."""
import csv
from datetime import date
from decimal import Decimal
from functools import wraps

from django import forms
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from artikel import kalkulation
from artikel.models import Artikel
from kern.models import Firma, kundenansicht_aktiv
from kern.rollen import BUERO, LAGER, STEUERBERATER, THEKE, rolle
from kunden.models import Bonusstaffel, Kunde, Kundengruppe, Vertreter

from . import bonus as bonus_logik
from . import einkauf, lager, verdichtung

NULL = Decimal("0")


# --- Hilfen ----------------------------------------------------------------------------

def nur_intern(view):
    """Seiten mit EK/Rohertrag: in der Kundenansicht nur ein Hinweis (serverseitig, nichts im HTML)."""
    @wraps(view)
    def innen(request, *args, **kwargs):
        if kundenansicht_aktiv(request.user):
            return render(request, "auswertung/intern.html")
        return view(request, *args, **kwargs)
    return innen


def _datum(text, standard):
    try:
        return date.fromisoformat(text) if text else standard
    except ValueError:
        return standard


def _zeitraum(request):
    heute = timezone.localdate()
    von = _datum(request.GET.get("von"), heute.replace(month=1, day=1))
    bis = _datum(request.GET.get("bis"), heute)
    return (von, bis) if von <= bis else (bis, von)


def _zelle(wert):
    if isinstance(wert, Decimal):
        return format(wert.quantize(Decimal("0.01")), "f").replace(".", ",")
    if isinstance(wert, date):
        return wert.strftime("%d.%m.%Y")
    return "" if wert is None else str(wert)


def ausgabe(request, titel, kopf, zeilen, dateiname, rechts=(), anschrift="", untertitel="", fuss=""):
    """CSV (?format=csv) oder Druckansicht (?druck=1); sonst None."""
    if request.GET.get("format") == "csv":
        antwort = HttpResponse(content_type="text/csv; charset=utf-8")
        antwort["Content-Disposition"] = f'attachment; filename="{dateiname}.csv"'
        antwort.write("﻿")
        w = csv.writer(antwort, delimiter=";")
        w.writerow(kopf)
        for z in zeilen:
            w.writerow([_zelle(x) for x in z])
        return antwort
    if request.GET.get("druck"):
        return render(request, "auswertung/druck_tabelle.html", {
            "titel": titel, "kopf": kopf, "zeilen": [[_zelle(x) for x in z] for z in zeilen], "rechts": set(rechts),
            "anschrift": anschrift, "untertitel": untertitel, "fuss": fuss, "firma": Firma.laden(), "jetzt": timezone.now()})
    return None


def _warengruppen():
    return Artikel.objects.exclude(warengruppe="").values_list("warengruppe", flat=True).distinct().order_by("warengruppe")


# --- Übersicht -------------------------------------------------------------------------

@rolle(BUERO, LAGER, STEUERBERATER)
def start(request):
    return render(request, "auswertung/start.html")


# --- Lager -----------------------------------------------------------------------------

@rolle(BUERO, LAGER, STEUERBERATER)
@nur_intern
def lagerwert(request):
    stichtag = _datum(request.GET.get("stichtag"), timezone.localdate())
    wg = request.GET.get("warengruppe", "")
    zeilen, gruppen, summe = lager.lagerwert(stichtag, wg)
    titel = f"Lagerwert zum {stichtag:%d.%m.%Y}"
    antwort = ausgabe(request, titel, ["Artikelnr.", "Bezeichnung", "Warengruppe", "Bestand", "EK netto", "Wert netto"],
                      [[z["artikel"].artikelnummer, z["artikel"].bezeichnung, z["artikel"].warengruppe, z["menge"], z["ek"],
                        z["wert"]] for z in zeilen] + [["", "Summe", "", "", "", summe]],
                      f"Lagerwert_{stichtag}", rechts=(3, 4, 5),
                      untertitel=f"{len(zeilen)} Artikel · bewertet zum Einkaufspreis am Stichtag, negative Bestände mit 0")
    return antwort or render(request, "auswertung/lagerwert.html", {
        "zeilen": zeilen[:1000], "anzahl": len(zeilen), "gruppen": gruppen, "summe": summe, "stichtag": stichtag,
        "warengruppen": _warengruppen(), "negativ": sum(1 for z in zeilen if z["negativ"])})


@rolle(BUERO, LAGER)
@nur_intern
def lageranalyse(request):
    def zahl(name, standard, hoechst):
        try:
            return max(1, min(int(request.GET.get(name, standard)), hoechst))
        except ValueError:
            return standard

    tage, ladenhueter_tage = zahl("tage", 365, 1095), zahl("ladenhueter", 180, 1095)
    zeilen = lager.analyse(tage, ladenhueter_tage)
    ansicht = request.GET.get("ansicht", "ladenhueter")
    if ansicht == "ladenhueter":
        zeilen = sorted((z for z in zeilen if z["ladenhueter"]), key=lambda z: -z["wert"])
    elif ansicht in ("A", "B", "C"):
        zeilen = sorted((z for z in zeilen if z["abc"] == ansicht), key=lambda z: -z["einsatz"])
    else:
        zeilen = sorted(zeilen, key=lambda z: -z["wert"])
    antwort = ausgabe(request, "Lageranalyse", ["Artikelnr.", "Bezeichnung", "Bestand", "Wert netto", f"Absatz {tage} T.",
                                                "Umschlag", "Reichweite Tage", "ABC", "Letzter Verkauf", "Ladenhüter"],
                      [[z["artikel"].artikelnummer, z["artikel"].bezeichnung, z["bestand"], z["wert"], z["absatz"],
                        z["umschlag"], z["reichweite"], z["abc"],
                        timezone.localdate(z["letzter_verkauf"]) if z["letzter_verkauf"] else "",
                        "ja" if z["ladenhueter"] else ""] for z in zeilen], f"Lageranalyse_{ansicht}", rechts=(2, 3, 4, 5, 6))
    return antwort or render(request, "auswertung/lageranalyse.html", {
        "zeilen": zeilen[:500], "anzahl": len(zeilen), "tage": tage, "ladenhueter_tage": ladenhueter_tage, "ansicht": ansicht,
        "wert": sum((z["wert"] for z in zeilen), NULL)})


@rolle(BUERO, LAGER)
def zaehlliste(request):
    from lager.models import Lagerplatz

    platz = Lagerplatz.objects.filter(pk=request.GET.get("lagerplatz") or 0).first()
    wg = request.GET.get("warengruppe", "")
    mit_soll = request.GET.get("soll") == "1"
    if request.GET.get("druck") or request.GET.get("format") == "csv":
        zeilen = lager.zaehlliste(platz, wg)
        kopf = ["Lagerplatz", "Artikelnr.", "EAN", "Bezeichnung"] + (["Soll"] if mit_soll else []) + ["Gezählt"]
        daten = [[z["platz"], z["artikel"].artikelnummer, z["artikel"].ean, z["artikel"].bezeichnung]
                 + ([z["soll"]] if mit_soll else []) + [""] for z in zeilen]
        return ausgabe(request, "Inventur-Zählliste" + (f" – {platz}" if platz else ""), kopf, daten, "Zaehlliste",
                       rechts=(4,) if mit_soll else (), untertitel=f"{len(daten)} Positionen" + (f" · Warengruppe {wg}" if wg else ""),
                       fuss="Gezählt von: ____________________   Datum: ____________   Unterschrift: ____________________")
    return render(request, "auswertung/zaehlliste.html", {"plaetze": Lagerplatz.objects.all(), "warengruppen": _warengruppen()})


# --- Verkauf ---------------------------------------------------------------------------

@rolle(BUERO)
@nur_intern
def verdichtung_view(request):
    von, bis = _zeitraum(request)
    nach = request.GET.get("nach", "kunde")
    if nach not in dict(verdichtung.DIMENSIONEN):
        nach = "kunde"
    zeilen, summe = verdichtung.verdichten(von, bis, nach)
    name = dict(verdichtung.DIMENSIONEN)[nach]
    antwort = ausgabe(request, f"Umsatz nach {name}", [name, "Umsatz netto", "Anteil %", "Rohertrag", "Marge %", "Menge", "Belege"],
                      [[z["name"], z["umsatz"], z["anteil"], z["rohertrag"], z["marge"], z["menge"], z["belege"]] for z in zeilen],
                      f"Umsatz_nach_{nach}_{von}_{bis}", rechts=(1, 2, 3, 4, 5, 6), untertitel=f"{von:%d.%m.%Y} – {bis:%d.%m.%Y}")
    return antwort or render(request, "auswertung/verdichtung.html", {
        "zeilen": zeilen[:500], "anzahl": len(zeilen), "summe": summe, "von": von, "bis": bis, "nach": nach,
        "dimensionen": verdichtung.DIMENSIONEN, "name": name})


@rolle(BUERO)
def nein_verkauf_csv(request):
    """CSV-Export der Nein-Verkäufe (Seite selbst unter Belege)."""
    from datetime import timedelta

    from belege.models import NeinVerkauf

    tage = int(request.GET.get("tage", 90)) if request.GET.get("tage", "90").isdigit() else 90
    qs = NeinVerkauf.objects.filter(zeitpunkt__gte=timezone.now() - timedelta(days=tage)).select_related("kunde")
    return ausgabe(request, "Nein-Verkäufe", ["Zeit", "Artikelnr.", "Bezeichnung", "Menge", "Preis netto", "Entgangen netto",
                                              "Grund", "Kunde"],
                   [[timezone.localtime(n.zeitpunkt).strftime("%d.%m.%Y %H:%M"), n.artikelnummer, n.bezeichnung, n.menge,
                     n.preis_netto, (n.menge * n.preis_netto).quantize(Decimal("0.01")), n.get_grund_display(), n.kunde or ""]
                    for n in qs], f"Nein-Verkaeufe_{tage}T") or redirect("belege:nein_verkaeufe")


# --- Einkauf ---------------------------------------------------------------------------

@rolle(BUERO)
@nur_intern
def konditionen(request):
    von, bis = _zeitraum(request)
    zeilen = einkauf.konditionen(von, bis)
    antwort = ausgabe(request, "Einkaufskonditionen", ["Lieferant", "Einkauf netto", "Bestellungen", "Ø Lieferzeit Tage",
                                                       "Pünktlich %", "Offene Positionen", "Retouren netto", "Retourenquote %",
                                                       "Vergleichbare Artikel", "Günstigster %", "Ø über Bestpreis %"],
                      [[z["lieferant"].name, z["einkauf"], z["bestellungen"], z["lieferzeit"], z["puenktlich"], z["offen"],
                        z["retouren"], z["retourenquote"], z["vergleich"], z["guenstigst_anteil"], z["abweichung"]]
                       for z in zeilen], f"Einkaufskonditionen_{von}_{bis}", rechts=tuple(range(1, 11)),
                      untertitel=f"{von:%d.%m.%Y} – {bis:%d.%m.%Y}")
    return antwort or render(request, "auswertung/konditionen.html", {"zeilen": zeilen, "von": von, "bis": bis,
                                                                      "summe": sum((z["einkauf"] for z in zeilen), NULL)})


# --- Vertreter & Provision ------------------------------------------------------------

class VertreterForm(forms.ModelForm):
    class Meta:
        model = Vertreter
        fields = ["name", "benutzer", "provision_prozent", "basis", "aktiv", "notiz"]


@rolle(BUERO)
@nur_intern
def provision(request):
    von, bis = _zeitraum(request)
    zeilen = verdichtung.provisionen(von, bis)
    antwort = ausgabe(request, "Provisionsabrechnung", ["Vertreter", "Umsatz netto", "Rohertrag", "Basis", "Provision %",
                                                        "Provision"],
                      [[z["vertreter"].name, z["umsatz"], z["rohertrag"], z["vertreter"].get_basis_display(),
                        z["vertreter"].provision_prozent, z["provision"]] for z in zeilen],
                      f"Provision_{von}_{bis}", rechts=(1, 2, 4, 5), untertitel=f"{von:%d.%m.%Y} – {bis:%d.%m.%Y}")
    detail = None
    v = Vertreter.objects.filter(pk=request.GET.get("vertreter") or 0).first()
    if v:
        detail = {"vertreter": v, "kunden": verdichtung.verdichten(von, bis, "kunde", {"beleg__kunde__vertreter": v})[0]}
    return antwort or render(request, "auswertung/provision.html", {
        "zeilen": zeilen, "von": von, "bis": bis, "detail": detail,
        "summe": sum((z["provision"] for z in zeilen), NULL)})


@rolle(BUERO)
def vertreter(request, pk=None):
    obj = get_object_or_404(Vertreter, pk=pk) if pk else None
    form = VertreterForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Vertreter gespeichert. Kunden ordnen Sie in den Kundendaten zu.")
        return redirect("auswertung:provision")
    return render(request, "formular.html", {"form": form, "titel": f"Vertreter {obj}" if obj else "Neuer Vertreter",
                                             "zurueck": "/auswertung/provision/"})


# --- Bonus -----------------------------------------------------------------------------

@rolle(BUERO)
def bonus(request):
    jahr = timezone.localdate().year - 1
    if request.GET.get("jahr", "").isdigit():
        jahr = int(request.GET["jahr"])
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion == "staffel":
            try:
                ab, pz = (Decimal(request.POST.get(f, "").replace(",", ".")) for f in ("ab_umsatz", "prozent"))
            except Exception:
                messages.error(request, "Bitte Umsatzgrenze und Prozent als Zahl eingeben.")
                return redirect(f"{request.path}?jahr={jahr}")
            gruppe = Kundengruppe.objects.filter(pk=request.POST.get("kundengruppe") or 0).first()
            kunde = Kunde.objects.filter(kundennummer=(request.POST.get("kundennummer") or "").strip()).first()
            if not gruppe and not kunde or (request.POST.get("kundennummer") and not kunde):
                messages.error(request, "Bitte Kundengruppe wählen oder eine gültige Kundennummer eingeben.")
            elif not (Decimal("0") < pz <= Decimal("50")) or ab < 0:
                messages.error(request, "Bonus muss zwischen 0 und 50 % liegen, die Umsatzgrenze ab 0 €.")
            else:
                Bonusstaffel.objects.create(kundengruppe=None if kunde else gruppe, kunde=kunde, ab_umsatz=ab, prozent=pz)
                messages.success(request, "Staffel gespeichert.")
        elif aktion == "staffel_loeschen":
            Bonusstaffel.objects.filter(pk=request.POST.get("staffel") or 0).delete()
        elif aktion == "gutschrift":
            ids = request.POST.getlist("kunde")
            erzeugt = []
            for k in Kunde.objects.filter(pk__in=[i for i in ids if i.isdigit()]):
                try:
                    erzeugt.append(bonus_logik.gutschrift_erzeugen(k, jahr, request.user))
                except bonus_logik.BonusFehler as e:
                    messages.warning(request, str(e))
            if erzeugt:
                messages.success(request, f"{len(erzeugt)} Bonus-Gutschrift(en) als Entwurf angelegt – bitte prüfen und abschließen.")
                if len(erzeugt) == 1:
                    return redirect("belege:detail", pk=erzeugt[0].pk)
        return redirect(f"{request.path}?jahr={jahr}")
    return render(request, "auswertung/bonus.html", {
        "jahr": jahr, "jahre": range(timezone.localdate().year, timezone.localdate().year - 4, -1),
        "zeilen": bonus_logik.vorschlag(jahr), "staffeln": Bonusstaffel.objects.select_related("kunde", "kundengruppe"),
        "gruppen": Kundengruppe.objects.all()})


# --- Listen ----------------------------------------------------------------------------

@rolle(BUERO, THEKE)
def kundenliste(request):
    qs = Kunde.objects.select_related("kundengruppe", "vertreter")
    if request.GET.get("aktiv", "1") == "1":
        qs = qs.filter(aktiv=True)
    if request.GET.get("gruppe", "").isdigit():
        qs = qs.filter(kundengruppe_id=int(request.GET["gruppe"]))
    if request.GET.get("vertreter", "").isdigit():
        qs = qs.filter(vertreter_id=int(request.GET["vertreter"]))
    if request.GET.get("typ") in dict(Kunde.TYPEN):
        qs = qs.filter(typ=request.GET["typ"])
    kunden = list(qs)
    antwort = ausgabe(request, "Kundenliste", ["Kundennr.", "Name", "Zusatz", "Straße", "PLZ", "Ort", "Telefon", "Mobil",
                                               "E-Mail", "Kundengruppe", "Vertreter", "Zahlungsart"],
                      [[k.kundennummer, k.name, k.zusatz, k.strasse, k.plz, k.ort, k.telefon, k.mobil, k.email,
                        k.kundengruppe or "", k.vertreter or "", k.get_zahlungsart_display() if k.zahlungsart else ""]
                       for k in kunden], "Kundenliste", untertitel=f"{len(kunden)} Kunden")
    return antwort or render(request, "auswertung/kundenliste.html", {
        "kunden": kunden[:500], "anzahl": len(kunden), "gruppen": Kundengruppe.objects.all(),
        "vertreter": Vertreter.objects.all(), "typen": Kunde.TYPEN})


@rolle(BUERO, THEKE)
def preisliste(request):
    """Sortiments-/Preisliste für Kunden (Preise nach Konditionen des Kunden) – enthält nie interne Zahlen."""
    from artikel.preise import preis_fuer
    from belege.models import runden

    kunde = Kunde.objects.filter(kundennummer=(request.GET.get("kunde") or "").strip()).first() if request.GET.get("kunde") else None
    qs = Artikel.objects.filter(aktiv=True).order_by("warengruppe", "hersteller", "artikelnummer")
    if request.GET.get("warengruppe"):
        qs = qs.filter(warengruppe=request.GET["warengruppe"])
    if request.GET.get("hersteller"):
        qs = qs.filter(hersteller=request.GET["hersteller"])
    gefiltert = bool(request.GET.get("warengruppe") or request.GET.get("hersteller") or request.GET.get("zeigen"))
    zeilen = []
    if gefiltert:
        for a in qs[:3000]:
            if request.GET.get("vorraetig") == "1" and a.bestand <= 0:
                continue
            preis = preis_fuer(a, kunde)
            netto = runden(preis.preis_netto * (1 - (preis.rabatt_prozent or NULL) / 100))
            zeilen.append([a.artikelnummer, a.bezeichnung, a.hersteller, a.herstellernummer, a.warengruppe, netto,
                           kalkulation.brutto(netto, a.steuersatz)])
    kopf = ["Artikelnr.", "Bezeichnung", "Marke", "Herstellernr.", "Warengruppe", "Preis netto", "Preis brutto"]
    antwort = ausgabe(request, "Preisliste" + (f" für {kunde.name}" if kunde else ""), kopf, zeilen,
                      f"Preisliste_{kunde.kundennummer if kunde else 'allgemein'}", rechts=(5, 6),
                      anschrift=kunde.anschrift if kunde else "",
                      untertitel=f"Stand {timezone.localdate():%d.%m.%Y} · Preise freibleibend")
    return antwort or render(request, "auswertung/preisliste.html", {
        "kunde": kunde, "zeilen": zeilen[:300], "anzahl": len(zeilen), "gefiltert": gefiltert,
        "warengruppen": _warengruppen(),
        "hersteller": Artikel.objects.exclude(hersteller="").values_list("hersteller", flat=True).distinct().order_by("hersteller")})


# --- Mehrjahresvergleich -------------------------------------------------------------------

@rolle(BUERO, STEUERBERATER)
def jahresvergleich(request):
    from . import jahresvergleich as jv

    heute = timezone.localdate()
    try:
        bis_jahr = int(request.GET.get("jahr") or heute.year)
        jahre = min(max(int(request.GET.get("jahre") or 3), 2), 6)
    except ValueError:
        bis_jahr, jahre = heute.year, 3
    kunde = Kunde.objects.filter(pk=request.GET.get("kunde")).first() if (request.GET.get("kunde") or "").isdigit() else None
    wg = request.GET.get("warengruppe", "")
    stichtag = heute if bis_jahr == heute.year else date(bis_jahr, 12, 31)
    d = jv.vergleich(bis_jahr, jahre, kunde, wg, stichtag)
    filter_text = " · ".join(t for t in [f"Kunde {kunde.name}" if kunde else "", f"Warengruppe {wg}" if wg else ""] if t)
    kopf = ["Monat"] + [str(j) for j in d["jahre"]] + ["Veränderung %"]
    zeilen = [[z["monat"], *z["werte"], z["diff"]] for z in d["zeilen"]]
    zeilen += [["Summe", *d["summe"], d["summe_diff"]], [f"Bis {stichtag:%d.%m.}", *d["bis_heute"], d["bis_heute_diff"]]]
    antwort = ausgabe(request, "Mehrjahresvergleich Umsatz netto", kopf, zeilen, f"Jahresvergleich_{bis_jahr}",
                      rechts=tuple(range(1, len(kopf))), untertitel=filter_text)
    return antwort or render(request, "auswertung/jahresvergleich.html", {
        **d, "bis_jahr": bis_jahr, "anzahl_jahre": jahre, "kunde": kunde, "warengruppe": wg,
        "warengruppen": _warengruppen(), "filter_text": filter_text, "jahr_auswahl": range(heute.year, heute.year - 10, -1)})
