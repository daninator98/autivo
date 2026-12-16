"""Belegerfassung (Arbeitsplatz): Kunden als Tabs, Register, Positionstabelle per Tastatur. Logik in `platz.py`."""
import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from kern.models import kundenansicht_aktiv
from kern.rollen import BUERO, THEKE, hat_rolle, rolle
from kunden.models import Kunde

from . import logik, platz
from .models import Beleg, BelegGesperrt, Position

ROLLEN = (THEKE, BUERO)


def _darf_typ(user, typ):
    from .views import _darf_typ as darf

    return darf(user, typ)


def _intern(request):
    return not kundenansicht_aktiv(request.user)


def _antwort(beleg, request, meldung="", **extra):
    beleg.refresh_from_db()
    daten = platz.daten(beleg, _intern(request))
    daten.update({"ok": True, "meldung": meldung}, **extra)
    return JsonResponse(daten)


def _fehler(text, status=400):
    return JsonResponse({"ok": False, "fehler": str(text)}, status=status)


def _beleg(pk, user, bearbeiten=True):
    beleg = get_object_or_404(Beleg.objects.select_related("kunde"), pk=pk)
    if beleg.typ == Beleg.KASSENBON or not _darf_typ(user, beleg.typ):
        raise platz.Fehler("Diesen Beleg darfst du hier nicht bearbeiten.")
    if bearbeiten and not beleg.ist_entwurf:
        raise platz.Fehler("Der Beleg ist abgeschlossen und kann nicht mehr geändert werden.")
    return beleg


def _platz_url(kunde_pk, register="auftraege", beleg=None):
    url = reverse("belege:platz_kunde", args=[kunde_pk or 0]) + f"?reg={register}"
    return url + (f"&beleg={beleg}" if beleg else "")


def _json_body(request):
    if request.content_type == "application/json":
        try:
            return json.loads(request.body or b"{}")
        except ValueError:
            return {}
    return request.POST


# --- Seiten -------------------------------------------------------------------------------------------------------

@rolle(*ROLLEN)
def start(request):
    """Ohne Kunde: letzten offenen Kunden-Tab zeigen, sonst Kundenauswahl."""
    tabs = platz.tabs(request.session)
    if tabs and (tabs[-1] == 0 or Kunde.objects.filter(pk=tabs[-1]).exists()) and "neu" not in request.GET:
        return redirect(_platz_url(tabs[-1], request.session.get("platz_register", "auftraege")))
    return render(request, "belege/platz.html", {"tabs": Kunde.objects.filter(pk__in=tabs), "kunde": None})


@rolle(*ROLLEN)
def kunde_seite(request, kunde_pk):
    if kunde_pk == 0:
        kunde = platz.LAUFKUNDE
    else:
        kunde = get_object_or_404(Kunde.objects.select_related("kundengruppe", "wunschtour"), pk=kunde_pk)
    platz.tab_oeffnen(request.session, kunde.pk)
    ohne = kunde_pk == 0
    register = request.GET.get("reg") or request.session.get("platz_register", "auftraege")
    if register not in dict((k, t) for k, t, _ in platz.REGISTER):
        register = "auftraege"
    request.session["platz_register"] = register
    reihenfolge = platz.tabs(request.session)
    kunden = {k.pk: k for k in Kunde.objects.filter(pk__in=reihenfolge)}
    kunden[0] = platz.LAUFKUNDE
    ctx = {
        "kunde": kunde, "tabs": [kunden[k] for k in reihenfolge if k in kunden], "register": register,
        "registerliste": [(k, t) for k, t, _ in platz.REGISTER], "intern": _intern(request),
        "debitor": "–" if ohne else _debitor(kunde), "touren": [] if ohne else _touren(), "laufkunde": ohne,
    }
    if register == "reklamationen" and not ohne:
        from einkauf.models import Reklamation

        ctx["reklamationen"] = Reklamation.objects.filter(kunde=kunde)[:100]
    typ = platz.REGISTER_TYP.get(register)
    if typ:
        belege = list(platz.belege_des_kunden(kunde, typ)[:200])
        gewaehlt = None
        wunsch = request.GET.get("beleg") or request.session.get(f"platz_beleg_{kunde.pk}_{typ}")
        if wunsch:
            gewaehlt = next((b for b in belege if str(b.pk) == str(wunsch)), None)
        if gewaehlt is None:
            gewaehlt = next((b for b in belege if b.ist_entwurf), belege[0] if belege else None)
        if gewaehlt:
            request.session[f"platz_beleg_{kunde.pk}_{typ}"] = gewaehlt.pk
        ctx.update({
            "typ": typ, "typ_name": dict(Beleg.TYPEN)[typ], "neu_titel": platz.NEU_TITEL.get(typ, "Neu"),
            "belege": belege, "b": gewaehlt, "darf_typ": _darf_typ(request.user, typ),
            "start_daten": platz.daten(gewaehlt, ctx["intern"]) if gewaehlt else None,
            "nachfolger": _nachfolger(gewaehlt, request.user) if gewaehlt else [],
            "angezahlt": logik.angezahlt(gewaehlt) if gewaehlt and typ == Beleg.AUFTRAG else None,
        })
    elif register == "packscheine":
        ctx["packbelege"] = (Beleg.objects.filter(kunde=None if ohne else kunde, typ__in=[Beleg.AUFTRAG, Beleg.LIEFERSCHEIN])
                             .order_by("-erstellt_am")[:100])
    elif register == "positionen":
        ctx["gekauft"] = platz.gekaufte_positionen(None if ohne else kunde)
    return render(request, "belege/platz.html", ctx)


def _debitor(kunde):
    from kern import datev

    return datev.debitor(kunde, {"sammeldebitor": 10000})


def _touren():
    from touren.models import Tour

    return Tour.objects.filter(aktiv=True)


def _nachfolger(beleg, user):
    """Was „Verarbeiten (F12)“ anbietet: Entwurf -> abschließen (+ direkt weiter), abgeschlossen -> Folgebelege."""
    folge = [(t, n) for t, n in ((t, dict(Beleg.TYPEN)[t]) for t in Beleg.NACHFOLGER.get(beleg.typ, []))
             if _darf_typ(user, t)]
    return [{"ziel": t, "text": f"→ {n}" + (" (abschließen + weiter)" if beleg.ist_entwurf else "")} for t, n in folge]


@rolle(*ROLLEN)
def kunden_suche(request):
    from kunden.views import suche_kunden

    q = request.GET.get("q", "").strip()
    qs = suche_kunden(q, Kunde.objects.filter(aktiv=True)) if q else Kunde.objects.none()
    return JsonResponse({"ok": True, "treffer": [{"pk": k.pk, "nummer": k.kundennummer, "name": k.name, "ort": k.ort,
                                      "url": _platz_url(k.pk)} for k in qs[:30]]})


@require_POST
@rolle(*ROLLEN)
def tab_schliessen(request, kunde_pk):
    rest = platz.tab_schliessen(request.session, kunde_pk)
    if rest:
        return redirect(_platz_url(rest[-1]))
    return redirect(reverse("belege:platz") + "?neu=1")


@require_POST
@rolle(*ROLLEN)
def neu(request, kunde_pk, typ):
    kunde = None if kunde_pk == 0 else get_object_or_404(Kunde, pk=kunde_pk)
    if typ not in platz.REGISTER_TYP.values() or not _darf_typ(request.user, typ):
        messages.error(request, "Diese Belegart darfst du nicht anlegen.")
        return redirect(_platz_url(kunde_pk))
    beleg = Beleg.objects.create(typ=typ, kunde=kunde, erstellt_von=request.user)
    return redirect(_platz_url(kunde_pk, platz.TYP_REGISTER[typ], beleg.pk))


@require_POST
@rolle(*ROLLEN)
def wunschtour(request, kunde_pk):
    from touren.models import Tour

    kunde = get_object_or_404(Kunde, pk=kunde_pk)
    tour = Tour.objects.filter(pk=request.POST.get("tour") or 0).first()
    kunde.wunschtour = tour
    kunde.save(update_fields=["wunschtour"])
    return JsonResponse({"ok": True, "meldung": f"Liefertour: {tour}" if tour else "Keine feste Liefertour."})


@rolle(*ROLLEN)
def tasten(request):
    return render(request, "belege/platz_tasten.html")


@rolle(*ROLLEN)
def pfandteile(request):
    return render(request, "belege/pfandteile.html", {"salden": platz.pfand_salden()})


# --- Daten der Tabelle (JSON) -------------------------------------------------------------------------------------

@rolle(*ROLLEN)
def daten(request, pk):
    try:
        beleg = _beleg(pk, request.user, bearbeiten=False)
    except platz.Fehler as e:
        return _fehler(e, 403)
    return _antwort(beleg, request)


@require_POST
@rolle(*ROLLEN)
def zelle(request, pk):
    d = _json_body(request)
    try:
        beleg = _beleg(pk, request.user)
        meldung = platz.zelle_setzen(beleg, d.get("pos"), d.get("feld", ""), d.get("wert", ""), request.user,
                                     intern=_intern(request))
    except (platz.Fehler, BelegGesperrt, logik.BelegFehler) as e:
        return _fehler(e)
    return _antwort(beleg, request, meldung)


@require_POST
@rolle(*ROLLEN)
def zeile(request, pk):
    d = _json_body(request)
    try:
        beleg = _beleg(pk, request.user)
        p, treffer, meldung = platz.zeile_neu(beleg, request.user, art_=d.get("art"), code=d.get("code", ""),
                                              artikel_pk=d.get("artikel"), bezeichnung=d.get("bezeichnung", ""),
                                              menge=d.get("menge") or "1", nach=d.get("nach"),
                                              scan=bool(d.get("scan")))
    except platz.NichtGefunden as e:
        return JsonResponse({"ok": False, "fehler": str(e), "nicht_gefunden": e.code}, status=400)
    except (platz.Fehler, BelegGesperrt, logik.BelegFehler) as e:
        return _fehler(e)
    if treffer:
        intern = _intern(request)
        return JsonResponse({"ok": True, "auswahl": [{
            "pk": a.pk, "artikelnummer": a.artikelnummer, "hersteller": a.hersteller,
            "bezeichnung": a.bezeichnung + (" · Auslaufartikel" if a.auslauf else ""),
            "vk": platz._e(a.vk_netto), "bestand": platz._z(a.bestand), "frei": platz._z(a.frei),
            **({"ek": platz._e(a.ek_netto)} if intern else {})} for a in treffer]})
    return _antwort(beleg, request, meldung, neu=p.pk)


@require_POST
@rolle(*ROLLEN)
def loeschen(request, pk):
    d = _json_body(request)
    try:
        beleg = _beleg(pk, request.user)
        n = platz.loeschen(beleg, [int(x) for x in d.get("pos", [])])
    except (platz.Fehler, BelegGesperrt, ValueError, TypeError) as e:
        return _fehler(e)
    return _antwort(beleg, request, f"{n} Position(en) gelöscht." if n else "Nichts gelöscht.")


@require_POST
@rolle(*ROLLEN)
def verschieben(request, pk):
    d = _json_body(request)
    try:
        beleg = _beleg(pk, request.user)
        p = beleg.positionen.filter(pk=d.get("pos") or 0).first()
        if p is None:
            raise platz.Fehler("Diese Position gibt es nicht mehr – bitte neu laden.")
        logik.position_verschieben(p, -1 if d.get("richtung") == "hoch" else 1)
    except (platz.Fehler, BelegGesperrt) as e:
        return _fehler(e)
    return _antwort(beleg, request)


@require_POST
@rolle(*ROLLEN)
def kopf(request, pk):
    d = _json_body(request)
    feld, wert = d.get("feld", ""), (d.get("wert") or "").strip()
    grenzen = {"bemerkung": 5000, "besteller": 100, "bestellnummer": 60, "laufkunde": 200}
    if feld not in grenzen:
        return _fehler("Dieses Feld gibt es hier nicht.")
    try:
        beleg = _beleg(pk, request.user)
        setattr(beleg, feld, wert[:grenzen[feld]])
        beleg.save(update_fields=[feld])
    except (platz.Fehler, BelegGesperrt) as e:
        return _fehler(e)
    return JsonResponse({"ok": True, "meldung": "Gespeichert."})


@require_POST
@rolle(*ROLLEN)
def kunde_aendern(request, pk):
    d = _json_body(request)
    try:
        beleg = _beleg(pk, request.user)
        neu_kunde = Kunde.objects.get(pk=d.get("kunde"), aktiv=True)
    except (platz.Fehler, Kunde.DoesNotExist, ValueError, TypeError) as e:
        return _fehler(e if isinstance(e, platz.Fehler) else "Kunde nicht gefunden.")
    alter = beleg.kunde
    with transaction.atomic():
        beleg.kunde, beleg.fahrzeug = neu_kunde, None
        beleg.save(update_fields=["kunde", "fahrzeug"])
        n = logik.kundenrabatt_uebernehmen(beleg, alter)
    platz.tab_oeffnen(request.session, neu_kunde.pk)
    return JsonResponse({"ok": True, "url": _platz_url(neu_kunde.pk, platz.TYP_REGISTER.get(beleg.typ, "auftraege"), beleg.pk),
                         "meldung": f"Kunde geändert, Preise auf {n} Position(en) neu." if n else "Kunde geändert."})


@require_POST
@rolle(*ROLLEN)
def verarbeiten(request, pk):
    """F12: Entwurf abschließen (Nummer vergeben) und auf Wunsch gleich den Folgebeleg anlegen."""
    d = _json_body(request)
    ziel = d.get("ziel", "")
    try:
        beleg = _beleg(pk, request.user, bearbeiten=False)
    except platz.Fehler as e:
        return _fehler(e)
    try:
        with transaction.atomic():
            if beleg.ist_entwurf:
                if not beleg.positionen.exists():
                    raise logik.BelegFehler("Der Beleg hat noch keine Positionen.")
                beleg = logik.abschliessen(beleg, request.user, kreditlimit_pruefen=True,
                                           kreditlimit_freigabe=d.get("freigabe") == "1" and hat_rolle(request.user, BUERO))
            if ziel and ziel != "abschliessen":
                if not _darf_typ(request.user, ziel):
                    raise logik.BelegFehler("Diese Belegart darfst du nicht anlegen.")
                folge = logik.weiterfuehren(beleg, ziel, request.user)
                return JsonResponse({"ok": True, "meldung": f"{beleg} abgeschlossen, {folge.get_typ_display()} angelegt.",
                                     "url": _platz_url(beleg.kunde_id, platz.TYP_REGISTER.get(ziel, "auftraege"), folge.pk)})
    except (logik.BelegFehler, BelegGesperrt) as e:
        return _fehler(e)
    return JsonResponse({"ok": True, "meldung": f"{beleg} abgeschlossen.",
                         "url": _platz_url(beleg.kunde_id, platz.TYP_REGISTER.get(beleg.typ, "auftraege"), beleg.pk)})


@require_POST
@rolle(*ROLLEN)
def anzahlen(request, pk):
    """Anzahlung zum abgeschlossenen Auftrag: Anzahlungsrechnung anlegen und abschließen (Zahlung über Kasse/Büro)."""
    d = _json_body(request)
    try:
        auftrag = _beleg(pk, request.user, bearbeiten=False)
        betrag = platz.zahl(d.get("betrag", ""))
        with transaction.atomic():
            re = logik.anzahlungsrechnung(auftrag, betrag, request.user)
            re = logik.abschliessen(re, request.user)
    except (platz.Fehler, logik.BelegFehler, BelegGesperrt, InvalidOperation) as e:
        return _fehler(e)
    return JsonResponse({"ok": True, "angezahlt": platz._e(logik.angezahlt(auftrag)),
                         "meldung": f"Anzahlungsrechnung {re.nummer} über {platz._e(betrag)} € erstellt.",
                         "rechnung": reverse("belege:detail", args=[re.pk])})


@rolle(*ROLLEN)
def verfuegbarkeit(request, pk):
    """Bestpreis-Vergleich (F6): alle Lieferantenangebote zur Position – Preisliste und Live-Abfrage.
    Kundenansicht: nur Lieferbarkeit/Lieferzeit, keine EK/Marge."""
    from einkauf import bestpreis

    try:
        beleg = _beleg(pk, request.user, bearbeiten=False)
        p = beleg.positionen.select_related("artikel", "lieferant").get(pk=request.GET.get("pos") or 0)
    except Exception:
        return _fehler("Bitte eine Artikelzeile wählen.")
    if not p.artikel_id:
        return _fehler("Bitte eine Artikelzeile wählen.")
    intern = _intern(request)
    nur_bestand = request.GET.get("nur_bestand")
    zeilen = bestpreis.angebote(p.artikel, max(p.menge, Decimal("1")), p.preis_nach_rabatt, beleg.kunde,
                                nur_bestand=None if nur_bestand is None else nur_bestand == "1")
    zeilen = bestpreis.sortieren(zeilen, request.GET.get("sort", "bester"))
    aus = []
    for a in zeilen:
        z = {"id": a["id"], "lieferant": a["lieferant_name"], "artnr": a["artnr"], "lieferbar": a["lieferbar"],
             "verfuegbar": "" if a["verfuegbar"] is None else platz._z(a["verfuegbar"]), "lieferzeit": a["tage"],
             "haupt": a["haupt"], "bester": a["bester"], "guenstigster": a["guenstigster"], "schnellster": a["schnellster"],
             "abgelaufen": a["abgelaufen"], "quelle": a["quelle"], "gewaehlt": p.lieferant_id == a["lieferant"].pk}
        if intern:
            z.update({"ek": platz._e(a["ek"]), "versand": platz._e(a["versand"]) if a["versand"] else "",
                      "mbw": platz._e(a["mindestbestellwert"]) if a["mindestbestellwert"] else "",
                      "marge": "" if a["marge"] is None else platz._z(a["marge"]) + " %",
                      "unter_ek": a["rohertrag"] is not None and a["rohertrag"] < 0})
        aus.append(z)
    return JsonResponse({"ok": True, "artikel": f"{p.artikel.artikelnummer} {p.artikel.bezeichnung}", "pos": p.pk,
                         "menge": platz._z(p.menge), "entwurf": beleg.ist_entwurf, "intern": intern,
                         "bestand": platz._z(p.artikel.bestand), "frei": platz._z(p.artikel.frei), "angebote": aus,
                         "hinweis": "Stand der Preislisten; „live“ = direkt beim Lieferanten abgefragt."})


@require_POST
@rolle(*ROLLEN)
def bestpreis(request, pk):
    """Angebot übernehmen (Lieferant + EK an die Position, VK halten oder kalkulieren) oder direkt bestellen."""
    from einkauf import bestpreis as bp

    if not _intern(request):
        return _fehler("In der Kundenansicht nicht verfügbar.", 403)
    daten = _json_body(request)
    try:
        beleg = _beleg(pk, request.user, bearbeiten=daten.get("aktion") != "bestellen")
        p = beleg.positionen.select_related("artikel").get(pk=int(daten.get("pos") or 0), artikel__isnull=False)
        angebot = int(daten.get("angebot") or 0)
        if daten.get("aktion") == "bestellen":
            b = bp.bestellen(p, angebot, request.user)
            return _antwort(beleg, request, f"In Bestellung bei {b.bestellung.lieferant} übernommen "
                                            f"({platz._z(b.menge)} × {b.lieferanten_artnr}) – unter Einkauf → Bestellungen absenden.")
        bp.uebernehmen(p, angebot, "kalkulieren" if daten.get("vk") == "kalkulieren" else "halten", request.user)
        return _antwort(beleg, request, "Lieferant und EK übernommen.")
    except (platz.Fehler, bp.BestpreisFehler) as e:
        return _fehler(e)
    except (ValueError, Position.DoesNotExist):
        return _fehler("Position nicht gefunden.")


@rolle(*ROLLEN)
def anfrage(request, pk):
    """Anfrage an Lieferanten: E-Mail-Entwurf (mailto) je Lieferant für die gewählten Positionen."""
    from urllib.parse import quote

    try:
        beleg = _beleg(pk, request.user, bearbeiten=False)
    except platz.Fehler as e:
        return _fehler(e)
    ids = [x for x in request.GET.get("pos", "").split(",") if x.isdigit()]
    qs = beleg.positionen.filter(artikel__isnull=False, ist_pfand=False).select_related("artikel__hauptlieferant")
    if ids:
        qs = qs.filter(pk__in=ids)
    je = {}
    for p in qs:
        l = p.artikel.hauptlieferant
        if l is None:
            continue
        je.setdefault(l, []).append(p)
    mails = []
    for l, ps in je.items():
        zeilen = "\n".join(f"{platz._z(p.menge)} × {p.artikel.herstellernummer or p.artikelnummer} {p.artikel.bezeichnung}"
                           for p in ps)
        text = f"Guten Tag,\n\nbitte nennen Sie uns Preis und Liefertermin für:\n\n{zeilen}\n\nVielen Dank!"
        mails.append({"lieferant": str(l), "email": l.email_bestellung or "",
                      "mailto": f"mailto:{l.email_bestellung or ''}?subject={quote('Anfrage ' + timezone.localdate().strftime('%d.%m.%Y'))}"
                                f"&body={quote(text)}"})
    if not mails:
        return _fehler("Für die gewählten Positionen ist kein Hauptlieferant hinterlegt.")
    return JsonResponse({"ok": True, "mails": mails})
