"""Kundenportal für Werkstätten: Teile suchen, bestellen, Belege und offene Posten einsehen."""
from decimal import Decimal, InvalidOperation
from functools import wraps

from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import DecimalField, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from artikel.models import Artikel
from artikel.views import suche_artikel
from belege import logik
from belege.models import Beleg
from einkauf.models import Lieferantenartikel

SICHTBAR = [Beleg.ANGEBOT, Beleg.AUFTRAG, Beleg.LIEFERSCHEIN, Beleg.RECHNUNG, Beleg.GUTSCHRIFT]


def portal(view):
    """Nur für angemeldete Portal-Benutzer; request.portal_kunde setzt die Middleware."""

    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if getattr(request, "portal_kunde", None) is None:
            return redirect("start")  # interne Benutzer haben hier nichts zu suchen
        return view(request, *args, **kwargs)

    return wrapper


def kundenpreis(artikel, kunde):
    from artikel.preise import preis_fuer

    return preis_fuer(artikel, kunde).effektiv


def verfuegbarkeit(artikel):
    """Grobe Angabe ohne genaue Bestände: (Text, CSS-Klasse)."""
    if getattr(artikel, "lagerbestand", artikel.bestand) > 0:
        return "sofort ab Lager", "plus"
    tage = [a.tage for a in Lieferantenartikel.objects.filter(artikel=artikel, lieferant__aktiv=True)
            .select_related("lieferant") if a.verfuegbar is None or a.verfuegbar > 0]
    if tage:
        t = min(tage)
        return ("heute lieferbar" if t == 0 else "morgen lieferbar" if t == 1 else f"lieferbar in {t} Tagen"), "gedimmt"
    return "auf Anfrage", "minus"


def bestellstatus(b):
    if b.ist_entwurf:
        return "Eingegangen – wird bearbeitet", "entwurf"
    folgetypen = set(b.nachfolger.filter(status=Beleg.ABGESCHLOSSEN).values_list("typ", flat=True))
    if Beleg.RECHNUNG in folgetypen:
        return "Berechnet", "abgeschlossen"
    if Beleg.LIEFERSCHEIN in folgetypen:
        return "Geliefert", "abgeschlossen"
    offen = b.bestellpositionen.exclude(bestellung__status="storniert").filter(geliefert__lt=F("menge"))
    if offen.exists():
        return "Bestätigt – Teile werden besorgt", "offen"
    return "Bestätigt", "abgeschlossen"


def _warenkorb(request):
    return request.session.setdefault("warenkorb", {})


def _korb_positionen(request):
    kunde = request.portal_kunde
    korb = _warenkorb(request)
    artikel = {str(a.pk): a for a in Artikel.objects.filter(pk__in=korb.keys(), aktiv=True)}
    positionen, summe = [], Decimal("0")
    for pk, menge in korb.items():
        a = artikel.get(pk)
        if a is None:
            continue
        menge = Decimal(menge)
        preis = kundenpreis(a, kunde)
        zeile = (preis * menge).quantize(Decimal("0.01"))
        pfand = (a.pfand_netto * menge).quantize(Decimal("0.01"))
        positionen.append({"artikel": a, "menge": menge, "preis": preis, "summe": zeile, "pfand": pfand,
                           "verfuegbar": verfuegbarkeit(a)})
        summe += zeile + pfand
    return positionen, summe


@portal
def start(request):
    kunde = request.portal_kunde
    rechnungen = Beleg.objects.filter(kunde=kunde, typ=Beleg.RECHNUNG, status=Beleg.ABGESCHLOSSEN)
    offen = [r for r in rechnungen.order_by("faellig_am") if r.offen > 0]
    bestellungen = Beleg.objects.filter(kunde=kunde, typ=Beleg.AUFTRAG).order_by("-erstellt_am")[:5]
    return render(request, "portal/start.html", {
        "offen": offen, "offen_summe": sum((r.offen for r in offen), Decimal("0")),
        "bestellungen": [(b, *bestellstatus(b)) for b in bestellungen],
        "letzte_rechnungen": rechnungen.order_by("-datum")[:5],
        "korb_anzahl": len(_warenkorb(request)),
    })


@portal
def artikel(request):
    kunde = request.portal_kunde
    q = request.GET.get("q", "").strip()
    treffer = []
    if q:
        qs = (suche_artikel(q, Artikel.objects.filter(aktiv=True))
              .annotate(lagerbestand=Coalesce(Sum("lagerbewegungen__menge"), Value(0), output_field=DecimalField()))
              .order_by("artikelnummer")[:50])
        treffer = [{"a": a, "preis": kundenpreis(a, kunde), "verfuegbar": verfuegbarkeit(a)} for a in qs]
    return render(request, "portal/artikel.html", {"q": q, "treffer": treffer, "korb_anzahl": len(_warenkorb(request))})


@portal
def warenkorb(request):
    kunde = request.portal_kunde
    korb = _warenkorb(request)
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        pk = request.POST.get("artikel", "")
        try:
            menge = Decimal((request.POST.get("menge") or "1").replace(",", "."))
        except InvalidOperation:
            menge = Decimal("0")
        if aktion == "hinzu" and Artikel.objects.filter(pk=pk or 0, aktiv=True).exists() and 0 < menge <= 999:
            korb[pk] = str(Decimal(korb.get(pk, "0")) + menge)
            messages.success(request, "In den Warenkorb gelegt.")
            request.session.modified = True
            return redirect(request.POST.get("zurueck") if str(request.POST.get("zurueck", "")).startswith("/portal/") else "portal:warenkorb")
        if aktion == "menge" and pk in korb:
            if 0 < menge <= 999:
                korb[pk] = str(menge)
            else:
                korb.pop(pk)
            request.session.modified = True
        if aktion == "entfernen":
            korb.pop(pk, None)
            request.session.modified = True
        if aktion == "absenden":
            return _absenden(request, kunde)
        return redirect("portal:warenkorb")
    positionen, summe = _korb_positionen(request)
    return render(request, "portal/warenkorb.html", {
        "positionen": positionen, "summe": summe, "korb_anzahl": len(korb),
        "fahrzeuge": kunde.fahrzeuge.all(),
    })


def _absenden(request, kunde):
    positionen, _ = _korb_positionen(request)
    if not positionen:
        messages.error(request, "Der Warenkorb ist leer.")
        return redirect("portal:warenkorb")
    teile = [f"Webbestellung von {request.user.get_full_name() or request.user.username}"]
    for feld, name in [("fahrzeug", "Fahrzeug"), ("referenz", "Ihre Referenz"), ("hinweis", "Hinweis")]:
        wert = request.POST.get(feld, "").strip()[:300]
        if wert:
            teile.append(f"{name}: {wert}")
    with transaction.atomic():
        auftrag = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=kunde, quelle=Beleg.PORTAL, bemerkung="\n".join(teile))
        for p in positionen:
            logik.artikel_hinzufuegen(auftrag, p["artikel"], p["menge"])  # Kundenrabatt wird automatisch gesetzt
    request.user.portalzugang.letzte_bestellung = timezone.now()
    request.user.portalzugang.save(update_fields=["letzte_bestellung"])
    request.session["warenkorb"] = {}
    messages.success(request, "Vielen Dank! Ihre Bestellung ist eingegangen. Wir bestätigen sie in Kürze.")
    return redirect("portal:beleg", pk=auftrag.pk)


@portal
def belege(request):
    kunde = request.portal_kunde
    typ = request.GET.get("typ", "")
    qs = Beleg.objects.filter(kunde=kunde, typ__in=SICHTBAR).filter(
        Q(status=Beleg.ABGESCHLOSSEN) | Q(quelle=Beleg.PORTAL)).order_by("-erstellt_am")
    if typ in SICHTBAR:
        qs = qs.filter(typ=typ)
    return render(request, "portal/belege.html", {
        "liste": [(b, *(bestellstatus(b) if b.typ == Beleg.AUFTRAG else ("", ""))) for b in qs[:200]],
        "typ": typ, "typen": [(t, n) for t, n in Beleg.TYPEN if t in SICHTBAR], "korb_anzahl": len(_warenkorb(request)),
    })


def _eigener_beleg(request, pk):
    b = get_object_or_404(Beleg.objects.select_related("kunde", "vorgaenger"), pk=pk, kunde=request.portal_kunde,
                          typ__in=SICHTBAR)
    if b.ist_entwurf and b.quelle != Beleg.PORTAL:
        raise Http404  # interne Entwürfe bleiben intern
    return b


@portal
def beleg(request, pk):
    b = _eigener_beleg(request, pk)
    status = bestellstatus(b) if b.typ == Beleg.AUFTRAG else ("", "")
    return render(request, "portal/beleg.html", {
        "b": b, "summen": b.berechne_summen(), "status": status, "korb_anzahl": len(_warenkorb(request)),
    })


@portal
def beleg_druck(request, pk):
    b = _eigener_beleg(request, pk)
    if b.ist_entwurf:
        raise Http404
    from belege.views import druck_kontext

    return render(request, "belege/druck.html", druck_kontext(b))


@portal
def beleg_xrechnung(request, pk):
    from belege.erechnung import fehlende_angaben, xrechnung

    b = _eigener_beleg(request, pk)
    if b.typ not in (Beleg.RECHNUNG, Beleg.GUTSCHRIFT) or fehlende_angaben(b):
        messages.error(request, "Für diesen Beleg ist keine E-Rechnung verfügbar. Bitte sprechen Sie uns an.")
        return redirect("portal:beleg", pk=pk)
    antwort = HttpResponse(xrechnung(b), content_type="application/xml; charset=utf-8")
    antwort["Content-Disposition"] = f'attachment; filename="XRechnung_{b.nummer}.xml"'
    return antwort


@require_POST
@portal
def nachbestellen(request, pk):
    b = _eigener_beleg(request, pk)
    korb = _warenkorb(request)
    anzahl = 0
    for p in b.positionen.filter(artikel__isnull=False, artikel__aktiv=True, ist_pfand=False):
        korb[str(p.artikel_id)] = str(Decimal(korb.get(str(p.artikel_id), "0")) + abs(p.menge))
        anzahl += 1
    request.session.modified = True
    messages.success(request, f"{anzahl} Artikel in den Warenkorb übernommen.")
    return redirect("portal:warenkorb")


class PasswortAendern(auth_views.PasswordChangeView):
    template_name = "portal/passwort.html"
    success_url = reverse_lazy("portal:start")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and getattr(request, "portal_kunde", None) is None:
            return redirect("start")
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        messages.success(self.request, "Passwort geändert.")
        return super().form_valid(form)
