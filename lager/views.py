from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import redirect, render

from artikel.models import Artikel
from kern.rollen import BUERO, LAGER, rolle

from .forms import BuchungForm, InventurForm, LagerplatzForm
from .models import Lagerbewegung, Lagerplatz, bestand, buchen, inventur


@rolle(LAGER, BUERO)
def journal(request):
    qs = Lagerbewegung.objects.select_related("artikel", "lagerplatz", "beleg", "benutzer")
    art = request.GET.get("art", "")
    if art:
        qs = qs.filter(art=art)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(artikel__artikelnummer__icontains=q) | qs.filter(artikel__bezeichnung__icontains=q)
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    return render(request, "lager/journal.html", {
        "seite": seite, "arten": Lagerbewegung.ARTEN, "art": art, "q": q,
    })


@rolle(LAGER, BUERO)
def buchung(request):
    initial = {}
    if request.GET.get("artikel"):
        initial["artikel"] = request.GET["artikel"]
    _scan_vorwahl(request, initial)
    form = BuchungForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        b = buchen(d["artikel"], d["menge"], d["art"], d["text"], d["lagerplatz"])
        messages.success(request, f"Gebucht: {b}. Neuer Bestand: {d['artikel'].bestand}.")
        return redirect("artikel:detail", pk=d["artikel"].pk)
    return render(request, "formular.html", {
        "form": form, "titel": "Lagerbuchung", "knopf": "Buchen", "zurueck": "/lager/",
        "untertitel": "Buchungen sind endgültig. Fehler werden mit einer Gegenbuchung korrigiert.", "scan": True,
    })


def _scan_vorwahl(request, initial):
    """?code=… (Kamera-/Hand-Scanner) -> Artikel im Formular vorwählen, Platz des Artikels übernehmen."""
    from artikel.models import finde_per_code

    code = request.GET.get("code", "").strip()
    if not code:
        return
    a = finde_per_code(code)
    if a is None:
        messages.error(request, f"Kein Artikel zum Code „{code}“ gefunden.")
        return
    initial["artikel"] = a.pk
    if a.standard_lagerplatz_id:
        initial["lagerplatz"] = a.standard_lagerplatz_id
    messages.info(request, f"{a.artikelnummer} – {a.bezeichnung} · Buchbestand {bestand(a)} {a.einheit}")


@rolle(LAGER, BUERO)
def inventur_view(request):
    initial = {"lagerplatz": Lagerplatz.standard().pk}
    if request.GET.get("artikel"):
        initial["artikel"] = request.GET["artikel"]
    _scan_vorwahl(request, initial)
    form = InventurForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        vorher = bestand(d["artikel"], d["lagerplatz"])
        b = inventur(d["artikel"], d["lagerplatz"], d["gezaehlt"], d["text"] or "Inventurzählung")
        if b is None:
            messages.info(request, f"Bestand stimmt ({vorher}). Keine Buchung nötig.")
        else:
            messages.success(request, f"Inventur gebucht: {vorher} → {d['gezaehlt']} (Differenz {b.menge}).")
        return redirect("lager:inventur")
    return render(request, "formular.html", {
        "form": form, "titel": "Inventur erfassen", "knopf": "Zählung buchen", "zurueck": "/lager/",
        "untertitel": "Gezählte Menge eingeben, die Differenz zum Buchbestand wird automatisch gebucht.", "scan": True,
    })


@rolle(LAGER, BUERO)
def mindestbestand(request):
    artikel = (
        Artikel.objects.filter(aktiv=True, mindestbestand__gt=0)
        .annotate(lagerbestand=Coalesce(Sum("lagerbewegungen__menge"), Value(0), output_field=DecimalField()))
        .filter(lagerbestand__lt=F("mindestbestand"))
        .annotate(fehlmenge=ExpressionWrapper(F("mindestbestand") - F("lagerbestand"), output_field=DecimalField()))
        .order_by("artikelnummer")
    )
    return render(request, "lager/mindestbestand.html", {"artikel": artikel})


@rolle(LAGER, BUERO)
def plaetze(request):
    form = LagerplatzForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Lagerplatz angelegt.")
        return redirect("lager:plaetze")
    liste = Lagerplatz.objects.annotate(
        artikel_anzahl=Count("bewegungen__artikel", distinct=True),
        menge=Coalesce(Sum("bewegungen__menge"), Value(0), output_field=DecimalField()),
    )
    return render(request, "lager/plaetze.html", {"form": form, "liste": liste})
