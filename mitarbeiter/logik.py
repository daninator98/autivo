"""App „Mitarbeiter“: Anwesenheit heute, Fahrten des Tages, gefahrene Strecke, Monatsübersicht und Paket für den
Steuerberater. Daten (Arbeitstage, Fahrten, GPS-Spur) liegen in der App `touren` – hier wird nur ausgewertet."""
import io
import zipfile

from django.db.models import Count, Q
from django.template.loader import render_to_string
from django.utils import timezone

from touren import auswertung, zeiten
from touren.logik import fahrer_name
from touren.models import Arbeitstag, Fahrer, Fahrereinstellung, Fahrzeug, Geopunkt, Monatsabschluss, Tourfahrt

DA, PAUSE, GEGANGEN, NICHT_DA = "da", "pause", "gegangen", "nicht_da"
STATUS_TEXT = {DA: "🟢 arbeitet", PAUSE: "☕ Pause", GEGANGEN: "⚪ Feierabend", NICHT_DA: "– nicht da"}


def anwesenheit(tag=None, jetzt=None):
    """Alle aktiven Mitarbeiter mit Zeiterfassung und ihr Stand am Tag. -> Liste von dicts"""
    jetzt = jetzt or timezone.now()
    tag = tag or timezone.localdate()
    heute = tag == timezone.localdate()
    tage = {}
    for t in Arbeitstag.objects.filter(datum=tag).prefetch_related("pausen").order_by("beginn"):
        tage.setdefault(t.fahrer_id, []).append(t)
    zeilen = []
    for f in Fahrer.objects.filter(Q(aktiv=True) | Q(pk__in=tage)).select_related("benutzer").prefetch_related("benutzer__groups"):
        eigene = tage.get(f.pk, [])
        offen = next((t for t in eigene if t.offen), None)
        if offen and heute:
            status = PAUSE if any(p.ende is None for p in offen.pausen.all()) else DA
        elif eigene:
            status = GEGANGEN
        else:
            status = NICHT_DA
        netto = sum((t.netto_sekunden(jetzt if heute else None) or 0) for t in eigene)
        pausen_liste = [f"{timezone.localtime(pa.beginn):%H:%M}–{timezone.localtime(pa.ende):%H:%M}" if pa.ende
                        else f"{timezone.localtime(pa.beginn):%H:%M}–…" for t in eigene for pa in t.pausen.all()]
        pausen = sum(t.pausen_sekunden(t.ende or (jetzt if heute else None)) for t in eigene)
        zeilen.append({
            "f": f, "status": status, "status_text": STATUS_TEXT[status], "ist_fahrer": f.ist_fahrer,
            "beginn": timezone.localtime(eigene[0].beginn) if eigene else None,
            "ende": timezone.localtime(eigene[-1].ende) if eigene and eigene[-1].ende else None,
            "netto_text": zeiten.dauer_text(netto) if eigene else "", "pausen_text": zeiten.dauer_text(pausen) if eigene else "",
            "pruefen": any(t.status == Arbeitstag.PRUEFEN or (t.ende is None and not heute) for t in eigene),
            "netto": netto, "pausen_liste": pausen_liste, "geaendert": any(t.geaendert for t in eigene),
            "offline": any(t.offline for t in eigene), "laeuft": any(t.ende is None for t in eigene),
        })
    reihenfolge = {DA: 0, PAUSE: 1, GEGANGEN: 2, NICHT_DA: 3}
    zeilen.sort(key=lambda z: (reihenfolge[z["status"]], z["f"].kuerzel))
    return zeilen


def fahrten_am(tag=None):
    tag = tag or timezone.localdate()
    qs = (Tourfahrt.objects.filter(datum=tag).select_related("tour", "fahrzeug", "fahrer")
          .annotate(stopps_gesamt=Count("stopps", distinct=True), gps=Count("gps_punkte", distinct=True)))
    zeilen = []
    for f in qs:
        erledigt = sum(1 for s in f.stopps.all() if s.erledigt)
        zeilen.append({"f": f, "fahrer": fahrer_name(f.fahrer) if f.fahrer_id else "– nicht zugeteilt –",
                       "erledigt": erledigt, "gesamt": f.stopps_gesamt, "gps": f.gps,
                       "beginn": timezone.localtime(f.gestartet_am) if f.gestartet_am else None,
                       "ende": timezone.localtime(f.beendet_am) if f.beendet_am else None})
    return zeilen


def _punkt(adresse):
    """Koordinate aus dem Zwischenspeicher (keine neue Abfrage beim Kartendienst)."""
    from touren.routen import _norm

    g = Geopunkt.objects.filter(adresse=_norm(adresse)).first()
    return [float(g.breite), float(g.laenge)] if g else None


def strecke(fahrt):
    """Daten für die Streckenkarte: GPS-Spur, Stopps mit Ankunftszeit, Start/Ziel. -> dict (JSON-fähig)"""
    from touren.logik import start_von, ziel_von

    spur = [[float(p.breite), float(p.laenge), timezone.localtime(p.zeit).strftime("%H:%M")]
            for p in fahrt.gps_punkte.order_by("zeit", "pk")]
    stopps = []
    for s in fahrt.stopps.select_related("beleg__kunde", "kunde").order_by("reihenfolge", "pk"):
        punkt = [float(s.breite), float(s.laenge)] if s.breite is not None and s.laenge is not None else _punkt(s.routen_adresse or s.adresse)
        zeit = s.angekommen_am or s.zeit
        stopps.append({"nr": s.reihenfolge, "name": s.name, "adresse": s.routen_adresse or s.adresse, "punkt": punkt,
                       "zeit": timezone.localtime(zeit).strftime("%H:%M") if zeit else "", "erledigt": s.erledigt})
    tage = Fahrereinstellung.laden().gps_aufbewahrung_tage
    return {"spur": spur, "stopps": stopps, "start": _punkt(start_von(fahrt)), "ziel": _punkt(ziel_von(fahrt)),
            "geloescht": not spur and fahrt.km_gps is not None, "aufbewahrung_tage": tage}


# --- Tagesbericht ---------------------------------------------------------------------------------------------

def tagesbericht(tag):
    """Stunden aller Mitarbeiter an einem Tag + Touren. Nicht Erschienene nur als Namensliste."""
    alle = anwesenheit(tag)
    da = [z for z in alle if z["status"] != NICHT_DA]
    for z in da:
        hinweise = []
        if z["laeuft"]:
            hinweise.append("läuft noch" if tag == timezone.localdate() else "Ende fehlt – zu prüfen")
        elif z["pruefen"]:
            hinweise.append("zu prüfen")
        if z["geaendert"]:
            hinweise.append("nachträglich geändert")
        if z["offline"]:
            hinweise.append("ohne Netz erfasst")
        z["hinweis"] = ", ".join(hinweise)
    summe = sum(z["netto"] for z in da)
    return {"tag": tag, "zeilen": da, "fehlen": [z["f"] for z in alle if z["status"] == NICHT_DA and z["f"].aktiv],
            "summe_text": zeiten.dauer_text(summe), "stunden": auswertung.stunden(summe), "fahrten": fahrten_am(tag)}


def tage_mit_zeiten(jahr, monat):
    return sorted(set(Arbeitstag.objects.filter(datum__year=jahr, datum__month=monat).values_list("datum", flat=True)))


def tagesbericht_csv(berichte):
    zeilen = []
    for b in berichte:
        for z in b["zeilen"]:
            zeilen.append([b["tag"].strftime("%d.%m.%Y"), z["f"].kuerzel, z["f"].name, "Fahrer" if z["ist_fahrer"] else "Mitarbeiter",
                           z["beginn"].strftime("%H:%M") if z["beginn"] else "", z["ende"].strftime("%H:%M") if z["ende"] else "",
                           z["pausen_text"], " ".join(z["pausen_liste"]), z["netto_text"], auswertung.stunden(z["netto"]),
                           z["hinweis"]])
    return auswertung._csv(["Datum", "Kürzel", "Name", "Art", "Beginn", "Ende", "Pausen", "Pausenzeiten", "Arbeitszeit",
                            "Stunden", "Hinweis"], zeilen)


# --- Monat + Paket für den Steuerberater -----------------------------------------------------------------------

def monatsuebersicht(jahr, monat):
    leute = []
    for f in Fahrer.objects.select_related("benutzer").prefetch_related("benutzer__groups"):
        z = auswertung.stundenzettel(f, jahr, monat)
        if z["zeilen"] or f.aktiv:
            leute.append({"f": f, "z": z, "tage": len(z["zeilen"]), "art": "Fahrer" if f.ist_fahrer else "Mitarbeiter",
                          "pruefen": sum(1 for r in z["zeilen"] if r["pruefen"])})
    autos = []
    for fz in Fahrzeug.objects.all():
        fb = auswertung.fahrtenbuch(fz, jahr, monat)
        if fb["zeilen"] or fz.aktiv:
            gps = sum((r["f"].km_gps or 0) for r in fb["zeilen"])
            autos.append({"fz": fz, "fb": fb, "fahrten": len(fb["zeilen"]), "km_gps": gps})
    return {"jahr": jahr, "monat": monat, "monat_text": auswertung.monat_text(jahr, monat), "leute": leute, "autos": autos,
            "stunden": sum(r["z"]["stunden"] for r in leute), "brutto": sum(r["z"]["brutto"] for r in leute),
            "km": sum(r["fb"]["km_summe"] or 0 for r in autos), "km_geld": sum(r["fb"]["km_geld"] or 0 for r in autos),
            "abgeschlossen": Monatsabschluss.objects.filter(jahr=jahr, monat=monat).first()}


def monatsuebersicht_csv(m):
    zeilen = [[r["f"].kuerzel, r["f"].name, r["art"], r["f"].get_beschaeftigung_display(), r["tage"], r["z"]["stunden"],
               r["f"].stundenlohn, r["z"]["brutto"], r["z"]["limit"] or "", "ja" if r["z"]["ueber_limit"] else ""]
              for r in m["leute"]]
    teil1 = auswertung._csv(["Kürzel", "Name", "Art", "Beschäftigung", "Arbeitstage", "Stunden", "Stundenlohn", "Brutto",
                             "Limit Std.", "Limit überschritten"], zeilen)
    zeilen = [[r["fz"].name, r["fz"].kennzeichen, r["fahrten"], r["fb"]["km_summe"], r["km_gps"], r["fz"].km_satz,
               r["fb"]["km_geld"]] for r in m["autos"]]
    teil2 = auswertung._csv(["Fahrzeug", "Kennzeichen", "Fahrten", "km (Tacho)", "km (GPS)", "km-Satz", "Kilometergeld"], zeilen)
    return teil1 + "\r\n" + teil2.lstrip("﻿")  # BOM nur einmal am Anfang


def _dokument(vorlage, kontext):
    """PDF (Server mit WeasyPrint) oder – ohne WeasyPrint – die Druckansicht als HTML. -> (bytes, endung)"""
    from kern import pdf
    from kern.models import Firma

    html = render_to_string(vorlage, {**kontext, "firma": Firma.laden(), "jetzt": timezone.now(), "als_pdf": True})
    if pdf.verfuegbar():
        return pdf.html_zu_pdf(html), "pdf"
    return html.encode("utf-8"), "html"


def paket(jahr, monat):
    """ZIP für den Steuerberater: Monatsübersicht + je Mitarbeiter Stundenzettel + je Fahrzeug Fahrtenbuch (PDF + CSV).
    -> (zip-bytes, dateiname, [enthaltene Dateien])"""
    m = monatsuebersicht(jahr, monat)
    teil = f"{jahr}-{monat:02d}"
    puffer, namen = io.BytesIO(), []
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        def rein(name, daten):
            z.writestr(name, daten)
            namen.append(name)

        inhalt, endung = _dokument("mitarbeiter/druck_monat.html", {"m": m})
        rein(f"Monatsuebersicht_{teil}.{endung}", inhalt)
        rein(f"Monatsuebersicht_{teil}.csv", monatsuebersicht_csv(m).encode("utf-8"))
        for r in m["leute"]:
            if not r["z"]["zeilen"]:
                continue
            name = f"Stundenzettel/{r['f'].kuerzel}_{r['f'].nachname}_{teil}"
            inhalt, endung = _dokument("touren/druck_stundenzettel.html", {"z": r["z"]})
            rein(f"{name}.{endung}", inhalt)
            rein(f"{name}.csv", auswertung.stundenzettel_csv(r["z"]).encode("utf-8"))
        for r in m["autos"]:
            if not r["fb"]["zeilen"]:
                continue
            name = f"Fahrtenbuch/{r['fz'].kennzeichen.replace(' ', '')}_{teil}"
            inhalt, endung = _dokument("touren/druck_fahrtenbuch.html", {"fb": r["fb"]})
            rein(f"{name}.{endung}", inhalt)
            rein(f"{name}.csv", auswertung.fahrtenbuch_csv(r["fb"]).encode("utf-8"))
        berichte = [tagesbericht(t) for t in tage_mit_zeiten(jahr, monat)]
        if berichte:
            rein(f"Tagesberichte/Tagesberichte_{teil}.csv", tagesbericht_csv(berichte).encode("utf-8"))
        for b in berichte:
            inhalt, endung = _dokument("mitarbeiter/druck_tag.html", {"b": b})
            rein(f"Tagesberichte/{b['tag']:%Y-%m-%d}.{endung}", inhalt)
    return puffer.getvalue(), f"Mitarbeiter_{teil}.zip", namen
