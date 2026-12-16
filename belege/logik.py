"""Geschäftslogik der Belege: Positionen, Abschluss, Belegkette."""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from artikel import kalkulation
from artikel.models import REGELSTEUERSATZ
from kern.models import Firma, Nummernkreis
from kunden.models import SOFORT_FAELLIG
from lager.models import Lagerbewegung, buchen

from .models import Beleg, BelegGesperrt, NeinVerkauf, Position, offene_positionen, runden


class BelegFehler(Exception):
    pass


def _naechste_pos(beleg):
    return (beleg.positionen.aggregate(m=Max("pos"))["m"] or 0) + 1


def _pruefe_entwurf(beleg):
    if not beleg.ist_entwurf:
        raise BelegGesperrt(f"{beleg} ist abgeschlossen und kann nicht geändert werden.")


@transaction.atomic
def artikel_hinzufuegen(beleg, artikel, menge=Decimal("1"), rabatt_prozent=None, preis_netto=None):
    """Fügt eine Artikelposition hinzu, bei Pfandartikeln automatisch die Pfandposition dazu."""
    _pruefe_entwurf(beleg)
    from artikel.preise import preis_fuer

    p = preis_fuer(artikel, beleg.kunde, beleg.leistungsdatum)
    quelle = p.quelle
    if preis_netto is None and rabatt_prozent is not None:
        # Rabatt vorgegeben (Kasse, Werkstatt): Preis ohne Kundenrabatt, aber mit Aktion/Festpreis
        p0 = preis_fuer(artikel, None, beleg.leistungsdatum)
        preis_netto, quelle = (p.preis_netto, p.quelle) if p.quelle.startswith("Festpreis") else (p0.preis_netto, p0.quelle)
    elif preis_netto is None:
        preis_netto = p.preis_netto
    if rabatt_prozent is None:
        rabatt_prozent = p.rabatt_prozent
    teile = artikel.set_teile
    langtext = artikel.verkaufstext.strip()
    if teile:
        inhalt = "Inhalt: " + ", ".join(f"{t.menge.normalize():f}× {t.bestandteil.bezeichnung}" for t in teile)
        langtext = f"{langtext}\n{inhalt}".strip()
    pos = Position.objects.create(
        beleg=beleg,
        pos=_naechste_pos(beleg),
        artikel=artikel,
        artikelnummer=artikel.artikelnummer,
        bezeichnung=artikel.bezeichnung if not artikel.hersteller else f"{artikel.bezeichnung} ({artikel.hersteller})",
        menge=menge,
        einheit=artikel.einheit,
        einzelpreis_netto=preis_netto,
        rabatt_prozent=rabatt_prozent,
        preisquelle=quelle[:120],
        steuersatz=artikel.steuersatz,
        langtext=langtext,
        # EK zum Zeitpunkt des Verkaufs festhalten (Rohertrag); Set ohne eigenen EK: Summe der Bestandteile
        ek_netto=artikel.ek_netto if artikel.ek_netto or not teile else artikel.set_ek,
    )
    zusatzpositionen_anlegen(pos)
    return pos


def _zusatz(pos, zusatz, nummer, bezeichnung, preis, steuersatz, ek):
    return Position.objects.create(
        beleg=pos.beleg, pos=_naechste_pos(pos.beleg), bezug=pos, artikelnummer=nummer, bezeichnung=bezeichnung,
        menge=pos.menge, einheit=pos.einheit, einzelpreis_netto=preis, steuersatz=steuersatz, ist_pfand=True,
        zusatz=zusatz, ek_netto=ek)


def altteilwert(pos):
    """Wert des zurückgegebenen Altteils je Einheit: Altteilwert-% vom tatsächlichen Verkaufspreis (nach Rabatt)."""
    prozent = Firma.laden().altteilwert_prozent
    return runden(pos.einzelpreis_netto * (1 - pos.rabatt_prozent / 100) * prozent / 100)


def zusatzpositionen_anlegen(pos):
    """Pfand, Umweltbeitrag und Altteilsteuer hängen als Zusatzpositionen an der Artikelposition (ohne Rabatt, ohne
    Rohertrag) und folgen ihr bei Menge, Weiterführen und Löschen.

    Altteilsteuer: Das zurückgegebene Altteil ist Teil des Entgelts (Tausch mit Baraufgabe). Es wird als Altteilwert
    mit dem Steuersatz des Teils berechnet und als „Rückgabe Altteil“ ohne Steuer wieder abgezogen – der Kunde zahlt
    so genau die Umsatzsteuer auf den Altteilwert."""
    a = pos.artikel
    if a.pfand_netto > 0:
        _zusatz(pos, Position.PFAND, "PFAND", f"Altteilpfand zu {a.artikelnummer}", a.pfand_netto, a.steuersatz,
                a.pfand_netto)  # Pfand ist durchlaufend: kein Rohertrag
    if a.umweltbeitrag_netto > 0:
        _zusatz(pos, Position.UMWELT, "UMWELT", f"Umwelt-/Entsorgungsbeitrag zu {a.artikelnummer}",
                a.umweltbeitrag_netto, a.steuersatz, a.umweltbeitrag_netto)
    if a.austauschteil and a.steuersatz > 0:
        wert = altteilwert(pos)
        if wert > 0:
            _zusatz(pos, Position.ALTTEIL, "ALTTEIL", f"Altteilwert zu {a.artikelnummer} (Altteilsteuer)", wert,
                    a.steuersatz, wert)
            _zusatz(pos, Position.ALTTEIL_RUECK, "ALTTEIL", f"Rückgabe Altteil zu {a.artikelnummer}", -wert,
                    Decimal("0"), -wert)


@transaction.atomic
def freie_position(beleg, bezeichnung, menge, preis_netto, steuersatz, einheit="Stk", ek_netto=None):
    """ek_netto: Einkaufspreis je Einheit; 0 = kein Wareneinsatz (z. B. Arbeitslohn), None = unbekannt."""
    _pruefe_entwurf(beleg)
    return Position.objects.create(
        beleg=beleg,
        pos=_naechste_pos(beleg),
        bezeichnung=bezeichnung,
        menge=menge,
        einheit=einheit,
        einzelpreis_netto=preis_netto,
        steuersatz=steuersatz,
        ek_netto=ek_netto,
    )


def _gruppen(beleg):
    """Positionen als Gruppen: Artikelposition samt ihren Zusatzpositionen (Pfand, Umweltbeitrag, Altteil)."""
    gruppen, index = [], {}
    for p in beleg.positionen.order_by("pos", "id"):
        if p.ist_pfand and p.bezug_id in index:
            gruppen[index[p.bezug_id]].append(p)
        else:
            index[p.pk] = len(gruppen)
            gruppen.append([p])
    return gruppen


def _gruppen_nummerieren(gruppen):
    nr = 0
    for g in gruppen:
        for p in g:
            nr += 1
            if p.pos != nr:
                p.pos = nr
                p.save(update_fields=["pos"])


@transaction.atomic
def position_verschieben(position, richtung):
    """Position (mit ihren Zusatzpositionen) eine Stelle nach oben (-1) oder unten (+1). -> neue Positionsnummer"""
    beleg = Beleg.objects.select_for_update().get(pk=position.beleg_id)
    _pruefe_entwurf(beleg)
    haupt = position.bezug_id if position.ist_pfand and position.bezug_id else position.pk
    gruppen = _gruppen(beleg)
    i = next((n for n, g in enumerate(gruppen) if g[0].pk == haupt), None)
    if i is None:
        return position.pos
    j = i + (1 if richtung > 0 else -1)
    if 0 <= j < len(gruppen):
        gruppen[i], gruppen[j] = gruppen[j], gruppen[i]
        _gruppen_nummerieren(gruppen)
    return Position.objects.get(pk=haupt).pos


@transaction.atomic
def position_einreihen(position, nach_pos):
    """Neue Position (samt Zusätzen) direkt hinter die Position mit der Nummer nach_pos stellen (Taste Einfg)."""
    beleg = position.beleg
    gruppen = _gruppen(beleg)
    neu_g = next((g for g in gruppen if g[0].pk == position.pk), None)
    if neu_g is None:
        return
    gruppen.remove(neu_g)
    ziel = next((n for n, g in enumerate(gruppen) if any(p.pos == nach_pos for p in g)), None)
    if ziel is None:
        gruppen.append(neu_g)
    else:
        gruppen.insert(ziel + 1, neu_g)
    _gruppen_nummerieren(gruppen)


def kundenrabatt_uebernehmen(beleg, alter_kunde):
    """Bei Kundenwechsel: Positionen, die noch Preis und Rabatt des alten Kunden haben, bekommen die des neuen
    (Festpreis, Gruppenregel, Kundenrabatt, Aktion). Von Hand geänderte Positionen bleiben. Pfand bleibt ohne Rabatt."""
    from artikel.preise import preis_fuer

    _pruefe_entwurf(beleg)
    anzahl = 0
    for pos in beleg.positionen.filter(artikel__isnull=False, ist_pfand=False).select_related("artikel"):
        alt = preis_fuer(pos.artikel, alter_kunde, beleg.leistungsdatum)
        if (pos.einzelpreis_netto, pos.rabatt_prozent) != (alt.preis_netto, alt.rabatt_prozent):
            continue
        neu = preis_fuer(pos.artikel, beleg.kunde, beleg.leistungsdatum)
        if (neu.preis_netto, neu.rabatt_prozent) != (alt.preis_netto, alt.rabatt_prozent):
            pos.einzelpreis_netto, pos.rabatt_prozent, pos.preisquelle = neu.preis_netto, neu.rabatt_prozent, neu.quelle[:120]
            pos.save(update_fields=["einzelpreis_netto", "rabatt_prozent", "preisquelle"])
            anzahl += 1
    return anzahl


def pfand_mitziehen(position):
    """Zusatzpositionen übernehmen die Menge ihrer Artikelposition; der Altteilwert folgt auch Preis und Rabatt."""
    wert = None
    for zusatz in position.pfandpositionen.all():
        felder = {}
        if zusatz.menge != position.menge:
            felder["menge"] = position.menge
        if zusatz.zusatz in (Position.ALTTEIL, Position.ALTTEIL_RUECK):
            wert = altteilwert(position) if wert is None else wert
            soll = wert if zusatz.zusatz == Position.ALTTEIL else -wert
            if zusatz.einzelpreis_netto != soll:
                felder["einzelpreis_netto"] = felder["ek_netto"] = soll
        if felder:
            for k, v in felder.items():
                setattr(zusatz, k, v)
            zusatz.save()


def neu_nummerieren(beleg):
    for i, pos in enumerate(beleg.positionen.order_by("pos", "id"), start=1):
        if pos.pos != i:
            pos.pos = i
            pos.save(update_fields=["pos"])


def _lager_wirksam(beleg):
    """Welche Menge-Richtung bucht dieser Beleg? (-1 Abgang, +1 Zugang, 0 keine Buchung)"""
    if beleg.typ in (Beleg.LIEFERSCHEIN, Beleg.KASSENBON):
        return -1  # Storno-Bons haben negative Mengen und buchen damit zurück
    if beleg.typ == Beleg.RECHNUNG:
        # Abgang nur, wenn die Ware nicht schon per Lieferschein gebucht wurde
        if any(v.typ == Beleg.LIEFERSCHEIN for v in beleg.kette()):
            return 0
        return -1
    if beleg.typ == Beleg.GUTSCHRIFT and beleg.ware_zurueck:
        return 1
    return 0


KREDIT_BELEGE = (Beleg.AUFTRAG, Beleg.LIEFERSCHEIN, Beleg.RECHNUNG)


def kreditlimit(beleg):
    """None ohne Limit, sonst {'limit', 'offen', 'neu', 'ueber'} – offen = unbezahlte Rechnungen des Kunden.
    Aufträge/Lieferscheine zählen mit ihrem Betrag, Rechnungen aus einer Kette nicht doppelt."""
    kunde = beleg.kunde
    if not kunde or kunde.kreditlimit is None or beleg.typ not in KREDIT_BELEGE:
        return None
    offen = sum((r.offen for r in kunde.belege.filter(typ=Beleg.RECHNUNG, status=Beleg.ABGESCHLOSSEN)), Decimal("0"))
    neu = beleg.summen["brutto"]
    return {"limit": kunde.kreditlimit, "offen": offen, "neu": neu, "ueber": offen + neu > kunde.kreditlimit}


@transaction.atomic
def abschliessen(beleg, benutzer, kreditlimit_pruefen=False, kreditlimit_freigabe=False):
    """Vergibt die lückenlose Nummer, friert den Beleg ein und bucht das Lager.
    kreditlimit_pruefen: an der Theke prüfen; kreditlimit_freigabe: Büro/Chef hat die Überschreitung bestätigt."""
    beleg = Beleg.objects.select_for_update().get(pk=beleg.pk)
    _pruefe_entwurf(beleg)
    if not beleg.positionen.exists():
        raise BelegFehler("Ein Beleg ohne Positionen kann nicht abgeschlossen werden.")
    k = kreditlimit(beleg) if kreditlimit_pruefen else None
    if k and k["ueber"] and not kreditlimit_freigabe:
        from kern.templatetags.autivo import euro

        raise BelegFehler(f"Kreditlimit überschritten: offen {euro(k['offen'])} + dieser Beleg {euro(k['neu'])} "
                          f"> Limit {euro(k['limit'])}. Freigabe nur durch Büro/Chef.")
    if beleg.typ in (Beleg.RECHNUNG, Beleg.GUTSCHRIFT) and beleg.kunde is None and beleg.summen["brutto"] > 250:
        raise BelegFehler("Rechnungen über 250 € brutto brauchen einen Kunden mit Anschrift.")

    heute = timezone.localdate()
    beleg.nummer = Nummernkreis.ziehe(beleg.typ, beleg.typ)
    beleg.datum = heute
    beleg.leistungsdatum = beleg.leistungsdatum or heute
    beleg.anschrift = beleg.anschrift_entwurf  # Rechnungsadresse (falls hinterlegt), sonst Kundenanschrift/Laufkunde
    beleg.lieferanschrift = beleg.lieferadresse.text if beleg.lieferadresse_id else ""
    beleg.rabatt_ausweisen = beleg.kunde.rabatt_ausweisen if beleg.kunde else True
    beleg.fahrzeug_text = beleg.fahrzeug.beleg_text() if beleg.fahrzeug_id else ""
    if not beleg.zahlungsart and beleg.kunde and beleg.kunde.zahlungsart:
        beleg.zahlungsart = beleg.kunde.zahlungsart  # Stand beim Abschluss festschreiben
    if beleg.typ == Beleg.RECHNUNG and beleg.zahlungsart in SOFORT_FAELLIG:
        beleg.faellig_am = heute
    elif beleg.typ == Beleg.RECHNUNG:
        tage = beleg.kunde.zahlungsziel_tage if beleg.kunde and beleg.kunde.zahlungsziel_tage is not None else None
        if tage is None:
            tage = Firma.laden().zahlungsziel_tage
        beleg.faellig_am = heute + timedelta(days=tage)
        kd = beleg.kunde
        if kd and kd.skonto_prozent and kd.skonto_tage is not None and beleg.zahlungsart_wirksam != "lastschrift":
            beleg.skonto_prozent, beleg.skonto_bis = kd.skonto_prozent, heute + timedelta(days=kd.skonto_tage)
    summen = beleg.berechne_summen()
    beleg.summe_netto, beleg.summe_steuer, beleg.summe_brutto = summen["netto"], summen["steuer"], summen["brutto"]

    richtung = _lager_wirksam(beleg)
    if richtung:
        positionen = beleg.positionen.filter(artikel__isnull=False, ist_pfand=False)
        if beleg.typ == Beleg.RECHNUNG:
            positionen = positionen.exclude(quelle__beleg__typ=Beleg.LIEFERSCHEIN)  # Sammelrechnung: schon geliefert
        for pos in positionen:
            menge = richtung * pos.menge
            art = Lagerbewegung.RETOURE if menge > 0 else Lagerbewegung.VERKAUF
            text = f"{beleg.get_typ_display()} {beleg.nummer}"
            teile = pos.artikel.set_teile
            if teile:  # Set: die Bestandteile werden gebucht
                for t in teile:
                    buchen(t.bestandteil, menge * t.menge, art, f"{text} (Set {pos.artikel.artikelnummer})", beleg=beleg)
            else:
                buchen(pos.artikel, menge, art, text, beleg=beleg)

    beleg.status = Beleg.ABGESCHLOSSEN
    beleg.abgeschlossen_von = benutzer
    beleg.abgeschlossen_am = timezone.now()
    beleg._abschluss_laeuft = True
    beleg.save()
    return beleg


@transaction.atomic
def weiterfuehren(quelle, neuer_typ, benutzer, nur_rueckstand=False):
    """Erzeugt aus einem abgeschlossenen Beleg den nächsten Beleg der Kette als Entwurf.
    Rückstandspositionen eines Auftrags bleiben offen (nur_rueckstand=True liefert genau diese nach)."""
    if neuer_typ not in dict(quelle.erlaubte_nachfolger()):
        raise BelegFehler(f"Aus {quelle} kann kein {dict(Beleg.TYPEN).get(neuer_typ, neuer_typ)} erstellt werden.")
    neu = Beleg.objects.create(
        typ=neuer_typ,
        kunde=quelle.kunde,
        fahrzeug=quelle.fahrzeug,
        vorgaenger=quelle,
        leistungsdatum=quelle.leistungsdatum,
        bemerkung=quelle.bemerkung,
        kommissionier_hinweis=quelle.kommissionier_hinweis,
        laufkunde=quelle.laufkunde,
        lieferadresse=quelle.lieferadresse,
        zahlungsart=quelle.zahlungsart,
        erstellt_von=benutzer,
    )
    zuordnung = {}
    offen_rueckstand = set(offene_positionen(Position.RUECKSTAND).filter(beleg=quelle).values_list("pk", flat=True))
    for pos in quelle.positionen.order_by("pos", "id"):
        alt_id = pos.pk
        bezug_alt = pos.bezug_id
        haupt = bezug_alt if pos.ist_pfand and bezug_alt else alt_id
        if pos.ist_pfand and bezug_alt and bezug_alt not in zuordnung:
            continue  # Pfand folgt seiner Artikelposition
        if not pos.ist_pfand:
            ist_rueckstand = pos.status == Position.RUECKSTAND
            if nur_rueckstand and haupt not in offen_rueckstand:
                continue
            if not nur_rueckstand and ist_rueckstand and quelle.typ == Beleg.AUFTRAG:
                continue
        pos.pk = None
        pos.id = None
        pos.beleg = neu
        pos.bezug = zuordnung.get(bezug_alt)
        pos.quelle_id = alt_id
        if neuer_typ != Beleg.AUFTRAG:
            pos.status = Position.VERKAUF
        pos.save()
        zuordnung[alt_id] = pos
    if nur_rueckstand and not zuordnung:
        neu.delete()
        raise BelegFehler(f"In {quelle} ist kein Rückstand mehr offen.")
    if quelle.typ == Beleg.AUFTRAG and neuer_typ == Beleg.RECHNUNG:
        anzahlungen_abziehen(neu, quelle)
    neu_nummerieren(neu)
    return neu


def nachtrag(lieferschein, benutzer):
    """Vergessene Positionen: neuer Lieferschein-Entwurf zum selben Kunden/Lieferort, verknüpft mit dem Original.
    Der abgeschlossene Lieferschein bleibt unverändert (GoBD); beide kommen später in die (Sammel-)Rechnung."""
    if lieferschein.typ != Beleg.LIEFERSCHEIN or lieferschein.status != Beleg.ABGESCHLOSSEN:
        raise BelegFehler("Ein Nachtrag geht nur zu einem abgeschlossenen Lieferschein.")
    return Beleg.objects.create(
        typ=Beleg.LIEFERSCHEIN, kunde=lieferschein.kunde, fahrzeug=lieferschein.fahrzeug, vorgaenger=lieferschein,
        leistungsdatum=lieferschein.leistungsdatum, laufkunde=lieferschein.laufkunde,
        lieferadresse=lieferschein.lieferadresse, zahlungsart=lieferschein.zahlungsart,
        besteller=lieferschein.besteller, bestellnummer=lieferschein.bestellnummer,
        bemerkung=f"Nachtrag zu Lieferschein {lieferschein.nummer}", erstellt_von=benutzer)


def nein_verkauf(position, grund, benutzer):
    """Position aus dem Entwurf entfernen und als Nein-Verkauf festhalten (Pfand geht mit)."""
    beleg = position.beleg
    NeinVerkauf.objects.create(
        grund=grund if grund in dict(NeinVerkauf.GRUENDE) else NeinVerkauf.SONSTIGES,
        artikel=position.artikel, artikelnummer=position.artikelnummer, bezeichnung=position.bezeichnung,
        menge=position.menge, preis_netto=position.einzelpreis_netto, kunde=beleg.kunde, beleg=beleg, benutzer=benutzer,
    )
    position.delete()



# ---------- Sammelrechnung ----------
def offene_lieferscheine(kunde=None):
    """Abgeschlossene Lieferscheine, die noch in keiner Rechnung stehen (auch nicht im Entwurf)."""
    qs = (Beleg.objects.filter(typ=Beleg.LIEFERSCHEIN, status=Beleg.ABGESCHLOSSEN)
          .exclude(nachfolger__typ=Beleg.RECHNUNG)
          .exclude(positionen__folgepositionen__beleg__typ=Beleg.RECHNUNG))
    if kunde is not None:
        qs = qs.filter(kunde=kunde)
    return qs.select_related("kunde").order_by("kunde__name", "datum", "nummer").distinct()


def offene_auftraege(kunde=None):
    """Abgeschlossene Aufträge, aus denen noch nichts weitergeführt wurde (kein Lieferschein, keine Rechnung –
    Anzahlungsrechnungen zählen nicht). Sie können ohne Lieferschein in eine Sammelrechnung."""
    qs = (Beleg.objects.filter(typ=Beleg.AUFTRAG, status=Beleg.ABGESCHLOSSEN)
          .exclude(nachfolger__typ=Beleg.LIEFERSCHEIN)
          .exclude(pk__in=Beleg.objects.filter(typ=Beleg.RECHNUNG, ist_anzahlung=False, vorgaenger__isnull=False)
                   .values("vorgaenger"))
          .exclude(positionen__folgepositionen__isnull=False))
    if kunde is not None:
        qs = qs.filter(kunde=kunde)
    return qs.select_related("kunde").order_by("kunde__name", "datum", "nummer").distinct()


def faellig_bis(intervall, heute=None):
    """Bis zu welchem Lieferdatum (ausschließlich) ein Intervall abgerechnet wird: Woche ab Montag, Monat ab dem 1."""
    heute = heute or timezone.localdate()
    if intervall == "woche":
        return heute - timedelta(days=heute.weekday())
    if intervall == "monat":
        return heute.replace(day=1)
    return None


@transaction.atomic
def sammelrechnung(lieferscheine, benutzer):
    """Eine Rechnung (Entwurf) über mehrere Lieferscheine und/oder Aufträge desselben Kunden. Jede Position merkt sich
    ihre Herkunft: Positionen aus Lieferscheinen buchen kein Lager mehr, kein Beleg kann zweimal abgerechnet werden.
    Aus Aufträgen werden Rückstandspositionen nicht berechnet (noch nicht geliefert); Anzahlungen werden abgezogen."""
    ids = [ls.pk for ls in lieferscheine]
    list(Beleg.objects.select_for_update().filter(pk__in=ids).values_list("pk", flat=True))  # Sperre gegen Doppelklick
    ls_liste = list(offene_lieferscheine().filter(pk__in=ids)) + list(offene_auftraege().filter(pk__in=ids))
    if len(ls_liste) != len(set(ids)) or not ls_liste:
        raise BelegFehler("Mindestens ein Lieferschein/Auftrag ist schon abgerechnet oder nicht abgeschlossen.")
    kunden = {ls.kunde_id for ls in ls_liste}
    if len(kunden) != 1 or None in kunden:
        raise BelegFehler("Eine Sammelrechnung geht nur über Belege desselben Kunden.")
    ls_liste.sort(key=lambda b: (b.datum, b.nummer))
    erster = ls_liste[0]
    re = Beleg.objects.create(
        typ=Beleg.RECHNUNG, kunde=erster.kunde, leistungsdatum=max(b.leistungsdatum or b.datum for b in ls_liste),
        bemerkung="Sammelrechnung über " + ", ".join(f"{b.nummer} vom {b.datum:%d.%m.%Y}" for b in ls_liste),
        lieferadresse=erster.lieferadresse if all(b.lieferadresse_id == erster.lieferadresse_id for b in ls_liste) else None,
        erstellt_von=benutzer,
    )
    nr = 0
    for ls in ls_liste:
        zuordnung, ausgelassen = {}, set()
        for pos in ls.positionen.order_by("pos", "id"):
            alt_id, bezug_alt = pos.pk, pos.bezug_id
            if ls.typ == Beleg.AUFTRAG and (pos.status == Position.RUECKSTAND or (pos.ist_pfand and bezug_alt in ausgelassen)):
                ausgelassen.add(alt_id)
                continue
            nr += 1
            pos.pk = pos.id = None
            pos.beleg, pos.pos, pos.quelle_id = re, nr, alt_id
            pos.bezug = zuordnung.get(bezug_alt)
            pos.status = Position.VERKAUF
            pos.save()
            zuordnung[alt_id] = pos
    for b in ls_liste:
        if b.typ == Beleg.AUFTRAG:
            anzahlungen_abziehen(re, b)
    if not re.positionen.exists():
        raise BelegFehler("In den gewählten Belegen ist nichts abzurechnen (nur Rückstand).")
    return re


def sammelrechnungen_faellig(benutzer=None, heute=None):
    """Für alle Kunden mit Intervall: Rechnungsentwürfe über die Lieferscheine bis Periodenbeginn. Idempotent."""
    from kunden.models import Kunde

    erstellt = []
    for kunde in Kunde.objects.exclude(sammelrechnung=""):
        bis = faellig_bis(kunde.sammelrechnung, heute)
        ls = [b for b in offene_lieferscheine(kunde) if b.datum and b.datum < bis]
        if ls:
            erstellt.append(sammelrechnung(ls, benutzer))
    return erstellt



# ---------- Anzahlung ----------
VERSAND_NR, RUECKGABE_NR, ANZAHLUNG_NR = "VERSAND", "RUECKGABE", "ANZAHLUNG"


@transaction.atomic
def anzahlungsrechnung(auftrag, betrag_brutto, benutzer, steuersatz=REGELSTEUERSATZ):
    """Anzahlungsrechnung (Entwurf) zu einem abgeschlossenen Auftrag. Die Schlussrechnung zieht sie automatisch ab."""
    if auftrag.typ != Beleg.AUFTRAG or auftrag.status != Beleg.ABGESCHLOSSEN:
        raise BelegFehler("Anzahlungen gibt es nur zu abgeschlossenen Aufträgen.")
    betrag_brutto = Decimal(betrag_brutto)
    if betrag_brutto <= 0 or betrag_brutto > auftrag.summe_brutto - angezahlt(auftrag):
        raise BelegFehler("Der Anzahlungsbetrag muss größer 0 sein und darf den offenen Auftragswert nicht übersteigen.")
    re = Beleg.objects.create(
        typ=Beleg.RECHNUNG, kunde=auftrag.kunde, laufkunde=auftrag.laufkunde, vorgaenger=auftrag, ist_anzahlung=True,
        fahrzeug=auftrag.fahrzeug, zahlungsart=auftrag.zahlungsart, lieferadresse=auftrag.lieferadresse, erstellt_von=benutzer,
    )
    netto = kalkulation.netto(betrag_brutto, steuersatz)
    Position.objects.create(beleg=re, pos=1, artikelnummer=ANZAHLUNG_NR, einheit="psch",
                            bezeichnung=f"Anzahlung zu Auftrag {auftrag.nummer} vom {auftrag.datum:%d.%m.%Y}",
                            menge=Decimal("1"), einzelpreis_netto=netto, steuersatz=steuersatz, ek_netto=Decimal("0"))
    return re


def anzahlungen(auftrag, nur_offen=True):
    """Positionen abgeschlossener Anzahlungsrechnungen zum Auftrag (nur_offen: noch nicht in einer Schlussrechnung)."""
    qs = Position.objects.filter(beleg__vorgaenger=auftrag, beleg__ist_anzahlung=True, beleg__status=Beleg.ABGESCHLOSSEN)
    return qs.filter(folgepositionen__isnull=True) if nur_offen else qs


def angezahlt(auftrag):
    return sum((kalkulation.brutto(p.gesamt_netto, p.steuersatz) for p in anzahlungen(auftrag, nur_offen=False)), Decimal("0"))


def anzahlungen_abziehen(rechnung, auftrag):
    """Schlussrechnung: jede noch nicht verrechnete Anzahlung als Minusposition (gleicher Steuersatz)."""
    for p in anzahlungen(auftrag):
        Position.objects.create(
            beleg=rechnung, pos=_naechste_pos(rechnung), artikelnummer=ANZAHLUNG_NR, einheit="psch",
            bezeichnung=f"abzüglich Anzahlung, Rechnung {p.beleg.nummer} vom {p.beleg.datum:%d.%m.%Y}",
            menge=Decimal("1"), einzelpreis_netto=-p.einzelpreis_netto, steuersatz=p.steuersatz, ek_netto=Decimal("0"),
            quelle=p,
        )


# ---------- Versandkosten ----------
def versand_berechnen(beleg):
    """{'gewicht', 'preis', 'frei', 'fehlt'} – Preis None, wenn das Gewicht über der höchsten Stufe liegt."""
    firma = Firma.laden()
    stufen = firma.versand_stufen()
    pos = list(beleg.positionen.filter(ist_pfand=False).exclude(artikelnummer__in=[VERSAND_NR, ANZAHLUNG_NR])
               .select_related("artikel"))
    gewicht = sum((p.menge * p.artikel.versandgewicht for p in pos if p.artikel), Decimal("0"))
    fehlt = [p.artikelnummer for p in pos if p.artikel and not p.artikel.gewicht_kg]
    warenwert = sum((p.gesamt_netto for p in pos), Decimal("0"))
    frei = firma.versand_frei_ab is not None and warenwert >= firma.versand_frei_ab
    preis = Decimal("0") if frei else next((p for kg, p in stufen if gewicht <= kg), None)
    return {"gewicht": gewicht, "preis": preis, "frei": frei, "fehlt": fehlt, "stufen": bool(stufen)}


@transaction.atomic
def versand_setzen(beleg):
    """Ersetzt die Versandposition des Entwurfs durch die aktuell berechnete."""
    _pruefe_entwurf(beleg)
    v = versand_berechnen(beleg)
    if not v["stufen"]:
        raise BelegFehler("Keine Versandkosten-Staffel hinterlegt (Firmendaten).")
    if v["preis"] is None:
        raise BelegFehler(f"{zahl_text(v['gewicht'])} kg liegen über der höchsten Staffel – bitte Spedition als freie Position.")
    beleg.positionen.filter(artikelnummer=VERSAND_NR).delete()
    text = "Versandkosten" + (" (frei)" if v["frei"] else f" ({zahl_text(v['gewicht'])} kg)")
    Position.objects.create(beleg=beleg, pos=_naechste_pos(beleg), artikelnummer=VERSAND_NR, bezeichnung=text,
                            menge=Decimal("1"), einheit="psch", einzelpreis_netto=v["preis"], ek_netto=Decimal("0"))
    return v


def zahl_text(wert):
    from kern.templatetags.autivo import zahl

    return zahl(wert)


# ---------- Rückgabegebühr ----------
@transaction.atomic
def rueckgabegebuehr(gutschrift, prozent):
    """Minusposition(en) in der Gutschrift: prozent vom Warenwert, je Steuersatz eine Position."""
    _pruefe_entwurf(gutschrift)
    if gutschrift.typ != Beleg.GUTSCHRIFT:
        raise BelegFehler("Eine Rückgabegebühr gibt es nur in Gutschriften.")
    prozent = Decimal(prozent)
    if not 0 < prozent <= 100:
        raise BelegFehler("Bitte einen Prozentsatz zwischen 0 und 100 angeben.")
    gutschrift.positionen.filter(artikelnummer=RUECKGABE_NR).delete()
    je_satz = {}
    for p in gutschrift.positionen.filter(artikel__isnull=False, ist_pfand=False):
        je_satz[p.steuersatz] = je_satz.get(p.steuersatz, Decimal("0")) + p.gesamt_netto
    for satz, netto in sorted(je_satz.items()):
        betrag = runden(netto * prozent / 100)
        if betrag:
            Position.objects.create(beleg=gutschrift, pos=_naechste_pos(gutschrift), artikelnummer=RUECKGABE_NR,
                                    bezeichnung=f"Rücknahmegebühr {zahl_text(prozent)} %", menge=Decimal("1"), einheit="psch",
                                    einzelpreis_netto=-betrag, steuersatz=satz, ek_netto=Decimal("0"))



# ---------- Rabatt auf den ganzen Beleg ----------
BELEGRABATT_NR = "BELEGRABATT"


@transaction.atomic
def belegrabatt(beleg, prozent):
    """Zusatzrabatt auf den Warenwert als Minusposition je Steuersatz (0 = entfernen). Pfand/Versand/Anzahlung zählen nicht."""
    _pruefe_entwurf(beleg)
    prozent = Decimal(prozent)
    if not 0 <= prozent < 100:
        raise BelegFehler("Bitte einen Rabatt zwischen 0 und 100 % angeben.")
    beleg.positionen.filter(artikelnummer=BELEGRABATT_NR).delete()
    if not prozent:
        return
    je_satz = {}
    for p in beleg.positionen.filter(ist_pfand=False).exclude(
            artikelnummer__in=[VERSAND_NR, ANZAHLUNG_NR, RUECKGABE_NR, BELEGRABATT_NR]):
        je_satz[p.steuersatz] = je_satz.get(p.steuersatz, Decimal("0")) + p.gesamt_netto
    for satz, netto in sorted(je_satz.items()):
        betrag = runden(netto * prozent / 100)
        if betrag:
            Position.objects.create(beleg=beleg, pos=_naechste_pos(beleg), artikelnummer=BELEGRABATT_NR,
                                    bezeichnung=f"Zusatzrabatt {zahl_text(prozent)} %", menge=Decimal("1"), einheit="psch",
                                    einzelpreis_netto=-betrag, steuersatz=satz, ek_netto=Decimal("0"))
