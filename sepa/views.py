from datetime import date, timedelta

from django import forms
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from belege.models import Beleg
from kern.models import Firma
from kern.rollen import BUERO, THEKE, rolle
from kunden.models import Kunde

from . import logik
from .models import Lastschriftlauf, LastschriftPosten, SepaMandat, Ueberweisungslauf


class MandatForm(forms.ModelForm):
    class Meta:
        model = SepaMandat
        fields = ["kontoinhaber", "iban", "bic", "unterschrieben_am", "art", "schon_genutzt"]
        widgets = {"unterschrieben_am": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


@rolle(BUERO)
def liste(request):
    if request.method == "POST":
        ids = request.POST.getlist("rechnung")
        try:
            faellig = date.fromisoformat(request.POST.get("faellig", ""))
            lauf = logik.lauf_erstellen(Beleg.objects.filter(pk__in=ids), faellig, request.user,
                                        zusammenfassen=request.POST.get("zusammenfassen") == "1")
        except ValueError:
            messages.error(request, "Bitte ein gültiges Einzugsdatum wählen.")
        except logik.SepaFehler as e:
            messages.error(request, str(e))
        else:
            messages.success(request, f"Lastschriftlauf mit {lauf.anzahl} Einzügen über {lauf.summe} € erstellt. "
                                      "Jetzt die Bankdatei herunterladen und im Online-Banking einreichen. "
                                      "Die Vorabankündigungen an die Kunden stehen in der Nachrichten-Warteschlange.")
            if not logik.vorab_frist_ok(faellig):
                messages.warning(request, f"Achtung: Das Einzugsdatum liegt weniger als {Firma.laden().sepa_vorab_tage} "
                                          "Tag(e) nach heute – die vereinbarte Vorabankündigungsfrist ist nicht eingehalten.")
            return redirect("sepa:lauf", pk=lauf.pk)
    firma = Firma.laden()
    return render(request, "sepa/liste.html", {
        "kandidaten": logik.kandidaten(), "fruehestens": logik.fruehestes_einzugsdatum(), "vorab_tage": firma.sepa_vorab_tage,
        "laeufe": Lastschriftlauf.objects.select_related("benutzer")[:30], "fehler": logik.pruefe_firma(firma),
        "mandate": SepaMandat.objects.filter(aktiv=True).select_related("kunde"),
    })


@rolle(BUERO)
def lauf(request, pk):
    l = get_object_or_404(Lastschriftlauf, pk=pk)
    if request.method == "POST":
        if request.POST.get("aktion") == "eingezogen":
            n = logik.als_eingezogen_buchen(l, request.user)
            messages.success(request, f"{n} Zahlungen gebucht. Die Rechnungen sind damit bezahlt.")
        elif request.POST.get("aktion") == "rueck":
            p = get_object_or_404(LastschriftPosten, pk=request.POST.get("posten"), lauf=l)
            n = logik.ruecklastschrift(p, request.user)
            messages.warning(request, f"Rücklastschrift erfasst – {n} Rechnung(en) wieder offen. Kunden kontaktieren!")
        return redirect("sepa:lauf", pk=pk)
    from werkstatt.models import Nachricht

    return render(request, "sepa/lauf.html", {
        "l": l, "posten": l.posten.select_related("rechnung__kunde", "mandat").order_by("end_to_end_id", "pk"),
        "vorab": Nachricht.objects.filter(ausloeser="sepa_vorab", schluessel__startswith=f"sepa-{l.nachricht_id}-")
        .select_related("kunde")})


@rolle(BUERO)
def bankdatei(request, pk):
    l = get_object_or_404(Lastschriftlauf, pk=pk)
    antwort = HttpResponse(l.xml.encode("utf-8"), content_type="application/xml; charset=utf-8")
    antwort["Content-Disposition"] = f'attachment; filename="SEPA-Lastschrift_{l.faellig:%Y%m%d}_{l.pk}.xml"'
    return antwort


@rolle(BUERO)
def mandat(request, kunde_pk):
    kunde = get_object_or_404(Kunde, pk=kunde_pk)
    form = MandatForm(request.POST or None, initial={"kontoinhaber": kunde.name, "unterschrieben_am": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        m = form.save(commit=False)
        m.kunde = kunde
        m.save()
        messages.success(request, f"SEPA-Mandat {m.referenz} gespeichert. Das unterschriebene Original bitte aufbewahren.")
        return redirect("kunden:detail", pk=kunde.pk)
    return render(request, "formular.html", {
        "form": form, "titel": f"SEPA-Lastschriftmandat erfassen – {kunde.name}", "zurueck": f"/kunden/{kunde.pk}/",
        "hinweis": "Nur erfassen, wenn das vom Kunden unterschriebene Mandat vorliegt (Formular: „Mandat drucken“ beim Kunden).\n"
                   "Die Mandatsreferenz wird automatisch vergeben.",
    })


@require_POST
@rolle(BUERO)
def widerrufen(request, pk):
    m = get_object_or_404(SepaMandat, pk=pk)
    m.aktiv, m.widerrufen_am = False, timezone.localdate()
    m.save(update_fields=["aktiv", "widerrufen_am"])
    messages.success(request, f"Mandat {m.referenz} widerrufen – es wird nicht mehr eingezogen.")
    return redirect("kunden:detail", pk=m.kunde_id)


@rolle(THEKE, BUERO)
def mandat_druck(request, kunde_pk):
    kunde = get_object_or_404(Kunde, pk=kunde_pk)
    return render(request, "sepa/mandat_druck.html", {"k": kunde, "firma": Firma.laden(),
                                                      "referenz": f"M-{kunde.kundennummer}-{kunde.sepa_mandate.count() + 1}"})


# --- Überweisungen (pain.001) --------------------------------------------------------------------------------

@rolle(BUERO)
def ueberweisungen(request):
    from . import ueberweisung as ue

    if request.method == "POST":
        try:
            ausfuehrung = date.fromisoformat(request.POST.get("ausfuehrung", ""))
            lauf = ue.lauf_erstellen(request.POST.getlist("posten"), ausfuehrung, request.user)
        except ValueError:
            messages.error(request, "Bitte ein gültiges Ausführungsdatum wählen.")
        except logik.SepaFehler as e:
            messages.error(request, str(e))
        else:
            messages.success(request, f"Überweisungsdatei mit {lauf.anzahl} Zahlungen über {lauf.summe} € erstellt. "
                                      "Jetzt herunterladen und im Online-Banking einreichen.")
            return redirect("sepa:ueberweisungslauf", pk=lauf.pk)
    firma = Firma.laden()
    heute = timezone.localdate()
    tag = heute
    while not logik.ist_bankarbeitstag(tag):
        tag = tag + timedelta(days=1)
    return render(request, "sepa/ueberweisungen.html", {
        "lieferanten": ue.lieferanten_posten(), "kunden": ue.kunden_posten(), "ausfuehrung": tag,
        "laeufe": Ueberweisungslauf.objects.select_related("benutzer")[:30], "fehler": logik.pruefe_firma(firma),
    })


@rolle(BUERO)
def ueberweisungslauf(request, pk):
    from . import ueberweisung as ue

    l = get_object_or_404(Ueberweisungslauf, pk=pk)
    if request.method == "POST":
        try:
            if request.POST.get("aktion") == "ausgefuehrt":
                ue.als_ausgefuehrt_buchen(l, request.user)
                messages.success(request, "Gebucht: Lieferantenrechnungen bezahlt, Erstattungen als Zahlung erfasst.")
            elif request.POST.get("aktion") == "verwerfen":
                ue.lauf_verwerfen(l)
                messages.success(request, "Lauf verworfen – die Zahlungen sind wieder auswählbar.")
                return redirect("sepa:ueberweisungen")
        except logik.SepaFehler as e:
            messages.error(request, str(e))
        return redirect("sepa:ueberweisungslauf", pk=l.pk)
    return render(request, "sepa/ueberweisungslauf.html", {
        "l": l, "posten": l.posten.select_related("lieferant", "kunde", "kundenrechnung").prefetch_related("eingangsrechnungen")})


@rolle(BUERO)
def ueberweisungsdatei(request, pk):
    l = get_object_or_404(Ueberweisungslauf, pk=pk)
    antwort = HttpResponse(l.xml, content_type="application/xml; charset=utf-8")
    antwort["Content-Disposition"] = f'attachment; filename="Ueberweisungen_{l.ausfuehrung:%Y%m%d}_{l.pk}.xml"'
    return antwort
