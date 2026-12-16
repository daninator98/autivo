"""Seiten des Reifenlagers."""
import mimetypes

import segno
from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Value
from django.db.models.functions import Replace, Upper
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from kern.models import Firma
from kern.rollen import BUERO, LAGER, THEKE, WERKSTATT, rolle
from kunden.models import Fahrzeug, Kunde
from kunden.views import suche_kunden

from . import reifen
from .forms import LagerorteAnlegenForm, LagerortWahlForm, ProfilForm, ReifensatzForm
from .models import ReifenFoto, Reifenlagerort, Reifensatz

ALLE = (THEKE, WERKSTATT, LAGER, BUERO)


@rolle(*ALLE)
def liste(request):
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "lager")
    saison = request.GET.get("saison", "")
    qs = reifen.suche(q)
    if status == "lager":
        qs = qs.filter(status__in=Reifensatz.IM_LAGER)
    elif status:
        qs = qs.filter(status=status)
    if saison:
        qs = qs.filter(saison=saison)
    if q and qs.count() == 1 and request.GET.get("direkt", "1") == "1":
        return redirect("werkstatt:reifen_detail", pk=qs.first().pk)
    seite = Paginator(qs.order_by("lagerort__halle", "lagerort__regal", "lagerort__ebene", "lagerort__platz", "-angelegt"),
                      50).get_page(request.GET.get("seite"))
    return render(request, "werkstatt/reifen_liste.html", {
        "seite": seite, "q": q, "status": status, "saison": saison, "auslastung": reifen.auslastung(),
        "status_liste": Reifensatz.STATUS, "saisons": Reifensatz.SAISONS,
    })


@rolle(*ALLE)
def kunde_waehlen(request):
    """Schritt 1 beim Einlagern: Kunde über Name, Kundennummer oder Kennzeichen finden."""
    q = request.GET.get("q", "").strip()
    kunden, fahrzeuge = [], []
    if q:
        kunden = list(suche_kunden(q, Kunde.objects.filter(aktiv=True))[:15])
        kz = "".join(c for c in q.upper() if c.isalnum())
        if len(kz) >= 3:
            fahrzeuge = list(Fahrzeug.objects.select_related("kunde").filter(kunde__isnull=False).annotate(
                kz_norm=Replace(Replace(Upper("kennzeichen"), Value(" "), Value("")), Value("-"), Value(""))
            ).filter(kz_norm__contains=kz)[:15])
    return render(request, "werkstatt/reifen_kunde.html", {"q": q, "kunden": kunden, "fahrzeuge": fahrzeuge})


def _fotos_speichern(satz, fotos):
    for f in fotos:
        ReifenFoto.objects.create(satz=satz, bild=f)


@rolle(*ALLE)
def neu(request, kunde_pk):
    kunde = get_object_or_404(Kunde, pk=kunde_pk)
    initial = {"fahrzeug": request.GET.get("fahrzeug")}
    form = ReifensatzForm(request.POST or None, request.FILES or None, kunde=kunde, initial=initial)
    platz = LagerortWahlForm(request.POST or None)
    if request.method == "POST" and form.is_valid() and platz.is_valid():
        satz = form.save(commit=False)
        satz.kunde = kunde
        try:
            with transaction.atomic():
                reifen.einlagern(satz, platz.cleaned_data["lagerort"], request.user)
                _fotos_speichern(satz, form.cleaned_data["fotos"])
        except reifen.PlatzBelegt as e:
            satz.pk = None
            platz.add_error("lagerort", str(e))
        else:
            messages.success(request, f"Eingelagert auf Platz {satz.lagerort}. Jetzt das Etikett drucken und an den Satz kleben.")
            return redirect(reverse("werkstatt:reifen_detail", args=[satz.pk]) + "?etikett=1")
    return render(request, "werkstatt/reifen_formular.html", {
        "form": form, "platz": platz, "kunde": kunde, "titel": f"Reifen einlagern – {kunde.name}",
        "zurueck": reverse("werkstatt:reifen_kunde")})


@rolle(*ALLE)
def bearbeiten(request, pk):
    satz = get_object_or_404(Reifensatz, pk=pk)
    form = ReifensatzForm(request.POST or None, request.FILES or None, instance=satz)
    if request.method == "POST" and form.is_valid():
        form.save()
        _fotos_speichern(satz, form.cleaned_data["fotos"])
        messages.success(request, "Gespeichert.")
        return redirect("werkstatt:reifen_detail", pk=satz.pk)
    return render(request, "werkstatt/reifen_formular.html", {
        "form": form, "kunde": satz.kunde, "titel": f"Reifensatz R{satz.pk} bearbeiten",
        "zurueck": reverse("werkstatt:reifen_detail", args=[satz.pk])})


@rolle(*ALLE)
def detail(request, pk):
    satz = get_object_or_404(Reifensatz.objects.select_related("kunde", "fahrzeug", "lagerort"), pk=pk)
    return render(request, "werkstatt/reifen_detail.html", {
        "s": satz, "historie": satz.historie.select_related("benutzer"), "fotos": satz.fotos.all(),
        "platz": LagerortWahlForm(), "profil": ProfilForm(initial={f: getattr(satz, f) for f in reifen.PROFILFELDER}),
        "zu_gering": satz.profil_zu_gering(), "etikett_zeigen": request.GET.get("etikett") == "1",
    })


@require_POST
@rolle(*ALLE)
def aktion(request, pk):
    satz = get_object_or_404(Reifensatz, pk=pk)
    was = request.POST.get("aktion")
    try:
        if was == "einlagern" or was == "umlagern":
            form = LagerortWahlForm(request.POST)
            if not form.is_valid():
                raise reifen.PlatzBelegt("Bitte einen freien Lagerplatz wählen.")
            if was == "einlagern":
                reifen.einlagern(satz, form.cleaned_data["lagerort"], request.user)
                messages.success(request, f"Eingelagert auf {satz.lagerort}.")
            else:
                reifen.umlagern(satz, form.cleaned_data["lagerort"], request.user)
                messages.success(request, f"Umgelagert nach {satz.lagerort}. Bitte neues Etikett drucken.")
        elif was == "bereitstellen":
            reifen.bereitstellen(satz, request.user)
            messages.success(request, f"Zur Abholung bereitgestellt (Platz {satz.lagerort} bleibt reserviert).")
        elif was == "auslagern":
            reifen.auslagern(satz, request.user, request.POST.get("notiz", ""))
            messages.success(request, "Ausgelagert – der Lagerplatz ist wieder frei.")
        elif was == "entsorgen":
            reifen.entsorgen(satz, request.user, request.POST.get("notiz", ""))
            messages.success(request, "Als entsorgt markiert.")
        elif was == "profil":
            form = ProfilForm(request.POST)
            if form.is_valid():
                reifen.profil_messen(satz, form.cleaned_data, request.user, form.cleaned_data.get("notiz", ""))
                messages.success(request, "Profiltiefen gespeichert.")
                if satz.profil_zu_gering():
                    messages.warning(request, f"Profil nur noch {satz.profil_min} mm – Kunde auf neue Reifen ansprechen.")
            else:
                messages.error(request, "Bitte gültige Profiltiefen (0–20 mm) eingeben.")
    except reifen.PlatzBelegt as e:
        messages.error(request, str(e))
    return redirect("werkstatt:reifen_detail", pk=pk)


@rolle(*ALLE)
def etikett(request, pk):
    satz = get_object_or_404(Reifensatz.objects.select_related("kunde", "fahrzeug", "lagerort"), pk=pk)
    pfad = reverse("werkstatt:reifen_detail", args=[satz.pk])
    adresse = settings.OEFFENTLICHE_URL + pfad if settings.DOMAIN else request.build_absolute_uri(pfad)
    qr = segno.make(adresse, error="m").svg_inline(scale=4, border=0)
    return render(request, "werkstatt/reifen_etikett.html", {"s": satz, "qr": qr, "firma": Firma.laden()})


@rolle(*ALLE)
def foto(request, pk):
    """Reifenfotos nur für angemeldete Mitarbeiter (nicht über /dateien/)."""
    f = get_object_or_404(ReifenFoto, pk=pk)
    try:
        datei = f.bild.open("rb")
    except FileNotFoundError:
        raise Http404
    return FileResponse(datei, content_type=mimetypes.guess_type(f.bild.name)[0] or "application/octet-stream")


@require_POST
@rolle(*ALLE)
def foto_loeschen(request, pk):
    f = get_object_or_404(ReifenFoto, pk=pk)
    satz_pk = f.satz_id
    f.bild.delete(save=False)
    f.delete()
    messages.success(request, "Foto gelöscht.")
    return redirect("werkstatt:reifen_detail", pk=satz_pk)


@rolle(LAGER, BUERO)
def lagerplaetze(request):
    form = LagerorteAnlegenForm(request.POST or None)
    if request.method == "POST":
        if request.POST.get("umschalten"):
            ort = get_object_or_404(Reifenlagerort, pk=request.POST["umschalten"])
            ort.aktiv = not ort.aktiv
            ort.save(update_fields=["aktiv"])
            messages.success(request, f"Platz {ort} ist jetzt {'aktiv' if ort.aktiv else 'gesperrt'}.")
            return redirect("werkstatt:reifen_plaetze")
        if form.is_valid():
            d = form.cleaned_data
            n = reifen.lagerorte_anlegen(d["halle"], d["regal_von"], d["regal_bis"], d["ebenen"], d["plaetze"])
            messages.success(request, f"{n} neue Lagerplätze angelegt.")
            return redirect("werkstatt:reifen_plaetze")
    belegung = {s.lagerort_id: s for s in Reifensatz.objects.filter(status__in=Reifensatz.IM_LAGER, lagerort__isnull=False)
                .select_related("fahrzeug", "kunde")}
    regale = {}
    for ort in Reifenlagerort.objects.all():
        regale.setdefault(f"{ort.halle}-{ort.regal:02d}", []).append({"ort": ort, "satz": belegung.get(ort.pk)})
    return render(request, "werkstatt/reifen_plaetze.html", {"form": form, "regale": regale,
                                                             "auslastung": reifen.auslastung()})
