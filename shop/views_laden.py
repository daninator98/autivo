"""Öffentliche Shop-Seiten auf der Domain der Firma (urlconf shop.urls_host, Firma über den Host bestimmt).

Strikte Trennung: die Datenbank ist bereits die der Firma (MandantMiddleware); hier wird nie eine andere Firma gelesen.
Anmeldung nur für Kundenkonten (Portalzugang) – Mitarbeiter sehen den Shop nur über die Vorschau.
"""
import functools
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.core.cache import cache
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from artikel.models import Artikel
from kern.models import Firma

from . import bestellung as bs
from . import hosts, katalog
from .models import PFLICHTSEITEN, Merkposten, Shopanfrage, Shopbestellung, Shopeinstellung


def _ip(request):
    return (request.META.get("HTTP_X_FORWARDED_FOR") or request.META.get("REMOTE_ADDR") or "?").split(",")[0].strip()


def begrenzt(request, art, anzahl=10, sekunden=600):
    """Einfache Bremse gegen Spam/Raten: True, wenn diese IP für `art` schon zu oft war."""
    schluessel = f"shopbremse:{art}:{_ip(request)}"
    n = cache.get(schluessel, 0) + 1
    cache.set(schluessel, n, sekunden)
    return n > anzahl


def shop_status(request, e):
    """-> (online: bool, grund) für die echte Domain."""
    from plattform import module
    from plattform.models import ShopDomain

    if module.zugriff("shop", request.mandant) != module.VOLL:
        return False, "modul"
    if not e.online or e.pflicht_fehlt():
        return False, "offline"
    sd = request.shop.domain
    if sd is None or sd.status != ShopDomain.VERBUNDEN:
        return False, "domain"
    return True, ""


def laden(view):
    @functools.wraps(view)
    def huelle(request, *args, **kwargs):
        sh = getattr(request, "shop", None)
        if sh is None:
            raise Http404
        e = Shopeinstellung.laden()
        request.shop_einstellung = e
        request.vorschau = sh.vorschau
        if sh.vorschau:
            if sh.domain is not None and sh.domain.status == sh.domain.VERBUNDEN:
                return HttpResponseRedirect(f"https://{sh.domain.domain}{request.get_full_path()}")
            if not hosts.vorschau_erlaubt(request, sh.mandant.nr):
                antwort = render(request, "shop/laden/hinweis.html", {
                    "titel": "Vorschau", "text": "Diese Vorschau ist nur für Mitarbeiter der Firma. Bitte in Autivo unter "
                    "„Shop“ → „Vorschau öffnen“ aufrufen."}, status=403)
                antwort["X-Robots-Tag"] = "noindex, nofollow"
                return antwort
        else:
            online, grund = shop_status(request, e)
            if not online:
                text = {"modul": "Dieser Shop ist derzeit nicht verfügbar.",
                        "domain": "Dieser Shop wird gerade eingerichtet.",
                        "offline": "Dieser Shop ist noch nicht online."}[grund]
                antwort = render(request, "shop/laden/hinweis.html", {"titel": "Bald geöffnet", "text": text}, status=503)
                antwort["X-Robots-Tag"] = "noindex, nofollow"
                return antwort
        request.shop_kunde = _kunde(request)
        antwort = view(request, *args, **kwargs)
        if sh.vorschau:
            antwort["X-Robots-Tag"] = "noindex, nofollow"
        return antwort
    return huelle


def _kunde(request):
    from portal.middleware import portal_zugang

    z = portal_zugang(request.user)
    return z.kunde if z is not None and z.aktiv and z.kunde.aktiv else None


def _kopf(request, **extra):
    e = request.shop_einstellung
    firma = Firma.laden()
    korb = bs.korb(request)
    merk = (Merkposten.objects.filter(benutzer=request.user).count() if request.shop_kunde
            else len(request.session.get("shop_merk", [])))
    from plattform import module

    termin_url = ""
    if module.zugriff("online_termine", request.mandant) == module.VOLL and _app_url():
        termin_url = f"{_app_url()}/f/{request.mandant.kennung}/termin/" if request.mandant else ""
    basis = {"e": e, "firma": firma, "shopname": e.titel or firma.name, "korb_anzahl": len(korb), "merk_anzahl": merk,
             "kunde": request.shop_kunde, "b2b": katalog.ist_geschaeftskunde(request.shop_kunde), "vorschau": request.vorschau,
             "pflichtseiten": PFLICHTSEITEN, "termin_url": termin_url, "fahrzeugauswahl": _fahrzeugauswahl(),
             "kanonisch": _kanonisch(request), "autivo_url": hosts.zurueck_adresse(request) if request.vorschau else ""}
    basis.update(extra)
    return basis


def _app_url():
    from django.conf import settings

    return settings.AUTIVO_APP_URL


def _fahrzeugauswahl():
    """Fahrzeugauswahl erst mit lizenzierten Katalogdaten (TecDoc o. Ä.) – bis dahin ausgeblendet."""
    from einkauf import katalog as teilekatalog

    try:
        return bool(teilekatalog.verfuegbar())
    except Exception:  # noqa: BLE001
        return False


def _kanonisch(request):
    sh = request.shop
    if sh.domain is not None:
        return f"https://{sh.domain.domain}{request.path}"
    return ""


def _seite(request, vorlage, **kontext):
    return render(request, f"shop/laden/{vorlage}", _kopf(request, **kontext))


# --- Katalog ------------------------------------------------------------------------------------------------------

@laden
def start(request):
    e = request.shop_einstellung
    neu = katalog.zeilen(katalog.sichtbar(e).order_by("-pk"), request.shop_kunde, e, limit=8)
    return _seite(request, "start.html", kategorien=katalog.kategorien()[:24], neu=neu)


@laden
def suche(request):
    e = request.shop_einstellung
    q = (request.GET.get("q") or "").strip()[:100]
    qs = katalog.sichtbar(e)
    titel = "Alle Artikel"
    if q:
        qs, titel = katalog.suchen(q, qs), f"Suche: {q}"
    return _liste(request, qs, titel, q=q)


@laden
def kategorie(request, slug):
    name = katalog.kategorie_name(slug)
    if name is None:
        raise Http404
    return _liste(request, katalog.sichtbar(request.shop_einstellung).filter(warengruppe=name), name, kategorie=slug)


PRO_SEITE = 48


def _ohne_seite(request):
    q = request.GET.copy()
    q.pop("seite", None)
    return q.urlencode()


def _liste(request, qs, titel, **extra):
    e = request.shop_einstellung
    hersteller = request.GET.get("hersteller", "")[:100]
    sort = request.GET.get("sort", "relevanz")
    hersteller_liste = katalog.hersteller_liste(qs)
    reihenfolge = {"preis": "vk_netto", "preis_ab": "-vk_netto", "name": "bezeichnung"}.get(sort, "artikelnummer")
    qs = katalog.filtern(qs, hersteller).order_by(reihenfolge, "pk")
    gesamt = qs.count()
    seiten = max(1, -(-gesamt // PRO_SEITE))
    seite = min(max(1, int(request.GET["seite"]) if (request.GET.get("seite") or "").isdigit() else 1), seiten)
    zeilen = katalog.zeilen(qs[(seite - 1) * PRO_SEITE:], request.shop_kunde, e, sort,
                            nur_lager=request.GET.get("lager") == "1", limit=PRO_SEITE)
    extra.update(gesamt=gesamt, seite=seite, seiten=seiten, vor=seite - 1 if seite > 1 else None,
                 weiter=seite + 1 if seite < seiten else None, parameter=_ohne_seite(request))
    ansicht = request.GET.get("ansicht") or request.COOKIES.get("shop_ansicht") or "kacheln"
    antwort = _seite(request, "liste.html", titel=titel, zeilen=zeilen, hersteller_liste=hersteller_liste,
                     hersteller=hersteller, sort=sort, sortierungen=katalog.SORTIERUNGEN,
                     ansicht="liste" if ansicht == "liste" else "kacheln", lager=request.GET.get("lager") == "1", **extra)
    if request.GET.get("ansicht") in ("liste", "kacheln"):
        antwort.set_cookie("shop_ansicht", request.GET["ansicht"], max_age=365 * 86400, samesite="Lax")
    return antwort


def _artikel_sichtbar(pk):
    a = katalog.sichtbar().filter(pk=pk).first()
    if a is None:
        raise Http404
    return a


@laden
def artikel(request, pk, slug=""):
    a = _artikel_sichtbar(pk)
    if slug != slugify(a.bezeichnung)[:80]:
        return redirect("shop_laden:artikel", pk=a.pk, slug=slugify(a.bezeichnung)[:80] or "a", permanent=True)
    e = request.shop_einstellung
    dazu = [(x, katalog.preis(x, request.shop_kunde), katalog.ampel(x, e)) for x in katalog.oft_zusammen(a)]
    return _seite(request, "artikel.html", a=a, preis=katalog.preis(a, request.shop_kunde), ampel=katalog.ampel(a, e),
                  vergleich=katalog.vergleichsnummern(a), dazu=dazu)


# --- Warenkorb & Merkzettel -----------------------------------------------------------------------------------------

@require_POST
@laden
def korb_legen(request):
    a = _artikel_sichtbar(request.POST.get("artikel") or 0)
    bs.legen(request, a, bs.menge_lesen(request.POST.get("menge"), "1") or Decimal("1"))
    messages.success(request, f"„{a.bezeichnung}“ liegt im Warenkorb.")
    return redirect(request.POST.get("weiter") if (request.POST.get("weiter") or "").startswith("/") else "shop_laden:warenkorb")


@laden
def warenkorb(request):
    if request.method == "POST":
        for schluessel, wert in request.POST.items():
            if schluessel.startswith("menge_") and schluessel[6:].isdigit():
                bs.setzen(request, schluessel[6:], bs.menge_lesen(wert, "0"))
        if request.POST.get("weg", "").isdigit():
            bs.setzen(request, request.POST["weg"], Decimal("0"))
        return redirect("shop_laden:warenkorb")
    pos, summen = bs.positionen(request, request.shop_kunde, request.shop_einstellung)
    return _seite(request, "warenkorb.html", positionen=pos, summen=summen)


@laden
def merkzettel(request):
    kunde = request.shop_kunde
    liste = request.GET.get("liste") or "Merkzettel"
    if request.method == "POST":
        a = _artikel_sichtbar(request.POST.get("artikel") or 0)
        weg = request.POST.get("aktion") == "weg"
        if kunde:
            ziel = (request.POST.get("liste") or liste).strip()[:60] or "Merkzettel"
            if weg:
                Merkposten.objects.filter(benutzer=request.user, liste=ziel, artikel=a).delete()
            else:
                Merkposten.objects.get_or_create(benutzer=request.user, liste=ziel, artikel=a)
        else:
            merk = [x for x in request.session.get("shop_merk", []) if x != a.pk]
            request.session["shop_merk"] = merk if weg else (merk + [a.pk])[-100:]
        if request.POST.get("aktion") == "in_korb":
            bs.legen(request, a, Decimal("1"))
        messages.success(request, "Merkzettel aktualisiert.")
        return redirect(request.POST.get("weiter") if (request.POST.get("weiter") or "").startswith("/") else "shop_laden:merkzettel")
    if kunde:
        listen = sorted(set(Merkposten.objects.filter(benutzer=request.user).values_list("liste", flat=True))) or ["Merkzettel"]
        ids = list(Merkposten.objects.filter(benutzer=request.user, liste=liste).values_list("artikel", flat=True))
    else:
        listen, ids = ["Merkzettel"], request.session.get("shop_merk", [])
    e = request.shop_einstellung
    zeilen = [(a, katalog.preis(a, kunde), katalog.ampel(a, e)) for a in katalog.sichtbar(e).filter(pk__in=ids)]
    return _seite(request, "merkzettel.html", zeilen=zeilen, listen=listen, liste=liste)


# --- Kasse ----------------------------------------------------------------------------------------------------------

@laden
def kasse(request):
    e = request.shop_einstellung
    kunde = request.shop_kunde
    pos, summen = bs.positionen(request, kunde, e)
    if not pos:
        return redirect("shop_laden:warenkorb")
    lieferart = request.POST.get("lieferart") or request.GET.get("lieferart") or (
        Shopbestellung.ABHOLUNG if e.abholung else Shopbestellung.VERSAND)
    daten = {k: (request.POST.get(k) or "").strip() for k in
             ("name", "email", "telefon", "strasse", "plz", "ort", "zahlart", "kommission", "hinweis", "gutschein")}
    if request.method == "GET" and kunde is not None:
        daten.update(name=kunde.name, email=kunde.email, telefon=kunde.telefon or kunde.mobil, strasse=kunde.strasse,
                     plz=kunde.plz, ort=kunde.ort)
    daten["lieferart"] = lieferart
    fehler = ""
    if request.method == "POST" and request.POST.get("absenden"):
        if request.POST.get("website"):  # Honigtopf gegen Bots
            raise Http404
        if begrenzt(request, "bestellen", 8, 600):
            fehler = "Zu viele Bestellversuche – bitte in einigen Minuten erneut versuchen."
        elif not request.POST.get("agb"):
            fehler = "Bitte AGB und Widerrufsbelehrung bestätigen."
        else:
            try:
                b = bs.bestellen((pos, summen), daten, kunde=kunde,
                                 benutzer=request.user if request.user.is_authenticated else None, einstellung=e)
            except bs.BestellFehler as f:
                fehler = str(f)
            else:
                bs.leeren(request)
                if b.zahlart == "online":
                    from . import zahlung

                    try:
                        return redirect(zahlung.starten(b, e, f"{request.scheme}://{request.get_host()}"))
                    except zahlung.ZahlungFehler as f:
                        messages.error(request, f"Online-Zahlung gerade nicht möglich ({f}). Ihre Bestellung ist "
                                                "eingegangen – wir melden uns.")
                return redirect("shop_laden:bestellung", token=b.token)
    versand = bs.versandkosten(e, lieferart, summen["brutto"])
    versand_preis = bs.versandkosten(e, Shopbestellung.VERSAND, summen["brutto"])
    return _seite(request, "kasse.html", versand_preis=versand_preis, positionen=pos, summen=summen, daten=daten, fehler=fehler, versand=versand,
                  gesamt=summen["brutto"] + summen["pfand_brutto"] + versand,
                  zahlarten=bs.zahlarten(e, kunde, lieferart))


@laden
def bestellung(request, token):
    b = get_object_or_404(Shopbestellung.objects.select_related("beleg"), token=token)
    return _seite(request, "bestellung.html", b=b, positionen=b.beleg.positionen.order_by("pos") if b.beleg_id else [],
                  sendungen=b.beleg.sendungen.all() if b.beleg_id else [], bezahlt_zurueck=request.GET.get("bezahlt"))


@laden
def zahlung_simulieren(request, token):
    from . import zahlung

    b = get_object_or_404(Shopbestellung, token=token, zahlart="online")
    if zahlung.modus(request.shop_einstellung) != "simulation":
        raise Http404
    if request.method == "POST":
        zahlung.bezahlt(b, ref="SIMULATION")
        messages.success(request, "Testzahlung erfolgreich (Simulation – es wurde kein Geld bewegt).")
        return redirect("shop_laden:bestellung", token=b.token)
    return _seite(request, "zahlung_simulation.html", b=b)


def stripe_webhook(request):
    """Zahlungsbestätigung von Stripe (Connect) – Signatur mit SHOP_STRIPE_WEBHOOK_SECRET geprüft."""
    import json

    from django.conf import settings

    from . import zahlung

    if request.method != "POST" or not settings.SHOP_STRIPE_WEBHOOK_SECRET:
        raise Http404
    if not zahlung.stripe_signatur_ok(request.META.get("HTTP_STRIPE_SIGNATURE", ""), request.body,
                                      settings.SHOP_STRIPE_WEBHOOK_SECRET):
        return HttpResponse(status=400)
    ereignis = json.loads(request.body.decode() or "{}")
    if ereignis.get("type") == "checkout.session.completed":
        objekt = ereignis.get("data", {}).get("object", {})
        token = (objekt.get("metadata") or {}).get("bestellung", "")
        b = Shopbestellung.objects.filter(token=token).first()
        if b is not None and objekt.get("payment_status") == "paid":
            zahlung.bezahlt(b, ref=objekt.get("id", ""))
    return HttpResponse("ok")


# --- Konto (Kundenkonto = Portalzugang) -----------------------------------------------------------------------------

@laden
def anmelden(request):
    from portal.middleware import portal_zugang

    fehler = ""
    if request.method == "POST":
        if begrenzt(request, "anmelden", 10, 600):
            fehler = "Zu viele Versuche – bitte später erneut."
        else:
            user = authenticate(request, username=request.POST.get("benutzer", "").strip(), password=request.POST.get("passwort", ""))
            z = portal_zugang(user)
            if user is None or z is None or not z.aktiv:
                fehler = "Benutzername oder Passwort falsch."
            else:
                korb = bs.korb(request).copy()
                login(request, user)
                request.session[bs.KORB] = korb
                return redirect(request.POST.get("weiter") if (request.POST.get("weiter") or "").startswith("/") else "shop_laden:konto")
    return _seite(request, "anmelden.html", fehler=fehler, weiter=request.GET.get("weiter", ""))


@laden
def registrieren(request):
    from django.contrib.auth.models import User
    from django.contrib.auth.password_validation import ValidationError, validate_password

    from kunden.models import Kunde
    from portal.models import PortalZugang

    fehler, daten = "", {k: (request.POST.get(k) or "").strip() for k in ("name", "email", "strasse", "plz", "ort", "telefon")}
    if request.method == "POST":
        if request.POST.get("website") or begrenzt(request, "registrieren", 5, 3600):
            fehler = "Bitte später erneut versuchen."
        elif not (daten["name"] and daten["email"] and "@" in daten["email"]):
            fehler = "Bitte Name und E-Mail angeben."
        elif User.objects.filter(username__iexact=daten["email"]).exists():
            fehler = "Für diese E-Mail gibt es schon ein Konto – bitte anmelden."
        elif request.POST.get("passwort") != request.POST.get("passwort2"):
            fehler = "Die Passwörter stimmen nicht überein."
        else:
            try:
                validate_password(request.POST.get("passwort", ""))
            except ValidationError as f:
                fehler = " ".join(f.messages)
            else:
                with transaction.atomic():
                    kunde = Kunde.objects.create(typ=Kunde.PRIVAT, name=daten["name"][:200], email=daten["email"],
                                                 strasse=daten["strasse"][:200], plz=daten["plz"][:10], ort=daten["ort"][:100],
                                                 telefon=daten["telefon"][:50], notiz="Shop-Konto")
                    user = User.objects.create_user(daten["email"][:150], email=daten["email"],
                                                    password=request.POST["passwort"])
                    PortalZugang.objects.create(user=user, kunde=kunde)
                korb = bs.korb(request).copy()
                login(request, user, backend="django.contrib.auth.backends.ModelBackend")
                request.session[bs.KORB] = korb
                messages.success(request, "Konto angelegt – willkommen!")
                return redirect("shop_laden:konto")
    return _seite(request, "registrieren.html", fehler=fehler, daten=daten)


@require_POST
@laden
def abmelden(request):
    logout(request)
    return redirect("shop_laden:start")


def _konto(view):
    @functools.wraps(view)
    def huelle(request, *args, **kwargs):
        if request.shop_kunde is None:
            return redirect(f"{reverse('shop_laden:anmelden')}?weiter={request.path}")
        return view(request, *args, **kwargs)
    return laden(huelle)


@_konto
def konto(request):
    from belege.models import Beleg

    kunde = request.shop_kunde
    belege = Beleg.objects.filter(kunde=kunde).exclude(typ__in=[Beleg.ANGEBOT]).filter(
        status=Beleg.ABGESCHLOSSEN).order_by("-datum", "-pk")[:30]
    from touren.models import Tour

    return _seite(request, "konto.html", bestellungen=Shopbestellung.objects.filter(kunde=kunde)[:20], belege=belege,
                  tour=kunde.wunschtour if getattr(kunde, "wunschtour_id", None) else None,
                  touren_aktiv=Tour.objects.exists())


@_konto
def beleg_pdf(request, pk):
    """Rechnung/Lieferschein des eigenen Kontos: Druckansicht (PDF über den Browser) bzw. E-Rechnung."""
    from belege.models import Beleg
    from belege.views import druck_kontext

    b = get_object_or_404(Beleg, pk=pk, kunde=request.shop_kunde, status=Beleg.ABGESCHLOSSEN)
    if request.GET.get("format") == "xrechnung" and b.typ == Beleg.RECHNUNG:
        from belege.erechnung import xrechnung

        antwort = HttpResponse(xrechnung(b), content_type="application/xml; charset=utf-8")
        antwort["Content-Disposition"] = f'attachment; filename="{b.nummer}.xml"'
        return antwort
    return render(request, "belege/druck.html", druck_kontext(b))


@require_POST
@_konto
def nachbestellen(request, pk):
    from belege.models import Beleg

    b = get_object_or_404(Beleg, pk=pk, kunde=request.shop_kunde)
    n = bs.nachbestellen(request, b, request.shop_kunde)
    messages.success(request, f"{n} Artikel in den Warenkorb gelegt.")
    return redirect("shop_laden:warenkorb")


@_konto
def schnellbestellung(request):
    if request.method == "POST":
        gelegt, fehlt = bs.schnellbestellung(request, request.POST.get("zeilen", ""))
        if gelegt:
            messages.success(request, f"{gelegt} Position(en) in den Warenkorb gelegt.")
        if fehlt:
            messages.error(request, "Nicht gefunden: " + ", ".join(fehlt[:20]))
        return redirect("shop_laden:warenkorb" if gelegt else "shop_laden:schnellbestellung")
    return _seite(request, "schnellbestellung.html")


# --- Recht, Widerruf, Rücksendung, SEO ---------------------------------------------------------------------------------

@laden
def recht(request, seite):
    if seite not in dict(PFLICHTSEITEN):
        raise Http404
    return _seite(request, "recht.html", seite_titel=dict(PFLICHTSEITEN)[seite], text=request.shop_einstellung.seite(seite),
                  seite=seite)


@laden
def anfrage(request, art):
    """Widerrufsformular bzw. Rücksendung ohne Login (Rücksendung legt im Büro eine Reklamation an)."""
    if art not in (Shopanfrage.WIDERRUF, Shopanfrage.RETOURE):
        raise Http404
    fehler, daten = "", {k: (request.POST.get(k) or "").strip() for k in ("bestellnummer", "name", "email", "text")}
    if request.method == "POST":
        if request.POST.get("website") or begrenzt(request, "anfrage", 5, 3600):
            fehler = "Bitte später erneut versuchen."
        elif not (daten["name"] and "@" in daten["email"]):
            fehler = "Bitte Name und E-Mail angeben."
        else:
            from . import mails

            b = Shopbestellung.objects.filter(nummer__iexact=daten["bestellnummer"], email__iexact=daten["email"]).first()
            a = Shopanfrage.objects.create(art=art, bestellnummer=daten["bestellnummer"][:30], bestellung=b,
                                           name=daten["name"][:200], email=daten["email"], text=daten["text"][:3000])
            if art == Shopanfrage.RETOURE:
                from einkauf import reklamation

                a.reklamation = reklamation.anlegen(None, bezeichnung=f"Shop-Rücksendung {a.bestellnummer or ''}".strip()[:300],
                                                    kunde=b.kunde if b else None, kundenbeleg=b.beleg if b else None,
                                                    beschreibung=f"{a.name} ({a.email}):\n{a.text}")
                a.save(update_fields=["reklamation"])
            transaction.on_commit(lambda: mails.anfrage_eingang(a))
            return _seite(request, "hinweis_innen.html", titel="Vielen Dank",
                          text=f"Ihre {a.get_art_display()} ist eingegangen. Sie erhalten eine Bestätigung per E-Mail.")
    return _seite(request, "anfrage.html", art=art, daten=daten, fehler=fehler,
                  art_titel="Widerruf erklären" if art == Shopanfrage.WIDERRUF else "Rücksendung anmelden")


def robots(request):
    sh = getattr(request, "shop", None)
    if sh is None or sh.vorschau:
        return HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")
    return HttpResponse(f"User-agent: *\nDisallow: /warenkorb/\nDisallow: /kasse/\nDisallow: /konto/\n"
                        f"Sitemap: https://{request.get_host()}/sitemap.xml\n", content_type="text/plain")


@laden
def sitemap(request):
    basis = f"https://{request.get_host()}"
    urls = [basis + "/"] + [f"{basis}/kategorie/{s}/" for s, _, _ in katalog.kategorien()]
    for pk, bez in katalog.sichtbar(request.shop_einstellung).values_list("pk", "bezeichnung")[:20000]:
        urls.append(f"{basis}/artikel/{pk}-{slugify(bez)[:80] or 'a'}/")
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    xml += [f"<url><loc>{u}</loc></url>" for u in urls]
    xml.append("</urlset>")
    antwort = HttpResponse("\n".join(xml), content_type="application/xml")
    antwort["Cache-Control"] = "public, max-age=3600"
    return antwort


def vorschau_einloesen(request, token):
    """Signierter Link aus Autivo → Vorschau-Cookie für diesen Shop (12 Std.)."""
    sh = getattr(request, "shop", None)
    d = hosts.vorschau_token_lesen(token)
    if sh is None or not sh.vorschau or d is None or d.get("m") != sh.mandant.nr:
        raise Http404
    antwort = redirect("/")
    antwort.set_cookie(hosts.VORSCHAU_COOKIE, hosts.vorschau_cookie(d["m"], d["u"], d.get("z", "")), max_age=12 * 3600, httponly=True,
                       samesite="Lax", secure=request.is_secure())
    return antwort


def artikel_bild(request, pk):
    """Produktbild nur für sichtbare Artikel."""
    from kern.views import datei

    a = get_object_or_404(Artikel, pk=pk, aktiv=True, im_shop=True)
    if not a.bild:
        raise Http404
    return datei(request, a.bild.name)
