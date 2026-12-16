"""Monatsauswertungen: Stundenzettel je Fahrer, Fahrtenbuch je Fahrzeug (ersetzt den Ringkalender), CSV."""
import csv
import io
from calendar import monthrange
from datetime import date
from decimal import Decimal

from django.utils import timezone

from belege.models import runden

from .models import Arbeitstag, Monatsabschluss, Tourfahrt, Zeitkorrektur
from .zeiten import dauer_text

MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
          "Dezember"]


def monat_text(jahr, monat):
    return f"{MONATE[monat - 1]} {jahr}"


def monat_aus(text):
    """'2026-12' -> (2026, 12); sonst aktueller Monat."""
    try:
        j, m = (int(x) for x in (text or "").split("-")[:2])
        date(j, m, 1)
        return j, m
    except (TypeError, ValueError):
        heute = timezone.localdate()
        return heute.year, heute.month


def stunden(sekunden):
    return (Decimal(sekunden or 0) / 3600).quantize(Decimal("0.01"))


def stundenzettel(fahrer, jahr, monat):
    tage = (Arbeitstag.objects.filter(fahrer=fahrer, datum__year=jahr, datum__month=monat)
            .prefetch_related("pausen").order_by("beginn"))
    korrigiert = set(Zeitkorrektur.objects.filter(fahrer=fahrer, datum__year=jahr, datum__month=monat)
                     .values_list("datum", flat=True))
    zeilen, summe = [], 0
    for t in tage:
        netto = t.netto_sekunden()
        summe += netto or 0
        zeilen.append({
            "tag": t, "datum": t.datum, "beginn": timezone.localtime(t.beginn),
            "ende": timezone.localtime(t.ende) if t.ende else None, "pausen": t.pausen_sekunden(t.ende),
            "pausen_text": dauer_text(t.pausen_sekunden(t.ende)), "netto": netto, "netto_text": dauer_text(netto),
            "geaendert": t.geaendert or t.datum in korrigiert, "offline": t.offline, "pruefen": t.status != Arbeitstag.BEENDET,
        })
    std = stunden(summe)
    brutto = runden(std * fahrer.stundenlohn)
    limit = fahrer.stundenlimit
    return {"fahrer": fahrer, "jahr": jahr, "monat": monat, "monat_text": monat_text(jahr, monat), "zeilen": zeilen,
            "summe_text": dauer_text(summe), "stunden": std, "brutto": brutto,
            "ueber_limit": bool(limit and std > limit), "limit": limit,
            "abgeschlossen": Monatsabschluss.objects.filter(jahr=jahr, monat=monat).first()}


def fahrtenbuch(fahrzeug, jahr, monat):
    fahrten = (Tourfahrt.objects.filter(fahrzeug=fahrzeug, datum__year=jahr, datum__month=monat, km_start__isnull=False)
               .select_related("fahrer", "tour").prefetch_related("stopps__kunde", "stopps__beleg__kunde")
               .order_by("datum", "gestartet_am", "pk"))
    zeilen, km_summe = [], 0
    for f in fahrten:
        km = f.km_gefahren or 0
        km_summe += km
        stopps = [{"name": s.name, "adresse": s.routen_adresse, "zeit": timezone.localtime(s.angekommen_am or s.zeit)
                   if (s.angekommen_am or s.zeit) else None, "zweck": s.zweck if s.art == s.SONDER else "Kunde",
                   "notiz": s.notiz} for s in f.stopps.all()]
        zeilen.append({"f": f, "fahrer": _fahrer_name(f.fahrer), "km": f.km_gefahren, "stopps": stopps,
                       "abfahrt": timezone.localtime(f.gestartet_am) if f.gestartet_am else None,
                       "rueckkehr": timezone.localtime(f.beendet_am) if f.beendet_am else None,
                       "zweck": _zweck(f)})
    geld = runden(Decimal(km_summe) * fahrzeug.km_satz)
    return {"fahrzeug": fahrzeug, "jahr": jahr, "monat": monat, "monat_text": monat_text(jahr, monat), "zeilen": zeilen,
            "km_summe": km_summe, "km_geld": geld, "abgeschlossen": Monatsabschluss.objects.filter(jahr=jahr, monat=monat).first()}


def _fahrer_name(user):
    if user is None:
        return ""
    p = getattr(user, "fahrer_profil", None)
    return p.kuerzel if p else (user.get_full_name() or user.username)


def _zweck(f):
    arten = {s.art for s in f.stopps.all()}
    teile = []
    if arten & {"lieferung", "kunde"}:
        teile.append("Auslieferung/Kundenbesuch")
    teile += sorted({s.zweck for s in f.stopps.all() if s.art == "sonder" and s.zweck})
    return ", ".join(teile) or "Betriebsfahrt"


def tage_im_monat(jahr, monat):
    return monthrange(jahr, monat)[1]


# --- CSV (für die Steuerberatung, öffnet direkt in Excel) ---------------------------------------------------

def _csv(kopf, zeilen):
    puffer = io.StringIO()
    puffer.write("﻿")
    w = csv.writer(puffer, delimiter=";")
    w.writerow(kopf)
    for z in zeilen:
        w.writerow([_zelle(x) for x in z])
    return puffer.getvalue()


def _zelle(x):
    if isinstance(x, Decimal):
        return f"{x:.2f}".replace(".", ",")
    if x is None:
        return ""
    return x


def stundenzettel_csv(z):
    zeilen = [[r["datum"].strftime("%d.%m.%Y"), r["beginn"].strftime("%H:%M"), r["ende"].strftime("%H:%M") if r["ende"] else "",
               r["pausen_text"], r["netto_text"], stunden(r["netto"]) if r["netto"] is not None else "",
               "ja" if r["geaendert"] else "", "zu prüfen" if r["pruefen"] else ""] for r in z["zeilen"]]
    zeilen.append(["Summe", "", "", "", z["summe_text"], z["stunden"], "", ""])
    zeilen.append(["Stundenlohn", "", "", "", "", z["fahrer"].stundenlohn, "", ""])
    zeilen.append(["Brutto", "", "", "", "", z["brutto"], "", ""])
    return _csv(["Datum", "Beginn", "Ende", "Pausen", "Arbeitszeit", "Stunden (dezimal)", "Nachträglich geändert", "Hinweis"],
                zeilen)


def fahrtenbuch_csv(fb):
    zeilen = []
    for r in fb["zeilen"]:
        f = r["f"]
        ziele = " | ".join(f"{s['zeit']:%H:%M} {s['name']} ({s['adresse']})" if s["zeit"] else f"{s['name']} ({s['adresse']})"
                           for s in r["stopps"])
        zeilen.append([f.datum.strftime("%d.%m.%Y"), r["fahrer"], r["abfahrt"].strftime("%H:%M") if r["abfahrt"] else "",
                       r["rueckkehr"].strftime("%H:%M") if r["rueckkehr"] else "", f.km_start, f.km_ende, r["km"],
                       f.km_berechnet, r["zweck"], ziele, f.km_hinweis])
    zeilen.append(["Summe", "", "", "", "", "", fb["km_summe"], "", "", "", ""])
    zeilen.append(["Kilometergeld", "", "", "", "", "", f"{fb['km_summe']} km × {fb['fahrzeug'].km_satz} €", fb["km_geld"], "", "", ""])
    return _csv(["Datum", "Fahrer", "Abfahrt", "Rückkehr", "km Start", "km Ende", "km gefahren", "km berechnet", "Zweck",
                 "Angefahrene Ziele", "Hinweis"], zeilen)


def monat_mail(jahr, monat):
    """E-Mail an die Steuerberatung mit dem Monatspaket (ZIP: Übersicht, Stundenzettel, Fahrtenbücher – PDF + CSV).
    -> Anzahl Dateien im Paket (0 = keine Adresse hinterlegt, nichts gesendet)"""
    from django.core.mail import EmailMessage

    from kern.models import Firma
    from mitarbeiter.logik import paket

    from .models import Fahrereinstellung

    e = Fahrereinstellung.laden()
    if not e.stb_email:
        return 0
    daten, name, dateien = paket(jahr, monat)
    if len(dateien) <= 2:  # nur die Monatsübersicht – keine Zeiten und keine Fahrten im Monat
        return 0
    mail = EmailMessage(f"Stundenzettel und Fahrtenbuch {monat_text(jahr, monat)} – {Firma.laden().name}",
                        f"Guten Tag,\n\nanbei das Paket für {monat_text(jahr, monat)}: Monatsübersicht, Stundenzettel und "
                        "Fahrtenbücher als PDF und CSV (öffnet in Excel).\n\nAutomatisch gesendet von Autivo.", to=[e.stb_email])
    mail.attach(name, daten, "application/zip")
    mail.send(fail_silently=False)
    return len(dateien)
