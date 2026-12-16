"""Kisten: Übersicht/Anlegen, Etiketten, Packen (Scan), Zuordnen zu Beleg oder Werkstattauftrag, Leergut."""
from decimal import Decimal

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from kern.rollen import BUERO, LAGER, THEKE, WERKSTATT, rolle

from . import logik
from .models import Kiste, Kistenereignis

ROLLEN = (LAGER, THEKE, BUERO, WERKSTATT)


def _zurueck(request, standard):
    ziel = request.POST.get("weiter") or request.GET.get("weiter") or ""
    from django.utils.http import url_has_allowed_host_and_scheme

    return ziel if ziel and url_has_allowed_host_and_scheme(ziel, allowed_hosts={request.get_host()}) else standard


@rolle(*ROLLEN)
def uebersicht(request):
    if request.method == "POST" and request.POST.get("aktion") == "anlegen":
        try:
            n = logik.anlegen(request.POST.get("praefix", "K-").strip()[:8] or "K-", int(request.POST.get("von") or 1),
                              int(request.POST.get("bis") or 0), request.POST.get("farbe", ""),
                              request.POST.get("bereich", "").strip()[:60], request.user)
            messages.success(request, f"{n} Kisten angelegt.")
        except (ValueError, logik.KistenFehler) as e:
            messages.error(request, str(e) if isinstance(e, logik.KistenFehler) else "Bitte Zahlen für von/bis angeben.")
        return redirect("kisten:uebersicht")
    status = request.GET.get("status", "")
    qs = Kiste.objects.filter(aktiv=True).select_related("kunde")
    if status in dict(Kiste.STATUS):
        qs = qs.filter(status=status)
    kisten = list(qs[:500])
    belegt = {b.kiste_id: b for b in logik.Kistenbelegung.objects.filter(kiste__in=kisten, beendet_am__isnull=True)
              .select_related("beleg__kunde", "werkstattauftrag__kunde")}
    for k in kisten:
        k.aktuell = belegt.get(k.pk)
    zaehler = {s: Kiste.objects.filter(aktiv=True, status=s).count() for s, _ in Kiste.STATUS}
    return render(request, "kisten/uebersicht.html", {
        "kisten": kisten, "status": status, "stati": Kiste.STATUS, "zaehler": zaehler, "farben": Kiste.FARBEN[1:],
        "bei_kunden": logik.bei_kunden()})


@rolle(*ROLLEN)
def etiketten(request):
    import segno

    qs = Kiste.objects.filter(aktiv=True)
    if request.GET.get("von"):
        qs = qs.filter(nummer__gte=request.GET["von"])
    if request.GET.get("bis"):
        qs = qs.filter(nummer__lte=request.GET["bis"])
    if request.GET.getlist("k"):
        qs = qs.filter(pk__in=[k for k in request.GET.getlist("k") if k.isdigit()])
    liste = [(k, segno.make(k.nummer, error="m").svg_inline(scale=4, border=1)) for k in qs[:300]]
    return render(request, "kisten/etiketten.html", {"liste": liste})


@rolle(*ROLLEN)
def kiste(request, pk):
    k = get_object_or_404(Kiste, pk=pk)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        if aktion == "frei":
            logik.freigeben(k, request.user)
            messages.success(request, f"Kiste {k} ist wieder frei.")
        elif aktion == "speichern":
            k.farbe = request.POST.get("farbe", "") if request.POST.get("farbe", "") in dict(Kiste.FARBEN) else k.farbe
            k.bereich, k.notiz = request.POST.get("bereich", "")[:60], request.POST.get("notiz", "")[:200]
            k.save(update_fields=["farbe", "bereich", "notiz"])
            messages.success(request, "Gespeichert.")
        elif aktion == "ausmustern":
            if k.status not in (Kiste.FREI, Kiste.ZURUECK):
                messages.error(request, "Nur leere Kisten können ausgemustert werden.")
            else:
                k.aktiv = False
                k.save(update_fields=["aktiv"])
                messages.success(request, f"Kiste {k} ausgemustert.")
                return redirect("kisten:uebersicht")
        return redirect("kisten:kiste", pk=k.pk)
    b = k.belegung
    return render(request, "kisten/kiste.html", {
        "k": k, "belegung": b, "stand": logik.stand(*logik._vorgang(b)) if b else None,
        "inhalt": b.inhalt.filter(menge__gt=0).select_related("artikel") if b else [],
        "ereignisse": k.ereignisse.select_related("benutzer", "kunde", "fahrt")[:50], "farben": Kiste.FARBEN})


@rolle(*ROLLEN)
def packen(request):
    """Kommissionieren: erst Kiste scannen, dann Artikel. Ein Eingabefeld für beides."""
    kiste_pk = request.POST.get("kiste") or request.GET.get("kiste") or ""
    k = Kiste.objects.filter(pk=kiste_pk, aktiv=True).first() if kiste_pk.isdigit() else None
    ok, meldung = None, ""
    if request.method == "POST":
        code = (request.POST.get("code") or "").strip()
        andere = logik.finde(code)
        if request.POST.get("raus", "").isdigit() and k:
            from artikel.models import Artikel

            try:
                logik.auspacken(k, get_object_or_404(Artikel, pk=int(request.POST["raus"])))
                ok, meldung = True, "Einen herausgenommen."
            except logik.KistenFehler as e:
                ok, meldung = False, str(e)
        elif andere is not None:
            k = andere
            b = k.belegung
            ok = b is not None
            meldung = (f"Kiste {k}: {b.vorgang_text} – jetzt Artikel scannen." if b
                       else f"Kiste {k} gehört zu keinem Auftrag. Am Auftrag „📦 Kiste“ wählen oder hier scannen.")
        elif k is None:
            ok, meldung = False, "Bitte zuerst die Kiste scannen."
        elif code:
            try:
                menge = Decimal((request.POST.get("menge") or "1").replace(",", "."))
            except Exception:
                menge = Decimal("1")
            ok, meldung = logik.packen(k, code, request.user, menge if menge > 0 else Decimal("1"))
    b = k.belegung if k else None
    return render(request, "kisten/packen.html", {
        "k": k, "belegung": b, "stand": logik.stand(*logik._vorgang(b)) if b else None, "ok": ok, "meldung": meldung,
        "inhalt": {i.artikel_id: i.menge for i in b.inhalt.all()} if b else {}})


@require_POST
@rolle(*ROLLEN)
def zuordnen(request):
    """Kiste an einen Beleg (Auftrag/LS/RE) oder Werkstattauftrag hängen: gescannt oder die nächste freie."""
    from belege.models import Beleg
    from werkstatt.models import Auftrag

    beleg = auftrag = None
    if (request.POST.get("beleg") or "").isdigit():
        beleg = get_object_or_404(Beleg, pk=int(request.POST["beleg"]))
        standard = f"{reverse('belege:detail', args=[beleg.pk])}?details=1"
    elif (request.POST.get("werkstattauftrag") or "").isdigit():
        auftrag = get_object_or_404(Auftrag, pk=int(request.POST["werkstattauftrag"]))
        standard = reverse("werkstatt:auftrag", args=[auftrag.pk])
    else:
        raise Http404
    try:
        b = logik.zuordnen(beleg, auftrag, request.POST.get("code", "").strip(), request.user,
                           farbe=request.POST.get("farbe", ""))
        messages.success(request, f"Kiste {b.kiste} ({b.nr}. Kiste) zugeordnet.")
        if request.POST.get("packen"):
            return redirect(f"{reverse('kisten:packen')}?kiste={b.kiste.pk}")
    except logik.KistenFehler as e:
        messages.error(request, str(e))
    return redirect(_zurueck(request, standard))


@require_POST
@rolle(*ROLLEN)
def loesen(request, pk):
    """Kiste vom Vorgang lösen (falsch zugeordnet) – sie wird wieder frei."""
    k = get_object_or_404(Kiste, pk=pk)
    logik.freigeben(k, request.user)
    messages.success(request, f"Kiste {k} gelöst und frei.")
    return redirect(_zurueck(request, reverse("kisten:uebersicht")))


def leergut_buchen(request, code, kunde=None):
    """Gemeinsam für Lager und Fahrer-App: leere Kiste zurück. -> (ok, meldung)"""
    k = logik.finde(code)
    if k is None:
        return False, f"Kiste „{code}“ nicht gefunden."
    if k.status in (Kiste.FREI, Kiste.ZURUECK):
        return True, f"Kiste {k} ist schon zurück."
    alt = k.kunde
    logik.freigeben(k, request.user, art=Kistenereignis.ZURUECK, kunde=kunde or alt)
    return True, f"✓ Kiste {k} leer zurück{f' (von {alt.name})' if alt else ''}."


@rolle(*ROLLEN)
def leergut(request):
    ok, meldung = None, ""
    if request.method == "POST":
        ok, meldung = leergut_buchen(request, request.POST.get("code", ""))
    return render(request, "kisten/leergut.html", {"ok": ok, "meldung": meldung, "bei_kunden": logik.bei_kunden(),
                                                   "basis": "base.html"})
