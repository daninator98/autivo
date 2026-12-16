"""Werkstatt: Tafel mit allen offenen Aufträgen (Tablet), Auftragsseite, Freigabe von Zusatzarbeiten."""
from datetime import time, timedelta
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from kern.models import Firma
from kern.rollen import BUERO, THEKE, WERKSTATT, rolle
from kisten import logik as kisten_logik
from kunden.models import Kunde
from kunden.views import suche_kunden

from . import auftraege, links, spam
from .auftraege import AuftragFehler
from .forms import LagerortWahlForm, ProfilForm, ReifensatzForm
from .models import Aufgabe, Auftrag, AuftragsPosition, Leistung, Reifensatz, Zusatzarbeit
from .reifen import PlatzBelegt
from .termine import lokal
from .views_oeffentlich import leistungen_aus, tag_aus

ALLE = (WERKSTATT, THEKE, BUERO)
SPALTEN = [Auftrag.GEPLANT, Auftrag.ANGENOMMEN, Auftrag.IN_ARBEIT, Auftrag.WARTET_TEILE, Auftrag.FERTIG]


def _mit_teilestatus(auftrag):
    """Positionen mit Kennzeichen „Teil kommt erst nach dem Termin“."""
    from . import teile

    liste = list(auftrag.positionen.select_related("artikel", "auftrag__termin"))
    for p in liste:
        p.verspaetet = teile.verspaetet(p)
    return liste


@rolle(*ALLE)
def tafel(request):
    tag = tag_aus(request.GET.get("tag")) or timezone.localdate()
    von, bis = lokal(tag, time(0)), lokal(tag + timedelta(days=1), time(0))
    auftraege.auftraege_sicherstellen(von, bis)
    qs = (Auftrag.objects.filter(status__in=Auftrag.OFFEN)
          .filter(Q(termin__isnull=True) | Q(termin__beginn__lt=bis))
          .exclude(status=Auftrag.GEPLANT, termin__beginn__lt=von)  # alte „geplant“ ohne Erscheinen: unten extra
          .select_related("kunde", "fahrzeug", "termin__arbeitsplatz", "termin__reifensatz__lagerort", "mechaniker")
          .prefetch_related("termin__leistungen", "zusatzarbeiten"))
    if request.GET.get("meine"):
        qs = qs.filter(Q(mechaniker=request.user) | Q(mechaniker__isnull=True))
    liste = sorted(qs, key=lambda a: (a.termin.beginn if a.termin_id else a.angelegt))
    spalten = [{"status": s, "titel": dict(Auftrag.STATUS)[s], "auftraege": [a for a in liste if a.status == s]}
               for s in SPALTEN]
    for a in liste:
        a.naechster, a.naechster_text = auftraege.NAECHSTER.get(a.status), auftraege.NAECHSTER_TEXT.get(a.status)
        a.zusatz_offen = any(z.status == Zusatzarbeit.OFFEN for z in a.zusatzarbeiten.all())
    return render(request, "werkstatt/tafel.html", {
        "tag": tag, "heute": timezone.localdate(), "gestern": tag - timedelta(days=1), "morgen": tag + timedelta(days=1),
        "spalten": spalten, "anzahl": len(liste), "meine": bool(request.GET.get("meine")),
        "liegengeblieben": Auftrag.objects.filter(status=Auftrag.GEPLANT, termin__beginn__lt=von)
        .select_related("kunde", "fahrzeug", "termin"),
        "aufgaben": Aufgabe.objects.filter(faellig_am__lte=tag, erledigt_am__isnull=True),
        "fertig": sum(1 for a in liste if a.status == Auftrag.FERTIG),
    })


class DatenForm(forms.ModelForm):
    class Meta:
        model = Auftrag
        fields = ["km_stand", "notiz"]
        widgets = {"notiz": forms.Textarea(attrs={"rows": 3}), "km_stand": forms.NumberInput(attrs={"inputmode": "numeric"})}


class _Weiter(Exception):
    """Nach einer Aktion woanders hin (z. B. zur neuen Rechnung)."""

    def __init__(self, ziel):
        self.ziel = ziel


def _betrag(text):
    try:
        wert = Decimal((text or "").replace(".", "").replace(",", ".") if "," in (text or "") else (text or ""))
    except InvalidOperation:
        raise AuftragFehler("Bitte einen gültigen Betrag eingeben.")
    if wert < 0 or wert > 100000:
        raise AuftragFehler("Bitte einen gültigen Betrag eingeben.")
    return wert


@rolle(*ALLE)
def auftrag(request, pk):
    a = get_object_or_404(Auftrag.objects.select_related("kunde", "fahrzeug", "termin__arbeitsplatz", "mechaniker"), pk=pk)
    if request.method == "POST":
        try:
            _aktion(request, a)
        except _Weiter as w:
            return redirect(w.ziel)
        except (AuftragFehler, PlatzBelegt) as e:
            messages.error(request, str(e))
        return redirect(reverse("werkstatt:auftrag", args=[pk]) + request.POST.get("anker", ""))
    tq = request.GET.get("tq", "")
    etikett = Reifensatz.objects.filter(pk=request.session.pop("etikett_satz", None), kunde=a.kunde).first()
    leistungen = list(a.termin.leistungen.all()) if a.termin_id else []
    kandidaten = auftraege.reifen_kandidaten(a)
    reifenwechsel = any(l.reifenwechsel or "reifen" in l.name.lower() for l in leistungen) or bool(kandidaten["im_lager"])
    ausgelagert_ids = {s.pk for s in kandidaten["am_auto"]}
    return render(request, "werkstatt/auftrag.html", {
        "a": a, "leistungen": leistungen, "positionen": _mit_teilestatus(a),
        "kisten": kisten_logik.belegungen_von(werkstattauftrag=a),
        "summen": auftraege.summen(a), "status_liste": [s for s in Auftrag.STATUS if s[0] != Auftrag.STORNIERT],
        "naechster": auftraege.NAECHSTER.get(a.status), "naechster_text": auftraege.NAECHSTER_TEXT.get(a.status),
        "offen": auftraege.offen_fuer_aenderungen(a), "daten": DatenForm(instance=a),
        "reifenwechsel": reifenwechsel, "im_lager": kandidaten["im_lager"], "am_auto": kandidaten["am_auto"],
        "ausgelagert_ids": ausgelagert_ids, "platz": LagerortWahlForm(prefix="ein"), "profil": ProfilForm(prefix="ein"),
        "neuer_satz": ReifensatzForm(prefix="neu", kunde=a.kunde, initial={"fahrzeug": a.fahrzeug_id}),
        "zusatzarbeiten": [(z, links.freigabe_link(z)) for z in a.zusatzarbeiten.all()],
        "positions_arten": AuftragsPosition.ARTEN, "etikett": etikett,
        "tq": tq, "teile_treffer": auftraege.artikel_suchen(tq) if tq else [],
        "darf_rechnung": a.beleg_id is None and a.status != Auftrag.STORNIERT and a.positionen.exists(),
    })


def _aktion(request, a):
    was = request.POST.get("aktion")
    if was == "weiter":
        neu = auftraege.NAECHSTER.get(a.status)
        if neu:
            auftraege.status_setzen(a, neu, request.user)
            messages.success(request, f"{a.nummer}: {a.get_status_display()}")
    elif was == "status":
        auftraege.status_setzen(a, request.POST.get("status"), request.user)
        messages.success(request, f"Status: {a.get_status_display()}")
    elif was == "uebernehmen":
        a.mechaniker = request.user
        a.save(update_fields=["mechaniker"])
        messages.success(request, "Du bist jetzt für diesen Auftrag eingetragen.")
    elif was == "daten":
        form = DatenForm(request.POST, instance=a)
        if not form.is_valid():
            raise AuftragFehler("Bitte km-Stand prüfen.")
        form.save()
        messages.success(request, "Gespeichert.")
    elif was == "position":
        bez = request.POST.get("bezeichnung", "").strip()
        if not bez:
            raise AuftragFehler("Bitte eine Bezeichnung eingeben.")
        art = request.POST.get("art") if request.POST.get("art") in dict(AuftragsPosition.ARTEN) else AuftragsPosition.LOHN
        ek = request.POST.get("ek", "").strip()
        auftraege.position_hinzufuegen(a, art, bez, _betrag(request.POST.get("menge") or "1"),
                                       _betrag(request.POST.get("preis")), einheit="Std." if art == "lohn" else "Stk",
                                       ek_netto=_betrag(ek) if ek and art == AuftragsPosition.TEIL else None)
        messages.success(request, "Position hinzugefügt.")
    elif was == "position_loeschen":
        pos = a.positionen.filter(pk=request.POST.get("pk")).first()
        if pos:
            auftraege.position_entfernen(a, pos)
    elif was == "teil":
        from artikel.models import Artikel

        artikel = get_object_or_404(Artikel, pk=request.POST.get("artikel"), aktiv=True)
        from . import teile

        pos, meldung = teile.teil_mit_beschaffung(a, artikel, _betrag(request.POST.get("menge") or "1"), request.user)
        if meldung:
            (messages.warning if teile.verspaetet(pos) or pos.teilestatus == pos.FEHLT else messages.info)(
                request, meldung + (" ⚠ Kommt voraussichtlich erst nach dem Termin!" if teile.verspaetet(pos) else ""))
        else:
            messages.success(request, f"{artikel.bezeichnung} hinzugefügt und reserviert.")
    elif was == "rechnung":
        from kern.rollen import hat_rolle

        if not hat_rolle(request.user, THEKE, BUERO):
            raise AuftragFehler("Rechnungen erstellt die Theke oder das Büro.")
        beleg = auftraege.rechnung_erstellen(a, request.user)
        messages.success(request, "Rechnungsentwurf erstellt – bitte prüfen und abschließen (bucht das Lager).")
        raise _Weiter(reverse("belege:detail", args=[beleg.pk]))
    elif was == "montiert":
        satz = get_object_or_404(Reifensatz, pk=request.POST.get("satz"), kunde=a.kunde)
        platz = satz.lagerort
        auftraege.reifen_montiert(a, satz, request.user)
        messages.success(request, f"Satz montiert – Lagerplatz {platz} ist wieder frei.")
    elif was == "einlagern":
        platz, profil = LagerortWahlForm(request.POST, prefix="ein"), ProfilForm(request.POST, prefix="ein")
        if not platz.is_valid() or not profil.is_valid():
            raise AuftragFehler("Bitte Lagerplatz und Profiltiefen prüfen.")
        werte = {f: profil.cleaned_data.get(f) for f in ("profil_vl", "profil_vr", "profil_hl", "profil_hr")}
        if request.POST.get("satz") == "neu":
            form = ReifensatzForm(request.POST, request.FILES, prefix="neu", kunde=a.kunde)
            if not form.is_valid():
                raise AuftragFehler("Bitte die Reifendaten prüfen: " + "; ".join(
                    f"{form.fields[f].label if f in form.fields else ''} {' '.join(e)}" for f, e in form.errors.items()))
            satz = form.save(commit=False)
        else:
            satz = get_object_or_404(Reifensatz, pk=request.POST.get("satz"), kunde=a.kunde, status=Reifensatz.AUSGELAGERT)
        auftraege.reifen_einlagern(a, satz, platz.cleaned_data["lagerort"], werte, request.user)
        messages.success(request, f"Eingelagert auf {satz.lagerort} – bitte Etikett drucken.")
        if satz.profil_zu_gering():
            messages.warning(request, f"Profil nur {satz.profil_min} mm – Kunde auf neue Reifen ansprechen.")
        request.session["etikett_satz"] = satz.pk
    elif was == "zusatz":
        if not request.POST.get("text", "").strip():
            raise AuftragFehler("Bitte beschreiben, was zusätzlich gemacht werden soll.")
        z = auftraege.zusatzarbeit_anfragen(a, request.POST["text"], _betrag(request.POST.get("betrag")))
        from .models import Nachricht

        n = Nachricht.objects.filter(schluessel=f"zusatz-{z.pk}").first()
        if n and n.status == Nachricht.WARTEND:
            messages.success(request, f"Zusatzarbeit angelegt – der Kunde bekommt den Freigabe-Link per {n.get_kanal_display()}.")
        else:
            messages.success(request, "Zusatzarbeit angelegt. Der Kunde hat keinen Nachrichtenkanal – Freigabe-Link "
                                      "selbst schicken oder telefonisch klären.")
    elif was == "zusatz_entscheiden":
        z = get_object_or_404(Zusatzarbeit, pk=request.POST.get("pk"), auftrag=a)
        auftraege.zusatzarbeit_entscheiden(z, request.POST.get("ja") == "1")
        messages.success(request, "Gespeichert (telefonische Entscheidung des Kunden).")


@rolle(*ALLE)
def auftrag_neu(request):
    """Auftrag ohne Termin (Kunde steht spontan vor der Tür)."""
    kunde = Kunde.objects.filter(pk=request.GET.get("kunde") or request.POST.get("kunde") or 0).first()
    if kunde is None:
        q = request.GET.get("q", "").strip()
        return render(request, "werkstatt/auftrag_kunde.html", {
            "q": q, "kunden": list(suche_kunden(q, Kunde.objects.filter(aktiv=True))[:20]) if q else []})
    if request.method == "POST":
        fahrzeug = kunde.fahrzeuge.filter(pk=request.POST.get("fahrzeug") or 0).first()
        a = Auftrag.objects.create(kunde=kunde, fahrzeug=fahrzeug, notiz=request.POST.get("notiz", "")[:2000],
                                   status=Auftrag.ANGENOMMEN, status_seit=timezone.now())
        for l in leistungen_aus(request.POST.getlist("l"), nur_online=False):
            auftraege.leistung_als_position(a, l)
        messages.success(request, f"Auftrag {a.nummer} angelegt.")
        return redirect("werkstatt:auftrag", pk=a.pk)
    return render(request, "werkstatt/auftrag_neu.html", {"kunde": kunde, "alle": Leistung.objects.filter(aktiv=True)})


# --- Öffentlich: Kunde gibt Zusatzarbeit frei ---------------------------------------------------------

def zusatz_freigabe(request, token):
    z = links.zusatzarbeit_aus_token(token)
    if z is None:
        raise Http404("Link ungültig oder abgelaufen")
    fehler = ""
    if request.method == "POST" and z.status == Zusatzarbeit.OFFEN:
        if spam.zu_viele(request, "freigabe", 20, 3600):
            fehler = "Zu viele Versuche. Bitte ruf uns an."
        else:
            try:
                z = auftraege.zusatzarbeit_entscheiden(z, request.POST.get("antwort") == "ja")
                from . import ereignisse

                ereignisse.zusatzarbeit_entschieden(z)
            except AuftragFehler as e:
                fehler = str(e)
    return render(request, "werkstatt/oeffentlich/freigabe.html", {
        "z": z, "a": z.auftrag, "firma": Firma.laden(), "fehler": fehler})
