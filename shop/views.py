"""Shop einrichten (in Autivo, App „Shop“): Status, Einstellungen, Rechtliches, Zahlung, Domain-Assistent, Vorschau,
Bestellungen und Anfragen. Öffentliche Shop-Seiten: views_laden.py."""
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from kern.rollen import BUERO, CHEF, THEKE, rolle

from . import domains, hosts, mails, zahlung
from .forms import AllgemeinForm, RechtForm, ZahlungForm
from .models import Shopanfrage, Shopbestellung, Shopeinstellung


def _mandant(request):
    return getattr(request, "mandant", None)


def _domains(request):
    from plattform.models import ShopDomain

    m = _mandant(request)
    return list(ShopDomain.objects.filter(mandant=m)) if m is not None else []


def _haupt(request):
    return next((d for d in _domains(request) if d.haupt), None)


def status_liste(request, e):
    from plattform.models import ShopDomain

    haupt = _haupt(request)
    fehlt = e.pflicht_fehlt()
    return [
        ("Pflichtseiten ausgefüllt", not fehlt, "Es fehlen: " + ", ".join(fehlt) if fehlt else "Impressum, AGB, Widerruf, Datenschutz, Versand"),
        ("Domain verbunden", bool(haupt and haupt.status == ShopDomain.VERBUNDEN),
         f"{haupt.domain}: {haupt.get_status_display()}" if haupt else "Noch keine Domain eingetragen"),
        ("Zahlung", e.zahlung_vorkasse or e.zahlung_abholung or bool(e.zahlung_online),
         "Online-Zahlung: " + ({"stripe": "Stripe", "mollie": "Mollie", "simulation": "Testmodus (Simulation)"}[zahlung.modus(e)]
                               if e.zahlung_online else "aus")),
        ("Shop online geschaltet", e.online, "Schalter unter „Allgemein“"),
    ]


def _basis(request, aktiv, **extra):
    e = Shopeinstellung.laden()
    m = _mandant(request)
    k = {"e": e, "aktiv": aktiv, "haupt": _haupt(request), "vorschau_host": hosts.vorschau_host(m) if m else "",
         "neue_anfragen": Shopanfrage.objects.filter(erledigt=False).count(),
         "neue_bestellungen": Shopbestellung.objects.filter(status=Shopbestellung.NEU).count()}
    k.update(extra)
    return k


@rolle(CHEF, BUERO)
def start(request):
    e = Shopeinstellung.laden()
    if request.method == "POST" and request.POST.get("aktion") in ("online", "offline"):
        if request.POST["aktion"] == "online":
            fehlt = [n for n, ok, _ in status_liste(request, e)[:2] if not ok]
            if fehlt:
                messages.error(request, "Noch nicht möglich: " + ", ".join(fehlt) + ".")
                return redirect("shop:start")
        e.online = request.POST["aktion"] == "online"
        e.save(update_fields=["online"])
        messages.success(request, "Shop ist jetzt online." if e.online else "Shop ist offline.")
        return redirect("shop:start")
    haupt = _haupt(request)
    url = f"https://{haupt.domain}/" if haupt else ""
    return render(request, "shop/start.html", _basis(
        request, "start", status=status_liste(request, e), shop_url=url,
        einbetten=f'<a href="{url}" style="display:inline-block;padding:12px 20px;background:#1f5fae;color:#fff;'
                  f'border-radius:8px;text-decoration:none;font-weight:600">🛒 Zum Online-Shop</a>' if url else ""))


def _formular(request, form_klasse, aktiv, titel, vorlage="shop/formular.html"):
    e = Shopeinstellung.laden()
    form = form_klasse(request.POST or None, request.FILES or None, instance=e)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Gespeichert.")
        return redirect(request.path)
    return render(request, vorlage, _basis(request, aktiv, form=form, titel=titel))


@rolle(CHEF, BUERO)
def allgemein(request):
    return _formular(request, AllgemeinForm, "allgemein", "Allgemein & Startseite")


@rolle(CHEF, BUERO)
def recht(request):
    return _formular(request, RechtForm, "recht", "Rechtliche Seiten (Pflicht vor dem Online-Schalten)")


@rolle(CHEF)
def zahlung_seite(request):
    return _formular(request, ZahlungForm, "zahlung", "Zahlungsarten")


@rolle(CHEF, BUERO)
def domain(request):
    m = _mandant(request)
    if m is None:
        return render(request, "shop/domain.html", _basis(request, "domain", ohne_plattform=True))
    if request.method == "POST":
        aktion = request.POST.get("aktion")
        try:
            if aktion == "anlegen":
                sd = domains.anlegen(m, request.POST.get("domain", ""))
                messages.success(request, f"{sd.domain} eingetragen – jetzt beim Domain-Anbieter den DNS-Eintrag setzen.")
            else:
                from plattform.models import ShopDomain

                sd = get_object_or_404(ShopDomain, pk=request.POST.get("sd") or 0, mandant=m)
                if aktion == "pruefen":
                    domains.pruefen(sd)
                    messages.info(request, f"{sd.domain}: {sd.get_status_display()} – {sd.meldung}")
                elif aktion == "haupt":
                    domains.haupt_setzen(sd)
                    messages.success(request, f"{sd.domain} ist jetzt die Hauptdomain; weitere leiten dorthin um.")
                elif aktion == "entfernen":
                    domains.entfernen(sd)
                    messages.success(request, "Domain entfernt.")
        except domains.DomainFehler as f:
            messages.error(request, str(f))
        return redirect("shop:domain")
    anbieter = request.GET.get("anbieter", "ionos")
    liste = _domains(request)
    beispiel = (_haupt(request).domain if liste else "www.ihr-teileshop.de")
    name, schritte = domains.anleitung(beispiel, anbieter)
    from django.conf import settings

    return render(request, "shop/domain.html", _basis(
        request, "domain", domains=liste, anbieter=anbieter, anbieter_liste=[(k, v[0]) for k, v in domains.ANBIETER.items()],
        anbieter_name=name, schritte=schritte, ziel=settings.AUTIVO_SHOP_ZIEL, server_ip=settings.AUTIVO_SERVER_IP,
        apex=domains.ist_apex(beispiel)))


@rolle(CHEF, BUERO, THEKE)
def vorschau(request):
    m = _mandant(request)
    host = hosts.vorschau_host(m) if m else ""
    if not host:
        messages.error(request, "Vorschau ist erst mit eingerichteter Autivo-Domain (AUTIVO_SHOP_DOMAIN) möglich.")
        return redirect("shop:start")
    zurueck = f"{request.scheme}://{request.get_host()}"
    return redirect(f"https://{host}/_vorschau/{hosts.vorschau_token(m.nr, request.user.pk, zurueck)}/")


@rolle(CHEF, BUERO, THEKE)
def bestellungen(request):
    status = request.GET.get("status", "")
    qs = Shopbestellung.objects.select_related("beleg", "kunde")
    if status in dict(Shopbestellung.STATUS):
        qs = qs.filter(status=status)
    return render(request, "shop/bestellungen.html", _basis(request, "bestellungen", liste=qs[:200], status=status,
                                                            stati=Shopbestellung.STATUS))


@require_POST
@rolle(CHEF, BUERO, THEKE)
def bestellung_status(request, pk):
    from django.utils import timezone

    b = get_object_or_404(Shopbestellung.objects.select_related("beleg"), pk=pk)
    neu = request.POST.get("status")
    if neu not in dict(Shopbestellung.STATUS):
        raise Http404
    if neu == Shopbestellung.BEZAHLT:
        zahlung.bezahlt(b, ref=f"manuell {request.user}")
    else:
        b.status, b.status_seit = neu, timezone.now()
        b.save(update_fields=["status", "status_seit"])
    sendung = None
    if b.beleg_id:
        from belege.models import Beleg, Sendung

        ids = [b.beleg_id] + list(Beleg.objects.filter(vorgaenger=b.beleg_id).values_list("pk", flat=True))
        sendung = Sendung.objects.filter(beleg_id__in=ids).order_by("-pk").first()
    mails.status(b, sendung)
    messages.success(request, f"{b.nummer}: {b.get_status_display()}" + (" – Kunde per E-Mail informiert." if neu in (
        Shopbestellung.VERSENDET, Shopbestellung.ABHOLBEREIT) else ""))
    return redirect(request.POST.get("weiter") or reverse("shop:bestellungen"))


@rolle(CHEF, BUERO, THEKE)
def anfragen(request):
    if request.method == "POST" and (request.POST.get("erledigt") or "").isdigit():
        Shopanfrage.objects.filter(pk=request.POST["erledigt"]).update(erledigt=True)
        return redirect("shop:anfragen")
    return render(request, "shop/anfragen.html", _basis(request, "anfragen", liste=Shopanfrage.objects.select_related(
        "bestellung", "reklamation")[:200]))
