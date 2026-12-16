from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from artikel.models import REGELSTEUERSATZ, Artikel
from kern.models import Firma
from kern.rollen import BUERO, STEUERBERATER, THEKE, hat_rolle, ist_nur_steuerberater, rolle
from kunden.models import Kunde

from . import logik, platz, unterschrift
from .forms import KopfForm, TextbausteinForm, ZahlungForm
from .models import Beleg, BelegGesperrt, Mahnung, Position, Sendung, Textbaustein, offene_positionen


def _darf_typ(user, typ):
    """Gutschriften nur fürs Büro, alles andere auch für die Theke."""
    if typ == Beleg.GUTSCHRIFT:
        return hat_rolle(user, BUERO)
    return hat_rolle(user, THEKE, BUERO)


@rolle(THEKE, BUERO, STEUERBERATER)
def liste(request):
    typ = request.GET.get("typ", "")
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    qs = Beleg.objects.select_related("kunde")
    if ist_nur_steuerberater(request.user):
        qs = qs.filter(status=Beleg.ABGESCHLOSSEN)  # Entwürfe sind interne Arbeitsstände
    if typ:
        qs = qs.filter(typ=typ)
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(nummer__icontains=q) | Q(kunde__name__icontains=q) | Q(kunde__kundennummer__icontains=q)
                       | Q(positionen__artikelnummer__icontains=q)).distinct()
    seite = Paginator(qs.prefetch_related("positionen"), 50).get_page(request.GET.get("seite"))
    return render(request, "belege/liste.html", {
        "seite": seite, "typ": typ, "status": status, "q": q, "typen": Beleg.TYPEN,
    })


@require_POST
@rolle(THEKE, BUERO)
def neu(request, typ):
    if typ == Beleg.KASSENBON:
        return redirect("kasse:kasse")
    if typ not in dict(Beleg.TYPEN) or not _darf_typ(request.user, typ):
        messages.error(request, "Diese Belegart darfst du nicht anlegen.")
        return redirect("belege:liste")
    kunde = Kunde.objects.filter(pk=request.POST.get("kunde") or 0).first()
    from kunden.models import Fahrzeug

    fahrzeug = Fahrzeug.objects.select_related("kunde").filter(pk=request.POST.get("fahrzeug") or 0).first()
    if fahrzeug and fahrzeug.kunde_id and (kunde is None or kunde.pk == fahrzeug.kunde_id):
        kunde = fahrzeug.kunde
    else:
        fahrzeug = None
    beleg = Beleg.objects.create(typ=typ, kunde=kunde, fahrzeug=fahrzeug, erstellt_von=request.user)
    return redirect("belege:detail", pk=beleg.pk)


def _details(pk):
    """Zurück auf die Belegdetails (ⓘ in der Belegerfassung)."""
    return redirect(reverse("belege:detail", args=[pk]) + "?details=1")


def platz_url(beleg):
    """Der Beleg in der Belegerfassung (Kunden-Tab, passendes Register, Beleg gewählt)."""
    return (reverse("belege:platz_kunde", args=[beleg.kunde_id or 0])
            + f"?reg={platz.TYP_REGISTER.get(beleg.typ, 'auftraege')}&beleg={beleg.pk}")


def in_belegerfassung_moeglich(request, beleg):
    """Kann der Beleg in der Belegerfassung bearbeitet werden (Typ, keine Anzahlungsrechnung, Theke/Büro)?"""
    return beleg.typ in platz.PLATZ_TYPEN and not beleg.ist_anzahlung and hat_rolle(request.user, THEKE, BUERO)


def in_belegerfassung(request, beleg):
    """Belege werden in der Belegerfassung bearbeitet und angezeigt – außer Kassenbon, Anzahlungsrechnung
    und für Benutzer ohne Theke/Büro (z. B. Steuerberater: nur lesen)."""
    return (in_belegerfassung_moeglich(request, beleg)
            and request.GET.get("details") != "1" and request.POST.get("details") != "1")


@rolle(THEKE, BUERO, STEUERBERATER)
def detail(request, pk):
    beleg = get_object_or_404(Beleg.objects.select_related("kunde", "vorgaenger"), pk=pk)
    if beleg.typ == Beleg.KASSENBON:
        return redirect("kasse:kasse") if beleg.ist_entwurf else redirect("kasse:bon", pk=beleg.pk)
    if request.method == "GET" and in_belegerfassung(request, beleg):
        return redirect(platz_url(beleg))
    if not beleg.ist_entwurf:
        return _anzeige(request, beleg)
    if not _darf_typ(request.user, beleg.typ):
        messages.error(request, "Diesen Beleg darfst du nicht bearbeiten.")
        return redirect("belege:liste")

    # Belegdetails: Kopfdaten und Zusatzfunktionen – die Positionen bearbeitet die Belegerfassung
    alter_kunde = beleg.kunde
    kopf = KopfForm(request.POST or None, instance=beleg, prefix="kopf")
    if request.method == "POST":
        if kopf.is_valid():
            with transaction.atomic():
                kopf.save()
                if beleg.kunde != alter_kunde:
                    n = logik.kundenrabatt_uebernehmen(beleg, alter_kunde)
                    if n:
                        messages.info(request, f"Preise und Rabatte des Kunden auf {n} Position(en) übernommen.")
            if "abschliessen" in request.POST:
                return _abschliessen(request, beleg)
            messages.success(request, "Gespeichert.")
            return redirect(platz_url(beleg)) if in_belegerfassung_moeglich(request, beleg) else _details(beleg.pk)
        messages.error(request, "Bitte die markierten Eingaben prüfen.")

    return render(request, "belege/bearbeiten.html", {
        "b": beleg, "kopf": kopf,
        "platz_link": platz_url(beleg) if in_belegerfassung_moeglich(request, beleg) else "",
        "kopf_felder": [f for f in kopf.visible_fields() if f.name not in ("kunde", "fahrzeug")],
        "kredit": logik.kreditlimit(beleg),
        "versand_moeglich": beleg.typ in (Beleg.ANGEBOT, Beleg.AUFTRAG, Beleg.LIEFERSCHEIN, Beleg.RECHNUNG)
        and not beleg.ist_anzahlung and bool(Firma.laden().versand_staffel.strip()),
        "rueckgabe_vorschlag": Firma.laden().rueckgabe_gebuehr_prozent if beleg.typ == Beleg.GUTSCHRIFT else None,
        "textbausteine": [{"titel": t.titel, "text": t.text} for t in Textbaustein.fuer(beleg.typ)],
        "summen": beleg.berechne_summen(),
    })


def _abschliessen(request, beleg):
    freigabe = request.POST.get("kreditlimit_freigabe") == "1" and hat_rolle(request.user, BUERO)
    try:
        beleg = logik.abschliessen(beleg, request.user, kreditlimit_pruefen=True, kreditlimit_freigabe=freigabe)
    except (logik.BelegFehler, BelegGesperrt) as e:
        messages.error(request, str(e))
        return redirect("belege:detail", pk=beleg.pk)
    messages.success(request, f"{beleg} abgeschlossen. Die Belegnummer ist vergeben, der Beleg ist jetzt unveränderbar.")
    return redirect("belege:detail", pk=beleg.pk)


def _anzeige(request, beleg):
    zahlung = ZahlungForm(rechnung=beleg) if beleg.typ == Beleg.RECHNUNG and beleg.offen > 0 else None
    nachfolger = [(t, n) for t, n in beleg.erlaubte_nachfolger() if _darf_typ(request.user, t)]
    return render(request, "belege/anzeige.html", {
        "b": beleg, "summen": beleg.berechne_summen(), "zahlung": zahlung, "nachfolger_typen": nachfolger,
        "druckvarianten": DRUCKVARIANTEN.get(beleg.typ, ()),
        "anzahlung_moeglich": beleg.typ == Beleg.AUFTRAG and not ist_nur_steuerberater(request.user)
        and beleg.summe_brutto > logik.angezahlt(beleg),
        "angezahlt": logik.angezahlt(beleg) if beleg.typ == Beleg.AUFTRAG else 0,
        "rueckstand_offen": offene_positionen(Position.RUECKSTAND).filter(beleg=beleg).count() if beleg.typ == Beleg.AUFTRAG else 0,
        "kette": beleg.kette(), "folgebelege": beleg.nachfolger.all(),
        "pdf_verfuegbar": _pdf_verfuegbar(), "versand": beleg.versand.all()[:3],
        "platz_link": platz_url(beleg) if in_belegerfassung_moeglich(request, beleg) else "",
        "unterschrift_moeglich": hat_rolle(request.user, THEKE, BUERO) and not ist_nur_steuerberater(request.user)
        and bool(unterschrift.kann_unterschreiben(beleg)),
        "bearbeiter": hat_rolle(request.user, THEKE, BUERO) and not ist_nur_steuerberater(request.user),
        "sendungen": beleg.sendungen.all(), "dienste": Sendung.DIENSTE,
        "kistenbelegungen": _kistenbelegungen(beleg),
    })


def _kistenbelegungen(beleg):
    if beleg.typ not in (Beleg.AUFTRAG, Beleg.LIEFERSCHEIN, Beleg.RECHNUNG):
        return None
    from kisten.logik import belegungen_von

    return belegungen_von(beleg)


def _kisten_text(beleg):
    if not beleg.pk or beleg.typ not in (Beleg.AUFTRAG, Beleg.LIEFERSCHEIN, Beleg.RECHNUNG):
        return ""
    from kisten.logik import kisten_text

    return kisten_text(beleg)


def _pdf_verfuegbar():
    from kern import pdf as kern_pdf

    return kern_pdf.verfuegbar()


@require_POST
@rolle(THEKE, BUERO)
def loeschen(request, pk):
    beleg = get_object_or_404(Beleg, pk=pk)
    try:
        beleg.delete()
    except BelegGesperrt as e:
        messages.error(request, str(e))
        return redirect("belege:detail", pk=pk)
    messages.success(request, "Entwurf gelöscht.")
    return redirect("belege:liste")


@require_POST
@rolle(THEKE, BUERO)
def weiterfuehren(request, pk, typ):
    quelle = get_object_or_404(Beleg, pk=pk)
    if not _darf_typ(request.user, typ):
        messages.error(request, "Diese Belegart darfst du nicht anlegen.")
        return redirect("belege:detail", pk=pk)
    try:
        neu = logik.weiterfuehren(quelle, typ, request.user)
    except logik.BelegFehler as e:
        messages.error(request, str(e))
        return redirect("belege:detail", pk=pk)
    messages.success(request, f"{neu.get_typ_display()} aus {quelle} erstellt. Bitte prüfen und abschließen.")
    return redirect("belege:detail", pk=neu.pk)


@require_POST
@rolle(THEKE, BUERO)
def nachtrag(request, pk):
    ls = get_object_or_404(Beleg, pk=pk)
    try:
        neu = logik.nachtrag(ls, request.user)
    except logik.BelegFehler as e:
        messages.error(request, str(e))
        return redirect("belege:detail", pk=pk)
    messages.success(request, f"Nachtrag zu {ls.nummer} angelegt – die vergessenen Positionen erfassen und abschließen.")
    return redirect("belege:detail", pk=neu.pk)


@require_POST
@rolle(THEKE, BUERO)
def sendung(request, pk):
    b = get_object_or_404(Beleg, pk=pk, typ__in=[Beleg.AUFTRAG, Beleg.LIEFERSCHEIN, Beleg.RECHNUNG],
                          status=Beleg.ABGESCHLOSSEN)
    if (request.POST.get("loeschen") or "").isdigit():
        Sendung.objects.filter(beleg=b, pk=int(request.POST["loeschen"])).delete()
        messages.success(request, "Sendungsnummer entfernt.")
    else:
        nummer = "".join((request.POST.get("nummer") or "").split())[:60]
        dienst = request.POST.get("dienst") if request.POST.get("dienst") in dict(Sendung.DIENSTE) else "sonst"
        if nummer:
            Sendung.objects.get_or_create(beleg=b, nummer=nummer, defaults={"dienst": dienst, "erstellt_von": request.user})
            messages.success(request, f"Sendungsnummer {nummer} gespeichert.")
        else:
            messages.error(request, "Bitte eine Sendungsnummer eingeben.")
    return redirect(f"{reverse('belege:detail', args=[pk])}?details=1")


@rolle(THEKE, BUERO, STEUERBERATER)
def druck(request, pk):
    beleg = get_object_or_404(Beleg.objects.select_related("kunde", "vorgaenger"), pk=pk)
    if beleg.typ == Beleg.KASSENBON:
        return redirect("kasse:bon", pk=beleg.pk)
    kontext = druck_kontext(beleg)
    if not ist_nur_steuerberater(request.user):  # „Gedruckt“ in der Belegerfassung (nur Anzeige, kein Belegfeld)
        Beleg.objects.filter(pk=beleg.pk).update(gedruckt_am=timezone.now())
    variante = request.GET.get("variante", "")
    if variante in DRUCKVARIANTEN.get(beleg.typ, ()):
        kontext["variante"] = variante
        if variante == "packschein":
            kontext["positionen"] = beleg.positionen.select_related("artikel__standard_lagerplatz")
    return render(request, "belege/druck.html", kontext)


# Zusätzliche Druckvarianten: Proforma (Zoll/Vorkasse, keine Rechnung) und Packschein (Kommissionierung ohne Preise)
DRUCKVARIANTEN = {
    Beleg.ANGEBOT: ("proforma",),
    Beleg.AUFTRAG: ("proforma", "packschein"),
    Beleg.LIEFERSCHEIN: ("packschein",),
    Beleg.RECHNUNG: ("packschein",),
}


def _beleg_qr(beleg):
    """QR mit der Belegnummer: in der Schnellsuche gescannt, öffnet er den Beleg."""
    if not beleg.nummer:
        return None
    from artikel.etiketten import qr_svg

    return qr_svg(beleg.nummer)


def druck_kontext(beleg):
    """Gemeinsam für interne Druckansicht und Werkstattportal (inkl. SEPA-Vorabankündigung)."""
    from sepa.models import aktives_mandat

    firma = Firma.laden()
    girocode = None
    if (beleg.typ == Beleg.RECHNUNG and beleg.status == Beleg.ABGESCHLOSSEN
            and beleg.zahlungsart_wirksam not in ("bar", "karte", "lastschrift")):
        from artikel.etiketten import girocode as giro

        betrag = beleg.offen if beleg.offen > 0 else None
        girocode = giro(firma, betrag, f"Rechnung {beleg.nummer}" + (f" Kd {beleg.kunde.kundennummer}"
                                                                    if beleg.kunde and getattr(beleg.kunde, "kundennummer", "") else ""))
    return {
        "b": beleg, "summen": beleg.berechne_summen(), "firma": firma, "girocode": girocode,
        "beleg_qr": _beleg_qr(beleg),
        "unterschriften": list(beleg.unterschriften.all()) if beleg.pk else [],
        "kisten": _kisten_text(beleg),
        "positionen": beleg.positionen.select_related("quelle__beleg"),
        "mandat": aktives_mandat(beleg.kunde) if beleg.typ == Beleg.RECHNUNG and beleg.zahlungsart_wirksam == "lastschrift"
        else None,
    }


@rolle(THEKE, BUERO, STEUERBERATER)
def pdf(request, pk):
    """Beleg als PDF (Rechnung/Gutschrift mit vollständigen Angaben: ZUGFeRD-PDF/A-3)."""
    from django.http import HttpResponse

    from kern import pdf as kern_pdf

    from . import versand

    beleg = get_object_or_404(Beleg.objects.select_related("kunde", "vorgaenger"), pk=pk)
    if beleg.typ == Beleg.KASSENBON:
        return redirect("kasse:bon", pk=beleg.pk)
    if not kern_pdf.verfuegbar():
        messages.error(request, "PDF-Erzeugung ist hier nicht eingerichtet – bitte „Drucken / PDF“ im Browser verwenden.")
        return _details(pk)
    daten, _ = versand.pdf_erzeugen(beleg, request)
    antwort = HttpResponse(daten, content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="{versand.dateiname(beleg)}"'
    return antwort


@rolle(THEKE, BUERO)
def senden(request, pk):
    from . import versand

    beleg = get_object_or_404(Beleg.objects.select_related("kunde", "vorgaenger"), pk=pk)
    if beleg.status != Beleg.ABGESCHLOSSEN or beleg.typ == Beleg.KASSENBON:
        messages.error(request, "Nur abgeschlossene Belege können verschickt werden.")
        return _details(pk)
    form = versand.VersandForm(request.POST or None, beleg=beleg, initial=versand.startwerte(beleg))
    if request.method == "POST" and form.is_valid():
        ok, meldung = versand.senden(beleg, form.cleaned_data, request.user, request)
        (messages.success if ok else messages.warning)(request, meldung)
        return _details(pk)
    return render(request, "belege/senden.html", {"b": beleg, "form": form, "verlauf": beleg.versand.select_related("benutzer")[:20]})


@rolle(THEKE, BUERO, STEUERBERATER)
def xrechnung(request, pk):
    from django.http import HttpResponse

    from .erechnung import fehlende_angaben
    from .erechnung import xrechnung as erzeugen

    beleg = get_object_or_404(Beleg.objects.select_related("kunde", "vorgaenger"), pk=pk)
    fehlt = fehlende_angaben(beleg)
    if fehlt:
        messages.error(request, "E-Rechnung nicht möglich – es fehlen: " + "; ".join(fehlt))
        return _details(pk)
    antwort = HttpResponse(erzeugen(beleg), content_type="application/xml; charset=utf-8")
    antwort["Content-Disposition"] = f'attachment; filename="XRechnung_{beleg.nummer}.xml"'
    return antwort


@require_POST
@rolle(BUERO)
def zahlung(request, pk):
    rechnung = get_object_or_404(Beleg, pk=pk, typ=Beleg.RECHNUNG, status=Beleg.ABGESCHLOSSEN)
    form = ZahlungForm(request.POST, rechnung=rechnung)
    if form.is_valid():
        z = form.save(commit=False)
        z.rechnung = rechnung
        z.erfasst_von = request.user
        z.save()
        rest = rechnung.offen
        messages.success(request, "Zahlung erfasst." + (" Rechnung ist vollständig bezahlt." if rest <= 0 else f" Noch offen: {rest} €."))
    else:
        for fehler in form.errors.values():
            messages.error(request, fehler.as_text())
    return _details(pk)


@rolle(BUERO, STEUERBERATER)
def offene_posten(request):
    heute = timezone.localdate()
    rechnungen = [
        r for r in Beleg.objects.filter(typ=Beleg.RECHNUNG, status=Beleg.ABGESCHLOSSEN)
        .select_related("kunde").prefetch_related("mahnungen").order_by("faellig_am")
        if r.offen > 0
    ]
    summe = sum((r.offen for r in rechnungen), Decimal("0"))
    ueberfaellig = sum((r.offen for r in rechnungen if r.faellig_am and r.faellig_am < heute), Decimal("0"))
    return render(request, "belege/offene_posten.html", {
        "rechnungen": rechnungen, "summe": summe, "ueberfaellig": ueberfaellig, "heute": heute,
    })


@require_POST
@rolle(BUERO)
def mahnen(request, pk):
    rechnung = get_object_or_404(Beleg, pk=pk, typ=Beleg.RECHNUNG, status=Beleg.ABGESCHLOSSEN)
    if rechnung.offen <= 0:
        messages.info(request, "Die Rechnung ist bereits bezahlt.")
        return redirect("belege:offene_posten")
    letzte = rechnung.mahnungen.order_by("-stufe").first()
    mahnung = Mahnung.objects.create(
        rechnung=rechnung, stufe=(letzte.stufe + 1) if letzte else 1, datum=timezone.localdate(),
        offener_betrag=rechnung.offen, erstellt_von=request.user,
    )
    return redirect("belege:mahnung_druck", pk=mahnung.pk)


@rolle(BUERO, STEUERBERATER)
def mahnung_druck(request, pk):
    mahnung = get_object_or_404(Mahnung.objects.select_related("rechnung__kunde"), pk=pk)
    return render(request, "belege/mahnung_druck.html", {"m": mahnung, "r": mahnung.rechnung, "firma": Firma.laden()})


@rolle(THEKE, BUERO)
def ki_bestellung(request):
    """Nachricht einfügen -> KI erkennt Positionen -> Vorschau mit Artikelzuordnung -> Auftragsentwurf."""
    from kern import ki

    from .ki import nachricht_auslesen

    if request.method == "POST" and request.POST.get("schritt") == "anlegen":
        kunde = Kunde.objects.filter(pk=request.POST.get("kunde") or 0).first()
        bemerkung = "\n".join(t for t in [request.POST.get("fahrzeug", ""), request.POST.get("bemerkung", "")] if t)
        with transaction.atomic():
            auftrag = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=kunde, erstellt_von=request.user,
                                           bemerkung=f"Aus Nachricht übernommen (KI). {bemerkung}".strip())
            anzahl = 0
            for i in range(int(request.POST.get("anzahl", 0))):
                artikel = Artikel.objects.filter(pk=request.POST.get(f"artikel_{i}") or 0, aktiv=True).first()
                try:
                    menge = Decimal(request.POST.get(f"menge_{i}", "1").replace(",", "."))
                except InvalidOperation:
                    menge = Decimal("1")
                if artikel and menge > 0:
                    logik.artikel_hinzufuegen(auftrag, artikel, menge)
                    anzahl += 1
                elif request.POST.get(f"frei_{i}") and menge > 0:
                    logik.freie_position(auftrag, f"[prüfen] {request.POST[f'frei_{i}']}", menge, Decimal("0"), REGELSTEUERSATZ)
                    anzahl += 1
        messages.success(request, f"Auftragsentwurf mit {anzahl} Positionen angelegt. Bitte Preise und Mengen prüfen.")
        return redirect("belege:detail", pk=auftrag.pk)

    ergebnis, text = None, request.POST.get("text", "")
    if request.method == "POST" and text.strip():
        try:
            ergebnis = nachricht_auslesen(text, request.user)
        except ki.KiFehler as e:
            messages.error(request, str(e))
        else:
            if not ergebnis["zeilen"]:
                messages.warning(request, "In der Nachricht wurden keine Teile erkannt.")
    return render(request, "belege/ki_bestellung.html", {
        "text": text, "e": ergebnis, "ki_bereit": ki.verfuegbar(),
        "alle_kunden": Kunde.objects.filter(aktiv=True).order_by("name")[:500],
    })


@rolle(BUERO)
def auswertung(request):
    """Rohertrag je Monat (Jahr) und je Tag (Monat) – intern, in der Kundenansicht ausgeblendet."""
    from datetime import date, timedelta

    from kern.models import kundenansicht_aktiv

    from .auswertung import auswerten, summe

    heute = timezone.localdate()
    try:
        jahr, monat = (int(x) for x in request.GET.get("monat", f"{heute:%Y-%m}").split("-"))
        erster = date(jahr, monat, 1)
    except (ValueError, TypeError):
        erster = heute.replace(day=1)
    naechster = (erster + timedelta(days=32)).replace(day=1)
    kontext = {"erster": erster, "vormonat": (erster - timedelta(days=1)).replace(day=1), "naechster": naechster,
               "kundenansicht": kundenansicht_aktiv(request.user)}
    if not kontext["kundenansicht"]:
        tage = auswerten(erster, naechster - timedelta(days=1), "tag")
        monate = auswerten(date(erster.year, 1, 1), date(erster.year, 12, 31), "monat")
        kontext.update({"tage": tage, "tage_summe": summe(tage), "monate": monate, "monate_summe": summe(monate)})
    return render(request, "belege/auswertung.html", kontext)


# ---- Textbausteine (Stammdaten, kein GoBD-Beleg: frei änderbar) ----
@rolle(BUERO)
def textbausteine(request):
    return render(request, "belege/textbausteine.html", {"bausteine": Textbaustein.objects.all()})


@rolle(BUERO)
def textbaustein_bearbeiten(request, pk=None):
    obj = get_object_or_404(Textbaustein, pk=pk) if pk else None
    form = TextbausteinForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Textbaustein gespeichert.")
        return redirect("belege:textbausteine")
    return render(request, "formular.html", {"form": form, "titel": "Textbaustein" if obj else "Neuer Textbaustein",
                                             "zurueck": reverse("belege:textbausteine")})


@rolle(BUERO)
@require_POST
def textbaustein_loeschen(request, pk):
    get_object_or_404(Textbaustein, pk=pk).delete()
    messages.success(request, "Textbaustein gelöscht.")
    return redirect("belege:textbausteine")


# ---- Rückstände & Nein-Verkäufe ----
@rolle(THEKE, BUERO)
def rueckstaende(request):
    from .models import offene_positionen

    offen = (offene_positionen(Position.RUECKSTAND).filter(beleg__status=Beleg.ABGESCHLOSSEN)
             .select_related("beleg__kunde", "artikel").order_by("beleg__datum", "beleg_id", "pos"))
    gruppen = {}
    for p in offen:
        p.lieferbar = p.artikel is None or p.artikel.frei >= p.menge
        gruppen.setdefault(p.beleg, []).append(p)
    auftraege = [{"beleg": b, "positionen": ps, "lieferbar": all(p.lieferbar for p in ps)} for b, ps in gruppen.items()]
    return render(request, "belege/rueckstaende.html", {"auftraege": auftraege})


@require_POST
@rolle(THEKE, BUERO)
def rueckstand_liefern(request, pk, typ):
    quelle = get_object_or_404(Beleg, pk=pk, typ=Beleg.AUFTRAG, status=Beleg.ABGESCHLOSSEN)
    if not _darf_typ(request.user, typ):
        messages.error(request, "Diese Belegart darfst du nicht anlegen.")
        return redirect("belege:rueckstaende")
    try:
        neu = logik.weiterfuehren(quelle, typ, request.user, nur_rueckstand=True)
    except logik.BelegFehler as e:
        messages.error(request, str(e))
        return redirect("belege:rueckstaende")
    messages.success(request, f"{neu.get_typ_display()} mit dem Rückstand aus {quelle} erstellt. Bitte prüfen und abschließen.")
    return redirect("belege:detail", pk=neu.pk)


@rolle(BUERO)
def nein_verkaeufe(request):
    from datetime import timedelta

    from django.db.models import Count, Sum

    from .models import NeinVerkauf

    try:
        tage = max(1, min(int(request.GET.get("tage", 90)), 730))
    except ValueError:
        tage = 90
    qs = NeinVerkauf.objects.filter(zeitpunkt__gte=timezone.now() - timedelta(days=tage))
    from django.db.models import DecimalField, ExpressionWrapper, F

    def wert():  # je Abfrage ein neuer Ausdruck
        return ExpressionWrapper(F("menge") * F("preis_netto"), output_field=DecimalField(max_digits=14, decimal_places=4))

    nach_artikel = (qs.values("artikelnummer", "bezeichnung").annotate(anzahl=Count("id"), wert=Sum(wert()), menge=Sum("menge"))  # wert vor menge (Namensgleichheit)
                    .order_by("-anzahl", "-menge")[:50])
    entgangen = qs.aggregate(s=Sum(wert()))["s"] or 0
    nach_grund = qs.values("grund").annotate(anzahl=Count("id")).order_by("-anzahl")
    gruende = dict(NeinVerkauf.GRUENDE)
    return render(request, "belege/nein_verkaeufe.html", {
        "tage": tage, "nach_artikel": nach_artikel, "letzte": qs.select_related("kunde", "benutzer")[:100], "entgangen": entgangen,
        "anzahl": qs.count(),
        "nach_grund": [{"grund": gruende.get(g["grund"], g["grund"]), "anzahl": g["anzahl"]} for g in nach_grund],
    })


# ---- Sammelrechnung ----
@rolle(BUERO)
def sammelrechnung(request):
    if request.method == "POST":
        ids = [int(i) for i in request.POST.getlist("lieferschein") + request.POST.getlist("beleg") if i.isdigit()]
        if not ids:
            messages.error(request, "Bitte mindestens einen Lieferschein oder Auftrag auswählen.")
            return redirect("belege:sammelrechnung")
        try:
            re = logik.sammelrechnung(Beleg.objects.filter(pk__in=ids), request.user)
        except logik.BelegFehler as e:
            messages.error(request, str(e))
            return redirect("belege:sammelrechnung")
        messages.success(request, f"Sammelrechnung über {len(ids)} Beleg(e) erstellt. Bitte prüfen und abschließen.")
        return redirect("belege:detail", pk=re.pk)
    from datetime import date as _date

    def _tag(name):
        try:
            return _date.fromisoformat(request.GET.get(name, ""))
        except ValueError:
            return None
    von, bis = _tag("von"), _tag("bis")
    mit_auftraegen = request.GET.get("auftraege") == "1"
    belege_offen = list(logik.offene_lieferscheine()) + (list(logik.offene_auftraege()) if mit_auftraegen else [])
    gruppen = {}
    for ls in sorted(belege_offen, key=lambda b: ((b.kunde.name if b.kunde else ""), b.datum, b.nummer)):
        if (von and ls.datum < von) or (bis and ls.datum > bis):
            continue
        gruppen.setdefault(ls.kunde, []).append(ls)
    kunden = []
    for kunde, liste in gruppen.items():
        stichtag = logik.faellig_bis(kunde.sammelrechnung) if kunde else None
        for ls in liste:
            ls.faellig = bool(stichtag and ls.datum and ls.datum < stichtag)
        kunden.append({"kunde": kunde, "lieferscheine": liste, "summe": sum((b.summe_brutto for b in liste), Decimal("0"))})
    return render(request, "belege/sammelrechnung.html", {"kunden": kunden, "von": von, "bis": bis,
                                                          "mit_auftraegen": mit_auftraegen})


# ---- Anzahlung, Versand, Rückgabegebühr ----
@require_POST
@rolle(THEKE, BUERO)
def anzahlung(request, pk):
    auftrag = get_object_or_404(Beleg, pk=pk)
    try:
        betrag = Decimal(request.POST.get("betrag", "").replace(".", "").replace(",", ".") or "0")
        re = logik.anzahlungsrechnung(auftrag, betrag, request.user)
    except (InvalidOperation, logik.BelegFehler) as e:
        messages.error(request, str(e) if isinstance(e, logik.BelegFehler) else "Bitte einen gültigen Betrag angeben.")
        return _details(pk)
    messages.success(request, "Anzahlungsrechnung erstellt. Bitte prüfen und abschließen.")
    return redirect("belege:detail", pk=re.pk)


@require_POST
@rolle(THEKE, BUERO)
def versand(request, pk):
    beleg = get_object_or_404(Beleg, pk=pk)
    try:
        v = logik.versand_setzen(beleg)
    except (logik.BelegFehler, BelegGesperrt) as e:
        messages.error(request, str(e))
    else:
        if v["fehlt"]:
            messages.warning(request, "Ohne Gewicht im Artikelstamm (zählt mit 0 kg): " + ", ".join(v["fehlt"]))
        messages.success(request, "Versandkosten aktualisiert.")
    return _details(pk)


@require_POST
@rolle(THEKE, BUERO)
def rueckgabegebuehr(request, pk):
    beleg = get_object_or_404(Beleg, pk=pk)
    try:
        logik.rueckgabegebuehr(beleg, (request.POST.get("prozent") or "0").replace(",", "."))
    except (logik.BelegFehler, BelegGesperrt, InvalidOperation) as e:
        messages.error(request, str(e) if not isinstance(e, InvalidOperation) else "Bitte einen gültigen Prozentsatz angeben.")
    else:
        messages.success(request, "Rücknahmegebühr eingetragen.")
    return _details(pk)



@require_POST
@rolle(THEKE, BUERO)
def belegrabatt(request, pk):
    beleg = get_object_or_404(Beleg, pk=pk)
    try:
        logik.belegrabatt(beleg, (request.POST.get("prozent") or "0").replace(",", "."))
    except (logik.BelegFehler, BelegGesperrt, InvalidOperation) as e:
        messages.error(request, str(e) if not isinstance(e, InvalidOperation) else "Bitte einen gültigen Prozentsatz angeben.")
    else:
        messages.success(request, "Zusatzrabatt aktualisiert.")
    return _details(pk)


@rolle(BUERO)
def erechnung_check(request):
    from .erechnung import bereitschaft

    punkte = bereitschaft()
    return render(request, "belege/erechnung_check.html",
                  {"punkte": punkte, "alles_ok": all(p["ok"] is not False for p in punkte)})
