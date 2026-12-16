from decimal import Decimal, InvalidOperation

import segno
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from artikel.models import Artikel
from artikel.views import suche_artikel
from belege import logik as beleg_logik
from belege.models import Beleg, BelegGesperrt, Position
from kern.models import Firma
from kern.rollen import BUERO, CHEF, STEUERBERATER, THEKE, rolle

from . import dsfinvk, logik
from .forms import GeldtransitForm, KasseForm, ZaehlForm
from .models import Kasse, Kassenvorgang, Tagesabschluss, TseVorgang  # noqa: F401


def _menge(text, standard="1"):
    try:
        m = Decimal((text or standard).replace(",", "."))
    except InvalidOperation:
        return None
    return m if m > 0 else None


@rolle(THEKE, BUERO)
def kasse(request):
    k = logik.kasse_fuer(request)
    bon = logik.offener_bon(k)
    suche = request.GET.get("suche", "").strip()
    treffer = suche_artikel(suche, Artikel.objects.filter(aktiv=True))[:15] if suche else None
    letzter = (Kassenvorgang.objects.filter(kasse=k, beleg__status=Beleg.ABGESCHLOSSEN)
               .select_related("beleg", "tse").order_by("-beleg__abgeschlossen_am").first())
    return render(request, "kasse/kasse.html", {
        "k": k, "bon": bon, "summen": (summen := bon.berechne_summen() if bon else None),
        "bar_regel": logik.bar_regel(summen["brutto"]) if summen else None,
        "positionen": bon.positionen.all() if bon else [], "suche": suche, "treffer": treffer,
        "letzter": letzter, "kassen": Kasse.objects.filter(aktiv=True),
    })


@require_POST
@rolle(THEKE, BUERO)
def kasse_waehlen(request):
    k = Kasse.objects.filter(pk=request.POST.get("kasse"), aktiv=True).first()
    if k:
        request.session["kasse_id"] = k.pk
    return redirect("kasse:kasse")


@require_POST
@rolle(THEKE, BUERO)
def scannen(request):
    k = logik.kasse_fuer(request)
    menge = _menge(request.POST.get("menge"))
    if menge is None:
        messages.error(request, "Ungültige Menge.")
        return redirect("kasse:kasse")
    artikel = None
    from . import gutscheine

    code = gutscheine.normalisieren(request.POST.get("suche", ""))
    if code and not request.POST.get("artikel"):  # Gutschein-QR gescannt -> einlösen
        bon = logik.offener_bon(k)
        if bon is None:
            messages.error(request, "Erst die Ware scannen, dann den Gutschein einlösen.")
        else:
            _gutschein_einloesen(request, bon, code)
        return redirect("kasse:kasse")
    if request.POST.get("artikel"):
        artikel = Artikel.objects.filter(pk=request.POST["artikel"], aktiv=True).first()
    else:
        eingabe = request.POST.get("suche", "").strip()
        if not eingabe:
            return redirect("kasse:kasse")
        artikel = Artikel.objects.filter(aktiv=True).filter(
            Q(artikelnummer__iexact=eingabe) | Q(ean=eingabe) | Q(herstellernummer__iexact=eingabe)
        ).first()
        if artikel is None:
            treffer = suche_artikel(eingabe, Artikel.objects.filter(aktiv=True))
            if treffer.count() != 1:
                from urllib.parse import urlencode
                return redirect(f"/kasse/?{urlencode({'suche': eingabe})}")
            artikel = treffer.first()
    if artikel is None:
        messages.error(request, "Artikel nicht gefunden.")
        return redirect("kasse:kasse")
    bon = logik.offener_bon(k) or logik.neuer_bon(k, request.user)
    logik.artikel_scannen(bon, artikel, menge)
    if artikel.bestand < 0:
        messages.warning(request, f"Hinweis: {artikel.artikelnummer} hat laut System keinen Bestand.")
    return redirect("kasse:kasse")


def _gutschein_einloesen(request, bon, code):
    from . import gutscheine

    try:
        p = gutscheine.einloesen(bon, code)
    except gutscheine.GutscheinFehler as e:
        messages.error(request, str(e))
        return
    messages.success(request, f"Gutschein {p.artikelnummer}: {-p.einzelpreis_netto:.2f} € angerechnet.".replace(".", ","))


@require_POST
@rolle(THEKE, BUERO)
def gutschein_einloesen(request):
    bon = logik.offener_bon(logik.kasse_fuer(request))
    if bon is None:
        messages.error(request, "Erst die Ware scannen, dann den Gutschein einlösen.")
    else:
        _gutschein_einloesen(request, bon, request.POST.get("code", ""))
    return redirect("kasse:kasse")


@require_POST
@rolle(THEKE, BUERO)
def gutschein_verkaufen(request):
    from . import gutscheine

    k = logik.kasse_fuer(request)
    try:
        betrag = Decimal((request.POST.get("betrag") or "").replace(",", "."))
    except InvalidOperation:
        messages.error(request, "Bitte einen Betrag eingeben.")
        return redirect("kasse:kasse")
    bon = logik.offener_bon(k) or logik.neuer_bon(k, request.user)
    try:
        gutscheine.verkaufen(bon, betrag)
    except gutscheine.GutscheinFehler as e:
        messages.error(request, str(e))
    return redirect("kasse:kasse")


@rolle(THEKE, BUERO, STEUERBERATER)
def gutscheine_liste(request):
    from .models import Gutschein

    q = request.GET.get("q", "").strip()
    qs = Gutschein.objects.all()
    if q:
        from . import gutscheine

        qs = qs.filter(Q(code__icontains=gutscheine.normalisieren(q) or q) | Q(notiz__icontains=q))
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    return render(request, "kasse/gutscheine.html", {"seite": seite, "q": q})


@rolle(THEKE, BUERO, STEUERBERATER)
def gutschein(request, pk):
    from .models import Gutschein

    g = get_object_or_404(Gutschein.objects.select_related("verkauf__beleg"), pk=pk)
    if request.method == "POST":
        from kern.rollen import hat_rolle

        if not hat_rolle(request.user, BUERO):
            messages.error(request, "Sperren darf nur das Büro.")
        else:
            g.gesperrt = request.POST.get("aktion") == "sperren"
            g.notiz = request.POST.get("notiz", g.notiz)[:200]
            g.save(update_fields=["gesperrt", "notiz"])
            messages.success(request, f"Gutschein {g.code} {'gesperrt' if g.gesperrt else 'freigegeben'}.")
        return redirect("kasse:gutschein", pk=g.pk)
    return render(request, "kasse/gutschein.html", {"g": g, "buchungen": g.buchungen.select_related("kassenvorgang__beleg", "benutzer")})


@rolle(THEKE, BUERO)
def gutschein_druck(request, pk):
    from .models import Gutschein

    g = get_object_or_404(Gutschein, pk=pk)
    qr = mark_safe(segno.make(g.code, error="m").svg_inline(scale=3, border=1))
    return render(request, "kasse/gutschein_druck.html", {"g": g, "qr": qr, "firma": Firma.laden(),
                                                          "breite": g.verkauf.kasse.bon_breite if g.verkauf else 80})


@require_POST
@rolle(THEKE, BUERO)
def position_menge(request, pk):
    pos = get_object_or_404(Position.objects.filter(Q(ist_pfand=False) | Q(zusatz__in=Position.GUTSCHEIN_ARTEN)),
                            pk=pk, beleg__typ=Beleg.KASSENBON, beleg__status=Beleg.ENTWURF)
    aktion = request.POST.get("aktion")
    if pos.ist_pfand:  # Gutscheinzeile: nur entfernen
        aktion = "weg"
    try:
        if aktion == "weg" or (aktion == "minus" and pos.menge <= 1):
            pos.delete()
            beleg_logik.neu_nummerieren(pos.beleg)
        else:
            pos.menge = pos.menge + 1 if aktion == "plus" else pos.menge - 1
            pos.save()
            beleg_logik.pfand_mitziehen(pos)
    except BelegGesperrt as e:
        messages.error(request, str(e))
    return redirect("kasse:kasse")


@require_POST
@rolle(THEKE, BUERO)
def bezahlen(request):
    k = logik.kasse_fuer(request)
    bon = logik.offener_bon(k)
    if bon is None:
        return redirect("kasse:kasse")
    gegeben = request.POST.get("gegeben", "").replace(",", ".").strip() or None
    try:
        bon = logik.bezahlen(bon, request.POST.get("zahlart", Kassenvorgang.BAR), gegeben, request.user,
                             ausweis_erfasst=request.POST.get("ausweis_erfasst") == "1",
                             ausweis_notiz=request.POST.get("ausweis_notiz", ""))
    except (logik.KassenFehler, InvalidOperation, beleg_logik.BelegFehler) as e:
        messages.error(request, str(e) or "Ungültiger Betrag.")
        return redirect("kasse:kasse")
    kv = bon.kassenvorgang
    if kv.tse.status == TseVorgang.AUSFALL:
        messages.warning(request, "TSE nicht erreichbar – Bon wurde im Notfallbetrieb erstellt und als TSE-Ausfall vermerkt.")
    if kv.zahlart == Kassenvorgang.BAR and kv.rueckgeld:
        messages.success(request, f"Rückgeld: {kv.rueckgeld:.2f} €".replace(".", ","))
    return redirect(f"/kasse/bon/{bon.pk}/?drucken=1")


@require_POST
@rolle(THEKE, BUERO)
def abbrechen(request):
    k = logik.kasse_fuer(request)
    bon = logik.offener_bon(k)
    if bon:
        logik.abbrechen(bon)
        messages.info(request, "Bon abgebrochen. Der Abbruch ist in der TSE protokolliert.")
    return redirect("kasse:kasse")


@rolle(THEKE, BUERO, STEUERBERATER)
def bon(request, pk):
    b = get_object_or_404(Beleg.objects.select_related("kassenvorgang__tse", "kassenvorgang__kasse", "vorgaenger"),
                          pk=pk, typ=Beleg.KASSENBON, status=Beleg.ABGESCHLOSSEN)
    kv = b.kassenvorgang
    qr = ""
    if kv.tse and kv.tse.qr_daten:
        qr = mark_safe(segno.make(kv.tse.qr_daten, error="m").svg_inline(scale=2, border=1))
    return render(request, "kasse/bon.html", {
        "b": b, "kv": kv, "t": kv.tse, "summen": b.berechne_summen(), "firma": Firma.laden(), "qr": qr,
        "hat_gutschein": b.positionen.filter(zusatz__in=Position.GUTSCHEIN_ARTEN).exists(),
        "drucken": request.GET.get("drucken") == "1",
    })


@rolle(THEKE, BUERO, STEUERBERATER)
def bons(request):
    k = logik.kasse_fuer(request)
    qs = Kassenvorgang.objects.filter(kasse=k, beleg__status=Beleg.ABGESCHLOSSEN).select_related(
        "beleg", "tse", "kassierer", "storno_von__beleg").order_by("-beleg__abgeschlossen_am")
    if request.GET.get("offen") == "1":
        qs = qs.filter(abschluss__isnull=True)
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    stornierte = set(Kassenvorgang.objects.filter(storno_von__isnull=False).values_list("storno_von_id", flat=True))
    return render(request, "kasse/bons.html", {"k": k, "seite": seite, "stornierte": stornierte})


@require_POST
@rolle(BUERO)
def storno(request, pk):
    kv = get_object_or_404(Kassenvorgang, pk=pk)
    try:
        s = logik.stornieren(kv, request.user)
    except logik.KassenFehler as e:
        messages.error(request, str(e))
        return redirect("kasse:bons")
    messages.success(request, f"Storno-Bon {s.nummer} erstellt. Ware ist zurückgebucht.")
    return redirect(f"/kasse/bon/{s.pk}/?drucken=1")


@rolle(THEKE, BUERO)
def geld(request):
    k = logik.kasse_fuer(request)
    form = GeldtransitForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            b = logik.geldtransit(k, d["art"], d["betrag"], d["grund"], request.user)
        except logik.KassenFehler as e:
            messages.error(request, str(e))
        else:
            messages.success(request, f"{b.get_art_display()} über {b.betrag} € gebucht.")
            return redirect("kasse:kassenbuch")
    return render(request, "formular.html", {
        "form": form, "titel": f"Einlage / Entnahme – {k}", "knopf": "Buchen", "zurueck": "/kasse/buch/",
        "untertitel": "Geldbewegungen ohne Verkauf, z. B. Wechselgeld einlegen oder Geld zur Bank bringen. Wird TSE-signiert.",
    })


@rolle(THEKE, BUERO, STEUERBERATER)
def kassenbuch(request):
    k = logik.kasse_fuer(request)
    return render(request, "kasse/kassenbuch.html", {
        "k": k, "z": logik.offene_zahlen(k), "abschluesse": k.abschluesse.all()[:30],
    })


@rolle(BUERO)
def abschluss(request):
    k = logik.kasse_fuer(request)
    form = ZaehlForm(request.POST or None)
    z = logik.offene_zahlen(k)
    if request.method == "POST" and form.is_valid():
        protokoll, summe = form.protokoll_und_summe()
        try:
            a = logik.tagesabschluss(k, summe, protokoll, form.cleaned_data["bemerkung"], request.user)
        except logik.KassenFehler as e:
            messages.error(request, str(e))
        else:
            if a.differenz:
                messages.warning(request, f"Kassendifferenz: {a.differenz} €. Bitte Grund dokumentieren.")
            messages.success(request, f"Tagesabschluss Z-{a.nummer} erstellt.")
            return redirect(f"/kasse/abschluss/{a.pk}/?drucken=1")
    return render(request, "kasse/abschluss.html", {"k": k, "z": z, "form": form})


@rolle(THEKE, BUERO, STEUERBERATER)
def zbon(request, pk):
    a = get_object_or_404(Tagesabschluss.objects.select_related("kasse", "benutzer"), pk=pk)
    return render(request, "kasse/zbon.html", {"a": a, "firma": Firma.laden(), "drucken": request.GET.get("drucken") == "1"})


@rolle(BUERO, STEUERBERATER)
def export(request, pk):
    a = get_object_or_404(Tagesabschluss, pk=pk)
    daten = dsfinvk.export_zip([a])
    antwort = HttpResponse(daten, content_type="application/zip")
    antwort["Content-Disposition"] = f'attachment; filename="dsfinvk_{a.kasse.seriennummer}_Z{a.nummer}.zip"'
    return antwort


@rolle(BUERO, STEUERBERATER)
def export_zeitraum(request):
    k = logik.kasse_fuer(request)
    von, bis = request.GET.get("von"), request.GET.get("bis")
    qs = k.abschluesse.all()
    if von:
        qs = qs.filter(ende__date__gte=von)
    if bis:
        qs = qs.filter(ende__date__lte=bis)
    abschluesse = list(qs.order_by("nummer"))
    if not abschluesse:
        messages.error(request, "Im gewählten Zeitraum gibt es keine Tagesabschlüsse.")
        return redirect("kasse:kassenbuch")
    antwort = HttpResponse(dsfinvk.export_zip(abschluesse), content_type="application/zip")
    antwort["Content-Disposition"] = f'attachment; filename="dsfinvk_{k.seriennummer}_{von or "anfang"}_{bis or "heute"}.zip"'
    return antwort


@rolle(CHEF)
def einstellungen(request, pk=None):
    k = get_object_or_404(Kasse, pk=pk) if pk else None
    form = KasseForm(request.POST or None, instance=k)
    if request.method == "POST" and form.is_valid():
        k = form.save()
        messages.success(request, f"{k} gespeichert.")
        return redirect("kasse:elster")
    return render(request, "formular.html", {
        "form": form, "titel": f"{k} einrichten" if k else "Neue Kasse", "zurueck": "/kasse/elster/",
        "hinweis": "fiskaly-Zugangsdaten (API-Key und Secret) werden NICHT hier gespeichert, sondern als "
                   "Umgebungsvariablen AUTIVO_FISKALY_API_KEY und AUTIVO_FISKALY_API_SECRET gesetzt.\n"
                   "Die Simulation erzeugt keine gültigen Signaturen und ist nur zum Testen gedacht.",
    })


@rolle(BUERO)
def elster(request):
    return render(request, "kasse/elster.html", {"kassen": Kasse.objects.all(), "firma": Firma.laden()})
