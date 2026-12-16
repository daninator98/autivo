"""Werkstattaufträge: aus Terminen anlegen, Status führen, Reifen beim Wechsel, Zusatzarbeiten mit Kundenfreigabe."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from artikel import kalkulation
from artikel.models import REGELSTEUERSATZ
from belege.models import runden

from . import reifen
from .models import Auftrag, AuftragsPosition, Reifensatz, Termin, Zusatzarbeit

STEUER = REGELSTEUERSATZ
# Ein Tipp auf dem Tablet bringt den Auftrag zum üblichen nächsten Schritt
NAECHSTER = {Auftrag.GEPLANT: Auftrag.ANGENOMMEN, Auftrag.ANGENOMMEN: Auftrag.IN_ARBEIT, Auftrag.IN_ARBEIT: Auftrag.FERTIG,
             Auftrag.WARTET_TEILE: Auftrag.IN_ARBEIT, Auftrag.FERTIG: Auftrag.ABGEHOLT}
NAECHSTER_TEXT = {Auftrag.GEPLANT: "Fahrzeug angenommen", Auftrag.ANGENOMMEN: "Arbeit beginnen",
                  Auftrag.IN_ARBEIT: "Fertig", Auftrag.WARTET_TEILE: "Teile da – weiter", Auftrag.FERTIG: "Abgeholt"}


class AuftragFehler(Exception):
    pass


def netto(brutto, steuersatz=STEUER):
    return kalkulation.netto(brutto, steuersatz)


def brutto(netto_betrag, steuersatz=STEUER):
    return kalkulation.brutto(netto_betrag, steuersatz)


def summen(auftrag):
    positionen = list(auftrag.positionen.all())
    n = sum((p.gesamt_netto for p in positionen), Decimal("0"))
    b = sum((p.gesamt_brutto for p in positionen), Decimal("0"))
    mit_ek = [p for p in positionen if p.rohertrag is not None]
    roh = sum((p.rohertrag for p in mit_ek), Decimal("0"))
    from artikel.kalkulation import marge

    return {"netto": n, "brutto": b, "steuer": b - n, "rohertrag": roh,
            "marge": marge(sum((p.gesamt_netto for p in mit_ek), Decimal("0")) - roh, sum((p.gesamt_netto for p in mit_ek), Decimal("0"))),
            "ohne_ek": len(positionen) - len(mit_ek)}


def leistung_als_position(auftrag, leistung):
    return AuftragsPosition.objects.create(
        auftrag=auftrag, art=AuftragsPosition.LOHN, leistung=leistung, bezeichnung=leistung.name, menge=Decimal("1"),
        einheit="Pausch.", einzelpreis_netto=netto(leistung.preis_ab), ek_netto=Decimal("0"))


@transaction.atomic
def aus_termin(termin):
    """Legt zum gebuchten Termin den Werkstattauftrag an (einmal; ein zweiter Aufruf ändert nichts)."""
    vorhanden = Auftrag.objects.filter(termin=termin).first()
    if vorhanden:
        return vorhanden
    auftrag = Auftrag.objects.create(termin=termin, kunde=termin.kunde, fahrzeug=termin.fahrzeug,
                                     notiz=termin.anliegen, status_seit=timezone.now())
    from . import teile

    meldungen = []
    for leistung in termin.leistungen.all():
        leistung_als_position(auftrag, leistung)
        for lt in leistung.teile.select_related("artikel"):  # z. B. Ölwechsel -> Ölfilter, Öl
            meldungen.append(teile.teil_mit_beschaffung(auftrag, lt.artikel, lt.menge, termin.erstellt_von)[1])
    unklar = []
    for tt in termin.teile.select_related("artikel"):  # bei der Buchung angegebene Teile
        if tt.artikel_id and tt.artikel.aktiv:
            meldungen.append(teile.teil_mit_beschaffung(auftrag, tt.artikel, tt.menge, termin.erstellt_von)[1])
        else:
            unklar.append(f"{tt.menge.normalize():f} × {tt.text}")
    if unklar:
        auftrag.notiz = (auftrag.notiz + "\n" if auftrag.notiz else "") + "Teile laut Buchung (bitte zuordnen): " + "; ".join(unklar)
        auftrag.save(update_fields=["notiz"])
    return auftrag


def auftraege_sicherstellen(tag_von, tag_bis):
    """Gebuchte Termine im Zeitraum ohne Auftrag nachziehen (z. B. Termine von vor dem Werkstatt-Modul)."""
    for t in Termin.objects.filter(status=Termin.GEBUCHT, beginn__gte=tag_von, beginn__lt=tag_bis, auftrag__isnull=True):
        aus_termin(t)


@transaction.atomic
def status_setzen(auftrag, neu, benutzer=None):
    if neu not in dict(Auftrag.STATUS):
        raise AuftragFehler("Unbekannter Status.")
    if auftrag.status in (Auftrag.ABGEHOLT, Auftrag.STORNIERT):
        raise AuftragFehler("Der Auftrag ist abgeschlossen und kann nicht mehr geändert werden.")
    if neu == auftrag.status:
        return auftrag
    alt = auftrag.status
    auftrag.status, auftrag.status_seit = neu, timezone.now()
    felder = ["status", "status_seit"]
    if neu == Auftrag.IN_ARBEIT and auftrag.mechaniker_id is None and benutzer is not None:
        auftrag.mechaniker = benutzer
        felder.append("mechaniker")
    auftrag.save(update_fields=felder)
    if neu == Auftrag.STORNIERT:
        reservierungen_aufloesen(auftrag)
    if neu in (Auftrag.FERTIG, Auftrag.ABGEHOLT):
        from .teile import verbaut

        verbaut(auftrag)
    if auftrag.termin_id:
        t = auftrag.termin
        if neu == Auftrag.ABGEHOLT and t.status in Termin.BELEGEND:
            t.status = Termin.ERLEDIGT
            t.save(update_fields=["status"])
        elif neu == Auftrag.STORNIERT and t.status in Termin.BELEGEND:
            t.status = Termin.STORNIERT
            t.save(update_fields=["status"])
            t.aufgaben.filter(erledigt_am__isnull=True).delete()
    from . import ereignisse

    ereignisse.auftrag_status(auftrag, alt)
    return auftrag


# --- Reifen beim Reifenwechsel --------------------------------------------------------------------

def reifen_kandidaten(auftrag):
    """Sätze des Fahrzeugs: im Lager (zum Montieren) und ausgelagert (wahrscheinlich gerade am Auto)."""
    qs = Reifensatz.objects.filter(kunde=auftrag.kunde).select_related("lagerort")
    if auftrag.fahrzeug_id:
        qs = qs.filter(fahrzeug=auftrag.fahrzeug)
    return {"im_lager": list(qs.filter(status__in=Reifensatz.IM_LAGER)),
            "am_auto": list(qs.filter(status=Reifensatz.AUSGELAGERT).order_by("-angelegt"))}


@transaction.atomic
def reifen_montiert(auftrag, satz, benutzer=None):
    if satz.kunde_id != auftrag.kunde_id or not satz.im_lager:
        raise AuftragFehler("Dieser Satz liegt nicht (mehr) im Lager.")
    reifen.auslagern(satz, benutzer, f"montiert – Auftrag {auftrag.nummer}")
    return satz


@transaction.atomic
def reifen_einlagern(auftrag, satz, lagerort, profile, benutzer=None, gebuehr_berechnen=True):
    """Abmontierten Satz (vorhanden oder neu) mit neuer Profiltiefe einlagern, Lagergebühr als Position."""
    if satz.pk and satz.kunde_id != auftrag.kunde_id:
        raise AuftragFehler("Der Satz gehört einem anderen Kunden.")
    satz.kunde = auftrag.kunde
    if auftrag.fahrzeug_id and not satz.fahrzeug_id:
        satz.fahrzeug = auftrag.fahrzeug
    for feld, wert in profile.items():
        if wert is not None:
            setattr(satz, feld, wert)
    reifen.einlagern(satz, lagerort, benutzer, f"abmontiert – Auftrag {auftrag.nummer}")
    if gebuehr_berechnen and satz.lagergebuehr and not auftrag.positionen.filter(art=AuftragsPosition.EINLAGERUNG).exists():
        AuftragsPosition.objects.create(
            auftrag=auftrag, art=AuftragsPosition.EINLAGERUNG, bezeichnung=f"Reifeneinlagerung {satz.get_saison_display()}"
            f"reifen ({satz.dimension or satz.anzahl})", menge=Decimal("1"), einheit="Saison",
            einzelpreis_netto=netto(satz.lagergebuehr), ek_netto=Decimal("0"))
    return satz


# --- Positionen & Zusatzarbeiten ------------------------------------------------------------------

def offen_fuer_aenderungen(auftrag):
    return auftrag.status not in (Auftrag.ABGEHOLT, Auftrag.STORNIERT) and auftrag.beleg_id is None


def position_hinzufuegen(auftrag, art, bezeichnung, menge, einzelpreis_brutto, artikel=None, einheit="Stk", ek_netto=None):
    """ek_netto: bei Teilen der Einkaufspreis je Einheit (sonst vom Artikel); Lohn & Co. haben keinen Wareneinsatz."""
    if not offen_fuer_aenderungen(auftrag):
        raise AuftragFehler("Der Auftrag ist abgeschlossen.")
    if ek_netto is None:
        ek_netto = artikel.ek_netto if artikel else (None if art == AuftragsPosition.TEIL else Decimal("0"))
    return AuftragsPosition.objects.create(auftrag=auftrag, art=art, artikel=artikel, bezeichnung=bezeichnung[:300],
                                           menge=Decimal(menge), einheit=einheit, einzelpreis_netto=netto(einzelpreis_brutto),
                                           ek_netto=ek_netto)


def zusatzarbeit_anfragen(auftrag, text, betrag_brutto):
    if not offen_fuer_aenderungen(auftrag):
        raise AuftragFehler("Der Auftrag ist abgeschlossen.")
    z = Zusatzarbeit.objects.create(auftrag=auftrag, text=text.strip()[:2000], betrag_brutto=runden(betrag_brutto))
    from . import ereignisse

    ereignisse.zusatzarbeit_angefragt(z)
    return z


@transaction.atomic
def zusatzarbeit_entscheiden(z, freigegeben):
    z = Zusatzarbeit.objects.select_for_update().get(pk=z.pk)
    if z.status != Zusatzarbeit.OFFEN:
        return z
    if not offen_fuer_aenderungen(z.auftrag):
        raise AuftragFehler("Der Auftrag ist bereits abgeschlossen.")
    z.status = Zusatzarbeit.FREIGEGEBEN if freigegeben else Zusatzarbeit.ABGELEHNT
    z.entschieden_am = timezone.now()
    z.save(update_fields=["status", "entschieden_am"])
    if freigegeben:
        AuftragsPosition.objects.create(auftrag=z.auftrag, art=AuftragsPosition.SONSTIGES,
                                        bezeichnung=f"Zusatzarbeit: {z.text}"[:300], menge=Decimal("1"),
                                        einheit="Pausch.", einzelpreis_netto=netto(z.betrag_brutto), ek_netto=Decimal("0"))
    return z


# --- Teile aus dem Artikelstamm & Rechnung ---------------------------------------------------------

def artikel_suchen(q, limit=10):
    from django.db.models import Q

    from artikel.models import Artikel, vergleich_q

    q = (q or "").strip()
    if len(q) < 2:
        return []
    treffer = Artikel.objects.filter(aktiv=True).filter(
        Q(artikelnummer__icontains=q) | Q(bezeichnung__icontains=q) | Q(herstellernummer__icontains=q)
        | Q(ean=q) | Q(hersteller__icontains=q) | vergleich_q(q)).order_by("bezeichnung")[:limit]
    from .models import verfuegbar

    return [(a, verfuegbar(a)) for a in treffer]


@transaction.atomic
def teil_hinzufuegen(auftrag, artikel, menge=Decimal("1")):
    """Artikel als Teil-Position (VK abzgl. Kundenrabatt, EK festgehalten) und für den Auftrag reservieren.
    -> (position, fehlmenge). Fehlmenge > 0: nicht genug frei am Lager – bestellen oder „wartet auf Teile“."""
    from .models import Reservierung, verfuegbar

    if not offen_fuer_aenderungen(auftrag):
        raise AuftragFehler("Der Auftrag ist abgeschlossen.")
    menge = Decimal(menge)
    if menge <= 0:
        raise AuftragFehler("Bitte eine Menge größer 0 eingeben.")
    frei = verfuegbar(artikel)
    from artikel.preise import preis_fuer

    preis = preis_fuer(artikel, auftrag.kunde).effektiv
    bez = artikel.bezeichnung if not artikel.hersteller else f"{artikel.bezeichnung} ({artikel.hersteller})"
    p = AuftragsPosition.objects.create(
        auftrag=auftrag, art=AuftragsPosition.TEIL, artikel=artikel, bezeichnung=f"{artikel.artikelnummer} {bez}"[:300],
        menge=menge, einheit=artikel.einheit, einzelpreis_netto=preis, steuersatz=artikel.steuersatz,
        ek_netto=artikel.ek_netto)
    Reservierung.objects.create(artikel=artikel, auftrag=auftrag, menge=menge)
    fehlt = max(menge - max(frei, Decimal("0")), Decimal("0"))
    if fehlt <= 0:
        p.teilestatus = AuftragsPosition.RESERVIERT
        p.save(update_fields=["teilestatus"])
    return p, fehlt


@transaction.atomic
def position_entfernen(auftrag, position):
    """Position löschen; bei Teilen die passende Reservierung mit auflösen."""
    from .models import Reservierung

    if not offen_fuer_aenderungen(auftrag):
        raise AuftragFehler("Der Auftrag ist abgeschlossen.")
    if position.artikel_id:
        r = Reservierung.objects.filter(auftrag=auftrag, artikel_id=position.artikel_id, menge=position.menge,
                                        aufgeloest_am__isnull=True).first()
        if r:
            r.delete()
    position.delete()


def reservierungen_aufloesen(auftrag):
    from .models import Reservierung

    Reservierung.objects.filter(auftrag=auftrag, aufgeloest_am__isnull=True).update(aufgeloest_am=timezone.now())


@transaction.atomic
def rechnung_erstellen(auftrag, benutzer):
    """Rechnungsentwurf aus dem Auftrag (Teile mit Pfand über belege.logik). Abschluss + Lagerbuchung im Beleg.
    Die Reservierungen enden, sobald die Rechnung abgeschlossen ist (Bestand ist dann gebucht)."""
    from belege import logik
    from belege.models import Beleg

    auftrag = Auftrag.objects.select_for_update().get(pk=auftrag.pk)
    if auftrag.beleg_id:
        return auftrag.beleg
    if auftrag.status == Auftrag.STORNIERT:
        raise AuftragFehler("Der Auftrag ist storniert.")
    positionen = list(auftrag.positionen.select_related("artikel"))
    if not positionen:
        raise AuftragFehler("Der Auftrag hat noch keine Positionen.")
    teile = [f"Werkstattauftrag {auftrag.nummer}"]
    if auftrag.fahrzeug_id:
        teile.append(f"Fahrzeug {auftrag.fahrzeug.kennzeichen}".strip())
    if auftrag.km_stand:
        teile.append(f"km-Stand {auftrag.km_stand:,}".replace(",", "."))
    beleg = Beleg.objects.create(typ=Beleg.RECHNUNG, kunde=auftrag.kunde, erstellt_von=benutzer,
                                 leistungsdatum=timezone.localdate(), bemerkung=" · ".join(teile))
    for p in positionen:
        if p.artikel_id:
            pos = logik.artikel_hinzufuegen(beleg, p.artikel, p.menge, rabatt_prozent=Decimal("0"),
                                            preis_netto=p.einzelpreis_netto)
            if p.ek_netto is not None and pos.ek_netto != p.ek_netto:
                pos.ek_netto = p.ek_netto
                pos.save(update_fields=["ek_netto"])
        else:
            logik.freie_position(beleg, p.bezeichnung, p.menge, p.einzelpreis_netto, p.steuersatz,
                                 einheit=p.einheit, ek_netto=p.ek_netto)
    auftrag.beleg = beleg
    auftrag.save(update_fields=["beleg"])
    return beleg
