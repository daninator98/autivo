from datetime import date

from django.contrib import messages
from django.contrib.auth.models import User
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from belege.models import Beleg
from kern.rollen import BUERO, FAHRER, LAGER, THEKE, rolle

from . import logik
from .forms import TourForm
from .models import Fahrzeug, Stopp, Tour, Tourfahrt

PLANER = (LAGER, BUERO, THEKE)


def _datum(text):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return timezone.localdate()


@rolle(*PLANER)
def planung(request):
    tag = _datum(request.GET.get("datum") or request.POST.get("datum"))
    if request.method == "POST":
        try:
            aktion = request.POST.get("aktion")
            if aktion == "zuordnen":
                tour = get_object_or_404(Tour, pk=request.POST.get("tour"))
                belege = list(Beleg.objects.filter(pk__in=request.POST.getlist("beleg")).order_by("kunde__name", "datum", "nummer"))
                n = logik.zuordnen(logik.fahrt_fuer(tour, tag), belege)
                messages.success(request, f"{n} Beleg(e) auf {tour.name} geplant.")
            elif aktion == "nummer":
                tour = get_object_or_404(Tour, pk=request.POST.get("tour"))
                nummer = request.POST.get("nummer", "").strip()
                beleg = Beleg.objects.filter(nummer__iexact=nummer).first()
                if beleg is None:
                    messages.error(request, f"Beleg „{nummer}“ nicht gefunden.")
                else:
                    logik.zuordnen(logik.fahrt_fuer(tour, tag), [beleg])
                    messages.success(request, f"{beleg} auf {tour.name} geplant.")
            elif aktion in ("hoch", "runter", "entfernen"):
                stopp = get_object_or_404(Stopp, pk=request.POST.get("stopp"))
                if aktion == "entfernen":
                    if stopp.erledigt:
                        messages.error(request, "Erledigte Stopps bleiben als Nachweis erhalten.")
                    else:
                        stopp.delete()
                else:
                    logik.verschieben(stopp, aktion)
        except logik.TourFehler as e:
            messages.error(request, str(e))
        return redirect(f"{request.path}?datum={tag.isoformat()}")

    touren = [t for t in Tour.objects.filter(aktiv=True).select_related("fahrer") if t.faehrt_am(tag)]
    alle = list(Tourfahrt.objects.filter(datum=tag).select_related("fahrer", "fahrzeug").prefetch_related("stopps__beleg__kunde", "stopps__kunde"))
    fahrten = {f.tour_id: f for f in alle if f.tour_id}
    freie = [f for f in alle if not f.tour_id]
    zeilen = [{"tour": t, "fahrt": fahrten.get(t.pk), "vorschlaege": logik.offene_belege(t)} for t in touren]
    # Fahrten von Touren, die heute eigentlich nicht fahren (von Hand angelegt), trotzdem zeigen
    for f in fahrten.values():
        if f.tour not in touren:
            zeilen.append({"tour": f.tour, "fahrt": f, "vorschlaege": logik.offene_belege(f.tour)})
    ohne_tour = logik.offene_belege().filter(kunde__wunschtour__isnull=True)[:30]
    return render(request, "touren/planung.html", {
        "tag": tag, "zeilen": zeilen, "ohne_tour": ohne_tour, "freie": freie, "alle_touren": Tour.objects.filter(aktiv=True),
        "gestern": date.fromordinal(tag.toordinal() - 1), "morgen": date.fromordinal(tag.toordinal() + 1),
    })


@rolle(BUERO)
def tour(request, pk=None):
    obj = get_object_or_404(Tour, pk=pk) if pk else None
    form = TourForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Tour gespeichert.")
        return redirect("touren:touren")
    return render(request, "formular.html", {"form": form, "titel": f"Tour {obj.name}" if obj else "Neue Tour",
                                             "untertitel": "Kunden ordnest du in den Kundendaten einer Liefertour zu."})


@rolle(*PLANER)
def touren(request):
    return render(request, "touren/touren.html", {"touren": Tour.objects.select_related("fahrer").prefetch_related("kunden")})


@rolle(*PLANER)
def fahrt(request, pk):
    from . import routen
    from .views_fahrer import bearbeiten

    f = get_object_or_404(Tourfahrt.objects.select_related("tour", "fahrer", "fahrzeug"), pk=pk)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion == "kopf":
            wahl = {k: request.POST.get(k, "") for k in ("fahrzeug", "fahrer")}
            fz = Fahrzeug.objects.filter(pk=wahl["fahrzeug"]).first() if wahl["fahrzeug"].isdigit() else None
            f.fahrer = User.objects.filter(pk=wahl["fahrer"]).first() if wahl["fahrer"].isdigit() else None
            f.name = request.POST.get("name", "")[:80] or f.name
            if f.km_start is None:
                f.fahrzeug = fz
                if request.POST.get("datum"):
                    f.datum = _datum(request.POST.get("datum"))
            f.start_adresse, f.ziel_adresse = request.POST.get("start", "")[:200], request.POST.get("ziel", "")[:200]
            if f.tour_id and Tourfahrt.objects.filter(tour=f.tour_id, datum=f.datum).exclude(pk=f.pk).exists():
                messages.error(request, "Für diese Tour gibt es an dem Tag schon eine Fahrt.")
                return redirect("touren:fahrt", pk=f.pk)
            f.save(update_fields=["fahrer", "name", "fahrzeug", "datum", "start_adresse", "ziel_adresse"])
            if f.fahrer_id:
                messages.success(request, f"Gespeichert – {logik.fahrer_name(f.fahrer)} sieht die Fahrt am {f.datum:%d.%m.} in der Fahrer-App.")
            else:
                messages.success(request, "Gespeichert. Noch kein Fahrer zugeteilt.")
        elif aktion == "einplanen":
            try:
                n = logik.belege_einplanen(f, list(Beleg.objects.filter(pk__in=[x for x in request.POST.getlist("beleg") if x.isdigit()])
                                                   .select_related("kunde")))
                messages.success(request, f"{n} Stopp(s) hinzugefügt.")
            except logik.TourFehler as e:
                messages.error(request, str(e))
        elif aktion == "kisten":
            try:
                n = logik.kisten_fuer_tour(f, request.user)
                messages.success(request, f"{n} Kiste(n) zugeordnet – jetzt packen (📦 Kisten → Packen).")
            except logik.TourFehler as e:
                messages.error(request, str(e))
        elif not bearbeiten(request, f):
            messages.error(request, "Unbekannte Aktion.")
        return redirect("touren:fahrt", pk=f.pk)
    stopps = list(f.stopps.select_related("beleg__kunde", "kunde", "fahrer").prefetch_related("belege"))
    return render(request, "touren/fahrt.html", {
        "f": f, "stopps": stopps, "routen": routen.eingerichtet(), "navi": logik.navi_link(f) if stopps else "",
        "zwecke": Stopp.ZWECKE, "fahrzeuge": Fahrzeug.objects.filter(aktiv=True),
        "fahrer_liste": logik.fahrer_auswahl(), "fahrer_name": logik.fahrer_name(f.fahrer),
        "planbar": logik.planbare_belege() if f.status != Tourfahrt.FERTIG else [],
        "start": logik.start_von(f), "ziel": logik.ziel_von(f),
        "kundenbelege": {s.pk: logik.kundenbelege(s.kunde) for s in stopps if s.kunde_id and not s.erledigt},
        "scan": logik.scan_stand(f) if f.km_start is None else None,
    })


@rolle(*PLANER)
def kunde_suche(request):
    """Kundenstamm für „Stopp hinzufügen“ (Name, Ort, Kundennummer)."""
    from django.db.models import Q
    from django.http import JsonResponse

    from kunden.models import Kunde

    q = request.GET.get("q", "").strip()
    treffer = []
    if len(q) >= 2:
        for k in Kunde.objects.filter(Q(name__icontains=q) | Q(ort__icontains=q) | Q(kundennummer__icontains=q))[:15]:
            treffer.append({"id": k.pk, "name": k.name, "ort": f"{k.strasse}, {k.plz} {k.ort}".strip(", ")})
    return JsonResponse({"treffer": treffer})


@rolle(*PLANER)
def fahrt_neu(request):
    tag = _datum(request.POST.get("datum") or request.GET.get("datum"))
    f = logik.fahrt_anlegen(tag, name=request.POST.get("name", "") or "Fahrt")
    return redirect("touren:fahrt", pk=f.pk)


@rolle(*PLANER)
def pickliste(request, pk):
    from kern.models import Firma

    f = get_object_or_404(Tourfahrt.objects.select_related("tour"), pk=pk)
    sammel, kisten = logik.pickliste(f)
    return render(request, "touren/pickliste.html", {"f": f, "sammel": sammel, "kisten": kisten, "firma": Firma.laden()})


@rolle(FAHRER, LAGER, BUERO, THEKE)
def stopp_datei(request, pk, art):
    s = get_object_or_404(Stopp, pk=pk)
    datei = {"unterschrift": s.unterschrift, "foto": s.foto}.get(art)
    if not datei:
        raise Http404
    return FileResponse(datei.open("rb"))




def scan_seite(request, f, basis, zurueck):
    """Belege der Fahrt scannen (Büro und Fahrer-App teilen sich die Seite)."""
    meldung, ok = "", None
    if request.method == "POST":
        ok, meldung = logik.beleg_scannen(f, request.POST.get("code"), request.user)
    from .models import Fahrereinstellung

    return render(request, "touren/scannen.html", {
        "f": f, "basis": basis, "zurueck": zurueck, "stand": logik.scan_stand(f), "meldung": meldung, "ok": ok,
        "pflicht": Fahrereinstellung.laden().scan_pflicht})


@rolle(*PLANER)
def scannen(request, pk):
    f = get_object_or_404(Tourfahrt, pk=pk)
    return scan_seite(request, f, "base.html", reverse("touren:fahrt", args=[f.pk]))
