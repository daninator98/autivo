"""Startseite (nur App-Icons, kundensicher) und Dashboard (Zahlen & Listen, früher auf der Startseite)."""
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import dashboard as db
from . import startlayout
from .context_processors import INTERNE_APPS
from .menue import GRUPPEN, apps_fuer
from .models import Benutzereinstellung, darf_startseite_anpassen, kundenansicht_aktiv
from .rollen import BUERO, hat_rolle, ist_nur_steuerberater


def _gruss(jetzt):
    stunde = timezone.localtime(jetzt).hour
    if 5 <= stunde < 11:
        return "Guten Morgen"
    if 18 <= stunde or stunde < 5:
        return "Guten Abend"
    return "Guten Tag"


def start_elemente(benutzer):
    """Startseite des Benutzers (eigenes Layout oder Vorlage der Rolle), nur erlaubte Apps; Kundenansicht ohne interne."""
    layout, eigen = startlayout.layout_fuer(benutzer)
    ausblenden = INTERNE_APPS if kundenansicht_aktiv(benutzer) else ()
    elemente = startlayout.anzeige(benutzer, layout, ausblenden)
    startlayout.schnellstart(elemente)
    return layout, elemente, eigen


@login_required
def start(request):
    layout, elemente, eigen = start_elemente(request.user)
    apps_flach = [e for e in startlayout.flach(elemente) if e["t"] == "app"]
    zahlen = db.badges([a["schluessel"] for a in apps_flach])
    for a in apps_flach:
        a["badge"] = zahlen.get(a["schluessel"])
    for e in elemente:
        if e["t"] == "ordner":
            e["badge"] = sum(k.get("badge") or 0 for k in e["kinder"]) or None
    probleme = []
    if hat_rolle(request.user, BUERO):
        from . import dienste

        probleme = dienste.probleme()
    anpassen = darf_startseite_anpassen(request.user) and not ist_nur_steuerberater(request.user)
    katalog = []
    if anpassen:
        katalog = [{"k": a["schluessel"], "titel": a["titel"], "icon": a["icon"], "farbe": a["farbe"], "gruppe": a["gruppe"],
                    "text": a["text"], "url": a["url"]} for a in apps_fuer(request.user)]
    aktionen = [{"k": k, "titel": t, "icon": i} for k, (t, i, _, _, rollen) in startlayout.AKTIONEN.items()
                if hat_rolle(request.user, *rollen)]
    return render(request, "kern/start.html", {
        "elemente": elemente, "groesse": layout.get("groesse", "m"), "eigen": eigen,
        "gruss": _gruss(timezone.now()), "dienst_probleme": probleme, "anordnen": anpassen,
        "katalog": katalog, "aktionen": aktionen, "gruppen": GRUPPEN,
        "bearbeiten_sofort": anpassen and request.GET.get("bearbeiten") == "1",
    })


def _json_liste(wert):
    if not isinstance(wert, list) or len(wert) > 200 or not all(isinstance(x, str) and len(x) <= 40 for x in wert):
        raise ValueError
    return wert


@require_POST
@login_required
def start_reihenfolge(request):
    """Reihenfolge der Start-Icons speichern: {"reihenfolge": [schlüssel, …]} oder {"standard": true}."""
    try:
        d = json.loads(request.body or b"{}")
        liste = [] if d.get("standard") else _json_liste(d.get("reihenfolge"))
    except (ValueError, AttributeError):
        return HttpResponseBadRequest("Ungültige Reihenfolge")
    e = Benutzereinstellung.fuer(request.user)
    e.start_reihenfolge = liste
    e.start_layout = {}
    e.save(update_fields=["start_reihenfolge", "start_layout"])
    return JsonResponse({"ok": True})


@login_required
def dashboard(request):
    if not db.darf_dashboard(request.user):
        messages.error(request, "Das Dashboard ist für deine Rolle nicht freigegeben.")
        return redirect("start")
    reihe, aus = db.kacheln_fuer(request.user)
    heute = timezone.localdate()
    kacheln = [{"schluessel": k, "titel": t, "aus": k in aus, "d": None if k in aus else db.daten(request.user, k, heute)}
               for k, t in reihe]
    return render(request, "kern/dashboard.html", {
        "kacheln": kacheln, "verdeckt": kundenansicht_aktiv(request.user), "heute": heute,
    })


@require_POST
@login_required
def dashboard_anpassen(request):
    """{"reihenfolge": [...], "aus": [...]} oder {"standard": true} – je Benutzer."""
    if not db.darf_dashboard(request.user):
        return HttpResponseBadRequest("Nicht freigegeben")
    try:
        d = json.loads(request.body or b"{}")
        reihe, aus = ([], []) if d.get("standard") else (_json_liste(d.get("reihenfolge")), _json_liste(d.get("aus", [])))
    except (ValueError, AttributeError):
        return HttpResponseBadRequest("Ungültige Angaben")
    bekannt = {k for k, _, _ in db.KACHELN}
    e = Benutzereinstellung.fuer(request.user)
    e.dashboard_reihenfolge = [k for k in reihe if k in bekannt]
    e.dashboard_aus = [k for k in aus if k in bekannt]
    e.save(update_fields=["dashboard_reihenfolge", "dashboard_aus"])
    return JsonResponse({"ok": True})
