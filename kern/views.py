from decimal import Decimal

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Sum
from django.shortcuts import redirect, render
from django.utils import timezone

from artikel import kalkulation
from belege.models import Beleg

from .models import Firma, Protokoll
from .rollen import BUERO, CHEF, LAGER, STEUERBERATER, THEKE, WERKSTATT, hat_rolle, rolle


class FirmaForm(forms.ModelForm):
    class Meta:
        model = Firma
        exclude = ["startpasswort_tage", "anmeldesperre_minuten"]  # stehen in der Benutzerverwaltung
        widgets = {"druck_farbe": forms.TextInput(attrs={"type": "color"}),
                   "druck_schlusstext": forms.Textarea(attrs={"rows": 2}), "druck_fusszeile": forms.Textarea(attrs={"rows": 2}),
                   "mail_text": forms.Textarea(attrs={"rows": 6})}


@rolle(CHEF)
def firma(request):
    form = FirmaForm(request.POST or None, request.FILES or None, instance=Firma.laden())
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Firmendaten gespeichert.")
        return redirect("firma")
    return render(request, "formular.html", {
        "form": form, "titel": "Firmendaten",
        "untertitel": "Erscheinen auf Rechnungen, Lieferscheinen und Mahnungen (Pflichtangaben nach § 14 UStG).",
    })


@rolle(CHEF)
def ki_verbrauch(request):
    from django.db.models import Count
    from django.db.models.functions import TruncMonth

    from . import ki
    from .models import KiAufruf

    monate = (KiAufruf.objects.annotate(monat=TruncMonth("zeit")).values("monat")
              .annotate(anzahl=Count("id"), kosten=Sum("kosten_usd")).order_by("-monat")[:12])
    return render(request, "kern/ki.html", {
        "aufrufe": KiAufruf.objects.select_related("benutzer")[:100], "monate": monate,
        "bereit": ki.verfuegbar(), "modell": settings.KI_MODELL,
    })


@rolle(CHEF, STEUERBERATER)
def protokoll(request):
    qs = Protokoll.objects.select_related("benutzer")
    modell = request.GET.get("modell", "")
    if modell:
        qs = qs.filter(modell=modell)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(objekt_text__icontains=q)
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    modelle = Protokoll.objects.order_by("modell").values_list("modell", flat=True).distinct()
    return render(request, "kern/protokoll.html", {"seite": seite, "modell": modell, "modelle": modelle, "q": q})


@rolle(BUERO, STEUERBERATER)
def datev(request):
    """DATEV-Export: Zeitraum wählen, Vorschau prüfen, Buchungsstapel herunterladen."""
    from collections import defaultdict
    from datetime import date, timedelta

    from django.http import HttpResponse

    from . import datev as dv
    from .models import DatevExport

    heute = timezone.localdate()
    ende_vormonat = heute.replace(day=1) - timedelta(days=1)
    try:
        von = date.fromisoformat(request.POST.get("von") or request.GET.get("von") or ende_vormonat.replace(day=1).isoformat())
        bis = date.fromisoformat(request.POST.get("bis") or request.GET.get("bis") or ende_vormonat.isoformat())
    except ValueError:
        messages.error(request, "Ungültiges Datum.")
        return redirect("datev")
    alle = ["rechnungen", "zahlungen", "kasse", "eingang"]
    teile = [t for t in alle if (request.POST or request.GET).get(t)] if (request.POST or "von" in request.GET) else alle
    firma = Firma.laden()

    if request.method == "POST":
        kuerzel = (request.user.first_name[:1] + request.user.last_name[:1]) or request.user.username[:2]
        try:
            if request.POST.get("belege") == "1":
                daten, name, liste, _ = dv.belege_zip(von, bis, kuerzel, teile)
            else:
                daten, name, liste, _ = dv.stapel(von, bis, kuerzel, teile)
        except dv.DatevFehler as e:
            messages.error(request, str(e))
            return redirect(f"/datev/?von={von}&bis={bis}&" + "&".join(f"{t}=1" for t in teile))
        DatevExport.objects.create(benutzer=request.user, von=von, bis=bis, anzahl=len(liste), dateiname=name)
        antwort = HttpResponse(daten, content_type="application/zip" if name.endswith(".zip") else "text/csv; charset=windows-1252")
        antwort["Content-Disposition"] = f'attachment; filename="{name}"'
        return antwort

    fehler = dv.pruefe_zeitraum(von, bis, firma)
    liste, hinweise = dv.buchungen(von, bis, teile)
    gruppen = defaultdict(lambda: {"anzahl": 0, "summe": Decimal("0")})
    for b in liste:
        gruppen[b.quelle]["anzahl"] += 1
        gruppen[b.quelle]["summe"] += b.betrag
    frueher = DatevExport.objects.filter(von__lte=bis, bis__gte=von).select_related("benutzer")
    return render(request, "kern/datev.html", {
        "von": von, "bis": bis, "teile": teile, "fehler": fehler, "hinweise": hinweise, "liste": liste[:300],
        "anzahl": len(liste), "gruppen": dict(gruppen), "frueher": frueher, "firma": firma, "konten": dv.konten(firma),
        "exporte": DatevExport.objects.select_related("benutzer")[:15],
    })


@rolle(THEKE, LAGER, BUERO)
def suche_view(request):
    """Schnellsuche; mit ?ki=1 legt die KI die Anfrage zuerst in Fachbegriffe aus."""
    from . import ki
    from .suche import ki_auslegen, suche

    q = request.GET.get("q", "").strip()
    marke = request.GET.get("marke")
    if q and hat_rolle(request.user, THEKE, BUERO, STEUERBERATER):
        # Gescannter Beleg-QR (genaue Belegnummer) öffnet den Beleg direkt
        treffer = list(Beleg.objects.filter(nummer__iexact=q.replace(" ", "")).exclude(nummer="")[:2])
        if len(treffer) == 1:
            return redirect("belege:detail", pk=treffer[0].pk)
    verstanden, bloecke = None, []
    if q and request.GET.get("ki") == "1":
        if not ki.verfuegbar():
            messages.warning(request, "Die KI ist nicht eingerichtet – es wurde normal gesucht.")
        else:
            try:
                verstanden, begriffe = ki_auslegen(q, request.user)
            except ki.KiFehler as e:
                messages.warning(request, f"KI-Suche nicht möglich ({e}) – es wurde normal gesucht.")
            else:
                bloecke = [suche(b, request.user) for b in begriffe[:4]]
    if not bloecke:
        bloecke = [suche(q, request.user, marke)] if q else []
    return render(request, "kern/suche.html", {
        "q": q, "bloecke": bloecke, "verstanden": verstanden, "ki_bereit": ki.verfuegbar(),
        "mindestmarge": Firma.laden().mindestmarge_prozent,
        "ki_aktiv": request.GET.get("ki") == "1",
    })


@rolle(THEKE, LAGER, BUERO)
def datei(request, pfad):
    """Liefert Bilder aus dem Ablageordner – nur Artikel- und Flyerbilder, nie Rechnungsoriginale."""
    import posixpath

    from django.http import Http404
    from django.views.static import serve

    # Erst normalisieren, dann prüfen – sonst käme "artikelbilder/../eingangsrechnungen/…" durch
    sauber = posixpath.normpath(pfad.replace("\\", "/")).lstrip("/")
    if ".." in sauber.split("/") or not sauber.startswith(("artikelbilder/", "flyer/")):
        raise Http404
    from plattform.mandant import medien_ordner

    return serve(request, sauber, document_root=str(medien_ordner()))


@login_required
def kundenansicht_umschalten(request):
    """Auge in der Kopfleiste: Kundenansicht je Benutzer ein/aus (bleibt gespeichert)."""
    from django.utils.http import url_has_allowed_host_and_scheme

    from .models import Benutzereinstellung

    if request.method != "POST":
        return redirect("start")
    e = Benutzereinstellung.fuer(request.user)
    e.kundenansicht = not e.kundenansicht
    e.save(update_fields=["kundenansicht"])
    weiter = request.POST.get("weiter") or "/"
    if not url_has_allowed_host_and_scheme(weiter, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        weiter = "/"
    return redirect(weiter)


class FotoSucheForm(forms.Form):
    foto = forms.FileField(
        label="Foto vom Teil, Etikett oder Karton", required=False,
        widget=forms.ClearableFileInput(attrs={"accept": "image/*", "capture": "environment", "id": "foto"}),
    )
    beschreibung = forms.CharField(
        label="Was weißt du dazu? (optional)", required=False, max_length=500,
        widget=forms.TextInput(attrs={"placeholder": "z. B. Golf 7 1.6 TDI, vorne links – oder: das runde Ding hinter dem Rad"}),
    )


@rolle(THEKE, LAGER, BUERO, WERKSTATT)
def fotosuche(request):
    """📸 Teil per Foto finden: KI liest Nummern + erklärt das Teil, Suche im Lager und bei allen Großhändlern."""
    from . import fotosuche as fs
    from . import ki

    form = FotoSucheForm(request.POST or None, request.FILES or None)
    erkannt = ergebnis = recherche = None
    aktion = request.POST.get("aktion", "erkennen")
    if request.method == "POST" and aktion == "nachrecherche":
        # Recherche zu einem schon erkannten Teil – das Foto muss nicht noch einmal hochgeladen werden
        try:
            erkannt = fs.TeilFoto.model_validate_json(request.POST.get("erkannt", "") or "{}")
        except ValueError:
            messages.error(request, "Die erkannten Daten fehlen – bitte das Foto noch einmal aufnehmen.")
            return redirect("fotosuche")
        beschreibung = request.POST.get("beschreibung_alt", "")[:500]
        try:
            recherche = fs.recherchieren(erkannt, beschreibung, request.user)
        except ki.KiFehler as e:
            messages.error(request, f"Internet-Recherche nicht möglich: {e}")
        ergebnis = fs.suchen(erkannt, beschreibung, recherche)
        form = FotoSucheForm(initial={"beschreibung": beschreibung})
    elif request.method == "POST" and form.is_valid():
        foto = form.cleaned_data["foto"]
        beschreibung = form.cleaned_data["beschreibung"]
        if not ki.verfuegbar():
            messages.warning(request, "Die KI ist nicht eingerichtet – Fotos können nicht gelesen werden. "
                                      "Bitte Nummer oder Begriff in die Suche eingeben.")
            return redirect(f"/suche/?q={beschreibung}" if beschreibung and not foto else "fotosuche")
        try:
            erkannt = fs.erkennen(foto.name if foto else "", foto.read() if foto else b"", beschreibung, request.user)
        except ki.KiFehler as e:
            messages.error(request, str(e))
        else:
            if not erkannt.ist_kfz_teil and not erkannt.nummern:
                messages.warning(request, "Auf dem Foto wurde kein Kfz-Teil erkannt. Bitte Etikett oder Teil näher "
                                          "und scharf fotografieren.")
            elif aktion == "recherche":
                try:
                    recherche = fs.recherchieren(erkannt, beschreibung, request.user)
                except ki.KiFehler as e:
                    messages.error(request, f"Internet-Recherche nicht möglich: {e}")
            ergebnis = fs.suchen(erkannt, beschreibung, recherche)
    from einkauf import katalog

    return render(request, "kern/fotosuche.html", {
        "form": form, "erkannt": erkannt, "e": ergebnis, "ki_bereit": ki.verfuegbar(), "recherche": recherche,
        "erkannt_json": erkannt.model_dump_json() if erkannt else "",
        "beschreibung": (request.POST.get("beschreibung") or request.POST.get("beschreibung_alt") or "")[:500],
        "katalog": katalog.verfuegbar(),
        "darf_merken": hat_rolle(request.user, LAGER, BUERO),
    })


@rolle(BUERO)
def dienste_view(request):
    from . import dienste
    from .models import Laufprotokoll

    if request.method == "POST":
        ok, meldung = dienste.ausfuehren(request.POST.get("dienst", ""), request.user)
        (messages.success if ok else messages.error)(request, meldung[:500])
        return redirect(f"{request.path}?dienst={request.POST.get('dienst', '')}")
    gewaehlt = dienste.finde(request.GET.get("dienst", ""))
    laeufe = Laufprotokoll.objects.filter(dienst=gewaehlt["schluessel"])[:50] if gewaehlt else None
    return render(request, "kern/dienste.html", {"zeilen": dienste.uebersicht(), "gewaehlt": gewaehlt, "laeufe": laeufe})


@rolle(THEKE, LAGER, BUERO)
def preispruefer(request):
    """Kunden-Scanterminal: Code scannen -> Bezeichnung, Bild, Endpreis (Laufkunde), verfügbar ja/nein. Keine internen Zahlen."""

    from artikel.models import finde_per_code
    from artikel.preise import preis_fuer

    code = request.GET.get("code", "").strip()
    artikel = finde_per_code(code) if code else None
    preis = None
    if artikel:
        p = preis_fuer(artikel)
        preis = kalkulation.brutto(p.effektiv, artikel.steuersatz)  # kaufmännisch wie an der Kasse
    return render(request, "kern/preispruefer.html", {
        "code": code, "artikel": artikel, "preis": preis,
        "verfuegbar": artikel.bestand > 0 if artikel else False,
    })


@rolle(CHEF)
def demo_view(request):
    """Übersicht der Demo-Daten mit Lösch-Knopf (Anlegen nur per Befehl, weil es dauert)."""
    from . import demodaten

    if request.method == "POST" and request.POST.get("aktion") == "loeschen":
        erg = demodaten.loeschen(benutzer=request.user)
        behalten = erg.pop("behalten", {})
        messages.success(request, f"Demo-Daten gelöscht ({sum(erg.values())} Datensätze).")
        if behalten:
            messages.info(request, "In echten Belegen verwendet und daher nur deaktiviert: "
                          + ", ".join(f"{k} {v}" for k, v in behalten.items()))
        return redirect("demo")
    return render(request, "kern/demo.html", {"anzahl": demodaten.zaehlen()})
