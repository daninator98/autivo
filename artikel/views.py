from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from kern.inline import fertig as inline_fertig
from kern.inline import ist_inline
from kern.models import kundenansicht_aktiv
from kern.rollen import BUERO, LAGER, THEKE, WERKSTATT, rolle
from lager.models import Lagerbewegung

from .forms import PREISFELDER, ArtikelForm, ImportForm
from .importer import SPALTEN, importiere
from .kalkulation import mindestmarge
from .models import Artikel, Vergleichsnummer, vergleich_q, vergleichsnummer_hinzufuegen


def suche_artikel(q, qs=None):
    qs = Artikel.objects.all() if qs is None else qs
    if not q:
        return qs
    import re

    from .models import nummer_norm, such_falten

    for teil in q.split():
        bedingung = (Q(suchindex__contains=such_falten(teil)) | Q(artikelnummer__icontains=teil)
                     | Q(bezeichnung__icontains=teil) | Q(ean=teil) | vergleich_q(teil))
        n = nummer_norm(teil)
        if len(n) >= 4 and re.search(r"\d", n):  # Nummer ohne Leer-/Trennzeichen
            bedingung |= Q(suchindex__contains=n.lower())
        qs = qs.filter(bedingung)
    return qs


def _filtern(request, qs):
    """Filter der Artikelliste: Hersteller, Warengruppe, Lieferant, Bestand."""
    from django.db.models import F

    g = request.GET
    if g.get("hersteller"):
        qs = qs.filter(hersteller=g["hersteller"])
    if g.get("warengruppe"):
        qs = qs.filter(warengruppe=g["warengruppe"])
    if g.get("lieferant", "").isdigit():
        qs = qs.filter(bezugsquellen__lieferant_id=int(g["lieferant"])).distinct()
    bestand = g.get("bestand")
    if bestand == "vorraetig":
        qs = qs.filter(lagerbestand__gt=0)
    elif bestand == "ohne":
        qs = qs.filter(lagerbestand__lte=0)
    elif bestand == "unter_min":
        qs = qs.filter(mindestbestand__gt=0, lagerbestand__lt=F("mindestbestand"))
    elif bestand == "sets":
        qs = qs.filter(bestandteile__isnull=False).distinct()
    return qs


@rolle(THEKE, LAGER, BUERO, WERKSTATT)
def liste(request):
    q = request.GET.get("q", "").strip()
    from einkauf.models import Lieferant

    qs = suche_artikel(q).annotate(
        lagerbestand=Coalesce(Sum("lagerbewegungen__menge"), Value(0), output_field=DecimalField())
    )
    if request.GET.get("inaktiv") != "1":
        qs = qs.filter(aktiv=True)
    qs = _filtern(request, qs).order_by("artikelnummer")
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    grenze = mindestmarge()
    for a in seite:
        a.warnung = a.preiswarnung(grenze)
    werte = Artikel.objects.filter(aktiv=True)
    return render(request, "artikel/liste.html", {
        "seite": seite, "q": q,
        "hersteller": werte.exclude(hersteller="").values_list("hersteller", flat=True).distinct().order_by("hersteller"),
        "warengruppen": werte.exclude(warengruppe="").values_list("warengruppe", flat=True).distinct().order_by("warengruppe"),
        "lieferanten": Lieferant.objects.filter(aktiv=True).order_by("name"),
        "filter_aktiv": any(request.GET.get(k) for k in ("hersteller", "warengruppe", "lieferant", "bestand")),
    })


@login_required
def detail(request, pk):
    artikel = get_object_or_404(Artikel, pk=pk)
    je_platz = (
        Lagerbewegung.objects.filter(artikel=artikel)
        .values("lagerplatz__bezeichnung", "lagerplatz_id")
        .annotate(menge=Sum("menge"))
        .order_by("lagerplatz__bezeichnung")
    )
    bewegungen = artikel.lagerbewegungen.select_related("lagerplatz", "beleg", "benutzer")[:30]
    from einkauf.logik import angebote
    from einkauf.models import bestellt_offen

    return render(request, "artikel/detail.html", {
        "a": artikel, "je_platz": je_platz, "bewegungen": bewegungen,
        "angebote": angebote(artikel), "unterwegs": bestellt_offen(artikel), "warnung": artikel.preiswarnung(),
        "vergleich": artikel.vergleichsnummern.all(), "vergleich_arten": Vergleichsnummer.ARTEN,
        "aktionspreise": artikel.aktionspreise.all()[:10], "festpreise": artikel.festpreise.select_related("kunde", "kundengruppe"),
        "aktion_form": _aktion_form(), **(_kalkulation_kontext(request, artikel) if not kundenansicht_aktiv(request.user) else {}),
        "in_sets": artikel.in_sets.select_related("set"), "bezuege": artikel.bezuege.select_related("ziel"),
        "bezogen_von": artikel.bezogen_von.filter(art="ersatz").select_related("artikel"),
        "verkaufstext_vorschlag": request.session.get(f"verkaufstext_{artikel.pk}"),
    })


def _aktion_form():
    from django.utils import timezone

    from .forms import AktionspreisForm

    return AktionspreisForm(initial={"von": timezone.localdate()})


def _art(wert):
    return wert if wert in dict(Vergleichsnummer.ARTEN) else Vergleichsnummer.OE


def _quelle(wert):
    return {"foto": Vergleichsnummer.FOTO, "internet": Vergleichsnummer.INTERNET}.get(wert, Vergleichsnummer.HAND)


@require_POST
@rolle(BUERO, LAGER)
def vergleichsnummer(request, pk):
    """Vergleichsnummer hinzufügen (nummer, marke, art) oder löschen (loeschen=<id>). Auch aus der Fotosuche."""
    artikel = get_object_or_404(Artikel, pk=pk)
    weiter = request.POST.get("weiter", "")
    if not url_has_allowed_host_and_scheme(weiter, allowed_hosts={request.get_host()}) or not weiter.startswith("/"):
        weiter = reverse("artikel:detail", args=[pk])
    if request.POST.get("loeschen"):
        v = artikel.vergleichsnummern.filter(pk=request.POST["loeschen"]).first()
        if v:
            v.delete()
            messages.success(request, f"Vergleichsnummer {v} entfernt.")
        return redirect(weiter)
    if "auswahl" in request.POST:
        # Mehrere Nummern aus der Fotosuche, je Häkchen "quelle|art|marke|nummer"
        gespeichert = []
        for wert in request.POST.getlist("auswahl"):
            teile = wert.split("|", 3)
            if len(teile) == 4:
                v, neu = vergleichsnummer_hinzufuegen(artikel, teile[3], teile[2], _art(teile[1]), _quelle(teile[0]))
                if neu:
                    gespeichert.append(str(v))
        if gespeichert:
            messages.success(request, f"Bei {artikel.artikelnummer} gespeichert: {', '.join(gespeichert)}.")
        else:
            messages.info(request, "Keine neue Nummer ausgewählt.")
        return redirect(weiter)
    v, neu = vergleichsnummer_hinzufuegen(artikel, request.POST.get("nummer", ""), request.POST.get("marke", ""),
                                          _art(request.POST.get("art")), _quelle(request.POST.get("quelle")))
    if v is None:
        messages.error(request, "Bitte eine gültige Nummer eingeben (mindestens 4 Buchstaben/Ziffern).")
    elif neu:
        messages.success(request, f"{v} als Vergleichsnummer bei {artikel.artikelnummer} gespeichert.")
    else:
        messages.info(request, f"{v} ist bei {artikel.artikelnummer} schon hinterlegt.")
    return redirect(weiter)


VORBELEGBAR = ("artikelnummer", "bezeichnung", "hersteller", "herstellernummer", "ean")


@xframe_options_sameorigin
@rolle(BUERO, LAGER)
def bearbeiten(request, pk=None):
    artikel = get_object_or_404(Artikel, pk=pk) if pk else None
    intern = not kundenansicht_aktiv(request.user)
    # Neuer Artikel aus einer Suche ohne Treffer: Felder vorbelegen (?artikelnummer=…&bezeichnung=…)
    vorbelegt = {f: request.GET[f][:200] for f in VORBELEGBAR if not artikel and request.GET.get(f)}
    form = ArtikelForm(request.POST or None, request.FILES or None, instance=artikel, intern=intern, initial=vorbelegt)
    if request.method == "POST" and form.is_valid():
        artikel = form.save()
        if ist_inline(request):
            return inline_fertig(request, "artikel", artikel, f"{artikel.artikelnummer} {artikel.bezeichnung}",
                                 reverse("artikel:detail", args=[artikel.pk]), artikelnummer=artikel.artikelnummer)
        messages.success(request, f"Artikel {artikel.artikelnummer} gespeichert.")
        if intern and artikel.preiswarnung():
            messages.warning(request, artikel.preiswarnung())
        return redirect("artikel:detail", pk=artikel.pk)
    return render(request, "artikel/formular.html", {
        "form": form, "preisfelder": PREISFELDER,
        "mindestmarge": mindestmarge(),
        "titel": f"Artikel {artikel.artikelnummer} bearbeiten" if artikel else "Neuer Artikel",
        "zurueck": request.META.get("HTTP_REFERER") or "/artikel/",
    })


@rolle(BUERO)
def import_csv(request):
    form = ImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            neu, geaendert, fehler = importiere(form.cleaned_data["datei"].read())
        except ValueError as e:
            messages.error(request, str(e))
        else:
            messages.success(request, f"Import fertig: {neu} neu, {geaendert} aktualisiert.")
            for f in fehler[:20]:
                messages.warning(request, f)
            if len(fehler) > 20:
                messages.warning(request, f"… und {len(fehler) - 20} weitere Fehler.")
            from .margenschutz import nach_import
            return redirect("artikel:margenschutz" if nach_import(request) else "artikel:liste")
    return render(request, "formular.html", {
        "form": form,
        "titel": "Artikel importieren",
        "untertitel": "Neue Artikel werden angelegt, vorhandene (gleiche Artikelnummer) aktualisiert.",
        "knopf": "Importieren",
        "zurueck": "/artikel/",
        "hinweis": "Mögliche Spalten: " + "; ".join(SPALTEN)
        + "\nPflicht: artikelnummer; bezeichnung. Zahlen mit Komma oder Punkt.\n"
        "Mehrere EANs in einer Zelle (oder Spalte weitere_eans) mit Komma oder | trennen – die erste ist die Haupt-EAN. "
        "OE-Nummern in oe_nummern, gern mit Marke davor (VW 1K0615301AA | BMW 34116794300).\n"
        "Eine Vorlage gibt es unter „Vorlage herunterladen“ in der Artikelliste.",
    })


@login_required
def vorlage(request):
    antwort = HttpResponse(content_type="text/csv; charset=utf-8")
    antwort["Content-Disposition"] = 'attachment; filename="artikel-vorlage.csv"'
    antwort.write("﻿" + ";".join(SPALTEN) + "\n")
    antwort.write("BOS-0986494104;Bremsbelagsatz vorne;Bosch;0 986 494 104;4047024969530;Bremse;Stk;"
                  "28,50;49,90;19;0;2\n")
    return antwort


# --- Margenschutz -------------------------------------------------------------------------------

def _margen_parameter(daten):
    from decimal import Decimal, InvalidOperation

    modus = daten.get("modus") if daten.get("modus") in ("mindestmarge", "marge", "aufschlag") else "mindestmarge"
    wert = None
    if modus != "mindestmarge":
        try:
            wert = Decimal((daten.get("wert") or "").replace(",", "."))
        except InvalidOperation:
            wert = None
        if wert is None or wert <= 0 or (modus == "marge" and wert >= 100) or wert > 1000:
            raise ValueError("Bitte einen gültigen Prozentwert eingeben (Marge unter 100 %).")
    return modus, wert, daten.get("schoen") == "1"


@rolle(BUERO)
def margenschutz(request):
    from . import margenschutz as ms

    if kundenansicht_aktiv(request.user):
        messages.info(request, "Der Margenschutz zeigt Einkaufspreise und ist in der Kundenansicht ausgeblendet.")
        return redirect("artikel:liste")
    grund = request.GET.get("grund", "")
    treffer = ms.pruefen()
    if grund:
        treffer = [t for t in treffer if t["grund"] == grund]
    daten = request.POST if request.method == "POST" else {}
    modus, wert, schoen, vorschau = "mindestmarge", None, False, False
    gewaehlt = {int(x) for x in request.POST.getlist("artikel") if x.isdigit()} if request.method == "POST" else set()
    if request.method == "POST":
        try:
            modus, wert, schoen = _margen_parameter(daten)
        except ValueError as e:
            messages.error(request, str(e))
        else:
            auswahl = [t for t in treffer if t["artikel"].pk in gewaehlt]
            if not auswahl:
                messages.error(request, "Bitte mindestens einen Artikel ankreuzen.")
            elif request.POST.get("aktion") == "uebernehmen":
                # Preise werden hier neu berechnet – nichts aus dem Formular wird ungeprüft übernommen
                neu = {t["artikel"].pk: ms.vorschlag(t, modus, wert, schoen) for t in auswahl}
                n = ms.uebernehmen(neu)
                messages.success(request, f"{n} Verkaufspreise angehoben. Die Änderungen stehen im Änderungsprotokoll.")
                return redirect(request.get_full_path())
            else:
                vorschau = True
    for t in treffer:
        if vorschau and t["artikel"].pk in gewaehlt:
            t["neu"] = ms.vorschlag(t, modus, wert, schoen)
            t["neu_marge"] = k_marge(t["ek_basis"], t["neu"])
            t["neu_brutto"] = k_brutto(t["neu"], t["artikel"].steuersatz)
    return render(request, "artikel/margenschutz.html", {
        "treffer": treffer, "grund": grund, "gruende": ms.GRUENDE, "mindestmarge": mindestmarge(),
        "modus": modus, "wert": wert, "schoen": schoen, "vorschau": vorschau, "gewaehlt": gewaehlt,
        "alle_anzahl": len(ms.pruefen()) if grund else len(treffer),
    })


def k_marge(ek, vk):
    from .kalkulation import marge

    return marge(ek, vk)


def k_brutto(vk, satz):
    from .kalkulation import brutto

    return brutto(vk, satz)



# ---- Aktionspreise ----
@rolle(BUERO)
@require_POST
def aktion_neu(request, pk):
    from .forms import AktionspreisForm

    artikel = get_object_or_404(Artikel, pk=pk)
    form = AktionspreisForm(request.POST)
    if form.is_valid():
        a = form.save(commit=False)
        a.artikel = artikel
        a.save()
        messages.success(request, f"Aktionspreis {a.preis_netto} € netto gespeichert.")
        from .kalkulation import warnung

        if warnung(artikel.ek_netto, a.preis_netto):
            messages.warning(request, "Achtung: Der Aktionspreis liegt unter EK bzw. Mindestmarge.")
    else:
        messages.error(request, "Aktionspreis: " + " ".join(e for es in form.errors.values() for e in es))
    return redirect("artikel:detail", pk=pk)


@rolle(BUERO)
@require_POST
def aktion_loeschen(request, pk):
    from .models import Aktionspreis

    a = get_object_or_404(Aktionspreis, pk=pk)
    a.delete()
    messages.success(request, "Aktionspreis gelöscht.")
    return redirect(request.POST.get("weiter") if request.POST.get("weiter", "").startswith("/") else "artikel:aktionen")


@rolle(BUERO)
def aktionen(request):
    from django.utils import timezone

    from .models import Aktionspreis

    heute = timezone.localdate()
    qs = Aktionspreis.objects.select_related("artikel").filter(Q(bis__isnull=True) | Q(bis__gte=heute)).order_by("von")
    return render(request, "artikel/aktionen.html", {"laufend": [a for a in qs if a.von <= heute],
                                                      "geplant": [a for a in qs if a.von > heute]})



# ---- Kalkulation & Preispflege ----
def _kalkulation_kontext(request, artikel):
    from datetime import timedelta

    from django.utils import timezone

    from einkauf.logik import bestes_angebot

    from .preispflege import vk_vorschlag

    la = bestes_angebot(artikel)
    vorschlag = vk_vorschlag(artikel, la.ek_netto, la.lieferant) if la else vk_vorschlag(artikel)
    vorschlag["lieferant"] = la.lieferant if la else None
    return {
        "vorschlag": vorschlag,
        "preis_verlauf": artikel.preisaenderungen.filter(angewendet_am__isnull=False).select_related("benutzer")[:8],
        "preis_geplant": artikel.preisaenderungen.filter(angewendet_am__isnull=True).order_by("gueltig_ab"),
        "marktpreise": artikel.marktpreise.filter(gefunden_am__gte=timezone.now() - timedelta(days=30))[:8],
        "ki_vorschlag": request.session.get(f"preisvorschlag_{artikel.pk}"),
        "heute": timezone.localdate(),
    }


@rolle(BUERO)
@require_POST
def preis_setzen(request, pk):
    from datetime import date
    from decimal import Decimal, InvalidOperation

    from .kalkulation import netto, warnung
    from .preispflege import preis_aendern

    artikel = get_object_or_404(Artikel, pk=pk)

    def zahl(name):
        wert = (request.POST.get(name) or "").strip()
        if "," in wert:
            wert = wert.replace(".", "").replace(",", ".")
        return Decimal(wert) if wert else None

    try:
        vk, ek, vk_brutto = zahl("vk_netto"), zahl("ek_netto"), zahl("vk_brutto")
        if vk is None and vk_brutto is not None:
            vk = netto(vk_brutto, artikel.steuersatz)
        ab = date.fromisoformat(request.POST["gueltig_ab"]) if request.POST.get("gueltig_ab") else None
    except (InvalidOperation, ValueError):
        messages.error(request, "Bitte gültige Preise bzw. ein gültiges Datum angeben.")
        return redirect("artikel:detail", pk=pk)
    if vk is None and ek is None:
        messages.error(request, "Bitte einen neuen VK oder EK angeben.")
        return redirect("artikel:detail", pk=pk)
    quelle = request.POST.get("quelle") if request.POST.get("quelle") in ("hand", "kalkulation", "ki") else "hand"
    p = preis_aendern(artikel, ek=ek, vk=vk, quelle=quelle, benutzer=request.user, gueltig_ab=ab,
                      notiz=request.POST.get("notiz", ""))
    if p is not None and p.geplant:
        messages.success(request, f"Preisänderung für den {p.gueltig_ab:%d.%m.%Y} geplant.")
    else:
        messages.success(request, "Preis geändert.")
        request.session.pop(f"preisvorschlag_{pk}", None)
    artikel.refresh_from_db()
    w = warnung(ek if ek is not None else artikel.ek_netto, vk if vk is not None else artikel.vk_netto)
    if w:
        messages.warning(request, w)
    return redirect(reverse("artikel:detail", args=[pk]) + "#preise")


@rolle(BUERO)
@require_POST
def preis_geplant_loeschen(request, pk):
    from .models import Preisaenderung

    p = get_object_or_404(Preisaenderung, pk=pk, angewendet_am__isnull=True)
    artikel_pk = p.artikel_id
    p.delete()
    messages.success(request, "Geplante Preisänderung gelöscht.")
    return redirect(reverse("artikel:detail", args=[artikel_pk]) + "#preise")


@rolle(BUERO)
@require_POST
def marktpreise(request, pk):
    from kern import ki

    from .ki_preis import recherchieren

    artikel = get_object_or_404(Artikel, pk=pk)
    try:
        erg, gefunden = recherchieren(artikel, request.user)
    except ki.KiFehler as e:
        messages.error(request, str(e))
        return redirect(reverse("artikel:detail", args=[pk]) + "#preise")
    vorschlag = ki.dezimal(erg.vorschlag_brutto)
    request.session[f"preisvorschlag_{pk}"] = {"brutto": str(vorschlag) if vorschlag else "", "begruendung": erg.begruendung[:600]}
    if gefunden:
        messages.success(request, f"{len(gefunden)} Marktpreis(e) gefunden – bitte prüfen, übernommen wird nur von Hand.")
    else:
        messages.info(request, "Keine verlässlichen Marktpreise gefunden.")
    return redirect(reverse("artikel:detail", args=[pk]) + "#preise")


@rolle(BUERO)
def kalkulation(request):
    from django import forms as dj_forms

    from .models import Kalkulationsstufe
    from .preispflege import rundungsstufen, vk_vorschlag

    Stufen = dj_forms.modelformset_factory(Kalkulationsstufe, fields=["warengruppe", "art", "bis_wert", "aufschlag_prozent"],
                                           extra=3, can_delete=True, widgets={
                                               "warengruppe": dj_forms.TextInput(attrs={"list": "liste-warengruppen", "placeholder": "alle"}),
                                               "bis_wert": dj_forms.NumberInput(attrs={"class": "mittel", "step": "0.01"}),
                                               "aufschlag_prozent": dj_forms.NumberInput(attrs={"class": "mittel", "step": "0.01"})})
    formset = Stufen(request.POST or None, queryset=Kalkulationsstufe.objects.all(), prefix="stufe")
    if request.method == "POST" and formset.is_valid():
        formset.save()
        messages.success(request, "Kalkulationsstaffel gespeichert.")
        return redirect("artikel:kalkulation")
    beispiel = None
    code = request.GET.get("artikel", "").strip()
    if code:
        from .models import finde_per_code

        a = finde_per_code(code)
        beispiel = {"artikel": a, "rechnung": vk_vorschlag(a) if a else None}
    return render(request, "artikel/kalkulation.html", {
        "formset": formset, "beispiel": beispiel, "code": code, "rundung": rundungsstufen(),
        "warengruppen": Artikel.objects.exclude(warengruppe="").values_list("warengruppe", flat=True).distinct().order_by("warengruppe"),
    })


def _menge(wert, standard="1"):
    from decimal import Decimal, InvalidOperation

    try:
        m = Decimal((wert or standard).strip().replace(",", "."))
    except InvalidOperation:
        return None
    return m if m > 0 else None


@require_POST
@rolle(BUERO, LAGER)
def bestandteil(request, pk):
    """Stückliste pflegen: Bestandteil per Code hinzufügen (code, menge) oder entfernen (loeschen=<id>)."""
    from .models import Setbestandteil, finde_per_code

    artikel = get_object_or_404(Artikel, pk=pk)
    zurueck = redirect(reverse("artikel:detail", args=[pk]) + "#set")
    if request.POST.get("loeschen"):
        artikel.bestandteile.filter(pk=request.POST["loeschen"]).delete()
        messages.success(request, "Bestandteil entfernt.")
        return zurueck
    teil, menge = finde_per_code(request.POST.get("code", "")), _menge(request.POST.get("menge"))
    if teil is None:
        messages.error(request, "Artikel nicht gefunden – Artikelnummer, EAN oder Herstellernummer genau angeben.")
    elif menge is None:
        messages.error(request, "Ungültige Menge.")
    elif teil == artikel or teil.set_teile:
        messages.error(request, "Ein Set kann nicht sich selbst oder ein anderes Set enthalten.")
    elif artikel.in_sets.exists():
        messages.error(request, f"{artikel.artikelnummer} ist selbst Bestandteil eines Sets.")
    elif not artikel.set_teile and artikel.lagerbewegungen.exists() and artikel.bestand != 0:
        messages.error(request, "Der Artikel hat eigenen Lagerbestand. Ein Set ist virtuell (Bestand aus den Bestandteilen) "
                                "– bitte den Bestand zuerst ausbuchen.")
    else:
        Setbestandteil.objects.update_or_create(set=artikel, bestandteil=teil, defaults={"menge": menge})
        messages.success(request, f"{menge.normalize():f}× {teil.artikelnummer} im Set.")
    return zurueck


@require_POST
@rolle(BUERO, LAGER)
def bezug(request, pk):
    """Ersatz-/Zubehörartikel hinzufügen (art, code, hinweis) oder entfernen (loeschen=<id>)."""
    from .models import Artikelbezug, finde_per_code

    artikel = get_object_or_404(Artikel, pk=pk)
    zurueck = redirect(reverse("artikel:detail", args=[pk]) + "#bezuege")
    if request.POST.get("loeschen"):
        artikel.bezuege.filter(pk=request.POST["loeschen"]).delete()
        messages.success(request, "Verweis entfernt.")
        return zurueck
    art = request.POST.get("art") if request.POST.get("art") in dict(Artikelbezug.ARTEN) else Artikelbezug.ZUBEHOER
    ziel = finde_per_code(request.POST.get("code", ""))
    if ziel is None or ziel == artikel:
        messages.error(request, "Artikel nicht gefunden – Artikelnummer, EAN oder Herstellernummer genau angeben.")
        return zurueck
    Artikelbezug.objects.update_or_create(artikel=artikel, ziel=ziel, art=art,
                                          defaults={"hinweis": request.POST.get("hinweis", "")[:120]})
    if art == Artikelbezug.ZUBEHOER and request.POST.get("beidseitig"):
        Artikelbezug.objects.get_or_create(artikel=ziel, ziel=artikel, art=art)
    messages.success(request, f"{ziel.artikelnummer} als {dict(Artikelbezug.ARTEN)[art]} hinterlegt.")
    return zurueck


@require_POST
@rolle(BUERO)
def verkaufstext(request, pk):
    """aktion=ki: Vorschlag holen (Sitzung) · aktion=speichern: Text übernehmen · aktion=verwerfen."""
    from kern import ki

    artikel = get_object_or_404(Artikel, pk=pk)
    schluessel = f"verkaufstext_{pk}"
    aktion = request.POST.get("aktion")
    if aktion == "ki":
        from .ki_texte import vorschlagen

        try:
            request.session[schluessel] = vorschlagen(artikel, request.user)
            messages.info(request, "Vorschlag erstellt – bitte prüfen und übernehmen.")
        except ki.KiFehler as e:
            messages.error(request, str(e))
    elif aktion == "speichern":
        artikel.verkaufstext = request.POST.get("text", "").strip()[:2000]
        artikel.save(update_fields=["verkaufstext", "geaendert"])
        request.session.pop(schluessel, None)
        messages.success(request, "Verkaufstext gespeichert.")
    else:
        request.session.pop(schluessel, None)
    return redirect(reverse("artikel:detail", args=[pk]) + "#verkaufstext")


@rolle(BUERO, LAGER)
def bestandsplanung(request):
    """Mindest-/Idealbestand aus dem Absatz vorschlagen; ausgewählte Vorschläge übernehmen."""
    from kern.models import Firma

    from .bestandsplanung import planung

    tage = request.GET.get("tage") or request.POST.get("tage") or "365"
    tage = int(tage) if tage.isdigit() else 365
    tage = tage if tage in (90, 180, 365) else 365
    qs = Artikel.objects.all()
    if request.GET.get("warengruppe"):
        qs = qs.filter(warengruppe=request.GET["warengruppe"])
    if request.GET.get("hersteller"):
        qs = qs.filter(hersteller=request.GET["hersteller"])
    if request.method == "POST":
        ids = {int(i) for i in request.POST.getlist("uebernehmen") if i.isdigit()}
        n = 0
        for z in planung(Artikel.objects.filter(pk__in=ids), tage):
            a = z["artikel"]
            a.mindestbestand, a.idealbestand = z["mindest"], z["ideal"]
            a.save(update_fields=["mindestbestand", "idealbestand", "geaendert"])
            n += 1
        messages.success(request, f"Bestände bei {n} Artikel(n) übernommen.")
        return redirect(request.get_full_path())
    werte = Artikel.objects.filter(aktiv=True)
    return render(request, "artikel/bestandsplanung.html", {
        "zeilen": planung(qs, tage), "tage": tage, "reichweite": Firma.laden().reichweite_tage,
        "warengruppen": werte.exclude(warengruppe="").values_list("warengruppe", flat=True).distinct().order_by("warengruppe"),
        "hersteller": werte.exclude(hersteller="").values_list("hersteller", flat=True).distinct().order_by("hersteller"),
    })


@rolle(THEKE, LAGER, BUERO)
def etiketten(request):
    """Druckseite für Artikel-Etiketten. ?a=<pk>[&a=…] (je Eintrag ein Etikett, „pk:anzahl“ für mehrere),
    ?bestellung=<pk> (gelieferte Mengen), format=a4|rolle, preis=0 ohne Preis, qr=1 mit QR-Code."""
    from kern.models import Firma

    from .etiketten import code128_svg, qr_svg

    anzahl = {}
    for wert in request.GET.getlist("a"):
        pk, _, n = wert.partition(":")
        if pk.isdigit():
            anzahl[int(pk)] = anzahl.get(int(pk), 0) + (int(n) if n.isdigit() else 1)
    if request.GET.get("bestellung", "").isdigit():
        from einkauf.models import Bestellposition

        for p in Bestellposition.objects.filter(bestellung_id=int(request.GET["bestellung"]), artikel__isnull=False,
                                                geliefert__gt=0):
            anzahl[p.artikel_id] = anzahl.get(p.artikel_id, 0) + int(p.geliefert)
    artikel = {a.pk: a for a in Artikel.objects.filter(pk__in=anzahl).select_related("standard_lagerplatz")}
    mit_qr = request.GET.get("qr") == "1"
    etiketten_liste = []
    for pk, n in anzahl.items():
        a = artikel.get(pk)
        if a is None:
            continue
        code = a.artikelnummer
        eintrag = {"a": a, "strich": code128_svg(code), "qr": qr_svg(code) if mit_qr else ""}
        etiketten_liste.extend([eintrag] * max(0, min(n, 200)))
    return render(request, "artikel/etiketten.html", {
        "etiketten": etiketten_liste[:1000], "format": "rolle" if request.GET.get("format") == "rolle" else "a4",
        "mit_preis": request.GET.get("preis") != "0", "mit_qr": mit_qr, "firma": Firma.laden(),
        "auswahl": [(pk, n) for pk, n in anzahl.items() if pk in artikel],
    })


@rolle(BUERO)
def marken(request):
    """Marken-Synonyme pflegen und vorhandene Schreibweisen vereinheitlichen."""
    from . import marken as m
    from .models import Markensynonym

    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion == "loeschen":
            Markensynonym.objects.filter(pk=request.POST.get("id")).delete()
            messages.success(request, "Synonym entfernt.")
        elif aktion == "zusammenfuehren":
            marke = request.POST.get("marke", "").strip()
            n = 0
            for name in request.POST.getlist("schreibweise"):
                if name and name != marke and marke:
                    Markensynonym.objects.update_or_create(schluessel=m.schluessel(name)[:100],
                                                           defaults={"synonym": name, "marke": marke})
                    n += 1
            messages.success(request, f"{n} Schreibweise(n) → „{marke}“. {m.vereinheitlichen()} Datensätze angepasst.")
        elif aktion == "anwenden":
            messages.success(request, f"{m.vereinheitlichen()} Datensätze vereinheitlicht.")
        else:
            synonym, marke = request.POST.get("synonym", "").strip(), request.POST.get("marke", "").strip()
            if not synonym or not marke or not m.schluessel(synonym):
                messages.error(request, "Bitte Schreibweise und Marke angeben.")
            elif m.schluessel(synonym) == m.schluessel(marke) and synonym == marke:
                messages.error(request, "Schreibweise und Marke sind gleich.")
            else:
                Markensynonym.objects.update_or_create(schluessel=m.schluessel(synonym)[:100],
                                                       defaults={"synonym": synonym, "marke": marke})
                messages.success(request, f"„{synonym}“ → „{marke}“ gespeichert. {m.vereinheitlichen()} Datensätze angepasst.")
        return redirect("artikel:marken")
    gruppen = m.uebersicht()
    return render(request, "artikel/marken.html", {
        "synonyme": Markensynonym.objects.all(), "gruppen": gruppen,
        "uneinheitlich": [g for g in gruppen if g["uneinheitlich"]],
    })
