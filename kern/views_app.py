"""Web-App (PWA) und Schnittstelle für PC-Programm/Handy-Apps.

Öffentlich (ohne Anmeldung, in `kern/test_anmeldung.py:OEFFENTLICH`): Manifest, Service Worker, App-Konfiguration
(nur Name/Version – keine Daten). Alles unter `/api/app/` braucht eine Sitzung oder ein Geräte-Token.
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.staticfiles import finders
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_POST

from . import geraete
from .models import Benutzereinstellung, Geraet
from .passwort import zugang_von
from .rollen import _gruppen


def version():
    return settings.AUTIVO_VERSION


# --- PWA -------------------------------------------------------------------------------------------------------------

@cache_control(max_age=3600)
def manifest(request):
    icons = [{"src": static(f"app/icon-{g}.png"), "sizes": f"{g}x{g}", "type": "image/png", "purpose": "any"}
             for g in (192, 512)]
    icons.append({"src": static("app/icon-maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"})
    daten = {
        "id": "/", "name": "Autivo – Warenwirtschaft & Kasse", "short_name": "Autivo", "lang": "de",
        "description": "Warenwirtschaft, Kasse und Werkstatt für den Kfz-Teilehandel",
        "start_url": "/?quelle=app", "scope": "/", "display": "standalone", "display_override": ["window-controls-overlay", "standalone"],
        "orientation": "any", "background_color": "#1f5fae", "theme_color": "#18212d", "icons": icons,
        "shortcuts": [
            {"name": "Kasse", "url": "/kasse/", "icons": [{"src": static("app/icon-192.png"), "sizes": "192x192"}]},
            {"name": "Belegerfassung", "url": "/belege/platz/"},
            {"name": "Wareneingang", "url": "/einkauf/annahme/"},
            {"name": "Werkstatt", "url": "/werkstatt/"},
        ],
    }
    return JsonResponse(daten, content_type="application/manifest+json", json_dumps_params={"ensure_ascii": False})


def service_worker(request):
    """Service Worker unter der Wurzel, damit er für alle Seiten gilt. Nie zwischenspeichern (Updates sofort)."""
    pfad = finders.find("js/sw.js")
    if not pfad:
        raise Http404
    with open(pfad, encoding="utf-8") as datei:
        text = datei.read().replace("__VERSION__", version())
    antwort = HttpResponse(text, content_type="application/javascript; charset=utf-8")
    antwort["Service-Worker-Allowed"] = "/"
    antwort["Cache-Control"] = "no-cache"
    return antwort


def offline(request):
    """Seite, die der Service Worker bei Verbindungsabbruch zeigt (wird beim Installieren zwischengespeichert)."""
    pfad = finders.find("app/offline.html")
    if not pfad:
        raise Http404
    return FileResponse(open(pfad, "rb"), content_type="text/html; charset=utf-8")


def konfig(request):
    """Für App-Start und Update-Prüfung: Name, Server-Version, Mindestversion der Apps. Keine Daten."""
    return JsonResponse({"name": "Autivo", "version": version(), "min_app_version": settings.APP_MIN_VERSION,
                         "server": settings.OEFFENTLICHE_URL})


# --- Downloads: Installer und Update-Datei des PC-Programms, Test-App für Android ---------------------------------------

DOWNLOAD_BEREICHE = {"pc", "android"}


def download(request, bereich, datei):
    """Öffentlich (das Update-Programm hat keine Anmeldung). Nur Dateien direkt in daten/downloads/pc|android –
    keine Unterordner, keine versteckten Dateien. latest.json nie zwischenspeichern (Update sofort sichtbar)."""
    if bereich not in DOWNLOAD_BEREICHE or datei.startswith(".") or "/" in datei or "\\" in datei:
        raise Http404
    ordner = (settings.DOWNLOADS_ROOT / bereich).resolve()
    pfad = (ordner / datei).resolve()
    if pfad.parent != ordner or not pfad.is_file():
        raise Http404
    antwort = FileResponse(open(pfad, "rb"), as_attachment=not datei.endswith(".json"), filename=datei)
    antwort["Cache-Control"] = "no-cache" if datei.endswith(".json") else "public, max-age=3600"
    return antwort


def verfuegbare_downloads():
    """Neueste Installer für „Meine Geräte“: {'pc': …, 'msi': …, 'android': …} – je {datei, url, mb} oder None."""
    from django.urls import reverse

    def eintrag(bereich, endung, bevorzugt=None):
        ordner = settings.DOWNLOADS_ROOT / bereich
        if not ordner.is_dir():
            return None
        kandidaten = [p for p in ordner.iterdir() if p.is_file() and p.name.endswith(endung) and not p.name.startswith(".")]
        if bevorzugt and (ordner / bevorzugt).is_file():
            datei = ordner / bevorzugt
        elif kandidaten:
            datei = max(kandidaten, key=lambda p: p.stat().st_mtime)
        else:
            return None
        return {"datei": datei.name, "mb": f"{datei.stat().st_size / 1_048_576:.1f}".replace(".", ","),
                "url": reverse("app_download", args=[bereich, datei.name], urlconf=settings.ROOT_URLCONF)}

    aktuell = settings.DOWNLOADS_ROOT / "pc" / "aktuell.txt"
    setup = aktuell.read_text(encoding="utf-8").strip() if aktuell.is_file() else None
    return {"pc": eintrag("pc", "-setup.exe", setup), "msi": eintrag("pc", ".msi"), "android": eintrag("android", ".apk")}


# --- Schnittstelle für die Apps --------------------------------------------------------------------------------------

def _angemeldet(request):
    return getattr(request.user, "is_authenticated", False)


def _ohne_login():
    return JsonResponse({"ok": False, "fehler": "Bitte anmelden.", "neu_anmelden": True}, status=401)


def ich(request):
    """Wer bin ich? Für die App nach dem Start (Sitzung oder Token)."""
    if not _angemeldet(request):
        return _ohne_login()
    u = request.user
    zugang = zugang_von(u)
    e = Benutzereinstellung.objects.filter(benutzer=u).first()
    return JsonResponse({
        "ok": True, "benutzer": u.username, "name": u.get_full_name() or u.username,
        "rollen": sorted(_gruppen(u)) + (["Admin"] if u.is_superuser else []),
        "kundenansicht": bool(e and e.kundenansicht),
        "passwort_aendern": bool(zugang and zugang.muss_aendern),
        "geraet": request.geraet.name if getattr(request, "geraet", None) else None,
        "version": version(),
    })


@require_POST
def geraet_anmelden(request):
    """Nach der normalen Anmeldung in der App: Geräte-Token holen (für Fingerabdruck/Face ID und Push).
    Braucht die Sitzung (mit CSRF-Schutz) – ein Token erzeugt kein weiteres Token."""
    if not _angemeldet(request) or getattr(request, "geraet", None):
        return _ohne_login()
    d = geraete.json_daten(request)
    geraet, token = geraete.geraet_anlegen(request.user, d.get("name", ""), d.get("plattform", "web"), d.get("version", ""))
    request.session["geraet"] = geraet.pk
    return JsonResponse({"ok": True, "token": token, "geraet": geraet.pk, "gueltig_bis": geraet.laeuft_ab.isoformat()})


@require_POST
def sitzung(request):
    """Wiederanmelden per Geräte-Token (nach Fingerabdruck/Face ID in der App): legt eine normale Sitzung an."""
    g = getattr(request, "geraet", None)
    if g is None:
        return _ohne_login()
    login(request, g.benutzer, backend="django.contrib.auth.backends.ModelBackend")
    request.session["geraet"] = g.pk
    weiter = geraete.json_daten(request).get("weiter") or "/"
    return JsonResponse({"ok": True, "weiter": weiter if str(weiter).startswith("/") and not str(weiter).startswith("//") else "/"})


@require_POST
def push_melden(request):
    """App meldet ihre Push-Kennung (FCM). Mit Token: für dieses Gerät; mit Sitzung: für das Gerät der Sitzung."""
    if not _angemeldet(request):
        return _ohne_login()
    g = getattr(request, "geraet", None)
    if g is None and request.session.get("geraet"):
        g = Geraet.objects.filter(pk=request.session["geraet"], benutzer=request.user).first()
    if g is None or not g.aktiv:
        return JsonResponse({"ok": False, "fehler": "Kein angemeldetes Gerät."}, status=400)
    token = str(geraete.json_daten(request).get("push_token", ""))[:500]
    g.push_token = token
    g.save(update_fields=["push_token"])
    return JsonResponse({"ok": True})


@require_POST
def geraet_abmelden(request):
    """Dieses Gerät abmelden (Token widerrufen). Die Sitzung endet über /abmelden/."""
    g = getattr(request, "geraet", None)
    if g is None:
        return _ohne_login()
    geraete.widerrufen(g, von=g.benutzer)
    return JsonResponse({"ok": True})


# --- Meine Geräte ----------------------------------------------------------------------------------------------------

@login_required
def meine_geraete(request):
    if request.method == "POST":
        if request.POST.get("aktion") == "alle":
            n_g, n_s = geraete.abmelden_ueberall(request.user, von=request.user)
            messages.success(request, f"Auf allen Geräten abgemeldet ({n_g} Geräte, {n_s} Sitzungen). Bitte neu anmelden.")
            return redirect("login")
        g = get_object_or_404(Geraet, pk=request.POST.get("geraet") or 0, benutzer=request.user)
        geraete.widerrufen(g, von=request.user)
        messages.success(request, f"„{g.name}“ wurde abgemeldet.")
        return redirect("meine_geraete")
    liste = Geraet.objects.filter(benutzer=request.user)[:50]
    return render(request, "kern/geraete.html", {"liste": liste, "dieses": request.session.get("geraet"),
                                                 "downloads": verfuegbare_downloads(), "version": version()})
