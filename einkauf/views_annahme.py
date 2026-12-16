"""Seiten für den Wareneingang nach der Zwei-Knopf-Methode und die automatische Nachbestellung."""
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.contrib import messages
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from artikel.models import Artikel
from artikel.views import suche_artikel
from kern.models import Firma
from kern.rollen import BUERO, LAGER, THEKE, rolle

from . import annahme as logik
from . import codes
from .models import Annahme, AnnahmeZeile, AutoBestellung, Lieferant

ROLLEN = (LAGER, THEKE, BUERO)
FOTO_ENDUNGEN = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".pdf")


def _menge(text, standard="1"):
    try:
        m = Decimal((text or standard).replace(",", "."))
    except InvalidOperation:
        return Decimal(standard)
    return m if m > 0 else Decimal(standard)


def _datum(text):
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


@rolle(*ROLLEN)
def liste(request):
    """Schritt 1: Lieferschein erfassen (Foto mit KI oder von Hand)."""
    if request.method == "POST":
        foto = request.FILES.get("foto")
        if foto and (not foto.name.lower().endswith(FOTO_ENDUNGEN) or foto.size > 20 * 1024 * 1024):
            messages.error(request, "Bitte ein Foto (JPG/PNG/HEIC) oder PDF bis 20 MB wählen.")
            return redirect("einkauf:annahmen")
        a = Annahme.objects.create(
            lieferant=Lieferant.objects.filter(pk=request.POST.get("lieferant") or 0).first(),
            lieferschein_nr=request.POST.get("lieferschein_nr", "").strip()[:60],
            lieferschein_datum=_datum(request.POST.get("lieferschein_datum")), benutzer=request.user)
        if foto:
            a.foto.save(foto.name[-80:], foto, save=True)
            if request.POST.get("ki") == "1":
                from kern import ki

                from .lieferschein import LieferscheinFehler

                try:
                    daten = logik.foto_auslesen(a, request.user)
                except (ki.KiFehler, LieferscheinFehler) as e:
                    messages.warning(request, f"Foto gespeichert, aber nicht ausgelesen: {e} – bitte von Hand ergänzen.")
                else:
                    messages.success(request, f"KI hat {len(daten['zeilen'])} Position(en) gelesen"
                                              + (f", Lieferant {a.lieferant}" if a.lieferant_id else
                                                 f" – Lieferant „{daten.get('lieferant_name', '')}“ nicht im Register, bitte wählen")
                                              + ". Bitte prüfen.")
        return redirect("einkauf:annahme", pk=a.pk)
    return render(request, "einkauf/annahme_liste.html", {
        "offen": Annahme.objects.filter(status=Annahme.OFFEN).select_related("lieferant", "benutzer"),
        "fertig": Annahme.objects.filter(status=Annahme.ABGESCHLOSSEN).select_related("lieferant")[:15],
        "lieferanten": Lieferant.objects.filter(aktiv=True), "heute": date.today(),
    })


def _zurueck(a, **params):
    url = reverse("einkauf:annahme", args=[a.pk])
    return redirect(url + ("?" + urlencode(params) if params else "") + "#scan")


@rolle(*ROLLEN)
def arbeiten(request, pk):
    """Schritt 2 + 3: scannen/eintippen (Knopf 1), Ziel bestätigen (Knopf 2)."""
    a = get_object_or_404(Annahme.objects.select_related("lieferant"), pk=pk)
    if request.method == "POST":
        if a.status != Annahme.OFFEN:
            messages.error(request, "Dieser Wareneingang ist abgeschlossen.")
            return redirect("einkauf:annahme", pk=a.pk)
        aktion = request.POST.get("aktion", "")
        try:
            return _aktion(request, a, aktion)
        except logik.AnnahmeFehler as e:
            messages.error(request, str(e))
            return _zurueck(a)
    code = request.GET.get("code", "").strip()
    kontext = {"a": a, "offen": logik.offen(a), "code": code, "menge": request.GET.get("menge", "1"),
               "bestaetigt": a.zeilen.filter(bestaetigt=True).select_related(
                   "artikel", "kundenbeleg__kunde", "werkstattauftrag__fahrzeug", "lagerplatz").order_by("-pk"),
               "lieferanten": Lieferant.objects.filter(aktiv=True), "ziele": AnnahmeZeile.ZIELE,
               "tasten": logik.ZIEL_TASTE, "auto": Firma.laden().wareneingang_auto_bestaetigen}
    for z in kontext["offen"]:
        z.ziel_text = logik.ziel_text(z)
    for z in kontext["bestaetigt"]:
        z.ziel_text = logik.ziel_text(z)
    if kontext["offen"]:
        art = kontext["offen"][0].artikel
        kontext["bestellt"] = logik.bestellt_beim_lieferanten(a, art)
        kontext["auf_ls"] = sum((Decimal(s["menge"]) for s in a.soll or [] if s.get("artikel") == art.pk), Decimal("0"))
    if request.GET.get("mehrere") and code:
        kontext["treffer"] = codes.finde(code)
    if request.GET.get("unbekannt") and code:
        such = request.GET.get("such", "").strip()
        kontext["unbekannt"] = True
        kontext["such"] = such
        kontext["such_treffer"] = list(suche_artikel(such, Artikel.objects.filter(aktiv=True))[:15]) if such else []
    waehle = request.GET.get("waehle")
    if waehle in (AnnahmeZeile.KUNDE, AnnahmeZeile.WERKSTATT) and kontext["offen"]:
        q = request.GET.get("q", "").strip()
        kontext["waehle"], kontext["q"] = waehle, q
        if waehle == AnnahmeZeile.KUNDE:
            bedarf = [b["beleg"] for b in logik.bedarfe(kontext["offen"][0].artikel, ausser=kontext["offen"])
                      if b["ziel"] == AnnahmeZeile.KUNDE]
            kontext["auswahl_kunde"] = bedarf + [b for b in logik.offene_kundenbestellungen(q) if b not in bedarf]
        else:
            bedarf = [b["auftrag"] for b in logik.bedarfe(kontext["offen"][0].artikel, ausser=kontext["offen"])
                      if b["ziel"] == AnnahmeZeile.WERKSTATT]
            kontext["auswahl_werkstatt"] = bedarf + [w for w in logik.offene_werkstattauftraege(q) if w not in bedarf]
    return render(request, "einkauf/annahme.html", kontext)


def _aktion(request, a, aktion):
    p = request.POST
    if aktion == "kopf":
        a.lieferant = Lieferant.objects.filter(pk=p.get("lieferant") or 0).first()
        a.lieferschein_nr = p.get("lieferschein_nr", "").strip()[:60]
        a.lieferschein_datum = _datum(p.get("lieferschein_datum"))
        a.save(update_fields=["lieferant", "lieferschein_nr", "lieferschein_datum"])
        messages.success(request, "Lieferschein-Angaben gespeichert.")
        return _zurueck(a)
    if aktion == "erfassen":
        code, menge = p.get("code", "").strip(), _menge(p.get("menge"))
        if not code:  # leeres Feld + Enter = Knopf 2 (Vorschlag bestätigen)
            if logik.offen(a):
                logik.bestaetigen(a)
            return _zurueck(a)
        if p.get("artikel"):
            artikel = get_object_or_404(Artikel, pk=p.get("artikel"), aktiv=True)
        else:
            treffer = codes.finde(code)
            if not treffer:
                messages.warning(request, f"„{code}“ ist unbekannt – bitte den Artikel suchen und zuordnen.")
                return _zurueck(a, code=code, menge=menge, unbekannt=1)
            if len(treffer) > 1:
                return _zurueck(a, code=code, menge=menge, mehrere=1)
            artikel = treffer[0]
        logik.erfassen(a, artikel, menge, eingabe=code)
        return _zurueck(a)
    if aktion == "zuordnen":  # unbekannten Code einem Artikel zuordnen und merken
        artikel = get_object_or_404(Artikel, pk=p.get("artikel"), aktiv=True)
        code = p.get("code", "").strip()
        codes.merken(code, artikel)
        logik.erfassen(a, artikel, _menge(p.get("menge")), eingabe=code)
        messages.success(request, f"„{code}“ ist jetzt {artikel.artikelnummer} zugeordnet – wird künftig sofort erkannt.")
        return _zurueck(a)
    if aktion == "bestaetigen":
        logik.bestaetigen(a)
        return _zurueck(a)
    if aktion == "ziel":
        ziel = p.get("ziel")
        from belege.models import Beleg
        from werkstatt.models import Auftrag

        beleg = Beleg.objects.filter(pk=p.get("beleg") or 0, typ=Beleg.AUFTRAG).first()
        auftrag = Auftrag.objects.filter(pk=p.get("auftrag") or 0).first()
        if ziel == AnnahmeZeile.KUNDE and beleg is None:
            return _zurueck(a, waehle=ziel)
        if ziel == AnnahmeZeile.WERKSTATT and auftrag is None:
            return _zurueck(a, waehle=ziel)
        logik.bestaetigen(a, ziel=ziel, beleg=beleg, auftrag=auftrag)
        return _zurueck(a)
    if aktion == "loeschen":
        zeile = get_object_or_404(AnnahmeZeile, pk=p.get("zeile"), annahme=a)
        logik.verwerfen(a, zeile)
        messages.info(request, "Zeile entfernt.")
        return _zurueck(a)
    if aktion == "verwerfen":
        if a.zeilen.exists():
            messages.error(request, "Bitte erst die erfassten Zeilen entfernen.")
            return _zurueck(a)
        a.delete()
        messages.info(request, "Wareneingang verworfen.")
        return redirect("einkauf:annahmen")
    return _zurueck(a)


@rolle(*ROLLEN)
def foto(request, pk):
    a = get_object_or_404(Annahme, pk=pk)
    if not a.foto:
        raise Http404
    return FileResponse(a.foto.open("rb"))


@rolle(*ROLLEN)
def abschluss(request, pk):
    a = get_object_or_404(Annahme.objects.select_related("lieferant"), pk=pk)
    if request.method == "POST" and a.status == Annahme.OFFEN:
        from .logik import EinkaufFehler

        try:
            erg = logik.abschliessen(a, request.user)
        except (logik.AnnahmeFehler, EinkaufFehler) as e:
            messages.error(request, str(e))
            return redirect("einkauf:annahme_abschluss", pk=a.pk)

        messages.success(request, f"Wareneingang abgeschlossen: {erg['zeilen']} Zeile(n) gebucht"
                                  + (f", {erg['kunden']} Kunde(n) benachrichtigt" if erg["kunden"] else "")
                                  + (f", {erg['ohne_bestellung']} ohne Bestellung" if erg["ohne_bestellung"] else "") + ".")
        return redirect("einkauf:annahme_abschluss", pk=a.pk)
    zeilen = list(a.zeilen.select_related("artikel", "kundenbeleg__kunde", "werkstattauftrag__fahrzeug", "lagerplatz"))
    for z in zeilen:
        z.ziel_text = logik.ziel_text(z)
    abgleich = logik.abgleich(a)
    return render(request, "einkauf/annahme_abschluss.html", {
        "a": a, "zeilen": zeilen, "abgleich": abgleich, "abweichungen": [x for x in abgleich if x["status"] != "ok"]})


@rolle(*ROLLEN)
def etiketten(request, pk):
    a = get_object_or_404(Annahme, pk=pk)
    zeilen = a.zeilen.select_related("artikel", "kundenbeleg__kunde", "werkstattauftrag__fahrzeug", "lagerplatz")
    if request.GET.get("zeile"):
        zeilen = zeilen.filter(pk=request.GET["zeile"])
    zeilen = list(zeilen)
    for z in zeilen:
        z.ziel_text = logik.ziel_text(z)
    return render(request, "einkauf/annahme_etiketten.html", {"a": a, "zeilen": zeilen})


@rolle(LAGER, BUERO)
def automatik(request):
    """Automatische Nachbestellung bei Bestand 0: Protokoll und Liste „Lieferant fehlt“."""
    if request.method == "POST":
        eintrag = get_object_or_404(AutoBestellung, pk=request.POST.get("eintrag"))
        if request.POST.get("aktion") == "erledigt":
            eintrag.status = AutoBestellung.ERLEDIGT
            eintrag.save(update_fields=["status"])
            messages.info(request, "Als erledigt markiert.")
        elif request.POST.get("aktion") == "nochmal":
            from .automatik import ausloesen

            neu = ausloesen(eintrag.artikel, anlass="erneut ausgelöst", benutzer=request.user)
            if neu is None:
                messages.info(request, "Nichts zu bestellen – Bestand ist wieder da oder schon genug bestellt.")
                eintrag.status = AutoBestellung.ERLEDIGT
                eintrag.save(update_fields=["status"])
            elif neu.status == AutoBestellung.LIEFERANT_FEHLT:
                messages.warning(request, "Immer noch kein Lieferant – bitte beim Artikel einen Hauptlieferanten eintragen.")
            else:
                messages.success(request, neu.meldung)
        return redirect("einkauf:automatik")
    return render(request, "einkauf/automatik.html", {
        "fehlt": AutoBestellung.objects.filter(status=AutoBestellung.LIEFERANT_FEHLT).select_related("artikel"),
        "letzte": AutoBestellung.objects.exclude(status=AutoBestellung.LIEFERANT_FEHLT)
        .select_related("artikel", "bestellposition__bestellung__lieferant")[:100],
        "modus": Firma.laden().get_auto_bestellung_display(),
    })
