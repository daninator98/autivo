"""Interne Seiten „Termine“: Tageskalender je Arbeitsplatz, Termin anlegen/ändern, Einstellungen."""
from datetime import time, timedelta

from django import forms
from django.contrib import messages
from django.forms import modelformset_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from kern.rollen import BUERO, THEKE, WERKSTATT, rolle
from kunden.models import Kunde
from kunden.views import suche_kunden

from . import ereignisse, links, termine
from .feiertage import feiertag, feiertage
from .models import Arbeitsplatz, Aufgabe, Auftrag, Einstellung, Leistung, Oeffnungszeit, Sperrzeit, Termin
from .views_oeffentlich import leistungen_aus, tag_aus, zeit_aus

ALLE = (THEKE, WERKSTATT, BUERO)
PX_JE_MINUTE = 1.4


@rolle(*ALLE)
def kalender(request):
    tag = tag_aus(request.GET.get("tag")) or timezone.localdate()
    e = Einstellung.laden()
    fenster = termine.oeffnungsfenster(tag, e)
    von = min((f[0] for f in fenster), default=termine.lokal(tag, time(8)))
    bis = max((f[1] for f in fenster), default=termine.lokal(tag, time(17)))
    tag_termine = list(Termin.objects.filter(beginn__gte=termine.lokal(tag, time(0)),
                                             beginn__lt=termine.lokal(tag + timedelta(days=1), time(0)))
                       .exclude(status=Termin.STORNIERT).select_related("kunde", "fahrzeug", "arbeitsplatz")
                       .prefetch_related("leistungen").order_by("beginn"))
    # Termine außerhalb der Öffnungszeit sollen sichtbar bleiben
    if tag_termine:
        von = min(von, min(timezone.localtime(t.beginn) for t in tag_termine))
        bis = max(bis, max(timezone.localtime(t.ende) for t in tag_termine))
    von = von.replace(minute=0)
    sperren = list(Sperrzeit.objects.filter(von__lt=bis, bis__gt=von))
    spalten = []
    for p in Arbeitsplatz.objects.filter(aktiv=True):
        bloecke = []
        for t in tag_termine:
            if t.arbeitsplatz_id == p.pk:
                bloecke.append({"t": t, "top": (t.beginn - von).total_seconds() / 60 * PX_JE_MINUTE,
                                "hoehe": max((t.ende - t.beginn).total_seconds() / 60 * PX_JE_MINUTE - 2, 22)})
        for s in sperren:
            if s.arbeitsplatz_id in (None, p.pk):
                a, b = max(s.von, von), min(s.bis, bis)
                bloecke.append({"sperre": s, "top": (a - von).total_seconds() / 60 * PX_JE_MINUTE,
                                "hoehe": (b - a).total_seconds() / 60 * PX_JE_MINUTE})
        for (_, ende), (start, _) in zip(sorted(fenster), sorted(fenster)[1:]):
            if start > ende:
                bloecke.append({"pause": True, "top": (ende - von).total_seconds() / 60 * PX_JE_MINUTE,
                                "hoehe": (start - ende).total_seconds() / 60 * PX_JE_MINUTE})
        spalten.append({"platz": p, "bloecke": bloecke})
    stunden = []
    h = von
    while h < bis:
        stunden.append({"zeit": h, "top": (h - von).total_seconds() / 60 * PX_JE_MINUTE})
        h += timedelta(hours=1)
    return render(request, "werkstatt/termine_kalender.html", {
        "tag": tag, "gestern": tag - timedelta(days=1), "morgen": tag + timedelta(days=1), "heute": timezone.localdate(),
        "spalten": spalten, "stunden": stunden, "hoehe": (bis - von).total_seconds() / 60 * PX_JE_MINUTE,
        "termine": tag_termine,
        "aufgaben": Aufgabe.objects.filter(faellig_am__lte=tag, erledigt_am__isnull=True).select_related("reifensatz__lagerort"),
        "feiertag": feiertag(tag, e.bundesland), "geschlossen": not fenster,
        "angefragt": Termin.objects.filter(status=Termin.ANGEFRAGT, beginn__gte=timezone.now()).count(),
        "buchungslink": links.absolut(reverse("termin_buchen")),
    })


@rolle(*ALLE)
def neu(request):
    kunde = Kunde.objects.filter(pk=request.GET.get("kunde") or request.POST.get("kunde") or 0).first()
    if kunde is None:
        q = request.GET.get("q", "").strip()
        return render(request, "werkstatt/termine_kunde.html", {
            "q": q, "kunden": list(suche_kunden(q, Kunde.objects.filter(aktiv=True))[:20]) if q else []})
    quelle = request.POST if request.method == "POST" else request.GET
    alle = list(Leistung.objects.filter(aktiv=True))
    gewaehlt = leistungen_aus(quelle.getlist("l"), nur_online=False)
    tag = tag_aus(quelle.get("tag")) or timezone.localdate()
    fahrzeug = kunde.fahrzeuge.filter(pk=quelle.get("fahrzeug") or 0).first()
    if request.method == "POST":
        beginn = zeit_aus(request.POST.get("zeit"))
        try:
            if beginn is None:
                raise termine.TerminFehler("Bitte eine Uhrzeit wählen.")
            t = termine.buchen(kunde, gewaehlt, beginn, fahrzeug=fahrzeug, anliegen=request.POST.get("anliegen", ""),
                               benutzer=request.user)
        except termine.TerminFehler as e:
            messages.error(request, str(e))
        else:
            from . import teile

            teile.termin_teile_speichern(t, request.POST.get("teile", ""))
            ereignisse.termin_gebucht(t)
            from .models import Auftrag

            auftrag = Auftrag.objects.filter(termin=t).first()
            if auftrag:
                for p in auftrag.positionen.filter(teilestatus__in=["bestellt", "fehlt"]).select_related("auftrag__termin"):
                    if p.teilestatus == "fehlt":
                        messages.warning(request, f"{p.bezeichnung}: nicht am Lager und kein Lieferant hinterlegt – bitte bestellen.")
                    elif teile.verspaetet(p):
                        messages.warning(request, f"⚠ {p.bezeichnung} wurde bestellt, kommt aber voraussichtlich erst am "
                                                  f"{p.liefertermin:%d.%m.%Y} – nach dem Termin!")
                    else:
                        messages.info(request, f"{p.bezeichnung} wurde bestellt, voraussichtlich da am {p.liefertermin:%d.%m.%Y}.")
            messages.success(request, f"Termin am {timezone.localtime(t.beginn):%d.%m.%Y %H:%M} auf {t.arbeitsplatz} gebucht.")
            if t.reifensatz_id:
                messages.info(request, f"Aufgabe angelegt: Reifen von Platz {t.reifensatz.lagerort} holen.")
            return redirect("werkstatt:termin", pk=t.pk)
    zeiten = termine.freie_zeiten(tag, gewaehlt) if gewaehlt else []
    return render(request, "werkstatt/termine_neu.html", {
        "kunde": kunde, "alle": alle, "gewaehlt_ids": [l.pk for l in gewaehlt], "tag": tag, "fahrzeug": fahrzeug,
        "zeiten": zeiten, "gewaehlt": gewaehlt, "naechste": termine.tage_mit_freien_zeiten(gewaehlt, anzahl=7, online=False)
        if gewaehlt else [], "dauer_min": int(termine.dauer(gewaehlt).total_seconds() // 60) if gewaehlt else 0,
    })


@rolle(*ALLE)
def detail(request, pk):
    t = get_object_or_404(Termin.objects.select_related("kunde", "fahrzeug", "arbeitsplatz", "reifensatz__lagerort"), pk=pk)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        try:
            if aktion == "bestaetigen" and t.status == Termin.ANGEFRAGT:
                t.status = Termin.GEBUCHT
                t.save(update_fields=["status"])
                ereignisse.termin_gebucht(t)
                messages.success(request, "Termin bestätigt.")
            elif aktion in (Termin.ERLEDIGT, Termin.NICHT_ERSCHIENEN) and t.status in Termin.BELEGEND:
                t.status = aktion
                t.save(update_fields=["status"])
                if aktion == Termin.NICHT_ERSCHIENEN:
                    ereignisse.termin_nicht_erschienen(t)
                messages.success(request, f"Status: {t.get_status_display()}.")
            elif aktion == "storno":
                termine.stornieren(t)
                ereignisse.termin_storniert(t)
                messages.success(request, "Termin storniert.")
            elif aktion == "verschieben":
                beginn = zeit_aus(request.POST.get("zeit"))
                if beginn is None:
                    raise termine.TerminFehler("Bitte eine neue Uhrzeit wählen.")
                termine.verschieben(t, beginn)
                ereignisse.termin_verschoben(t)
                messages.success(request, f"Verschoben auf {timezone.localtime(t.beginn):%d.%m.%Y %H:%M}.")
        except termine.TerminFehler as e:
            messages.error(request, str(e))
        return redirect("werkstatt:termin", pk=pk)
    leistungen = list(t.leistungen.all())
    tag = tag_aus(request.GET.get("tag"))
    zeiten = [z for z, _ in termine.freie_zeiten(tag, leistungen, ausser=t)] if tag else []
    return render(request, "werkstatt/termine_detail.html", {
        "t": t, "leistungen": leistungen, "tag": tag, "zeiten": zeiten, "kundenlink": links.termin_link(t),
        "aufgaben": t.aufgaben.all(), "auftrag": Auftrag.objects.filter(termin=t).first(),
    })


@require_POST
@rolle(*ALLE)
def aufgabe_erledigt(request, pk):
    a = get_object_or_404(Aufgabe, pk=pk)
    if a.erledigt_am is None:
        a.erledigt_am, a.erledigt_von = timezone.now(), request.user
        a.save(update_fields=["erledigt_am", "erledigt_von"])
        if a.art == "reifen_holen" and a.reifensatz_id and a.reifensatz.status == a.reifensatz.EINGELAGERT:
            from . import reifen

            reifen.bereitstellen(a.reifensatz, request.user)
        messages.success(request, f"Erledigt: {a.text}")
    weiter = request.POST.get("weiter", "")
    if not url_has_allowed_host_and_scheme(weiter, allowed_hosts={request.get_host()}):
        weiter = reverse("werkstatt:termine")
    return redirect(weiter)


# --- Einstellungen ---------------------------------------------------------------------------------

class EinstellungForm(forms.ModelForm):
    class Meta:
        model = Einstellung
        fields = ["bundesland", "raster_min", "mitarbeiter_parallel", "vorlauf_stunden", "horizont_tage",
                  "storno_frist_stunden", "sofort_fest", "stundensatz_netto", "lagergebuehr", "winter_ab", "sommer_ab",
                  "profil_min_sommer", "profil_min_winter"]


class LeistungForm(forms.ModelForm):
    class Meta:
        model = Leistung
        fields = ["name", "beschreibung", "dauer_min", "preis_ab", "arbeitsplatz_art", "reifenwechsel",
                  "mit_einlagerung", "online_buchbar", "freitext", "reihenfolge", "aktiv"]


class SperrzeitForm(forms.ModelForm):
    class Meta:
        model = Sperrzeit
        fields = ["von", "bis", "arbeitsplatz", "grund"]
        widgets = {"von": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                   "bis": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")}

    def clean(self):
        d = super().clean()
        if d.get("von") and d.get("bis") and d["bis"] <= d["von"]:
            raise forms.ValidationError("„bis“ muss nach „von“ liegen.")
        return d


ZeitWidget = forms.TimeInput(attrs={"type": "time"}, format="%H:%M")
OeffnungszeitSet = modelformset_factory(Oeffnungszeit, fields=["wochentag", "von", "bis"], extra=2, can_delete=True,
                                        widgets={"von": ZeitWidget, "bis": ZeitWidget})
ArbeitsplatzSet = modelformset_factory(Arbeitsplatz, fields=["name", "art", "reihenfolge", "aktiv"], extra=1,
                                       can_delete=False)


@rolle(BUERO)
def einstellungen(request):
    e = Einstellung.laden()
    form = EinstellungForm(request.POST or None, instance=e, prefix="e")
    zeiten = OeffnungszeitSet(request.POST or None, prefix="o", queryset=Oeffnungszeit.objects.all())
    plaetze = ArbeitsplatzSet(request.POST or None, prefix="a", queryset=Arbeitsplatz.objects.all())
    sperre = SperrzeitForm(request.POST or None, prefix="s")
    if request.method == "POST":
        teil = request.POST.get("teil")
        ziel = {"allgemein": form, "zeiten": zeiten, "plaetze": plaetze, "sperre": sperre}.get(teil)
        if teil == "sperre_loeschen":
            Sperrzeit.objects.filter(pk=request.POST.get("pk")).delete()
            messages.success(request, "Sperrzeit gelöscht.")
            return redirect("werkstatt:termine_einstellungen")
        if ziel is not None and ziel.is_valid():
            ziel.save()
            messages.success(request, "Gespeichert.")
            return redirect("werkstatt:termine_einstellungen")
        messages.error(request, "Bitte die markierten Felder prüfen.")
    jahr = timezone.localdate().year
    return render(request, "werkstatt/termine_einstellungen.html", {
        "form": form, "zeiten": zeiten, "plaetze": plaetze, "sperre": sperre,
        "sperrzeiten": Sperrzeit.objects.filter(bis__gte=timezone.now()).select_related("arbeitsplatz"),
        "leistungen": Leistung.objects.all(), "buchungslink": links.absolut(reverse("termin_buchen")),
        "feiertage": sorted(feiertage(jahr, e.bundesland).items()) + sorted(feiertage(jahr + 1, e.bundesland).items())[:3],
    })


@rolle(BUERO)
def leistung(request, pk=None):
    obj = get_object_or_404(Leistung, pk=pk) if pk else None
    form = LeistungForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Leistung gespeichert.")
        return redirect("werkstatt:termine_einstellungen")
    return render(request, "formular.html", {
        "form": form, "titel": f"Leistung {obj.name}" if obj else "Neue Leistung",
        "zurueck": reverse("werkstatt:termine_einstellungen"),
        "hinweis": "Dauer und benötigter Arbeitsplatz bestimmen die freien Zeiten der Online-Buchung.\n"
                   "„Ist Reifenwechsel“: Ist beim Kunden ein Satz eingelagert, wird automatisch die Aufgabe "
                   "„Reifen aus dem Lager holen“ für den Vortag angelegt.\n"
                   "Teile, die die Leistung braucht (z. B. Öl + Filter), folgen mit der Teilehandel-Anbindung.",
    })
