from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from artikel.models import Artikel
from artikel.views import suche_artikel
from belege.models import Beleg
from kern.models import Firma
from kern.rollen import BUERO, LAGER, STEUERBERATER, THEKE, rolle

from . import logik
from .adapter import WEGE, adapter_fuer, bestell_csv
from .forms import LieferantForm, PreislisteForm
from .models import Benachrichtigung, Bestellposition, Bestellung, Lieferant, Lieferantenartikel

ALLE = (THEKE, LAGER, BUERO)


def _zurueck(request, standard):
    ziel = request.POST.get("zurueck") or request.GET.get("zurueck") or ""
    if ziel and url_has_allowed_host_and_scheme(ziel, allowed_hosts={request.get_host()}):
        return redirect(ziel)
    return redirect(standard)


def _menge(text):
    try:
        m = Decimal((text or "1").replace(",", "."))
    except InvalidOperation:
        return None
    return m if m > 0 else None


@rolle(*ALLE)
def anfrage(request):
    """Teileanfrage an der Theke: eigener Bestand und alle Lieferanten nebeneinander."""
    q = request.GET.get("q", "").strip()
    eigene = suche_artikel(q, Artikel.objects.filter(aktiv=True))[:20] if q else []
    gruppen = logik.suche(q) if q else []
    return render(request, "einkauf/anfrage.html", {
        "q": q, "eigene": eigene, "gruppen": gruppen, "lieferanten_anzahl": Lieferant.objects.filter(aktiv=True).count(),
    })


@require_POST
@rolle(*ALLE)
def in_bestellung(request):
    angebot = get_object_or_404(Lieferantenartikel.objects.select_related("lieferant", "artikel"), pk=request.POST.get("angebot"))
    menge = _menge(request.POST.get("menge"))
    kundenbeleg = Beleg.objects.filter(pk=request.POST.get("kundenbeleg") or 0).first()
    if menge is None:
        messages.error(request, "Ungültige Menge.")
    else:
        pos = logik.in_bestellung_legen(angebot, menge, request.user, kundenbeleg)
        messages.success(request, f"{menge.normalize():f} × {pos.bezeichnung} in die Bestellung bei {angebot.lieferant} gelegt.")
    return _zurueck(request, "einkauf:bestellungen")


# --- Lieferanten ----------------------------------------------------------------------

@rolle(*ALLE)
def lieferanten(request):
    liste = Lieferant.objects.annotate(angebote=Count("artikel")).order_by("-aktiv", "prioritaet", "name")
    return render(request, "einkauf/lieferanten.html", {"liste": liste})


@rolle(BUERO)
def lieferant_bearbeiten(request, pk=None):
    l = get_object_or_404(Lieferant, pk=pk) if pk else None
    form = LieferantForm(request.POST or None, instance=l)
    if request.method == "POST" and form.is_valid():
        l = form.save()
        messages.success(request, f"{l} gespeichert.")
        return redirect("einkauf:lieferanten")
    return render(request, "formular.html", {
        "form": form, "titel": f"{l} bearbeiten" if l else "Neuer Lieferant", "zurueck": "/einkauf/lieferanten/",
        "kopf_links": ([("🔐 Online-Abfrage & Vorrang", reverse("einkauf:lieferant_zugang", args=[l.pk]))] if l else [])
        + ([("🧾 USt-IdNr. beim BZSt prüfen", reverse("ustid", args=["lieferant", l.pk]))] if l and l.ust_id else []),
        "hinweis": "Anbindungsart TecCom oder API: Solange der Status nicht „Live“ ist, wird automatisch per E-Mail "
                   "(oder, ohne E-Mail-Adresse, manuell) bestellt.",
    })


@rolle(BUERO)
def lieferant_zugang(request, pk):
    """Zugangsdaten zur Online-Abfrage (verschlüsselt, je Firma) und Vorrang-Regeln je Hersteller/Kunde."""
    from kunden.models import Kunde

    from . import preisabfrage
    from .models import Lieferantenvorrang, Lieferantenzugang

    l = get_object_or_404(Lieferant, pk=pk)
    z, _ = Lieferantenzugang.objects.get_or_create(lieferant=l)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion == "zugang":
            adapter = request.POST.get("adapter", "")
            z.adapter = adapter if adapter in preisabfrage.SCHNITTSTELLEN else ""
            z.url = request.POST.get("url", "").strip()[:200]
            z.benutzer = request.POST.get("benutzer", "").strip()[:100]
            z.aktiv = bool(request.POST.get("aktiv")) and bool(z.adapter)
            if request.POST.get("geheim"):
                z.geheim_setzen(request.POST["geheim"])
            elif request.POST.get("geheim_loeschen"):
                z.geheim = ""
            z.save()
            messages.success(request, "Zugang gespeichert (Passwort/Schlüssel verschlüsselt).")
        elif aktion == "vorrang":
            kunde = Kunde.objects.filter(pk=request.POST.get("kunde")).first() if request.POST.get("kunde", "").isdigit() else None
            Lieferantenvorrang.objects.create(lieferant=l, hersteller=request.POST.get("hersteller", "").strip()[:100],
                                              kunde=kunde, rang=int(request.POST.get("rang") or 1))
            messages.success(request, "Vorrang-Regel angelegt.")
        elif aktion == "vorrang_weg":
            Lieferantenvorrang.objects.filter(lieferant=l, pk=request.POST.get("regel") or 0).delete()
            messages.success(request, "Regel entfernt.")
        elif aktion == "testen":
            from artikel.models import Artikel

            artikel = Artikel.objects.filter(bezugsquellen__lieferant=l).first()
            treffer = preisabfrage.live(artikel, [l.pk]).get(l.pk) if artikel else None
            z.refresh_from_db()
            if treffer is not None:
                messages.success(request, f"Verbindung OK – {len(treffer)} Angebot(e) für {artikel.artikelnummer}.")
            else:
                messages.error(request, z.letzter_fehler or "Keine Antwort (Schnittstelle aus oder kein Artikel zugeordnet).")
        return redirect("einkauf:lieferant_zugang", pk=l.pk)
    return render(request, "einkauf/lieferant_zugang.html", {
        "l": l, "z": z, "schnittstellen": preisabfrage.auswahl(), "regeln": l.vorraenge.select_related("kunde"),
        "kunden": Kunde.objects.filter(aktiv=True).order_by("name")[:500]})


@rolle(BUERO)
def preisliste(request, pk):
    l = get_object_or_404(Lieferant, pk=pk)
    form = PreislisteForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            e = logik.preisliste_importieren(l, d["datei"].read(), d["neue_artikel_anlegen"], d["aufschlag"],
                                             dateiname=d["datei"].name)
        except (logik.EinkaufFehler, ValueError) as fehler:
            messages.error(request, str(fehler))
        else:
            messages.success(request, f"Preisliste {l} ({e['format']}): {e['neu']} neu, {e['aktualisiert']} aktualisiert, "
                                      f"{e['zugeordnet']} eigenen Artikeln zugeordnet, {e['angelegt']} Artikel neu angelegt.")
            for f in e["fehler"][:15]:
                messages.warning(request, f)
            from artikel.margenschutz import nach_import
            if nach_import(request):
                return redirect("artikel:margenschutz")
            return redirect("einkauf:lieferanten")
    return render(request, "formular.html", {
        "form": form, "titel": f"Preisliste importieren – {l}", "knopf": "Importieren", "zurueck": "/einkauf/lieferanten/",
        "untertitel": ("Importprofil: " + ", ".join(f"{dict(logik.PREIS_FELDER)[f].rstrip(' *')} = „{s}“"
                                                    for f, s in l.importprofil.get("spalten", {}).items() if s))
        if l.importprofil.get("spalten") else "Kein Importprofil – Spalten werden automatisch erkannt.",
        "hinweis": "Formate: CSV (Trennzeichen ; , oder Tab), Excel .xlsx (erstes Tabellenblatt), Datanorm 4 (A- und B-Sätze).\n"
        "Pflicht: Artikelnummer, Bezeichnung, EK. Weichen die Spaltennamen ab: Lieferanten-Register → „Importprofil“.\n"
        + (f"Rabatt {l.preisliste_rabatt_prozent} % wird vom Preis abgezogen (Listenpreis → EK).\n"
           if l.preisliste_rabatt_prozent else "")
        + "Zuordnung zu eigenen Artikeln über EAN, sonst Hersteller + Herstellernummer.\nVorlage: /einkauf/preisliste-vorlage.csv",
    })


@rolle(*ALLE)
def preisliste_vorlage(request):
    antwort = HttpResponse(content_type="text/csv; charset=utf-8")
    antwort["Content-Disposition"] = 'attachment; filename="preisliste-vorlage.csv"'
    antwort.write("﻿" + ";".join(logik.PREIS_SPALTEN) + "\n")
    antwort.write("123456;Bremsbelagsatz Vorderachse;Musterbrems;MB-4471;;23,40;15;1\n")
    return antwort


# --- Bestellungen ---------------------------------------------------------------------

@rolle(*ALLE)
def bestellungen(request):
    status = request.GET.get("status", "offen")
    qs = Bestellung.objects.select_related("lieferant").annotate(anzahl=Count("positionen")).order_by("-erstellt_am")
    if status == "offen":
        qs = qs.filter(status__in=[Bestellung.ENTWURF, Bestellung.BESTELLT, Bestellung.TEILGELIEFERT])
    elif status:
        qs = qs.filter(status=status)
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    return render(request, "einkauf/bestellungen.html", {"seite": seite, "status": status, "stati": Bestellung.STATUS})


@rolle(*ALLE)
def bestellung(request, pk):
    b = get_object_or_404(Bestellung.objects.select_related("lieferant"), pk=pk)
    positionen = b.positionen.select_related("artikel", "kundenbeleg__kunde")
    if request.method == "POST" and b.ist_entwurf:
        for p in positionen:
            if request.POST.get(f"weg_{p.pk}"):
                p.delete()
                continue
            menge = _menge(request.POST.get(f"menge_{p.pk}"))
            if menge and menge != p.menge:
                p.menge = menge
                p.save(update_fields=["menge"])
        b.bemerkung = request.POST.get("bemerkung", "")
        b.save(update_fields=["bemerkung"])
        messages.success(request, "Gespeichert.")
        return redirect("einkauf:bestellung", pk=pk)
    return render(request, "einkauf/bestellung.html", {
        "b": b, "positionen": positionen, "wege": WEGE, "adapter": adapter_fuer(b.lieferant),
        "wareneingaenge": b.wareneingaenge.select_related("benutzer"),
    })


@require_POST
@rolle(LAGER, BUERO)
def versenden(request, pk):
    b = get_object_or_404(Bestellung, pk=pk)
    try:
        meldung = logik.versenden(b, request.user, request.POST.get("weg", "auto"))
    except logik.EinkaufFehler as e:
        messages.error(request, str(e))
    else:
        messages.success(request, f"Bestellung {Bestellung.objects.get(pk=pk).nummer}: {meldung}")
    return redirect("einkauf:bestellung", pk=pk)


@require_POST
@rolle(LAGER, BUERO)
def stornieren(request, pk):
    b = get_object_or_404(Bestellung, pk=pk)
    if b.ist_entwurf:
        b.delete()
        messages.success(request, "Entwurf gelöscht.")
        return redirect("einkauf:bestellungen")
    if b.status == Bestellung.BESTELLT:
        b.status = Bestellung.STORNIERT
        b.save(update_fields=["status"])
        messages.success(request, "Bestellung als storniert markiert. Bitte dem Lieferanten Bescheid geben.")
    else:
        messages.error(request, "Teilweise gelieferte Bestellungen können nicht storniert werden.")
    return redirect("einkauf:bestellung", pk=pk)


@require_POST
@rolle(LAGER, BUERO)
def wareneingang(request, pk):
    b = get_object_or_404(Bestellung, pk=pk)
    mengen = {}
    for p in b.positionen.all():
        if request.POST.get("komplett"):  # Knopf 1: alles wie bestellt
            mengen[p.pk] = p.offen
            continue
        try:
            m = Decimal((request.POST.get(f"ein_{p.pk}") or "0").replace(",", "."))
        except InvalidOperation:
            messages.error(request, f"Ungültige Menge bei {p.bezeichnung}.")
            return redirect("einkauf:bestellung", pk=pk)
        mengen[p.pk] = m
    try:
        we, kunden = logik.wareneingang(b, mengen, request.POST.get("lieferschein_nr", "").strip(),
                                        request.POST.get("ek_uebernehmen") == "1", request.user)
    except logik.EinkaufFehler as e:
        messages.error(request, str(e))
    else:
        messages.success(request, "Wareneingang gebucht, Lagerbestand erhöht.")
        if kunden:
            messages.warning(request, f"{kunden} Kundenauftrag/-aufträge: Ware ist da – bitte Kunden benachrichtigen.")
    return redirect("einkauf:bestellung", pk=pk)


@rolle(*ALLE)
def bestellung_druck(request, pk):
    b = get_object_or_404(Bestellung.objects.select_related("lieferant"), pk=pk)
    return render(request, "einkauf/bestellung_druck.html", {"b": b, "firma": Firma.laden()})


@rolle(*ALLE)
def bestellung_csv(request, pk):
    b = get_object_or_404(Bestellung, pk=pk)
    antwort = HttpResponse(bestell_csv(b), content_type="text/csv; charset=utf-8")
    antwort["Content-Disposition"] = f'attachment; filename="Bestellung_{b.nummer or b.pk}.csv"'
    return antwort


# --- Bestellvorschlag & Kundenaufträge ------------------------------------------------

@rolle(LAGER, BUERO)
def vorschlag(request):
    from .models import Ablage, geparkt

    vorschlaege = logik.bestellvorschlag()
    if request.method == "POST":
        gewaehlt = set(request.POST.getlist("artikel"))
        auswahl = [(v["artikel"], _menge(request.POST.get(f"menge_{v['artikel'].pk}")) or v["menge"], v["angebot"])
                   for v in vorschlaege if str(v["artikel"].pk) in gewaehlt]
        if "parken" in request.POST:
            if not auswahl:
                messages.error(request, "Bitte mindestens einen Artikel ankreuzen.")
                return redirect("einkauf:vorschlag")
            ablage = logik.parken(request.POST.get("ablage_name"), auswahl, request.user)
            messages.success(request, f"{len(auswahl)} Artikel in der Ablage „{ablage}“ geparkt.")
            return redirect("einkauf:vorschlag")
        anzahl = 0
        for artikel, menge, angebot in auswahl:
            if angebot:
                logik.in_bestellung_legen(angebot, menge, request.user)
                anzahl += 1
        messages.success(request, f"{anzahl} Artikel in Bestellentwürfe übernommen. Bitte prüfen und versenden.")
        return redirect("einkauf:bestellungen")
    return render(request, "einkauf/vorschlag.html", {
        "vorschlaege": vorschlaege, "geparkt": geparkt(),
        "ablagen": Ablage.objects.prefetch_related("positionen__artikel", "positionen__angebot__lieferant").select_related("erstellt_von"),
    })


@require_POST
@rolle(LAGER, BUERO)
def ablage(request, pk):
    from .models import Ablage

    a = get_object_or_404(Ablage, pk=pk)
    if request.POST.get("aktion") == "loeschen":
        a.delete()
        messages.success(request, f"Ablage „{a}“ gelöscht.")
        return redirect("einkauf:vorschlag")
    gelegt, ohne = logik.ablage_bestellen(a, request.user)
    messages.success(request, f"{gelegt} Artikel aus „{a}“ in Bestellentwürfe gelegt.")
    if ohne:
        messages.warning(request, f"Ohne lieferbares Angebot, bleiben geparkt: {', '.join(ohne)}")
    return redirect("einkauf:bestellungen")


@rolle(*ALLE)
def fuer_auftrag(request, pk):
    beleg = get_object_or_404(Beleg.objects.select_related("kunde"), pk=pk)
    fehl = logik.fehlmengen_fuer_auftrag(beleg)
    if request.method == "POST":
        strecke = request.POST.get("strecke") == "1"
        anschrift = ""
        if strecke:
            anschrift = beleg.lieferanschrift_anzeige or (beleg.anschrift_entwurf if beleg.kunde_id else "")
            if not anschrift.strip():
                messages.error(request, "Für ein Streckengeschäft braucht der Beleg einen Kunden mit Anschrift.")
                return redirect("einkauf:fuer_auftrag", pk=pk)
        anzahl = 0
        for f in fehl:
            if f["angebot"]:
                logik.in_bestellung_legen(f["angebot"], f["menge"], request.user, kundenbeleg=beleg,
                                          strecke=strecke, lieferanschrift=anschrift)
                anzahl += 1
        messages.success(request, f"{anzahl} Teile für {beleg} in Bestellentwürfe gelegt"
                         + (" – als Streckengeschäft direkt an den Kunden." if strecke else "."))
        return redirect("einkauf:bestellungen")
    bestellt = Bestellposition.objects.filter(kundenbeleg=beleg).select_related("bestellung__lieferant")
    return render(request, "einkauf/fuer_auftrag.html", {"beleg": beleg, "fehl": fehl, "bestellt": bestellt})


@rolle(*ALLE)
def benachrichtigungen(request):
    if request.method == "POST":
        n = get_object_or_404(Benachrichtigung, pk=request.POST.get("id"))
        n.erledigt_am, n.erledigt_von = timezone.now(), request.user
        n.save()
        messages.success(request, "Als erledigt markiert.")
        return redirect("einkauf:benachrichtigungen")
    offen = Benachrichtigung.objects.filter(erledigt_am__isnull=True).select_related("kunde", "beleg")
    erledigt = Benachrichtigung.objects.filter(erledigt_am__isnull=False).select_related("kunde", "beleg", "erledigt_von")[:30]
    return render(request, "einkauf/benachrichtigungen.html", {"offen": offen, "erledigt": erledigt, "firma": Firma.laden()})


# --- Eingangsrechnungen ---------------------------------------------------------------

@rolle(BUERO, STEUERBERATER)
def rechnungen(request):
    from django import forms as dj_forms

    from kern import ki

    from . import eingang
    from . import rechnungen as rl
    from .models import Eingangsrechnung

    class UploadForm(dj_forms.Form):
        datei = dj_forms.FileField(label="Rechnung (XML, PDF oder Foto)",
                                   widget=dj_forms.ClearableFileInput(attrs={"accept": ".xml,.pdf,image/*"}))

    form = UploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            r = rl.erfassen(form.cleaned_data["datei"], request.user)
        except (eingang.KeineERechnung, ki.KiFehler) as e:
            messages.error(request, str(e))
        else:
            messages.success(request, f"{r} erfasst ({r.format}).")
            return redirect("einkauf:rechnung", pk=r.pk)
    status = request.GET.get("status", "offen")
    qs = Eingangsrechnung.objects.select_related("lieferant", "bestellung")
    if status:
        qs = qs.filter(status=status)
    return render(request, "einkauf/rechnungen.html", {
        "form": form, "liste": qs[:200], "status": status, "stati": Eingangsrechnung.STATUS, "ki_bereit": ki.verfuegbar(),
    })


@rolle(BUERO, STEUERBERATER)
def rechnung(request, pk):
    from . import rechnungen as rl
    from .models import Eingangsrechnung

    r = get_object_or_404(Eingangsrechnung.objects.select_related("lieferant", "bestellung"), pk=pk)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion == "zuordnen":
            r.lieferant = Lieferant.objects.filter(pk=request.POST.get("lieferant") or 0).first()
            r.bestellung = Bestellung.objects.filter(pk=request.POST.get("bestellung") or 0).first()
            r.save(update_fields=["lieferant", "bestellung"])
            messages.success(request, "Zuordnung gespeichert.")
        elif aktion in (Eingangsrechnung.GEPRUEFT, Eingangsrechnung.BEZAHLT, Eingangsrechnung.OFFEN):
            r.status = aktion
            if aktion == Eingangsrechnung.GEPRUEFT:
                r.geprueft_von = request.user
            r.save(update_fields=["status", "geprueft_von"])
            messages.success(request, f"Status: {r.get_status_display()}.")
        return redirect("einkauf:rechnung", pk=pk)
    zeilen, hinweise = rl.abgleich(r)
    bestellungen = Bestellung.objects.exclude(status__in=[Bestellung.ENTWURF, Bestellung.STORNIERT])
    if r.lieferant:
        bestellungen = bestellungen.filter(lieferant=r.lieferant)
    return render(request, "einkauf/rechnung.html", {
        "r": r, "zeilen": zeilen, "abgleich_hinweise": hinweise, "lieferanten": Lieferant.objects.order_by("name"),
        "bestellungen": bestellungen.select_related("lieferant").order_by("-bestellt_am")[:50],
        "abweichungen": sum(1 for z in zeilen if z["status"] in ("abweichung", "fehlt")),
    })


@rolle(BUERO, STEUERBERATER)
def rechnung_datei(request, pk):
    from django.http import FileResponse

    from .models import Eingangsrechnung

    r = get_object_or_404(Eingangsrechnung, pk=pk)
    return FileResponse(r.datei.open("rb"), as_attachment=request.GET.get("download") == "1", filename=r.dateiname or None)



# --- Wareneingänge: Lieferschein-Import und Liste --------------------------------------

@rolle(BUERO)
def importprofil(request, pk):
    """Spalten einer Lieferanten-Preisliste (CSV/Excel) einmal zuordnen; gilt für alle künftigen Importe."""
    from . import importformate as fmt

    l = get_object_or_404(Lieferant, pk=pk)
    profil = l.importprofil or {}
    kontext = {"l": l, "profil": profil, "felder": logik.PREIS_FELDER,
               "namen": dict(logik.PREIS_FELDER)}
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion == "loeschen":
            l.importprofil = {}
            l.save(update_fields=["importprofil"])
            messages.info(request, "Importprofil gelöscht – Spalten werden wieder automatisch erkannt.")
            return redirect("einkauf:importprofil", pk=pk)
        if aktion == "speichern":
            spalten = {f: request.POST.get(f"feld_{f}", "") for f, _ in logik.PREIS_FELDER}
            fehlend = [dict(logik.PREIS_FELDER)[f].rstrip(" *") for f in logik.PFLICHT if not spalten.get(f)]
            if fehlend:
                messages.error(request, "Bitte zuordnen: " + ", ".join(fehlend))
            else:
                kz = request.POST.get("kopfzeile", "1")
                l.importprofil = {"kopfzeile": int(kz) if kz.isdigit() and int(kz) > 0 else 1,
                                  "spalten": {f: s for f, s in spalten.items() if s}}
                l.save(update_fields=["importprofil"])
                messages.success(request, f"Importprofil für {l} gespeichert.")
                return redirect("einkauf:preisliste", pk=pk)
        datei = request.FILES.get("datei")
        if aktion == "lesen" and datei:
            roh = datei.read()
            try:
                if not fmt.ist_xlsx(roh) and fmt.ist_datanorm(roh):
                    messages.info(request, "Datanorm-Dateien haben ein festes Format – kein Importprofil nötig.")
                    return redirect("einkauf:importprofil", pk=pk)
                zeilen = fmt.tabelle(datei.name, roh)
            except fmt.FormatFehler as e:
                messages.error(request, str(e))
                return redirect("einkauf:importprofil", pk=pk)
            kz = request.POST.get("kopfzeile", "")
            k = int(kz) - 1 if kz.isdigit() and 0 < int(kz) <= len(zeilen) else logik._kopfzeile(zeilen, {})
            kopf = [s for s in zeilen[k] if s]
            erkannt = fmt.spalten_finden(zeilen[k], logik.PREIS_ALIASE)
            vorbelegt = {f: (profil.get("spalten", {}).get(f) if profil.get("spalten", {}).get(f) in kopf
                             else (zeilen[k][erkannt[f]] if f in erkannt else "")) for f, _ in logik.PREIS_FELDER}
            kontext.update({"kopf": kopf, "kopfzeile": k + 1, "vorbelegt": vorbelegt, "dateiname": datei.name,
                            "beispiel": [dict(zip(zeilen[k], z)) for z in zeilen[k + 1:k + 4]]})
    return render(request, "einkauf/importprofil.html", kontext)


@rolle(*ALLE)
def wareneingaenge(request):
    """Wareneingangsliste (Zeitraum, Lieferant) mit CSV-Export; oben Lieferschein einlesen."""
    import csv
    from datetime import date

    from .models import Wareneingang

    heute = timezone.localdate()
    try:
        von = date.fromisoformat(request.GET["von"]) if request.GET.get("von") else heute.replace(day=1)
        bis = date.fromisoformat(request.GET["bis"]) if request.GET.get("bis") else heute
    except ValueError:
        von, bis = heute.replace(day=1), heute
    qs = (Wareneingang.objects.filter(zeit__date__gte=von, zeit__date__lte=bis)
          .select_related("bestellung__lieferant", "benutzer").prefetch_related("positionen__artikel", "positionen__bestellposition"))
    if request.GET.get("lieferant", "").isdigit():
        qs = qs.filter(bestellung__lieferant_id=int(request.GET["lieferant"]))
    liste = list(qs)
    if request.GET.get("format") == "csv":
        antwort = HttpResponse(content_type="text/csv; charset=utf-8")
        antwort["Content-Disposition"] = f'attachment; filename="Wareneingaenge_{von}_{bis}.csv"'
        antwort.write("\ufeff")
        w = csv.writer(antwort, delimiter=";")
        w.writerow(["Datum", "Lieferant", "Bestellung", "Lieferschein", "Artikelnr.", "Bezeichnung", "Menge", "EK netto",
                    "Wert netto", "Benutzer"])
        for we in liste:
            for p in we.positionen.all():
                w.writerow([f"{timezone.localtime(we.zeit):%d.%m.%Y %H:%M}", we.bestellung.lieferant.name, we.bestellung.nummer,
                            we.lieferschein_nr, p.artikel.artikelnummer if p.artikel else "", p.bestellposition.bezeichnung,
                            str(p.menge).replace(".", ","), str(p.ek_netto).replace(".", ","), str(p.wert).replace(".", ","),
                            we.benutzer or ""])
        return antwort
    return render(request, "einkauf/wareneingaenge.html", {
        "liste": liste, "von": von, "bis": bis, "summe": sum((we.wert for we in liste), Decimal("0")),
        "lieferanten": Lieferant.objects.filter(aktiv=True).order_by("name"),
    })


@rolle(LAGER, BUERO)
def lieferschein(request):
    """Lieferschein-Datei hochladen -> Zuordnung zu offenen Bestellungen -> Vorschau."""
    from kern import ki

    from . import lieferschein as ls

    if request.method != "POST":
        return redirect("einkauf:wareneingaenge")
    lieferant = Lieferant.objects.filter(pk=request.POST.get("lieferant") or 0).first()
    datei = request.FILES.get("datei")
    if lieferant is None or datei is None:
        messages.error(request, "Bitte Lieferant und Lieferschein-Datei wählen.")
        return redirect("einkauf:wareneingaenge")
    try:
        daten = ls.lesen(datei.name, datei.read(), request.user)
    except (ls.LieferscheinFehler, ki.KiFehler) as e:
        messages.error(request, str(e))
        return redirect("einkauf:wareneingaenge")
    zuordnung, unbekannt = ls.zuordnen(lieferant, daten["zeilen"])
    request.session["lieferschein"] = {
        "lieferant": lieferant.pk, "ls_nr": (request.POST.get("lieferschein_nr") or daten["lieferschein_nr"])[:60],
        "format": daten["format"], "zuordnung": [[z["pos"].pk, str(z["menge"]), z["text"]] for z in zuordnung],
        "unbekannt": [{"text": u["text"], "menge": str(u["menge"]), "grund": u["grund"]} for u in unbekannt],
    }
    return redirect("einkauf:lieferschein_vorschau")


@rolle(LAGER, BUERO)
def lieferschein_vorschau(request):
    """2-Knopf-Entscheidung: alles wie Lieferschein buchen oder Mengen anpassen und buchen."""
    from collections import defaultdict

    from django.db import transaction

    daten = request.session.get("lieferschein")
    if not daten:
        return redirect("einkauf:wareneingaenge")
    lieferant = get_object_or_404(Lieferant, pk=daten["lieferant"])
    positionen = {p.pk: p for p in Bestellposition.objects.filter(pk__in=[z[0] for z in daten["zuordnung"]])
                  .select_related("bestellung", "artikel")}
    zeilen = [{"pos": positionen[pk], "menge": Decimal(m), "text": t} for pk, m, t in daten["zuordnung"] if pk in positionen]
    if request.method == "POST":
        if request.POST.get("aktion") == "verwerfen":
            request.session.pop("lieferschein", None)
            messages.info(request, "Lieferschein verworfen.")
            return redirect("einkauf:wareneingaenge")
        je_bestellung = defaultdict(dict)
        for z in zeilen:
            menge = _menge(request.POST.get(f"ein_{z['pos'].pk}")) if request.POST.get("aktion") != "alles" else z["menge"]
            if menge:
                je_bestellung[z["pos"].bestellung][z["pos"].pk] = menge
        if not je_bestellung:
            messages.error(request, "Keine Menge zum Buchen.")
            return redirect("einkauf:lieferschein_vorschau")
        try:
            with transaction.atomic():
                kunden = 0
                for b, mengen in je_bestellung.items():
                    _, k = logik.wareneingang(b, mengen, daten["ls_nr"], request.POST.get("ek_uebernehmen") == "1",
                                              request.user)
                    kunden += k
        except logik.EinkaufFehler as e:
            messages.error(request, str(e))
            return redirect("einkauf:lieferschein_vorschau")
        request.session.pop("lieferschein", None)
        messages.success(request, f"Wareneingang zu {len(je_bestellung)} Bestellung(en) gebucht.")
        if kunden:
            messages.warning(request, f"{kunden} Kundenauftrag/-aufträge: Ware ist da – bitte Kunden benachrichtigen.")
        return redirect("einkauf:wareneingaenge")
    return render(request, "einkauf/lieferschein_vorschau.html", {
        "lieferant": lieferant, "daten": daten, "zeilen": zeilen, "unbekannt": daten["unbekannt"],
        "passt": bool(zeilen) and not daten["unbekannt"],
    })



# --- Rückstände, Reklamationen, Retouren (E3d) -----------------------------------------

@rolle(*ALLE)
def rueckstaende(request):
    lieferant = Lieferant.objects.filter(pk=request.GET.get("lieferant") or 0).first()
    liste = logik.rueckstaende(lieferant)
    if request.GET.get("nur") == "ueberfaellig":
        liste = [p for p in liste if p.ueberfaellig]
    kontext = {"liste": liste, "lieferant": lieferant, "firma": Firma.laden(), "jetzt": timezone.now(),
               "lieferanten": Lieferant.objects.filter(aktiv=True).order_by("name"),
               "ueberfaellig": sum(1 for p in liste if p.ueberfaellig)}
    vorlage = "einkauf/rueckstaende_druck.html" if request.GET.get("druck") else "einkauf/rueckstaende.html"
    return render(request, vorlage, kontext)


@rolle(*ALLE)
def reklamationen(request):
    from .models import Reklamation

    qs = Reklamation.objects.select_related("kunde", "lieferant", "artikel", "kundenbeleg")
    filter_ = request.GET.get("status", "offen")
    if filter_ == "offen":
        qs = qs.filter(status__in=Reklamation.OFFENE)
    elif filter_ in dict(Reklamation.STATUS):
        qs = qs.filter(status=filter_)
    if request.GET.get("q"):
        q = request.GET["q"].strip()
        from django.db.models import Q

        qs = qs.filter(Q(nummer__icontains=q) | Q(bezeichnung__icontains=q) | Q(kunde__name__icontains=q)
                       | Q(kundenbeleg__nummer__iexact=q))
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    return render(request, "einkauf/reklamationen.html", {"seite": seite, "filter": filter_, "status": Reklamation.STATUS})


@rolle(*ALLE)
def reklamation_neu(request):
    from . import reklamation as rk
    from .forms import ReklamationForm
    from .models import ReklamationFoto

    initial = {}
    if request.GET.get("beleg", "").isdigit():
        b = Beleg.objects.filter(pk=int(request.GET["beleg"])).first()
        if b and b.nummer:
            initial["belegnummer"] = b.nummer
    form = ReklamationForm(request.POST or None, request.FILES or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            if d.get("foto"):
                rk.foto_pruefen(d["foto"])
            rek = rk.anlegen(request.user, art=d["art"], artikel=d["artikel"], bezeichnung=(d["bezeichnung"] or "").strip(),
                             menge=d["menge"], kundenbeleg=d["kundenbeleg"], lieferant=d["lieferant"],
                             beschreibung=d["beschreibung"])
        except rk.ReklamationFehler as e:
            messages.error(request, str(e))
        else:
            if d.get("foto"):
                ReklamationFoto.objects.create(reklamation=rek, datei=d["foto"])
            messages.success(request, f"Reklamation {rek.nummer} angelegt.")
            return redirect("einkauf:reklamation", pk=rek.pk)
    return render(request, "formular.html", {"form": form, "titel": "Reklamation erfassen", "knopf": "Anlegen",
                                             "zurueck": "/einkauf/reklamationen/"})


@rolle(*ALLE)
def reklamation(request, pk):
    from . import reklamation as rk
    from .models import Reklamation, ReklamationFoto

    rek = get_object_or_404(Reklamation.objects.select_related("kunde", "lieferant", "artikel", "kundenbeleg",
                                                                "kunden_gutschrift"), pk=pk)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        try:
            if aktion == "status":
                gs = None
                nr = (request.POST.get("gutschrift") or "").strip()
                if nr:
                    gs = Beleg.objects.filter(nummer__iexact=nr, typ=Beleg.GUTSCHRIFT).first()
                    if gs is None:
                        raise rk.ReklamationFehler(f"Gutschrift {nr} nicht gefunden.")
                rk.status_setzen(rek, request.POST.get("status", rek.status), request.POST.get("text", "").strip(),
                                 request.user, kunden_gutschrift=gs)
            elif aktion == "lieferant":
                rek.lieferant = Lieferant.objects.filter(pk=request.POST.get("lieferant") or 0).first()
                rek.save(update_fields=["lieferant"])
                rk.ereignis(rek, f"Lieferant: {rek.lieferant or '–'}", request.user, rek.status)
            elif aktion == "foto" and request.FILES.get("foto"):
                rk.foto_pruefen(request.FILES["foto"])
                ReklamationFoto.objects.create(reklamation=rek, datei=request.FILES["foto"])
                rk.ereignis(rek, "Foto hinzugefügt", request.user, rek.status)
            elif aktion == "retoure":
                retoure = rk.retoure_aus_reklamation(rek, request.user)
                messages.success(request, "Retoure vorbereitet – bitte prüfen und versenden.")
                return redirect("einkauf:retoure", pk=retoure.pk)
        except rk.ReklamationFehler as e:
            messages.error(request, str(e))
        return redirect("einkauf:reklamation", pk=pk)
    retouren = {p.retoure for p in rek.retourepositionen.select_related("retoure")}
    return render(request, "einkauf/reklamation.html", {
        "rek": rek, "ereignisse": rek.ereignisse.select_related("benutzer"), "fotos": rek.fotos.all(), "retouren": retouren,
        "status": Reklamation.STATUS, "lieferanten": Lieferant.objects.filter(aktiv=True).order_by("name")})


@rolle(*ALLE)
def reklamation_foto(request, pk):
    from django.http import FileResponse

    from .models import ReklamationFoto

    f = get_object_or_404(ReklamationFoto, pk=pk)
    return FileResponse(f.datei.open("rb"), filename=f.datei.name.rsplit("/", 1)[-1])


@rolle(LAGER, BUERO)
def retouren(request):
    from . import reklamation as rk
    from .models import Retoure

    if request.method == "POST":
        l = get_object_or_404(Lieferant, pk=request.POST.get("lieferant") or 0)
        return redirect("einkauf:retoure", pk=rk.retoure_entwurf(l, request.user).pk)
    qs = Retoure.objects.select_related("lieferant").prefetch_related("positionen")
    if request.GET.get("status") in dict(Retoure.STATUS):
        qs = qs.filter(status=request.GET["status"])
    return render(request, "einkauf/retouren.html", {
        "seite": Paginator(qs, 50).get_page(request.GET.get("seite")), "status": Retoure.STATUS,
        "lieferanten": Lieferant.objects.filter(aktiv=True).order_by("name")})


@rolle(LAGER, BUERO)
def retoure(request, pk):
    from artikel.models import finde_per_code

    from . import reklamation as rk
    from .models import Retoure

    r = get_object_or_404(Retoure.objects.select_related("lieferant"), pk=pk)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        try:
            if aktion == "hinzufuegen":
                code = (request.POST.get("code") or "").strip()
                artikel = finde_per_code(code)
                if artikel is None:
                    raise rk.ReklamationFehler(f"Kein Artikel zu „{code}“ gefunden.")
                rk.position_hinzufuegen(r, artikel, _menge(request.POST.get("menge")) or Decimal("1"))
            elif aktion == "entfernen" and r.status == Retoure.ENTWURF:
                r.positionen.filter(pk=request.POST.get("position") or 0).delete()
            elif aktion == "grund" and r.status == Retoure.ENTWURF:
                r.grund = request.POST.get("grund", "")
                r.save(update_fields=["grund"])
            elif aktion == "versenden":
                r = rk.retoure_versenden(r, request.user, lager_buchen=request.POST.get("lager_buchen") == "1")
                messages.success(request, f"Retoure {r.nummer} versendet – Retourenschein drucken und der Ware beilegen.")
            elif aktion in (Retoure.GUTGESCHRIEBEN, Retoure.ABGELEHNT):
                rk.retoure_abschliessen(r, aktion, request.user, betrag=_menge(request.POST.get("betrag")),
                                        zurueck_ins_lager=request.POST.get("zurueck") == "1",
                                        notiz=request.POST.get("notiz", "").strip())
                messages.success(request, "Retoure abgeschlossen.")
            elif aktion == "loeschen" and r.status == Retoure.ENTWURF:
                r.delete()
                messages.info(request, "Retoure-Entwurf gelöscht.")
                return redirect("einkauf:retouren")
        except rk.ReklamationFehler as e:
            messages.error(request, str(e))
        return redirect("einkauf:retoure", pk=pk)
    return render(request, "einkauf/retoure.html", {"r": r, "positionen": r.positionen.select_related("artikel", "reklamation")})


@rolle(LAGER, BUERO)
def retoure_druck(request, pk):
    from .models import Retoure

    r = get_object_or_404(Retoure.objects.select_related("lieferant"), pk=pk)
    return render(request, "einkauf/retoure_druck.html", {"r": r, "firma": Firma.laden(), "positionen": r.positionen.all()})
