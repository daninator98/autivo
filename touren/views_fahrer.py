"""Fahrer-App: Anmeldung mit Kürzel + PIN, Arbeitszeit (beginnen/Pause/beenden), Meine Tour heute, Stopps abhaken.

Groß und einfach: nach dem Login nur „Arbeit beginnen“, „Meine Tour heute“ und „Arbeit beenden“. Fahrer sehen nur ihre
eigenen Zeiten und Fahrten. Ortung nur während einer laufenden Fahrt in der Navigation (navigation.py).
"""
import json
from datetime import timedelta
from functools import wraps
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from kern.rollen import BUERO, FAHRER, LAGER, THEKE, hat_rolle, ist_nur_fahrer, rolle
from kunden.models import Kunde

from . import logik, navigation, routen, zeiten
from .models import Arbeitstag, Fahrereinstellung, Fahrzeug, Stopp, Tourfahrt

PLANER = (LAGER, BUERO, THEKE)


def fahrer_app(view):
    """Wie @rolle(FAHRER, LAGER), schickt Nicht-Angemeldete aber zur PIN-Anmeldung und erzwingt die PIN-Änderung."""
    geschuetzt = rolle(FAHRER, LAGER)(view)

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect(f"{reverse('touren:fahrer_anmelden')}?next={quote(request.get_full_path())}")
        f = zeiten.fahrer_von(request.user)
        if f and f.pin_aendern and view.__name__ != "pin_aendern":
            return redirect("touren:fahrer_pin")
        return geschuetzt(request, *args, **kwargs)

    wrapper.autivo_rollen = geschuetzt.autivo_rollen
    return wrapper


def _fahrzeug(wert):
    """Aktives Fahrzeug aus einem Auswahlfeld – leer oder ungültig = keins."""
    return Fahrzeug.objects.filter(pk=wert, aktiv=True).first() if str(wert or "").isdigit() else None


def _darf_fahrt(user, fahrt):
    """Reine Fahrer: nur die ihnen zugeteilten Fahrten. Lager-Springer zusätzlich noch nicht zugeteilte."""
    if ist_nur_fahrer(user):
        return fahrt.fahrer_id == user.pk
    return fahrt.fahrer_id in (None, user.pk) or hat_rolle(user, *PLANER)


def _meine_fahrten(user, tag, bis=None):
    qs = Tourfahrt.objects.filter(datum__gte=tag, datum__lte=bis or tag)
    qs = qs.filter(fahrer=user) if ist_nur_fahrer(user) else qs.filter(Q(fahrer=user) | Q(fahrer__isnull=True))
    return qs.select_related("tour", "fahrzeug").prefetch_related("stopps").order_by("datum", "tour__abfahrt", "pk")


# --- Anmeldung ------------------------------------------------------------------------------------------------

def anmelden(request):
    """Öffentliche Seite: Kürzel + PIN (Sperre nach 5 Fehlversuchen, 15 Minuten)."""
    ziel = request.POST.get("next") or request.GET.get("next") or ""
    if not url_has_allowed_host_and_scheme(ziel, {request.get_host()}, request.is_secure()) or not ziel.startswith("/"):
        ziel = reverse("touren:fahrer")
    if request.method == "POST":
        try:
            f = zeiten.pin_pruefen(request.POST.get("kuerzel", ""), request.POST.get("pin", ""))
        except zeiten.ZeitFehler as e:
            messages.error(request, str(e))
            return render(request, "touren/fahrer_anmelden.html", {"next": ziel, "kuerzel": request.POST.get("kuerzel", "")},
                          status=200)
        login(request, f.benutzer, backend="django.contrib.auth.backends.ModelBackend")
        return redirect("touren:fahrer_pin" if f.pin_aendern else ziel)
    return render(request, "touren/fahrer_anmelden.html", {"next": ziel})


@fahrer_app
def pin_aendern(request):
    f = zeiten.fahrer_von(request.user)
    if f is None:
        messages.error(request, "Nur für Fahrer mit Kürzel und PIN.")
        return redirect("touren:fahrer")
    if request.method == "POST":
        try:
            zeiten.pin_aendern(f, request.POST.get("neu", ""), request.POST.get("wiederholung", ""))
        except zeiten.ZeitFehler as e:
            messages.error(request, str(e))
        else:
            messages.success(request, "Neue PIN gespeichert.")
            return redirect("touren:fahrer")
    return render(request, "touren/fahrer_pin.html", {"f": f})


# --- Startseite der Fahrer-App -----------------------------------------------------------------------------

def _zustand(f):
    tag = zeiten.offener_tag(f) if f else None
    jetzt = timezone.now()
    pause = next((p for p in tag.pausen.all() if p.ende is None), None) if tag else None
    return {
        "laeuft": bool(tag), "tag": tag, "pause": bool(pause),
        "beginn": tag.beginn.isoformat() if tag else "", "pause_seit": pause.beginn.isoformat() if pause else "",
        "pausen_sek": int(tag.pausen_sekunden(jetzt)) if tag else 0,
        "pruefen": bool(tag and tag.status == Arbeitstag.PRUEFEN),
        "serverzeit_ms": int(jetzt.timestamp() * 1000),
    }


@fahrer_app
def start(request):
    f = zeiten.fahrer_von(request.user)
    if f:
        zeiten.vergessene_pruefen(f)
    heute = timezone.localdate()
    fahrten = list(_meine_fahrten(request.user, heute))
    demnaechst = list(_meine_fahrten(request.user, heute + timedelta(days=1), heute + timedelta(days=7)))
    z = _zustand(f)
    return render(request, "touren/fahrer_start.html", {
        "f": f, "z": z, "fahrten": fahrten, "demnaechst": demnaechst, "tag": heute, "stunden": Fahrereinstellung.laden().erinnerung_stunden,
        "zusammenfassung": request.session.pop("fahrer_zusammenfassung", None),
    })


@require_POST
@fahrer_app
def zeit(request):
    """Arbeit beginnen/Pause/beenden. Formular (Weiterleitung) oder JSON (App, auch Offline-Nachträge)."""
    f = zeiten.fahrer_von(request.user)
    ist_json = request.content_type == "application/json"
    daten = json.loads(request.body or "{}") if ist_json else request.POST
    if f is None:
        fehler = "Für die Zeiterfassung braucht es ein Fahrer-Kürzel (im Büro anlegen lassen)."
        return JsonResponse({"ok": False, "fehler": fehler}, status=400) if ist_json else _meldung(request, fehler)
    aktion = daten.get("aktion", "")
    try:
        tag = zeiten.stempeln(f, aktion, daten.get("offline_ms"), daten.get("versatz_ms") or 0)
    except zeiten.ZeitFehler as e:
        if ist_json:
            return JsonResponse({"ok": False, "fehler": str(e), "zustand": _json_zustand(f)}, status=409)
        return _meldung(request, str(e))
    if aktion == "beenden":
        z = zeiten.zusammenfassung(tag)
        request.session["fahrer_zusammenfassung"] = {
            "netto": zeiten.dauer_text(z["netto"]), "pausen": zeiten.dauer_text(z["pausen"]), "fahrten": z["fahrten"],
            "stopps": z["stopps"], "km": z["km"], "pruefen": tag.status == Arbeitstag.PRUEFEN}
    if ist_json:
        return JsonResponse({"ok": True, "zustand": _json_zustand(f)})
    if aktion == "beenden":
        return redirect("touren:fahrer_feierabend")
    return redirect("touren:fahrer")


def _json_zustand(f):
    z = _zustand(f)
    z.pop("tag", None)
    return z


def _meldung(request, text):
    messages.error(request, text)
    return redirect("touren:fahrer")


@fahrer_app
def feierabend(request):
    """Zusammenfassung nach „Arbeit beenden“ – danach abmelden."""
    z = request.session.get("fahrer_zusammenfassung")
    if request.method == "POST":
        request.session.pop("fahrer_zusammenfassung", None)
        logout(request)
        return redirect("touren:fahrer_anmelden")
    if not z:
        return redirect("touren:fahrer")
    return render(request, "touren/fahrer_feierabend.html", {"z": z})


@fahrer_app
def meine_zeiten(request):
    from .auswertung import monat_aus, stundenzettel

    f = zeiten.fahrer_von(request.user)
    if f is None:
        raise Http404
    jahr, monat = monat_aus(request.GET.get("monat"))
    return render(request, "touren/fahrer_zeiten.html", {"z": stundenzettel(f, jahr, monat), "monat": f"{jahr}-{monat:02d}"})


# --- Touren ----------------------------------------------------------------------------------------------------

def bearbeiten(request, fahrt):
    """Gemeinsame Aktionen für Planung (Büro) und Fahrer-App: Stopps, Reihenfolge, Route. -> True wenn behandelt."""
    aktion = request.POST.get("aktion", "")
    try:
        if aktion == "kunde":
            if not str(request.POST.get("kunde", "")).isdigit():
                raise logik.TourFehler("Bitte einen Kunden aus der Liste antippen.")
            kunde = get_object_or_404(Kunde, pk=request.POST.get("kunde"))
            s = logik.kunde_hinzufuegen(fahrt, kunde)
            messages.success(request, f"{kunde.name} als Stopp {s.reihenfolge} hinzugefügt.")
        elif aktion == "sonder":
            zweck = request.POST.get("zweck_frei") or request.POST.get("zweck", "")
            logik.sonderstopp_hinzufuegen(fahrt, zweck, request.POST.get("adresse", ""))
            messages.success(request, f"Sonderfahrt „{zweck}“ hinzugefügt.")
        elif aktion == "belege":
            from belege.models import Beleg

            s = get_object_or_404(Stopp, pk=request.POST.get("stopp"), fahrt=fahrt)
            logik.belege_zuordnen(s, list(Beleg.objects.filter(pk__in=request.POST.getlist("beleg"))))
            messages.success(request, "Belege zugeordnet.")
        elif aktion == "reihenfolge":
            logik.reihenfolge_setzen(fahrt, request.POST.get("ids", "").split(","))
            if fahrt.km_berechnet is not None and routen.eingerichtet():
                logik.route_berechnen(fahrt)
        elif aktion == "optimieren":
            km, minuten = logik.optimieren(fahrt)
            messages.success(request, f"Reihenfolge optimiert: {km} km, etwa {minuten // 60}:{minuten % 60:02d} h Fahrzeit.")
        elif aktion == "route":
            km, minuten = logik.route_berechnen(fahrt)
            messages.success(request, f"Route: {km} km, etwa {minuten // 60}:{minuten % 60:02d} h Fahrzeit.")
        elif aktion == "stopp_entfernen":
            s = get_object_or_404(Stopp, pk=request.POST.get("stopp"), fahrt=fahrt)
            if s.erledigt:
                messages.error(request, "Erledigte Stopps bleiben als Nachweis erhalten.")
            else:
                s.delete()
        else:
            return False
    except (logik.TourFehler, routen.RoutenFehler, zeiten.ZeitFehler) as e:
        messages.error(request, str(e))
    return True




@fahrer_app
def fahrt(request, pk):
    f = get_object_or_404(Tourfahrt.objects.select_related("tour", "fahrzeug"), pk=pk)
    if not _darf_fahrt(request.user, f):
        raise Http404
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        try:
            if aktion == "start":
                fz = _fahrzeug(request.POST.get("fahrzeug"))
                logik.fahrt_starten(f, request.user, fz, request.POST.get("km_start"), request.POST.get("luecke_ok") == "1")
                messages.success(request, "Gute Fahrt!")
                if navigation.eingerichtet() and f.stopps.exists():
                    return redirect("touren:fahrer_navi", pk=f.pk)
            elif aktion == "ende":
                logik.fahrt_beenden(f, request.POST.get("km_ende"))
                messages.success(request, f"Fahrt beendet: {f.km_gefahren} km.")
            elif aktion == "sonder":
                bearbeiten(request, f)  # Zwischenstopp unterwegs (Tanken, Großhändler …) – alles andere plant das Büro
            else:
                messages.error(request, "Die Tour plant das Büro.")
        except logik.LueckeFehler as e:
            messages.warning(request, str(e))
            return redirect(f"{reverse('touren:fahrer_fahrt', args=[f.pk])}?luecke=1&km={quote(request.POST.get('km_start', ''))}"
                            f"&fz={quote(request.POST.get('fahrzeug', ''))}")
        except (logik.TourFehler, zeiten.ZeitFehler) as e:
            messages.error(request, str(e))
        return redirect("touren:fahrer_fahrt", pk=f.pk)
    stopps = list(f.stopps.select_related("beleg__kunde", "kunde"))
    return render(request, "touren/fahrer_fahrt.html", {
        "f": f, "stopps": stopps, "offen": sum(1 for s in stopps if not s.erledigt),
        "fahrzeuge": Fahrzeug.objects.filter(aktiv=True), "navi": logik.navi_link(f) if stopps else "",
        "navi_intern": navigation.eingerichtet(),
        "routen": routen.eingerichtet(), "zwecke": Stopp.ZWECKE,
        "luecke": request.GET.get("luecke") == "1", "km_vorgabe": request.GET.get("km", ""),
        "fz_vorgabe": request.GET.get("fz") or (f.fahrzeug_id or ""),
        "scan": logik.scan_stand(f) if f.km_start is None else None,
        "scan_pflicht": Fahrereinstellung.laden().scan_pflicht,
    })


@fahrer_app
def stopp(request, pk):
    s = get_object_or_404(Stopp.objects.select_related("fahrt__tour", "beleg__kunde", "kunde"), pk=pk)
    if not _darf_fahrt(request.user, s.fahrt):
        raise Http404
    if request.method == "POST":
        try:
            if s.art == Stopp.LIEFERUNG:
                logik.zustellen(s, request.POST.get("status", ""), request.user, request.POST.get("empfaenger", ""),
                                request.POST.get("unterschrift", ""), request.FILES.get("foto"), request.POST.get("notiz", ""))
            else:
                logik.ankommen(s, request.user, request.POST.get("notiz", ""), request.FILES.get("foto"),
                               request.POST.get("unterschrift", ""), request.POST.get("breite"), request.POST.get("laenge"))
        except logik.TourFehler as e:
            messages.error(request, str(e))
            return redirect("touren:fahrer_stopp", pk=s.pk)
        except Exception as e:  # noqa: BLE001 – z. B. Validierung des Fotos
            messages.error(request, f"Nicht gespeichert: {e}")
            return redirect("touren:fahrer_stopp", pk=s.pk)
        messages.success(request, f"Stopp {s.reihenfolge} abgehakt ({timezone.localtime(s.angekommen_am or s.zeit):%H:%M} Uhr).")
        if request.POST.get("navi") == "1":
            return redirect("touren:fahrer_navi", pk=s.fahrt_id)
        return redirect("touren:fahrer_fahrt", pk=s.fahrt_id)
    adresse = s.routen_adresse or s.adresse
    telefon = ""
    kunde = s.beleg.kunde if s.beleg_id else s.kunde
    if kunde:
        telefon = kunde.mobil or kunde.telefon
    return render(request, "touren/fahrer_stopp.html", {
        "s": s, "positionen": s.beleg.positionen.filter(ist_pfand=False) if s.beleg_id else [],
        "zugeordnet": s.belege.all(), "karte": "https://www.google.com/maps/search/?api=1&query=" + quote(adresse),
        "telefon": telefon, "standort": Fahrereinstellung.laden().standort_beim_abhaken, "navi": request.GET.get("navi") == "1",
        "kisten": logik.stopp_kisten(s),
        "kisten_beim_kunden": list(kunde.kisten.filter(status="kunde")) if kunde else [],
    })


# --- Navigation (eigene Karte, OpenStreetMap) ---------------------------------------------------------------

@fahrer_app
def navi(request, pk):
    f = get_object_or_404(Tourfahrt.objects.select_related("fahrzeug"), pk=pk)
    if not _darf_fahrt(request.user, f):
        raise Http404
    if f.km_start is None or f.km_ende is not None:
        messages.info(request, "Die Navigation startet mit „Tour starten“.")
        return redirect("touren:fahrer_fahrt", pk=f.pk)
    stopps = [{"id": s.pk, "nr": s.reihenfolge, "name": s.name, "adresse": s.routen_adresse or s.adresse, "erledigt": s.erledigt,
               "url": f"{reverse('touren:fahrer_stopp', args=[s.pk])}?navi=1"}
              for s in f.stopps.select_related("beleg__kunde", "kunde").order_by("reihenfolge", "pk")]
    daten = {
        "route": reverse("touren:fahrer_navi_route", args=[f.pk]), "spur": reverse("touren:fahrer_spur", args=[f.pk]),
        "fahrt": reverse("touren:fahrer_fahrt", args=[f.pk]), "stopps": stopps,
        "aufzeichnen": navigation.darf_aufzeichnen(f, request.user),
        "kacheln": settings.AUTIVO_KARTEN_KACHELN, "quelle": settings.AUTIVO_KARTEN_QUELLE,
    }
    return render(request, "touren/fahrer_navi.html", {"f": f, "daten": daten, "eingerichtet": navigation.eingerichtet()})


def _json_fahrt(request, pk):
    f = get_object_or_404(Tourfahrt, pk=pk)
    if not _darf_fahrt(request.user, f):
        raise Http404
    try:
        daten = json.loads(request.body or "{}")
    except ValueError:
        daten = {}
    return f, daten if isinstance(daten, dict) else {}


@require_POST
@fahrer_app
def navi_route(request, pk):
    """Route vom aktuellen Standort zum nächsten offenen Stopp (bzw. zurück zur Firma)."""
    f, daten = _json_fahrt(request, pk)
    try:
        return JsonResponse({"ok": True, **navigation.route_fuer(f, daten.get("breite"), daten.get("laenge"))})
    except routen.RoutenFehler as e:
        return JsonResponse({"ok": False, "fehler": str(e)}, status=502)


@require_POST
@fahrer_app
def spur(request, pk):
    """GPS-Punkte der laufenden Fahrt (gesammelt alle ~30 s, offline gepuffert)."""
    f, daten = _json_fahrt(request, pk)
    punkte = daten.get("punkte")
    anzahl = navigation.spur_speichern(f, request.user, punkte if isinstance(punkte, list) else [])
    f.refresh_from_db(fields=["km_gps"])
    return JsonResponse({"ok": True, "gespeichert": anzahl, "km": str(f.km_gps or "")})


@fahrer_app
def scannen(request, pk):
    from .views import scan_seite

    f = get_object_or_404(Tourfahrt, pk=pk)
    if not _darf_fahrt(request.user, f):
        raise Http404
    return scan_seite(request, f, "touren/fahrer_basis.html", reverse("touren:fahrer_fahrt", args=[f.pk]))


@fahrer_app
def leergut(request):
    """Leere Kisten beim Kunden einsammeln: scannen = zurück."""
    from kisten import logik as kisten_logik
    from kisten.views import leergut_buchen

    ok, meldung = None, ""
    if request.method == "POST":
        ok, meldung = leergut_buchen(request, request.POST.get("code", ""))
    return render(request, "kisten/leergut.html", {
        "ok": ok, "meldung": meldung, "bei_kunden": kisten_logik.bei_kunden(), "basis": "touren/fahrer_basis.html",
        "zurueck": request.GET.get("zurueck") if (request.GET.get("zurueck") or "").startswith("/touren/fahrer/") else
        reverse("touren:fahrer")})
