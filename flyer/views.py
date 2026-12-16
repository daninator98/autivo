from decimal import Decimal, InvalidOperation
from typing import Optional

from django import forms
from django.contrib import messages
from django.db.models import Max
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from pydantic import BaseModel, Field

from artikel.models import Artikel
from kern import ki
from kern.models import Firma
from kern.rollen import BUERO, THEKE, rolle
from kern.suche import _artikel_basis, artikel_filter

from .models import Flyer, FlyerPosten


class FlyerForm(forms.ModelForm):
    class Meta:
        model = Flyer
        fields = ["titel", "untertitel", "gueltig_bis", "farbe", "spalten", "fusszeile"]
        widgets = {"gueltig_bis": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


def _dezimal(text):
    try:
        wert = Decimal((text or "").replace(",", ".").replace("€", "").strip())
        return wert.quantize(Decimal("0.01")) if wert >= 0 else None
    except InvalidOperation:
        return None


@rolle(THEKE, BUERO)
def liste(request):
    if request.method == "POST":
        f = Flyer.objects.create(benutzer=request.user)
        return redirect("flyer:bearbeiten", pk=f.pk)
    return render(request, "flyer/liste.html", {"liste": Flyer.objects.prefetch_related("posten")[:50]})


def artikel_hinzufuegen(flyer, artikel, rabatt_prozent=Decimal("10")):
    """Übernimmt Bild, Art.-Nr. und Preis; Vorschlag Aktionspreis = VK brutto minus Rabatt."""
    bild = ""
    if not artikel.bild:
        la = artikel.bezugsquellen.exclude(bild_url="").first()
        bild = la.bild_url if la else ""
    naechste = (flyer.posten.aggregate(m=Max("pos"))["m"] or 0) + 1
    statt = artikel.vk_brutto
    preis = (statt * (1 - rabatt_prozent / 100)).quantize(Decimal("0.10"))  # glatte Aktionspreise
    if preis >= Decimal("10"):
        preis = preis.quantize(Decimal("1")) - Decimal("0.01")  # z. B. 44,99
    return FlyerPosten.objects.create(
        flyer=flyer, pos=naechste, artikel=artikel, artikelnummer=artikel.artikelnummer,
        bezeichnung=artikel.bezeichnung[:120], hersteller=artikel.hersteller, preis_brutto=max(preis, Decimal("0")),
        statt_brutto=statt, bild_url=bild,
    )


@rolle(THEKE, BUERO)
def bearbeiten(request, pk):
    flyer = get_object_or_404(Flyer, pk=pk)
    form = FlyerForm(request.POST if request.POST.get("aktion") == "kopf" else None, instance=flyer)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion == "kopf" and form.is_valid():
            form.save()
            for p in flyer.posten.all():
                preis, statt = _dezimal(request.POST.get(f"preis_{p.pk}")), _dezimal(request.POST.get(f"statt_{p.pk}"))
                p.preis_brutto = preis if preis is not None else p.preis_brutto
                p.statt_brutto = statt
                p.werbetext = request.POST.get(f"text_{p.pk}", "")[:160]
                p.bezeichnung = (request.POST.get(f"bez_{p.pk}") or p.bezeichnung)[:120]
                p.save()
            messages.success(request, "Flyer gespeichert.")
        elif aktion == "artikel":
            a = get_object_or_404(Artikel, pk=request.POST.get("artikel"), aktiv=True)
            artikel_hinzufuegen(flyer, a)
        elif aktion == "entfernen":
            flyer.posten.filter(pk=request.POST.get("posten")).delete()
        elif aktion == "ki":
            _ki_texte(request, flyer)
        return redirect("flyer:bearbeiten", pk=pk)
    q = request.GET.get("q", "").strip()
    treffer = list(_artikel_basis().filter(artikel_filter(q)).order_by("hersteller", "bezeichnung")[:20]) if q else None
    return render(request, "flyer/bearbeiten.html", {"f": flyer, "form": form, "posten": flyer.posten.select_related("artikel"),
                                                      "q": q, "treffer": treffer, "ki_bereit": ki.verfuegbar()})


class FlyerTexte(BaseModel):
    ueberschrift: str = Field(description="Kurze, zugkräftige Überschrift, max. 40 Zeichen")
    unterzeile: Optional[str] = Field(None, description="Ein Satz, max. 120 Zeichen")
    texte: list[str] = Field(default_factory=list, description="Je Artikel ein kurzer Werbetext (max. 80 Zeichen), gleiche Reihenfolge")


def _ki_texte(request, flyer):
    posten = list(flyer.posten.all())
    if not posten:
        messages.warning(request, "Erst Artikel hinzufügen, dann kann die KI Texte vorschlagen.")
        return
    liste = "\n".join(f"{i + 1}. {p.bezeichnung} ({p.hersteller}) – Aktion {p.preis_brutto} €" for i, p in enumerate(posten))
    try:
        d = ki.extrahiere(FlyerTexte, [{"type": "text", "text": liste}],
                          "Schreibe Werbetexte für einen Angebotsflyer eines Kfz-Teilehändlers an Werkstätten und Autofahrer. "
                          "Sachlich-sympathisch, keine Superlative, keine erfundenen Eigenschaften, keine Preisangaben im Text.",
                          "Flyer-Texte", request.user)
    except ki.KiFehler as e:
        messages.error(request, str(e))
        return
    flyer.titel = d.ueberschrift[:80]
    flyer.untertitel = (d.unterzeile or "")[:160]
    flyer.save(update_fields=["titel", "untertitel"])
    for p, text in zip(posten, d.texte):
        p.werbetext = text[:160]
        p.save(update_fields=["werbetext"])
    messages.success(request, "Die KI hat Texte vorgeschlagen – bitte prüfen und bei Bedarf anpassen.")


@require_POST
@rolle(THEKE, BUERO)
def loeschen(request, pk):
    get_object_or_404(Flyer, pk=pk).delete()
    messages.success(request, "Flyer gelöscht.")
    return redirect("flyer:liste")


@rolle(THEKE, BUERO)
def druck(request, pk):
    flyer = get_object_or_404(Flyer, pk=pk)
    return render(request, "flyer/druck.html", {"f": flyer, "posten": flyer.posten.select_related("artikel"), "firma": Firma.laden()})
