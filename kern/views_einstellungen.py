"""App „Einstellungen“: Kategorien links, Suche oben. Plus Rechte-Tabelle, Startseiten-Vorlagen je Rolle,
System und „Über Autivo“ (für alle sichtbar, nicht änderbar)."""
import json
import platform
import subprocess
from datetime import datetime
from importlib import metadata
from pathlib import Path

import django
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import startlayout
from .menue import APPS, GRUPPEN, KATALOG, darf_schluessel, rollen_der_app
from .models import Benutzereinstellung, Firma, Rollenvorgabe, darf_startseite_anpassen
from .rollen import ALLE_ROLLEN, BUERO, CHEF, STEUERBERATER, hat_rolle, ist_nur_steuerberater, rolle

ENTWICKLER = "Daniel Winkler"


def _e(titel, text, url, sichtbar=True, suche=""):
    return {"titel": titel, "text": text, "url": url, "sichtbar": sichtbar, "suche": f"{titel} {text} {suche}".lower()}


def _app(user, k, text=None, titel=None, anker=""):
    app = KATALOG[k]
    return _e(titel or app[1], text or app[8], reverse(app[4]) + anker, darf_schluessel(user, k))


def kategorien(user):
    chef = hat_rolle(user, CHEF)
    admin = user.is_superuser or chef
    kat = [
        ("profil", "Mein Profil", "👤", [
            _e("Passwort ändern", "Eigenes Passwort neu festlegen", reverse("passwort_festlegen")),
            _e("Startseite anpassen", "Icons hinzufügen, entfernen, sortieren, Ordner, Größe", reverse("start") + "?bearbeiten=1",
               darf_startseite_anpassen(user) and not ist_nur_steuerberater(user)),
            _e("Tastenkürzel", "Alle Tasten auf einen Blick", "#tasten", suche="shortcuts strg f2 f3"),
            _app(user, "geraete", "PC-Programm & Apps, angemeldete Geräte"),
        ]),
        ("firma", "Firma", "🏢", [
            _app(user, "firma", "Name, Adresse, Kontakt, Druck"),
            _app(user, "firma", "IBAN, BIC, Bank", "Bankverbindung", "#bank"),
            _app(user, "firma", "SEPA-Gläubiger-Identifikationsnummer", "Gläubiger-ID", "#sepa"),
            _app(user, "firma", "Steuernummer, USt-IdNr., DATEV", "Steuer & DATEV", "#steuer"),
            _app(user, "design", "Logo, Farben, Hintergrund, Icons, Schrift"),
            _e("Abo & Module", "Paket, Add-ons dazubuchen, Zahlung, Rechnungen, Datenexport, Support-Zugang",
               reverse("plattform:abo"), hat_rolle(user, CHEF), suche="abo module buchen kündigen rechnung export"),
            _e("Zwei-Faktor-Anmeldung", "Zusätzlicher Schutz mit Code vom Handy", reverse("plattform:zweifaktor_einrichten"),
               suche="2fa sicherheit authenticator"),
            _e("Nummernkreise", "Belegnummern je Belegart", "/verwaltung/kern/nummernkreis/", admin),
        ]),
        ("benutzer", "Benutzer & Rechte", "🔐", [
            _app(user, "benutzer", "Zugänge anlegen, Rollen, Startpasswort"),
            _e("Rechte-Tabelle", "Welche Rolle welche App nutzen darf", reverse("rechte"), admin),
            _e("Startseiten-Vorlagen & Sonderrechte", "Vorlage je Rolle, Anpassen erlauben, EK/Marge sehen", reverse("startvorlagen"), admin),
            _e("Startseite & Dashboard (Firma)", "Wer das Dashboard sieht, Zahlen-Badges", reverse("benutzer_einstellungen"), admin),
            _app(user, "protokoll", "Wer hat wann was geändert"),
        ]),
        ("verkauf", "Verkauf & Belege", "🧾", [
            _app(user, "textbausteine"), _app(user, "kalkulation"), _app(user, "margenschutz"), _app(user, "kundengruppen"),
            _app(user, "aktionen"), _app(user, "kassen"), _app(user, "gutscheine"),
            _e("E-Rechnung bereit?", "Prüfliste für XRechnung/ZUGFeRD: Firmendaten, Bank, Kunden", reverse("belege:erechnung_check"),
               hat_rolle(user, BUERO), suche="xrechnung zugferd e-rechnung"),
        ]),
        ("lager", "Lager & Einkauf", "📦", [
            _app(user, "lagerplaetze"), _app(user, "lieferanten"), _app(user, "nachbestellung"), _app(user, "mindestbestand"),
            _app(user, "marken"),
        ]),
        ("werkstatt", "Werkstatt & Termine", "🛠️", [
            _app(user, "termin_einstellungen"), _app(user, "reifenplaetze"),
        ]),
        ("nachrichten", "Benachrichtigungen", "🔔", [
            _app(user, "nachrichten", "Vorlagen & Versand an Kunden (E-Mail, WhatsApp)"),
            _app(user, "benachrichtigen"),
            _app(user, "geraete", "Push-Mitteilungen auf Handy und PC", "Push auf Geräten"),
        ]),
        ("system", "System", "🖥️", [
            _e("Server & Verbindung", "Version, Datenbank, Adresse, Sicherungen", reverse("system"), hat_rolle(user, BUERO)),
            _app(user, "dienste", "Zeitpläne, Sicherungen (Backup), Fehler"),
            _app(user, "artikel_import", "Artikel aus CSV einlesen", "Import"),
            _app(user, "datev", "Export für den Steuerberater", "Export (DATEV)"),
            _app(user, "geraete", "PC-Programm und Apps aktualisieren", "Updates"),
            _app(user, "ki"), _app(user, "demo"),
        ]),
        ("ueber", "Über Autivo", "ℹ️", [
            _e("Über Autivo", f"Version {settings.AUTIVO_VERSION}, Entwickler, Lizenzen, Systeminfo", reverse("ueber")),
        ]),
    ]
    ergebnis = []
    for k, titel, icon, eintraege in kat:
        sichtbar = [e for e in eintraege if e["sichtbar"]]
        if sichtbar or k == "profil":
            ergebnis.append({"k": k, "titel": titel, "icon": icon, "eintraege": sichtbar})
    return ergebnis


class ProfilForm(forms.Form):
    first_name = forms.CharField(label="Vorname", max_length=150, required=False)
    last_name = forms.CharField(label="Nachname", max_length=150, required=False)
    email = forms.EmailField(label="E-Mail", required=False)
    thema = forms.ChoiceField(label="Darstellung", choices=Benutzereinstellung.THEMEN)


@login_required
def einstellungen(request):
    e = Benutzereinstellung.fuer(request.user)
    if request.method == "POST":
        form = ProfilForm(request.POST)
        if form.is_valid() and not ist_nur_steuerberater(request.user):
            u = request.user
            u.first_name, u.last_name, u.email = (form.cleaned_data[f] for f in ("first_name", "last_name", "email"))
            u.save(update_fields=["first_name", "last_name", "email"])
            e.thema = form.cleaned_data["thema"]
            e.save(update_fields=["thema"])
            messages.success(request, "Profil gespeichert.")
            return redirect(reverse("einstellungen") + "?k=profil")
    else:
        u = request.user
        form = ProfilForm(initial={"first_name": u.first_name, "last_name": u.last_name, "email": u.email, "thema": e.thema})
    kat = kategorien(request.user)
    gewaehlt = request.GET.get("k") or "profil"
    if gewaehlt not in {k["k"] for k in kat}:
        gewaehlt = "profil"
    return render(request, "kern/einstellungen.html", {"kategorien": kat, "gewaehlt": gewaehlt, "form": form,
                                                       "profil_aenderbar": not ist_nur_steuerberater(request.user)})


# ---------- Rechte-Tabelle (Rollen × Apps) und Sonderrechte ----------

def _rechte_tabelle():
    rollen = [r for r in ALLE_ROLLEN if r != CHEF] + [CHEF]
    from .rollen import ERBT

    zeilen = []
    for g in GRUPPEN:
        for app in [a for a in APPS if a[5] == g]:
            r = set(rollen_der_app(app))
            werte = []
            for rolle_name in rollen:
                eff = {rolle_name} | ERBT.get(rolle_name, set())
                if rolle_name == CHEF or app[0] in ("alle_apps", "einstellungen", "geraete"):
                    werte.append(True)
                elif app[0] == "dashboard":
                    werte.append(rolle_name in Firma.laden().dashboard_rollen.split(","))
                elif rolle_name == STEUERBERATER:
                    werte.append(STEUERBERATER in app[6])
                else:
                    werte.append(not r or bool(r & eff))
            zeilen.append({"gruppe": g, "icon": app[2], "titel": app[1], "werte": werte})
    return rollen, zeilen


@rolle(CHEF)
def rechte(request):
    rollen, zeilen = _rechte_tabelle()
    vorgaben = {r: Rollenvorgabe.fuer(r) for r in ALLE_ROLLEN if r != CHEF}
    if request.method == "POST":
        for r, v in vorgaben.items():
            ek = request.POST.get(f"ek_{r}") == "1"
            anp = request.POST.get(f"anpassen_{r}") == "1"
            if (v.ek_sehen, v.anpassen_erlaubt) != (ek, anp):
                v.ek_sehen, v.anpassen_erlaubt = ek, anp
                v.save()
        messages.success(request, "Sonderrechte gespeichert.")
        return redirect("rechte")
    return render(request, "kern/rechte.html", {"rollen": rollen, "zeilen": zeilen, "vorgaben": vorgaben})


# ---------- Startseiten-Vorlagen je Rolle ----------

def _katalog_json(user):
    return [{"k": a[0], "titel": a[1], "icon": a[2], "farbe": a[3], "gruppe": a[5], "text": a[8]} for a in APPS]


@rolle(CHEF)
def startvorlagen(request):
    rollen = [r for r in ALLE_ROLLEN]
    gewaehlt = request.GET.get("rolle") if request.GET.get("rolle") in rollen else rollen[0]
    v = Rollenvorgabe.fuer(gewaehlt)
    layout = startlayout.vorlage_der_rolle(gewaehlt)
    return render(request, "kern/startvorlagen.html", {
        "rollen": rollen, "gewaehlt": gewaehlt, "vorgabe": v, "layout": layout, "eigen": bool(v.start_layout.get("elemente")),
        "katalog": _katalog_json(request.user), "aktionen": [{"k": k, "titel": a[0], "icon": a[1]} for k, a in startlayout.AKTIONEN.items()],
    })


@require_POST
@rolle(CHEF)
def startvorlage_speichern(request, rolle_name):
    if rolle_name not in ALLE_ROLLEN:
        return HttpResponseBadRequest("Unbekannte Rolle")
    try:
        d = json.loads(request.body or b"{}")
        layout = {} if d.get("standard") else startlayout.bereinigen(d.get("layout"))
    except (ValueError, AttributeError, TypeError):
        return HttpResponseBadRequest("Ungültige Vorlage")
    v = Rollenvorgabe.fuer(rolle_name)
    v.start_layout = layout
    v.save()
    return JsonResponse({"ok": True})


# ---------- System ----------

def _git_stand():
    basis = Path(settings.BASE_DIR)
    try:
        aus = subprocess.run(["git", "log", "-1", "--format=%h %cs"], cwd=basis, capture_output=True, text=True, timeout=3)
        if aus.returncode == 0 and aus.stdout.strip():
            h, datum = aus.stdout.strip().split(" ", 1)
            return h, datum
    except (OSError, subprocess.SubprocessError):
        pass
    datei = basis / "VERSION"
    return "", datetime.fromtimestamp(datei.stat().st_mtime).strftime("%Y-%m-%d") if datei.exists() else ""


def systeminfo():
    h, datum = _git_stand()
    return {
        "Autivo": settings.AUTIVO_VERSION + (f" ({h})" if h else ""), "Build-Datum": datum,
        "Python": platform.python_version(), "Django": django.get_version(),
        "Datenbank": connection.vendor, "Betriebssystem": f"{platform.system()} {platform.release()}",
        "Adresse": getattr(settings, "DOMAIN", "") or "–", "Debug-Modus": "an" if settings.DEBUG else "aus",
    }


@rolle(BUERO)
def system(request):
    sicherungen = []
    from plattform.mandant import aktuelle_nr

    nr = aktuelle_nr()
    ordner = Path(getattr(settings, "BACKUP_DIR", ""))
    if nr != 1:
        ordner = ordner / f"firma-{nr}"  # jede Firma sieht nur ihre eigenen Sicherungen
    if ordner.is_dir():
        dateien = sorted((p for p in ordner.glob("*") if p.is_file() and not p.name.startswith("zentrale")),
                         key=lambda p: p.stat().st_mtime, reverse=True)[:5]
        sicherungen = [{"name": p.name, "zeit": datetime.fromtimestamp(p.stat().st_mtime), "kb": p.stat().st_size // 1024}
                       for p in dateien]
    return render(request, "kern/system.html", {"info": systeminfo(), "sicherungen": sicherungen})


# ---------- Über Autivo ----------

# Im Browser/den Apps mitgelieferte Fremdbibliotheken (nicht über pip)
JS_BIBLIOTHEKEN = [
    ("ZXing (zxing-js/library)", "Apache-2.0", "Barcode-Erkennung im Browser ohne BarcodeDetector"),
    ("Tauri 2", "MIT / Apache-2.0", "PC-Programm (apps/src-tauri)"),
    ("Capacitor 8", "MIT", "Android- und iOS-App (apps/android, apps/ios)"),
]


def _lizenz(dist):
    m = dist.metadata
    lizenz = (m.get("License-Expression") or "").strip()
    if not lizenz:
        l2 = (m.get("License") or "").strip()
        lizenz = l2 if l2 and len(l2) < 60 and "\n" not in l2 else ""
    if not lizenz:
        klassen = [c.split("::")[-1].strip() for c in (m.get_all("Classifier") or []) if c.startswith("License ::")]
        lizenz = ", ".join(klassen)
    return lizenz or "siehe Paket"


def bibliotheken():
    """Automatisch aus den installierten Paketen (requirements.txt) erzeugt."""
    gewuenscht = []
    req = Path(settings.BASE_DIR) / "requirements.txt"
    if req.exists():
        for zeile in req.read_text(encoding="utf-8").splitlines():
            z = zeile.split("#")[0].strip()
            if z:
                gewuenscht.append(z.split(";")[0].split("[")[0].split("=")[0].split(">")[0].split("<")[0].split("~")[0].strip())
    liste = []
    for name in gewuenscht:
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        liste.append({"name": dist.metadata["Name"], "version": dist.version, "lizenz": _lizenz(dist)})
    return sorted(liste, key=lambda x: x["name"].lower())


def aenderungen():
    datei = Path(settings.BASE_DIR) / "AENDERUNGEN.md"
    if not datei.exists():
        return []
    eintraege, aktuell = [], None
    for zeile in datei.read_text(encoding="utf-8").splitlines():
        if zeile.startswith("## "):
            aktuell = {"titel": zeile[3:].strip(), "punkte": []}
            eintraege.append(aktuell)
        elif zeile.startswith("- ") and aktuell:
            aktuell["punkte"].append(zeile[2:].strip())
    return eintraege[:12]


@login_required
def ueber(request):
    firma = Firma.laden()
    return render(request, "kern/ueber.html", {
        "info": systeminfo(), "bibliotheken": bibliotheken(), "js_bibliotheken": JS_BIBLIOTHEKEN,
        "aenderungen": aenderungen(), "entwickler": ENTWICKLER, "jahr": 2026,
        "support_email": getattr(settings, "AUTIVO_SUPPORT_EMAIL", ""), "support_web": getattr(settings, "AUTIVO_SUPPORT_WEB", ""),
        "impressum_url": firma.impressum_url, "datenschutz_url": firma.datenschutz_url,
    })


# Kurzform für Tests/Doku
SONDERRECHTE = [("ek_sehen", "EK, Rohertrag & Marge sehen"), ("anpassen_erlaubt", "Startseite anpassen")]
