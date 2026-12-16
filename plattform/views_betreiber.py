"""Betreiber-Bereich /betreiber/ – nur für den Plattform-Betreiber.

Strikt getrennt vom normalen Autivo-Login: eigene Zugänge (`Betreiber`, Befehl betreiber_anlegen), eigene Sitzung
(Cookie `autivo_betreiber`, Hash in der Plattform-Datenbank) und Pflicht zur Zwei-Faktor-Anmeldung (TOTP).
"""
import hashlib
import secrets
from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.hashers import check_password
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from . import abo, limit, module, preise, totp
from . import mandant as mandanten
from .models import AboRechnung, Anfrage, Betreiber, BetreiberSitzung, Buchung, Ereignis, Gutschein, Mandant, Modul

COOKIE = "autivo_betreiber"
DAUER = timedelta(hours=8)


def _hash(wert):
    return hashlib.sha256(wert.encode()).hexdigest()


def _sitzung(request):
    roh = request.COOKIES.get(COOKIE, "")
    if not roh:
        return None
    s = BetreiberSitzung.objects.select_related("betreiber").filter(schluessel_hash=_hash(roh)).first()
    if s is None or s.laeuft_ab < timezone.now() or not s.betreiber.aktiv:
        return None
    return s


def betreiber_noetig(view):
    @wraps(view)
    @never_cache
    def innen(request, *a, **kw):
        s = _sitzung(request)
        if s is None:
            return redirect("betreiber:anmelden")
        if not s.zweiter_faktor:
            return redirect("betreiber:zweiter_faktor")
        request.betreiber = s.betreiber
        return view(request, *a, **kw)
    return innen


def _log(request, art, text="", m=None):
    Ereignis.objects.create(mandant=m, wer=f"Betreiber {request.betreiber.benutzername}", art=art, text=text)


@never_cache
def anmelden(request):
    fehler = ""
    if request.method == "POST":
        name = (request.POST.get("benutzername") or "").strip()
        if limit.zu_viele(request, "betreiber", 10, 900) or limit.zu_viele(request, "betreiber_name", 5, 900, name):
            fehler = "Zu viele Versuche. Bitte in 15 Minuten erneut versuchen."
        else:
            b = Betreiber.objects.filter(benutzername=name, aktiv=True).first()
            if b is not None and check_password(request.POST.get("passwort") or "", b.passwort):
                roh = secrets.token_urlsafe(32)
                BetreiberSitzung.objects.filter(laeuft_ab__lt=timezone.now()).delete()
                BetreiberSitzung.objects.create(betreiber=b, schluessel_hash=_hash(roh), laeuft_ab=timezone.now() + DAUER)
                antwort = redirect("betreiber:zweiter_faktor")
                antwort.set_cookie(COOKIE, roh, max_age=int(DAUER.total_seconds()), httponly=True, samesite="Strict",
                                   secure=request.is_secure(), path="/betreiber/")
                return antwort
            check_password("x", "argon2$argon2id$v=19$m=102400,t=2,p=8$eA$eA")  # gleiche Laufzeit bei falschem Namen
            fehler = "Benutzername oder Passwort ist falsch."
    return render(request, "plattform/betreiber/anmelden.html", {"fehler": fehler})


@never_cache
def zweiter_faktor(request):
    s = _sitzung(request)
    if s is None:
        return redirect("betreiber:anmelden")
    b = s.betreiber
    neu = not b.totp_aktiv
    if neu and not b.totp_geheim:
        b.totp_geheim = totp.neues_geheimnis()
        b.save(update_fields=["totp_geheim"])
    fehler = ""
    if request.method == "POST":
        if limit.zu_viele(request, "betreiber_2fa", 8, 900, b.benutzername):
            fehler = "Zu viele falsche Codes."
        elif totp.pruefen(b.totp_geheim, request.POST.get("code")):
            if neu:
                b.totp_aktiv = True
            b.letzte_anmeldung = timezone.now()
            b.save()
            s.zweiter_faktor = True
            s.save(update_fields=["zweiter_faktor"])
            Ereignis.objects.create(wer=f"Betreiber {b.benutzername}", art="betreiber_anmeldung")
            return redirect("betreiber:uebersicht")
        else:
            fehler = "Der Code stimmt nicht."
    return render(request, "plattform/betreiber/zweiter_faktor.html", {
        "neu": neu, "fehler": fehler, "qr": totp.qr_svg(b.totp_geheim, b.benutzername, "Autivo Betreiber") if neu else None,
        "geheim": b.totp_geheim if neu else None})


def abmelden(request):
    s = _sitzung(request)
    if s is not None:
        s.delete()
    antwort = redirect("betreiber:anmelden")
    antwort.delete_cookie(COOKIE, path="/betreiber/")
    return antwort


def kennzahlen(heute=None):
    heute = heute or timezone.localdate()
    kunden = Mandant.objects.filter(eigenbetrieb=False)
    mrr = Decimal("0")
    for m in kunden.filter(status__in=[Mandant.AKTIV, Mandant.GEKUENDIGT]).select_related("grundpaket"):
        r = preise.fuer_mandant(m, heute)
        mrr += r["netto_nach_rabatt"] / (12 if m.intervall == Mandant.JAHR else 1)
    monat_start = heute.replace(day=1)
    return {
        "kunden": kunden.filter(status=Mandant.AKTIV).count(),
        "tests": kunden.filter(status=Mandant.TEST).count(),
        "gekuendigt": kunden.filter(status=Mandant.GEKUENDIGT).count(),
        "abgelaufen": kunden.filter(status=Mandant.ABGELAUFEN).count(),
        "mrr": preise.runden(mrr),
        "kuendigungen_monat": Ereignis.objects.filter(art="gekuendigt", zeit__date__gte=monat_start).count(),
        "neu_monat": kunden.filter(angelegt__date__gte=monat_start).count(),
        "umsatz_monat": sum((r.netto for r in AboRechnung.objects.filter(datum__gte=monat_start)), Decimal("0")),
        "anfragen": Anfrage.objects.filter(erledigt=False).count(),
    }


@betreiber_noetig
def uebersicht(request):
    q = (request.GET.get("q") or "").strip()
    status = request.GET.get("status") or ""
    firmen = Mandant.objects.select_related("grundpaket").annotate(
        addons=Count("buchungen", filter=Q(buchungen__bis__isnull=True)))
    if q:
        firmen = firmen.filter(Q(name__icontains=q) | Q(email__icontains=q) | Q(kennung__icontains=q))
    if status:
        firmen = firmen.filter(status=status)
    zeilen = []
    for m in firmen:
        r = preise.fuer_mandant(m) if not m.eigenbetrieb and m.grundpaket_id else None
        umsatz = sum((x.netto for x in m.rechnungen.all()), Decimal("0"))
        zeilen.append({"m": m, "preis": r, "umsatz": umsatz, "zugriff": module.mandant_status(m)})
    return render(request, "plattform/betreiber/uebersicht.html", {
        "zeilen": zeilen, "k": kennzahlen(), "q": q, "status": status, "stati": Mandant.STATUS,
        "anfragen": Anfrage.objects.filter(erledigt=False)[:10], "ereignisse": Ereignis.objects.select_related("mandant")[:25]})


class MandantForm(forms.ModelForm):
    class Meta:
        model = Mandant
        fields = ["name", "ansprechpartner", "email", "telefon", "grundpaket", "intervall", "rabatt_prozent", "notiz"]


@betreiber_noetig
def firma(request, nr):
    m = get_object_or_404(Mandant.objects.select_related("grundpaket"), nr=nr)
    form = MandantForm(request.POST or None, instance=m)
    form.fields["grundpaket"].queryset = Modul.objects.filter(kategorie__in=["grundpaket", "komplett"])
    if request.method == "POST":
        aktion = request.POST.get("aktion", "speichern")
        heute = timezone.localdate()
        if aktion == "speichern" and form.is_valid():
            form.save()
            _log(request, "firma_geaendert", ", ".join(form.changed_data), m)
            messages.success(request, "Gespeichert.")
        elif aktion == "test_verlaengern" and not m.eigenbetrieb:
            tage = max(1, min(90, int(request.POST.get("tage") or 14)))
            m.test_bis = max(m.test_bis or heute, heute) + timedelta(days=tage)
            m.status, m.abgelaufen_seit, m.erinnert_1, m.erinnert_7 = Mandant.TEST, None, False, False
            m.save()
            _log(request, "test_verlaengert", f"+{tage} Tage bis {m.test_bis:%d.%m.%Y}", m)
            messages.success(request, f"Testphase verlängert bis {m.test_bis:%d.%m.%Y}.")
        elif aktion == "sperren" and not m.eigenbetrieb:
            m.status = Mandant.GESPERRT
            m.save(update_fields=["status"])
            _log(request, "gesperrt", request.POST.get("grund", ""), m)
            messages.success(request, "Firma gesperrt.")
        elif aktion == "freischalten" and not m.eigenbetrieb:
            m.status = Mandant.AKTIV
            m.abgelaufen_seit, m.gekuendigt_zum = None, None
            if not m.periode_bis or m.periode_bis < heute:
                m.periode_bis = preise.periode_ende(heute, m.intervall)
            m.save()
            _log(request, "freigeschaltet", "", m)
            messages.success(request, "Firma freigeschaltet (aktiv).")
        elif aktion == "addon" and not m.eigenbetrieb:
            mod = get_object_or_404(Modul, schluessel=request.POST.get("modul"))
            try:
                abo.addon_buchen(m, mod, request.POST.get("menge") or 1, wer=f"Betreiber {request.betreiber}")
                messages.success(request, f"{mod.name} gebucht.")
            except abo.AboFehler as f:
                messages.error(request, str(f))
        elif aktion == "addon_kuendigen":
            b = get_object_or_404(Buchung, pk=request.POST.get("buchung"), mandant=m)
            abo.addon_kuendigen(m, b, wer=f"Betreiber {request.betreiber}")
            messages.success(request, f"{b.modul.name} gekündigt.")
        elif aktion == "support":
            return _support_anmelden(request, m)
        elif aktion == "daten_loeschen":
            return _daten_loeschen(request, m)
        return redirect("betreiber:firma", nr=m.nr)
    return render(request, "plattform/betreiber/firma.html", {
        "m": m, "form": form, "buchungen": m.buchungen.select_related("modul"), "zugriff": module.mandant_status(m),
        "addons": Modul.objects.filter(kategorie=Modul.ADDON), "rechnungen": m.rechnungen.all()[:24],
        "ereignisse": m.ereignisse.all()[:40], "preis": preise.fuer_mandant(m) if m.grundpaket_id else None,
        "support_erlaubt": bool(m.support_erlaubt_bis and m.support_erlaubt_bis > timezone.now())})


def _support_anmelden(request, m):
    """Support-Zugang: nur solange der Kunde ihn erlaubt hat; jeder Zugriff wird protokolliert (für den Kunden sichtbar)."""
    from django.contrib.auth import login
    from django.contrib.auth.models import Group, User

    from kern.rollen import CHEF

    from .middleware import COOKIE as FIRMA_COOKIE
    from .middleware import SUPPORT_PRAEFIX, cookie_wert

    if not m.support_erlaubt_bis or m.support_erlaubt_bis < timezone.now():
        messages.error(request, "Der Kunde hat keinen Support-Zugang erlaubt (Einstellungen → Abo & Module).")
        return redirect("betreiber:firma", nr=m.nr)
    # Für den Rest der Anfrage in die Firma wechseln – auch die Sitzung muss in deren Datenbank landen
    mandanten.umschalten(None if m.ist_haupt else m)
    u, neu = User.objects.get_or_create(username=f"{SUPPORT_PRAEFIX}{m.nr}",
                                        defaults={"first_name": "Autivo", "last_name": "Support"})
    if neu:
        u.set_unusable_password()  # nie per Passwort anmeldbar
        u.save()
        u.groups.add(Group.objects.get(name=CHEF))
    login(request, u, backend="django.contrib.auth.backends.ModelBackend")
    Ereignis.objects.create(mandant=m, wer=f"Betreiber {request.betreiber.benutzername}", art="support_zugriff",
                            text=f"Support-Anmeldung (Freigabe bis {timezone.localtime(m.support_erlaubt_bis):%d.%m.%Y %H:%M})")
    antwort = redirect("/")
    antwort.set_cookie(FIRMA_COOKIE, cookie_wert(m.nr), max_age=86400, httponly=True, samesite="Lax",
                       secure=request.is_secure())
    return antwort


def _daten_loeschen(request, m):
    """Nach Ablauf der Aufbewahrungsfrist: Datenbank der Firma endgültig löschen (nur mit Bestätigung)."""
    from .bereitstellung import datenbank_loeschen

    if m.eigenbetrieb or m.status != Mandant.ABGELAUFEN or not m.loeschen_ab or m.loeschen_ab > timezone.localdate():
        messages.error(request, "Löschen ist erst nach Ablauf der 60-Tage-Frist bei abgelaufenen Firmen möglich.")
    elif request.POST.get("bestaetigung") != m.kennung:
        messages.error(request, "Bitte zur Bestätigung die Kennung der Firma eintippen.")
    else:
        datenbank_loeschen(m)
        _log(request, "daten_geloescht", "Firmendatenbank gelöscht", m)
        messages.success(request, f"Daten von {m.name} wurden gelöscht.")
    return redirect("betreiber:firma", nr=m.nr)


class ModulForm(forms.ModelForm):
    class Meta:
        model = Modul
        fields = ["name", "kurz", "beschreibung", "preis_monat", "preis_jahr", "abhaengig_von", "inklusive_benutzer",
                  "hervorheben", "sortierung", "aktiv"]
        widgets = {"beschreibung": forms.Textarea(attrs={"rows": 2})}


@betreiber_noetig
def module_view(request):
    formulare = []
    gespeichert = False
    for mod in Modul.objects.all():
        f = ModulForm(request.POST if request.method == "POST" else None, instance=mod, prefix=mod.schluessel)
        if request.method == "POST" and f.is_valid() and f.has_changed():
            f.save()
            _log(request, "modul_geaendert", f"{mod.schluessel}: {', '.join(f.changed_data)}")
            gespeichert = True
        formulare.append((mod, f))
    if request.method == "POST":
        if gespeichert:
            messages.success(request, "Module und Preise gespeichert.")
        return redirect("betreiber:module")
    return render(request, "plattform/betreiber/module.html", {"formulare": formulare})


class GutscheinForm(forms.ModelForm):
    class Meta:
        model = Gutschein
        fields = ["code", "beschreibung", "rabatt_prozent", "gueltig_bis", "max_einloesungen", "aktiv"]
        widgets = {"gueltig_bis": forms.DateInput(attrs={"type": "date"})}


@betreiber_noetig
def gutscheine(request):
    form = GutscheinForm(request.POST or None)
    if request.method == "POST":
        if request.POST.get("aus"):
            Gutschein.objects.filter(pk=request.POST["aus"]).update(aktiv=False)
            return redirect("betreiber:gutscheine")
        if form.is_valid():
            g = form.save(commit=False)
            g.code = g.code.strip().upper()
            g.save()
            _log(request, "gutschein", f"{g.code} {g.rabatt_prozent} %")
            messages.success(request, f"Gutschein {g.code} angelegt.")
            return redirect("betreiber:gutscheine")
    return render(request, "plattform/betreiber/gutscheine.html", {"form": form, "gutscheine": Gutschein.objects.all()})


@betreiber_noetig
def anfrage_erledigt(request, pk):
    if request.method == "POST":
        Anfrage.objects.filter(pk=pk).update(erledigt=True)
    return redirect("betreiber:uebersicht")


class NeueFirmaForm(forms.Form):
    name = forms.CharField(label="Firmenname", max_length=150)
    email = forms.EmailField(label="E-Mail des Admins")
    ansprechpartner = forms.CharField(max_length=120, required=False)
    telefon = forms.CharField(max_length=40, required=False)
    paket = forms.ChoiceField(choices=[])
    aktiv = forms.BooleanField(label="Sofort aktiv (ohne Testphase)", required=False)

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["paket"].choices = [(m.schluessel, m.name) for m in
                                        Modul.objects.filter(kategorie__in=["grundpaket", "komplett"])]


@betreiber_noetig
def neue_firma(request):
    from .bereitstellung import BereitstellungFehler, anlegen

    form = NeueFirmaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            m, benutzer, passwort = anlegen(d["name"], ansprechpartner=d["ansprechpartner"], email=d["email"],
                                            telefon=d["telefon"], grundpaket=d["paket"],
                                            status=Mandant.AKTIV if d["aktiv"] else Mandant.TEST,
                                            wer=f"Betreiber {request.betreiber}")
        except BereitstellungFehler as f:
            form.add_error(None, str(f))
        else:
            if m.status == Mandant.AKTIV:
                m.periode_bis = preise.periode_ende(timezone.localdate(), m.intervall)
                m.save(update_fields=["periode_bis"])
            antwort = render(request, "plattform/betreiber/firma_neu_fertig.html",
                             {"m": m, "benutzer": benutzer, "passwort": passwort})
            antwort["Cache-Control"] = "no-store"
            return antwort
    return render(request, "plattform/betreiber/firma_neu.html", {"form": form})


@betreiber_noetig
def shops(request):
    """Alle Firmen-Shops: Domains und Status (Zentrale) – Shop-Inhalte selbst liegen in der Datenbank der Firma."""
    from django.conf import settings

    from shop import domains as shop_domains
    from shop import hosts as shop_hosts

    from .models import ShopDomain

    if request.method == "POST" and (request.POST.get("pruefen") or "").isdigit():
        sd = ShopDomain.objects.filter(pk=request.POST["pruefen"]).first()
        if sd is not None:
            shop_domains.pruefen(sd)
            _log(request, "shopdomain", f"{sd.domain} geprüft: {sd.status}")
            messages.info(request, f"{sd.domain}: {sd.get_status_display()} – {sd.meldung}")
        return redirect("betreiber:shops")
    firmen = [(m, shop_hosts.vorschau_host(m), "shop" in module.bausteine_von(m)[0],
               bool(m.support_erlaubt_bis and m.support_erlaubt_bis > timezone.now())) for m in Mandant.objects.order_by("nr")]
    liste = ShopDomain.objects.select_related("mandant").order_by("mandant__nr", "-haupt", "domain")
    return render(request, "plattform/betreiber/shops.html", {
        "domains": liste, "firmen": firmen,
        "ziel": settings.AUTIVO_SHOP_ZIEL, "basis": settings.AUTIVO_SHOP_BASIS})


# --- Entwickler-Bereich ------------------------------------------------------------------------------------------------

@betreiber_noetig
def system(request):
    from . import system as sysinfo

    return render(request, "plattform/betreiber/system.html", {
        "reiter": "system", "s": sysinfo.uebersicht(), "dienste": sysinfo.dienste_je_firma(),
        "sicherungen": sysinfo.sicherungen()})


@betreiber_noetig
def fehler(request):
    from .models import Fehlermeldung

    if request.method == "POST":
        if request.POST.get("alle_erledigt"):
            n = Fehlermeldung.objects.filter(erledigt=False).update(erledigt=True)
            _log(request, "fehler_erledigt", f"{n} Fehler als erledigt markiert")
        elif (request.POST.get("erledigt") or "").isdigit():
            Fehlermeldung.objects.filter(pk=request.POST["erledigt"]).update(erledigt=True)
        return redirect("betreiber:fehler")
    zeige_alle = request.GET.get("alle") == "1"
    qs = Fehlermeldung.objects.all() if zeige_alle else Fehlermeldung.objects.filter(erledigt=False)
    firmen = dict(Mandant.objects.values_list("nr", "name"))
    liste = list(qs[:200])
    for f in liste:
        f.firma = firmen.get(f.mandant_nr, "–")
    return render(request, "plattform/betreiber/fehler.html", {"reiter": "fehler", "liste": liste, "alle": zeige_alle})


class HinweisForm(forms.ModelForm):
    class Meta:
        from .models import Systemhinweis

        model = Systemhinweis
        fields = ["text", "art", "von", "bis"]
        widgets = {"von": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                   "bis": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")}

    def clean(self):
        d = super().clean()
        if d.get("von") and d.get("bis") and d["bis"] <= d["von"]:
            raise forms.ValidationError("„Anzeigen bis“ muss nach „Anzeigen ab“ liegen.")
        return d


@betreiber_noetig
def hinweise(request):
    from django.core.cache import cache

    from .models import Systemhinweis

    jetzt = timezone.localtime().replace(second=0, microsecond=0)
    form = HinweisForm(request.POST or None, initial={"von": jetzt, "bis": jetzt + timedelta(hours=24)})
    if request.method == "POST":
        if (request.POST.get("loeschen") or "").isdigit():
            Systemhinweis.objects.filter(pk=request.POST["loeschen"]).delete()
            cache.delete("systemhinweise")
            _log(request, "hinweis_geloescht", request.POST["loeschen"])
            return redirect("betreiber:hinweise")
        if form.is_valid():
            h = form.save(commit=False)
            h.angelegt_von = request.betreiber.benutzername
            h.save()
            cache.delete("systemhinweise")
            _log(request, "hinweis", f"{h.text} ({h.von:%d.%m. %H:%M}–{h.bis:%d.%m. %H:%M})")
            messages.success(request, "Hinweis gespeichert – erscheint bei allen Firmen im angegebenen Zeitraum.")
            return redirect("betreiber:hinweise")
    return render(request, "plattform/betreiber/hinweise.html", {
        "reiter": "hinweise", "form": form, "liste": Systemhinweis.objects.all()[:50], "jetzt": timezone.now()})


@betreiber_noetig
def fernwartung_seite(request):
    from . import fernwartung

    e = fernwartung.einstellungen()
    if request.method == "POST":
        m = get_object_or_404(Mandant, nr=request.POST.get("firma") or 0)
        try:
            fernwartung.sitzung_eintragen(m, f"Betreiber {request.betreiber.benutzername}", request.POST.get("kunden_id"),
                                          request.POST.get("grund"))
            messages.success(request, f"Sitzung für {m.name} eingetragen – steht im Support-Protokoll der Firma.")
            return redirect("betreiber:fernwartung")
        except fernwartung.EingabeFehler as f:
            messages.error(request, str(f))
    return render(request, "plattform/betreiber/fernwartung.html", {
        "reiter": "fernwartung", "e": e, "status": fernwartung.erreichbar() if e["aktiv"] else {},
        "firmen": Mandant.objects.order_by("nr"), "eingabe": request.POST,
        "sitzungen": Ereignis.objects.filter(art="support_fernwartung").select_related("mandant")[:30]})


# --- Shop für eine Firma einrichten (Auftrag der Firma, nur mit Support-Freigabe) -------------------------------------

class ShopDesignForm(forms.Form):
    hauptfarbe = forms.RegexField(regex=r"^#[0-9a-fA-F]{6}$", label="Hauptfarbe",
                                  widget=forms.TextInput(attrs={"type": "color"}))
    akzentfarbe = forms.RegexField(regex=r"^#[0-9a-fA-F]{6}$", label="Akzentfarbe (Knöpfe)",
                                   widget=forms.TextInput(attrs={"type": "color"}))
    logo = forms.FileField(label="Logo (PNG/JPG/SVG/WebP)", required=False)


@betreiber_noetig
def shop_firma(request, nr):
    """Shop einer Firma komplett einrichten: Einstellungen, Rechtstexte, Zahlung, Design, Domain, online schalten.
    Ändern nur, solange die Firma den Support-Zugang freigegeben hat; jede Änderung steht im Support-Protokoll der Firma."""
    from django.conf import settings

    from kern import design as dz
    from kern.models import Design, Firma
    from shop import domains as shop_domains
    from shop import hosts as shop_hosts
    from shop.forms import AllgemeinForm, RechtForm, ZahlungForm
    from shop.models import Shopeinstellung

    from .models import ShopDomain

    m = get_object_or_404(Mandant, nr=nr)
    if not m.ist_haupt and not m.db_bereit:
        messages.error(request, "Die Datenbank dieser Firma ist noch nicht eingerichtet.")
        return redirect("betreiber:shops")
    darf = bool(m.support_erlaubt_bis and m.support_erlaubt_bis > timezone.now())
    gebucht = "shop" in module.bausteine_von(m)[0]
    teil = request.POST.get("teil") or request.GET.get("teil") or "allgemein"
    klassen = {"allgemein": AllgemeinForm, "recht": RechtForm, "zahlung": ZahlungForm}

    def wer():
        return f"Betreiber {request.betreiber.benutzername}"

    with mandanten.aktiv(None if m.ist_haupt else m):
        e = Shopeinstellung.laden()
        d = Design.laden()
        firma = Firma.laden()
        form = None
        if request.method == "POST":
            if not darf:
                messages.error(request, "Ändern geht nur mit Support-Freigabe der Firma (Einstellungen → Abo & Module).")
                return redirect(f"{request.path}?teil={teil}")
            aktion = request.POST.get("aktion", "speichern")
            if aktion == "speichern" and teil in klassen:
                form = klassen[teil](request.POST, request.FILES, instance=e)
                if form.is_valid():
                    form.save()
                    Ereignis.objects.create(mandant=m, wer=wer(), art="support_shop",
                                            text=f"Shop {teil}: {', '.join(form.changed_data) or 'ohne Änderung'}")
                    messages.success(request, "Gespeichert.")
                    return redirect(f"{request.path}?teil={teil}")
            elif aktion == "speichern" and teil == "design":
                form = ShopDesignForm(request.POST, request.FILES)
                if form.is_valid():
                    d.hauptfarbe, d.akzentfarbe = form.cleaned_data["hauptfarbe"], form.cleaned_data["akzentfarbe"]
                    d.save()
                    if form.cleaned_data.get("logo"):
                        try:
                            inhalt, endung = dz.bild_pruefen(form.cleaned_data["logo"])
                        except ValueError as f:
                            messages.error(request, f"Logo nicht übernommen: {f}")
                            return redirect(f"{request.path}?teil=design")
                        from django.core.files.base import ContentFile

                        if firma.logo:
                            firma.logo.delete(save=False)
                        firma.logo.save(f"logo.{endung}", ContentFile(inhalt), save=True)
                    Ereignis.objects.create(mandant=m, wer=wer(), art="support_shop", text="Shop-Design (Farben/Logo)")
                    messages.success(request, "Design gespeichert.")
                    return redirect(f"{request.path}?teil=design")
            elif teil == "domain":
                try:
                    if aktion == "anlegen":
                        sd = shop_domains.anlegen(m, request.POST.get("domain", ""))
                        Ereignis.objects.create(mandant=m, wer=wer(), art="support_shop", text=f"Domain {sd.domain} eingetragen")
                    else:
                        sd = get_object_or_404(ShopDomain, pk=request.POST.get("sd") or 0, mandant=m)
                        if aktion == "pruefen":
                            shop_domains.pruefen(sd)
                            messages.info(request, f"{sd.domain}: {sd.get_status_display()} – {sd.meldung}")
                        elif aktion == "haupt":
                            shop_domains.haupt_setzen(sd)
                        elif aktion == "entfernen":
                            shop_domains.entfernen(sd)
                            Ereignis.objects.create(mandant=m, wer=wer(), art="support_shop", text=f"Domain {sd.domain} entfernt")
                except shop_domains.DomainFehler as f:
                    messages.error(request, str(f))
                return redirect(f"{request.path}?teil=domain")
            elif aktion in ("online", "offline"):
                haupt = ShopDomain.objects.filter(mandant=m, haupt=True).first()
                fehlt = e.pflicht_fehlt()
                if aktion == "online" and (fehlt or not haupt or haupt.status != ShopDomain.VERBUNDEN or not gebucht):
                    grund = ("Modul „Autivo Shop“ nicht gebucht" if not gebucht else
                             "Pflichtseiten fehlen: " + ", ".join(fehlt) if fehlt else "Domain noch nicht verbunden")
                    messages.error(request, f"Noch nicht möglich – {grund}.")
                else:
                    e.online = aktion == "online"
                    e.save(update_fields=["online"])
                    Ereignis.objects.create(mandant=m, wer=wer(), art="support_shop",
                                            text="Shop online geschaltet" if e.online else "Shop offline geschaltet")
                    messages.success(request, "Shop ist online." if e.online else "Shop ist offline.")
                return redirect(request.path)
        if form is None or not getattr(form, "is_bound", False):
            if teil in klassen:
                form = klassen[teil](instance=e)
            elif teil == "design":
                form = ShopDesignForm(initial={"hauptfarbe": d.hauptfarbe, "akzentfarbe": d.akzentfarbe})
        kontext = {
            "m": m, "darf": darf, "gebucht": gebucht, "teil": teil, "form": form, "e": e,
            "pflicht_fehlt": e.pflicht_fehlt(), "hat_logo": bool(firma.logo), "firmenname": firma.name,
            "domains": list(ShopDomain.objects.filter(mandant=m)), "ziel": settings.AUTIVO_SHOP_ZIEL,
            "vorschau_host": shop_hosts.vorschau_host(m),
            "protokoll": Ereignis.objects.filter(mandant=m, art="support_shop")[:15],
            "teile": [("allgemein", "Allgemein"), ("recht", "Rechtliches"), ("zahlung", "Zahlung"), ("design", "Design"),
                      ("domain", "Domain")],
        }
    return render(request, "plattform/betreiber/shop_firma.html", kontext)


@betreiber_noetig
def shop_vorschau(request, nr):
    """Vorschau des Firmen-Shops für den Betreiber (Rücksprung hierher)."""
    from shop import hosts as shop_hosts

    m = get_object_or_404(Mandant, nr=nr)
    host = shop_hosts.vorschau_host(m)
    if not host:
        messages.error(request, "Vorschau braucht AUTIVO_SHOP_DOMAIN auf dem Server.")
        return redirect("betreiber:shop_firma", nr=nr)
    _log(request, "shop_vorschau", "", m)
    zurueck = f"{request.scheme}://{request.get_host()}/betreiber/shops/{m.nr}/"
    return redirect(f"https://{host}/_vorschau/{shop_hosts.vorschau_token(m.nr, 0, zurueck)}/")
