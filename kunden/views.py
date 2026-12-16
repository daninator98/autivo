from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from belege.models import Beleg
from kern import ki
from kern.inline import fertig as inline_fertig
from kern.inline import ist_inline
from kern.models import kundenansicht_aktiv
from kern.rollen import BUERO, THEKE, WERKSTATT, rolle

from .forms import AdresseForm, FahrzeugForm, FotoForm, KundeForm
from .models import Adresse, Fahrzeug, Kunde


def suche_kunden(q, qs=None):
    qs = Kunde.objects.all() if qs is None else qs
    for teil in q.split():
        qs = qs.filter(
            Q(kundennummer__icontains=teil) | Q(name__icontains=teil) | Q(zusatz__icontains=teil)
            | Q(ort__icontains=teil) | Q(telefon__icontains=teil) | Q(mobil__icontains=teil) | Q(email__icontains=teil)
        )
    return qs


@rolle(THEKE, BUERO)
def liste(request):
    q = request.GET.get("q", "").strip()
    typ = request.GET.get("typ", "")
    qs = suche_kunden(q)
    if typ:
        qs = qs.filter(typ=typ)
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    return render(request, "kunden/liste.html", {"seite": seite, "q": q, "typ": typ, "typen": Kunde.TYPEN})


@rolle(THEKE, BUERO)
def detail(request, pk):
    kunde = get_object_or_404(Kunde, pk=pk)
    belege = kunde.belege.order_by("-erstellt_am")[:30]
    rechnungen = kunde.belege.filter(typ=Beleg.RECHNUNG, status=Beleg.ABGESCHLOSSEN)
    offen = sum((r.offen for r in rechnungen), Decimal("0"))
    from .models import Einwilligung

    return render(request, "kunden/detail.html", {"k": kunde, "belege": belege, "offen": offen,
                                                  "einwilligung_kanaele": Einwilligung.KANAELE})


@xframe_options_sameorigin
@rolle(THEKE, BUERO)
def bearbeiten(request, pk=None):
    kunde = get_object_or_404(Kunde, pk=pk) if pk else None
    form = KundeForm(request.POST or None, instance=kunde)
    if kundenansicht_aktiv(request.user):
        form.fields.pop("notiz", None)  # interne Notiz in der Kundenansicht weder zeigen noch überschreiben
    if request.method == "POST" and form.is_valid():
        kunde = form.save()
        if ist_inline(request):
            ort = f", {kunde.ort}" if kunde.ort else ""
            return inline_fertig(request, "kunde", kunde, f"{kunde.kundennummer} – {kunde.name}{ort}",
                                 reverse("kunden:detail", args=[kunde.pk]), zahlungsart=kunde.zahlungsart)
        messages.success(request, f"Kunde {kunde.kundennummer} gespeichert.")
        weiter = request.GET.get("weiter", "")
        if weiter.startswith("/") and url_has_allowed_host_and_scheme(weiter, allowed_hosts={request.get_host()}):
            return redirect(f"{weiter}?kunde={kunde.pk}")
        return redirect("kunden:detail", pk=kunde.pk)
    return render(request, "formular.html", {
        "form": form,
        "titel": f"Kunde {kunde.kundennummer} bearbeiten" if kunde else "Neuer Kunde",
        "zurueck": "/kunden/",
    })


@xframe_options_sameorigin
@rolle(THEKE, BUERO)
def fahrzeug(request, kunde_pk, pk=None):
    kunde = get_object_or_404(Kunde, pk=kunde_pk)
    fz = get_object_or_404(Fahrzeug, pk=pk, kunde=kunde) if pk else None
    form = FahrzeugForm(request.POST or None, instance=fz)
    if request.method == "POST" and form.is_valid():
        fz = form.save(commit=False)
        fz.kunde = kunde
        fz.save()
        if ist_inline(request):
            return inline_fertig(request, "fahrzeug", fz, str(fz), reverse("kunden:fahrzeug", args=[kunde.pk, fz.pk]),
                                 kunde=kunde.pk, hu_ueberfaellig=fz.hu_ueberfaellig)
        messages.success(request, f"Fahrzeug {fz} gespeichert.")
        return redirect("kunden:detail", pk=kunde.pk)
    return render(request, "formular.html", {
        "form": form, "titel": f"Fahrzeug {'bearbeiten' if fz else 'anlegen'} – {kunde.name}",
        "zurueck": f"/kunden/{kunde.pk}/",
    })


@rolle(THEKE, BUERO)
def fahrzeuge_json(request, kunde_pk):
    from django.http import JsonResponse

    kunde = get_object_or_404(Kunde, pk=kunde_pk)
    return JsonResponse({"fahrzeuge": [{"pk": f.pk, "kennzeichen": f.kennzeichen, "text": str(f),
                                        "hu_ueberfaellig": f.hu_ueberfaellig} for f in kunde.fahrzeuge.all()]})


@rolle(THEKE, BUERO)
def fahrzeugschein(request, kunde_pk):
    """Foto hochladen -> KI liest aus -> vorausgefülltes Formular zum Prüfen und Speichern."""
    from .ki import fahrzeugschein_lesen

    kunde = get_object_or_404(Kunde, pk=kunde_pk)
    if not ki.verfuegbar():
        messages.error(request, "Die KI ist nicht eingerichtet (ANTHROPIC_API_KEY in daten/geheim.env). "
                                "Fahrzeug bitte von Hand anlegen.")
        return redirect("kunden:fahrzeug_neu", kunde_pk=kunde.pk)
    foto = FotoForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and foto.is_valid():
        datei = foto.cleaned_data["foto"]
        try:
            werte, hinweise = fahrzeugschein_lesen(datei.name, datei.read(), request.user)
        except ki.KiFehler as e:
            messages.error(request, str(e))
        else:
            for h in hinweise:
                messages.warning(request, h)
            messages.info(request, "Von der KI ausgelesen – bitte mit dem Fahrzeugschein vergleichen und speichern.")
            return render(request, "formular.html", {
                "form": FahrzeugForm(initial=werte), "titel": f"Fahrzeug prüfen – {kunde.name}",
                "aktion": f"/kunden/{kunde.pk}/fahrzeug/neu/", "zurueck": f"/kunden/{kunde.pk}/",
                "knopf": "Geprüft, speichern",
            })
    return render(request, "formular.html", {
        "form": foto, "titel": f"Fahrzeugschein fotografieren – {kunde.name}", "knopf": "Auslesen", "warten": "KI liest den Fahrzeugschein … bitte warten",
        "zurueck": f"/kunden/{kunde.pk}/",
        "hinweis": "Die KI liest Kennzeichen, FIN, HSN/TSN, Hersteller, Modell, Erstzulassung, Leistung, Hubraum und "
                   "Kraftstoff aus. Angaben zum Halter werden nicht übernommen. Das Bild wird zur Auswertung an "
                   "Anthropic (Claude) übermittelt und hier nicht gespeichert.",
    })


@xframe_options_sameorigin
@rolle(THEKE, BUERO)
def adresse(request, kunde_pk, pk=None):
    kunde = get_object_or_404(Kunde, pk=kunde_pk)
    obj = get_object_or_404(Adresse, pk=pk, kunde=kunde) if pk else None
    art = request.GET.get("art") if request.GET.get("art") in dict(Adresse.ARTEN) else Adresse.LIEFER
    form = AdresseForm(request.POST or None, instance=obj, initial=None if obj else {"art": art, "name": kunde.name})
    if request.method == "POST" and form.is_valid():
        a = form.save(commit=False)
        a.kunde = kunde
        a.save()
        if a.standard:  # nur eine Standardadresse je Art
            kunde.adressen.filter(art=a.art).exclude(pk=a.pk).update(standard=False)
        if ist_inline(request):
            return inline_fertig(request, "adresse", a, str(a), reverse("kunden:adresse", args=[kunde.pk, a.pk]),
                                 kunde=kunde.pk, adressart=a.art)
        messages.success(request, f"{a.get_art_display()} gespeichert.")
        return redirect("kunden:detail", pk=kunde.pk)
    return render(request, "formular.html", {
        "form": form, "titel": f"Adresse {'bearbeiten' if obj else 'anlegen'} – {kunde.name}", "zurueck": f"/kunden/{kunde.pk}/",
    })


@require_POST
@rolle(THEKE, BUERO)
def adresse_loeschen(request, kunde_pk, pk):
    from django.db.models import ProtectedError

    a = get_object_or_404(Adresse, pk=pk, kunde_id=kunde_pk)
    try:
        a.delete()
        messages.success(request, "Adresse gelöscht.")
    except ProtectedError:
        messages.error(request, "Die Adresse steht schon auf Belegen und bleibt deshalb erhalten.")
    return redirect("kunden:detail", pk=kunde_pk)


# ---- Konditionen: Kundengruppen, Rabattregeln, Festpreise ----
def _konditionen_bearbeiten(request, besitzer, kopf_form=None, titel="", zurueck="/"):
    """Gemeinsame Seite für Kunde und Kundengruppe: Regeln + Festpreise + Preis-Test."""
    from django.db import transaction

    from artikel.models import Artikel, Festpreis, Rabattregel, finde_per_code
    from artikel.preise import preis_fuer

    from .forms import festpreis_formset, regel_formset

    feld = "kunde" if isinstance(besitzer, Kunde) else "kundengruppe"
    daten = request.POST if request.method == "POST" else None
    regeln = regel_formset(data=daten, prefix="regel", queryset=Rabattregel.objects.filter(**{feld: besitzer}))
    fest = festpreis_formset(data=daten, prefix="fest",
                             queryset=Festpreis.objects.filter(**{feld: besitzer}).select_related("artikel"))
    if daten is not None and regeln.is_valid() and fest.is_valid() and (kopf_form is None or kopf_form.is_valid()):
        with transaction.atomic():
            if kopf_form is not None:
                besitzer = kopf_form.save()
            for fs in (regeln, fest):
                for obj in fs.save(commit=False):
                    setattr(obj, feld, besitzer)
                    obj.save()
                for obj in fs.deleted_objects:
                    obj.delete()
        messages.success(request, "Konditionen gespeichert.")
        return redirect(request.path)
    test = request.GET.get("test", "").strip()
    test_ergebnis = None
    if test and isinstance(besitzer, Kunde):
        a = finde_per_code(test)
        test_ergebnis = {"artikel": a, "preis": preis_fuer(a, besitzer) if a else None}
    return render(request, "kunden/konditionen.html", {
        "titel": titel, "zurueck": zurueck, "kopf": kopf_form, "regeln": regeln, "fest": fest, "besitzer": besitzer,
        "ist_kunde": feld == "kunde", "test": test, "test_ergebnis": test_ergebnis,
        "hersteller": Artikel.objects.exclude(hersteller="").values_list("hersteller", flat=True).distinct().order_by("hersteller"),
        "warengruppen": Artikel.objects.exclude(warengruppe="").values_list("warengruppe", flat=True).distinct().order_by("warengruppe"),
    })


@rolle(BUERO)
def konditionen(request, pk):
    kunde = get_object_or_404(Kunde, pk=pk)
    return _konditionen_bearbeiten(request, kunde, titel=f"Konditionen – {kunde.name}", zurueck=f"/kunden/{kunde.pk}/")


@rolle(BUERO)
def gruppen(request):
    from django.db.models import Count

    from .models import Kundengruppe

    return render(request, "kunden/gruppen.html", {
        "gruppen": Kundengruppe.objects.annotate(anzahl=Count("kunden", distinct=True), regeln_n=Count("regeln", distinct=True)),
    })


@rolle(BUERO)
def gruppe(request, pk=None):
    from .forms import KundengruppeForm
    from .models import Kundengruppe

    obj = get_object_or_404(Kundengruppe, pk=pk) if pk else None
    form = KundengruppeForm(request.POST or None, instance=obj, prefix="gruppe")
    if obj is None:
        if request.method == "POST" and form.is_valid():
            obj = form.save()
            messages.success(request, f"Kundengruppe {obj} angelegt – jetzt Regeln eintragen.")
            return redirect("kunden:gruppe", pk=obj.pk)
        return render(request, "formular.html", {"form": form, "titel": "Neue Kundengruppe", "zurueck": "/kunden/gruppen/"})
    return _konditionen_bearbeiten(request, obj, kopf_form=form, titel=f"Kundengruppe {obj}", zurueck="/kunden/gruppen/")


@rolle(THEKE, BUERO, WERKSTATT)
def anrufer(request):
    """Wer ruft an? Nummer -> Kunde mit letzten Belegen und Fahrzeugen. ?format=json für die Telefonanlage."""
    from django.http import JsonResponse

    from .anrufer import finde

    nummer = request.GET.get("nummer", "").strip()
    kunden = finde(nummer) if nummer else []
    if request.GET.get("format") == "json":
        return JsonResponse({"nummer": nummer, "kunden": [
            {"kundennummer": k.kundennummer, "name": k.name, "ort": k.ort, "url": request.build_absolute_uri(
                reverse("kunden:detail", args=[k.pk]))} for k in kunden]})
    if len(kunden) == 1 and request.GET.get("direkt"):
        return redirect("kunden:detail", kunden[0].pk)
    karten = [{"k": k, "belege": k.belege.order_by("-erstellt_am")[:5], "fahrzeuge": k.fahrzeuge.all()[:5]} for k in kunden]
    return render(request, "kunden/anrufer.html", {"nummer": nummer, "karten": karten})
