"""App-Rahmen: „Alle Apps“, Schnellsuche (Strg+K / F3), Startseite bearbeiten, Hell/Dunkel."""
import json
import re

from django.contrib.auth.decorators import login_required
from django.db.models import Q, Value
from django.db.models.functions import Replace, Upper
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import startlayout
from .context_processors import INTERNE_APPS
from .menue import apps_fuer, gruppiert
from .models import Benutzereinstellung, darf_startseite_anpassen, kundenansicht_aktiv
from .rollen import BUERO, LAGER, STEUERBERATER, THEKE, hat_rolle


@login_required
def alle_apps(request):
    apps = apps_fuer(request.user)
    if kundenansicht_aktiv(request.user):
        apps = [a for a in apps if a["schluessel"] not in INTERNE_APPS]
    return render(request, "kern/alle_apps.html", {"gruppen": gruppiert(apps), "anzahl": len(apps)})


def _norm(text):
    return re.sub(r"[^0-9A-Z]", "", (text or "").upper())


@login_required
def schnellsuche(request):
    """JSON für die Befehlspalette: Kunden, Artikel/EAN, Kennzeichen, Belegnummern – nur, was die Rolle sehen darf.
    Apps sucht der Browser selbst (Liste steht schon in der Seite)."""
    from artikel.models import finde_per_code
    from belege.models import Beleg
    from kunden.models import Fahrzeug, Kunde
    from kunden.views import suche_kunden

    from .suche import _artikel_basis, artikel_filter

    q = request.GET.get("q", "").strip()[:100]
    gruppen = []
    if len(q) < 2:
        return JsonResponse({"q": q, "gruppen": gruppen})
    u = request.user
    if hat_rolle(u, THEKE, LAGER, BUERO):
        treffer = []
        genau = finde_per_code(q)
        if genau:
            treffer.append(genau)
        treffer += [a for a in _artikel_basis().filter(artikel_filter(q)).order_by("bezeichnung")[:8] if a != genau]
        if treffer:
            gruppen.append({"titel": "Artikel", "eintraege": [
                {"titel": f"{a.artikelnummer} · {a.bezeichnung}", "unter": a.hersteller or "", "icon": "🔧",
                 "url": reverse("artikel:detail", args=[a.pk])} for a in treffer[:8]]})
    if hat_rolle(u, THEKE, BUERO):
        kunden = list(suche_kunden(q, Kunde.objects.filter(aktiv=True))[:6])
        if kunden:
            gruppen.append({"titel": "Kunden", "eintraege": [
                {"titel": k.name, "unter": " · ".join(x for x in [k.kundennummer, k.ort] if x), "icon": "👤",
                 "url": reverse("kunden:detail", args=[k.pk])} for k in kunden]})
        kz = _norm(q)
        if len(kz) >= 3:
            fz = Fahrzeug.objects.select_related("kunde").annotate(
                kz_norm=Replace(Replace(Upper("kennzeichen"), Value(" "), Value("")), Value("-"), Value("")))
            fahrzeuge = [f for f in fz.filter(Q(kz_norm__contains=kz) | Q(fin__icontains=kz))[:6] if f.kunde_id]
            if fahrzeuge:
                gruppen.append({"titel": "Fahrzeuge", "eintraege": [
                    {"titel": f.kennzeichen or f.fin, "unter": " · ".join(x for x in [f"{f.hersteller} {f.modell}".strip(), f.kunde.name] if x),
                     "icon": "🚗", "url": reverse("kunden:detail", args=[f.kunde_id])} for f in fahrzeuge]})
    if hat_rolle(u, THEKE, BUERO, STEUERBERATER) and re.search(r"\d", q):
        belege = Beleg.objects.filter(nummer__icontains=q.replace(" ", "")).select_related("kunde").order_by("-erstellt_am")[:6]
        if belege:
            gruppen.append({"titel": "Belege", "eintraege": [
                {"titel": f"{b.get_typ_display()} {b.nummer}", "unter": (b.kunde.name if b.kunde else b.laufkunde) or "",
                 "icon": "📄", "url": reverse("belege:detail", args=[b.pk])} for b in belege]})
    return JsonResponse({"q": q, "gruppen": gruppen})


# ---------- Startseite bearbeiten ----------

@require_POST
@login_required
def start_layout(request):
    """{"layout": {...}} speichern oder {"standard": true} = Vorlage der Rolle. Rechte prüft die Anzeige (anzeige())."""
    if not darf_startseite_anpassen(request.user):
        return HttpResponseBadRequest("Anpassen der Startseite ist für deine Rolle nicht freigegeben.")
    try:
        d = json.loads(request.body or b"{}")
        layout = {} if d.get("standard") else startlayout.bereinigen(d.get("layout"))
    except (ValueError, AttributeError, TypeError):
        return HttpResponseBadRequest("Ungültige Startseite")
    e = Benutzereinstellung.fuer(request.user)
    e.start_layout = layout
    e.start_reihenfolge = []
    e.save(update_fields=["start_layout", "start_reihenfolge"])
    return JsonResponse({"ok": True})


@require_POST
@login_required
def thema(request):
    wert = request.POST.get("thema")
    if wert in dict(Benutzereinstellung.THEMEN):
        e = Benutzereinstellung.fuer(request.user)
        e.thema = wert
        e.save(update_fields=["thema"])
    weiter = request.POST.get("weiter") or "/"
    if not url_has_allowed_host_and_scheme(weiter, allowed_hosts={request.get_host()}):
        weiter = "/"
    return redirect(weiter)
