"""USt-IdNr. eines Kunden oder Lieferanten beim BZSt bestätigen; Verlauf als Nachweis."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import ustid
from .rollen import BUERO, rolle


def _partner(art, pk):
    if art == "kunde":
        from kunden.models import Kunde

        return get_object_or_404(Kunde, pk=pk)
    from einkauf.models import Lieferant

    return get_object_or_404(Lieferant, pk=pk)


@rolle(BUERO)
def pruefung(request, art, pk):
    partner = _partner(art, pk)
    if request.method == "POST":
        try:
            p = ustid.pruefen(partner, request.user)
        except ustid.UstIdFehler as e:
            messages.error(request, str(e))
        else:
            (messages.success if p.gueltig else messages.warning)(request, f"{p.ust_id}: {p.meldung}")
        return redirect("ustid", art=art, pk=pk)
    return render(request, "kern/ustid.html", {
        "partner": partner, "art": art, "pruefungen": partner.ustid_pruefungen.select_related("benutzer"),
        "ergebnis_text": ustid.ERGEBNIS,
        "zurueck": reverse("kunden:detail", args=[pk]) if art == "kunde" else reverse("einkauf:lieferant", args=[pk]),
    })
