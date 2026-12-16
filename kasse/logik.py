"""Kassenlogik: Bon erfassen, bezahlen, abbrechen, stornieren, Geldtransit, Tagesabschluss."""
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from belege import logik as beleg_logik
from belege.models import Beleg

from . import tse
from .models import Kasse, Kassenbewegung, Kassenvorgang, Tagesabschluss, TseVorgang

NULL = Decimal("0")


class KassenFehler(Exception):
    pass


# --- Kassenplatz ----------------------------------------------------------------------

def kasse_fuer(request):
    kasse = Kasse.objects.filter(pk=request.session.get("kasse_id"), aktiv=True).first()
    if kasse is None:
        kasse = Kasse.objects.filter(aktiv=True).order_by("pk").first()
    if kasse is None:
        kasse = Kasse.objects.create(name="Kasse 1", seriennummer="AUTIVO-K1")
    request.session["kasse_id"] = kasse.pk
    return kasse


def offener_bon(kasse):
    return (
        Beleg.objects.filter(typ=Beleg.KASSENBON, status=Beleg.ENTWURF, kassenvorgang__kasse=kasse)
        .select_related("kassenvorgang").order_by("pk").first()
    )


@transaction.atomic
def neuer_bon(kasse, benutzer):
    bon = Beleg.objects.create(typ=Beleg.KASSENBON, erstellt_von=benutzer)
    Kassenvorgang.objects.create(beleg=bon, kasse=kasse, kassierer=benutzer, training=kasse.trainingsmodus)
    return bon


def _tse_sicherstellen(kv):
    if kv.tse_id is None:
        kv.tse = tse.vorgang_starten(kv.kasse, belegart="TRAINING" if kv.training else "RECEIPT")
        kv.save(update_fields=["tse"])
    return kv.tse


def artikel_scannen(bon, artikel, menge=Decimal("1")):
    kv = bon.kassenvorgang
    _tse_sicherstellen(kv)  # TSE-Transaktion beginnt mit dem ersten Artikel
    # Gleicher Artikel nochmal gescannt -> Menge erhöhen statt neue Zeile
    vorhanden = bon.positionen.filter(artikel=artikel, ist_pfand=False).first()
    if vorhanden:
        vorhanden.menge += menge
        vorhanden.save()
        beleg_logik.pfand_mitziehen(vorhanden)
        return vorhanden
    return beleg_logik.artikel_hinzufuegen(bon, artikel, menge, rabatt_prozent=NULL)


def brutto_je_satz(summen):
    return {s["satz"]: s["netto"] + s["steuer"] for s in summen["saetze"]}


def bar_regel(brutto, heute=None):
    """Einstellbare Bar-Regeln aus den Firmendaten (Standard: keine). Es gibt keine fest eingebaute Betragsgrenze.
    -> {'ausweis': bool, 'ausweis_pflicht': bool, 'grenze': Decimal|None, 'grenze_ab': date|None, 'ueber_grenze': bool}"""
    from kern.models import Firma

    f = Firma.laden()
    heute = heute or timezone.localdate()
    brutto = Decimal(brutto or 0)
    ausweis = f.bar_ausweis_ab is not None and brutto >= f.bar_ausweis_ab
    grenze_aktiv = f.bar_obergrenze is not None and (f.bar_obergrenze_ab is None or heute >= f.bar_obergrenze_ab)
    return {"ausweis": ausweis, "ausweis_pflicht": ausweis and f.bar_ausweis_pflicht, "ausweis_ab": f.bar_ausweis_ab,
            "grenze": f.bar_obergrenze, "grenze_ab": f.bar_obergrenze_ab, "grenze_aktiv": grenze_aktiv,
            "ueber_grenze": grenze_aktiv and brutto > f.bar_obergrenze}


def bezahlen(bon, zahlart, gegeben, benutzer, ausweis_erfasst=False, ausweis_notiz=""):
    from . import gutscheine

    summen = bon.berechne_summen()
    brutto = summen["brutto"]
    if not bon.positionen.exists():
        raise KassenFehler("Der Bon ist leer.")
    if brutto < 0:
        raise KassenFehler("Der Gutschein ist höher als der Bon – bitte die Gutschein-Zeile entfernen und neu einlösen.")
    try:
        gutscheine.vor_zahlung_pruefen(bon)
    except gutscheine.GutscheinFehler as e:
        raise KassenFehler(str(e))
    if zahlart == Kassenvorgang.BAR:
        regel = bar_regel(brutto)
        if regel["ueber_grenze"]:
            from kern.templatetags.autivo import euro

            raise KassenFehler(f"Barzahlung ist auf {euro(regel['grenze'])} begrenzt (Firmendaten) – bitte mit Karte "
                               "oder per Rechnung bezahlen.")
        if regel["ausweis_pflicht"] and not ausweis_erfasst:
            raise KassenFehler("Ab diesem Betrag muss der Ausweis des Kunden erfasst werden – bitte Häkchen "
                               "„Ausweis erfasst“ setzen.")
        gegeben = brutto if gegeben in (None, "") else Decimal(gegeben)
        if gegeben < brutto:
            raise KassenFehler(f"Gegeben ({gegeben} €) ist weniger als der Betrag ({brutto} €).")
    else:
        gegeben = brutto
    kv = bon.kassenvorgang
    _tse_sicherstellen(kv)
    try:
        with transaction.atomic():
            bon = beleg_logik.abschliessen(bon, benutzer)
            kv.beleg = bon
            gutscheine.nach_abschluss_buchen(kv, benutzer)
    except gutscheine.GutscheinFehler as e:
        raise KassenFehler(str(e))
    bar = brutto if zahlart == Kassenvorgang.BAR else NULL
    unbar = brutto if zahlart == Kassenvorgang.KARTE else NULL
    je_satz = brutto_je_satz(summen)
    tse.vorgang_beenden(kv.tse, tse.prozessdaten(je_satz, bar, unbar), je_satz, bar, unbar)
    kv.zahlart, kv.gegeben, kv.rueckgeld = zahlart, gegeben, gegeben - brutto
    kv.ausweis_erfasst = bool(ausweis_erfasst)
    kv.ausweis_notiz = (ausweis_notiz or "").strip()[:200] if ausweis_erfasst else ""
    kv.save(update_fields=["zahlart", "gegeben", "rueckgeld", "ausweis_erfasst", "ausweis_notiz"])
    return bon


@transaction.atomic
def abbrechen(bon):
    """Belegabbruch: TSE-Transaktion wird als abgebrochen signiert, der Entwurf verworfen.
    Der Abbruch bleibt in TSE-Vorgang und Änderungsprotokoll nachvollziehbar."""
    kv = bon.kassenvorgang
    if kv.tse_id:
        je_satz = brutto_je_satz(bon.berechne_summen())
        positionen = "; ".join(f"{p.menge.normalize():f}x {p.artikelnummer}" for p in bon.positionen.all())
        v = tse.vorgang_beenden(kv.tse, tse.prozessdaten(je_satz, NULL, NULL), je_satz, abbruch=True)
        TseVorgang.objects.filter(pk=v.pk).update(fehler=f"Belegabbruch: {positionen}"[:2000] if not v.fehler else v.fehler)
    kv.delete()
    bon.delete()


def stornieren(original_kv, benutzer):
    """Storno-Bon mit negativen Mengen; bucht Lager und Kasse zurück."""
    if original_kv.beleg.status != Beleg.ABGESCHLOSSEN:
        raise KassenFehler("Nur abgeschlossene Bons können storniert werden.")
    if original_kv.storno_von_id:
        raise KassenFehler("Ein Storno-Bon kann nicht storniert werden.")
    if Kassenvorgang.objects.filter(storno_von=original_kv).exists():
        raise KassenFehler("Dieser Bon wurde bereits storniert.")
    from . import gutscheine

    try:
        gutscheine.storno_pruefen(original_kv.beleg)
    except gutscheine.GutscheinFehler as e:
        raise KassenFehler(str(e))
    with transaction.atomic():
        orig = original_kv.beleg
        storno = Beleg.objects.create(typ=Beleg.KASSENBON, vorgaenger=orig, erstellt_von=benutzer,
                                      bemerkung=f"Storno zu {orig.nummer}")
        kv = Kassenvorgang.objects.create(beleg=storno, kasse=original_kv.kasse, kassierer=benutzer,
                                          training=original_kv.training, storno_von=original_kv)
        zuordnung = {}
        for p in orig.positionen.order_by("pos", "id"):
            alt_id, bezug_alt = p.pk, p.bezug_id
            p.pk = p.id = None
            p.beleg = storno
            p.menge = -p.menge
            p.bezug = zuordnung.get(bezug_alt)
            p.save()
            zuordnung[alt_id] = p
    kv.tse = tse.vorgang_starten(kv.kasse, belegart="TRAINING" if kv.training else "RECEIPT")
    kv.save(update_fields=["tse"])
    return bezahlen_storno(storno, kv, original_kv.zahlart, benutzer)


def bezahlen_storno(bon, kv, zahlart, benutzer):
    from . import gutscheine

    summen = bon.berechne_summen()
    with transaction.atomic():
        bon = beleg_logik.abschliessen(bon, benutzer)
        kv.beleg = bon
        gutscheine.nach_abschluss_buchen(kv, benutzer)
    brutto = summen["brutto"]  # negativ
    bar = brutto if zahlart == Kassenvorgang.BAR else NULL
    unbar = brutto if zahlart == Kassenvorgang.KARTE else NULL
    je_satz = brutto_je_satz(summen)
    tse.vorgang_beenden(kv.tse, tse.prozessdaten(je_satz, bar, unbar), je_satz, bar, unbar)
    kv.zahlart, kv.gegeben, kv.rueckgeld = zahlart, brutto, NULL
    kv.save(update_fields=["zahlart", "gegeben", "rueckgeld"])
    return bon


def geldtransit(kasse, art, betrag, grund, benutzer):
    betrag = Decimal(betrag)
    if betrag <= 0:
        raise KassenFehler("Der Betrag muss größer als 0 sein.")
    wirkung = betrag if art == Kassenbewegung.EINLAGE else -betrag
    if art == Kassenbewegung.ENTNAHME and betrag > offene_zahlen(kasse)["bar_soll"]:
        raise KassenFehler("Entnahme ist höher als der Bargeldbestand laut Kasse.")
    v = tse.vorgang_starten(kasse, belegart="TRANSFER")
    v = tse.vorgang_beenden(v, tse.prozessdaten({NULL: wirkung}, wirkung, NULL), {Decimal("0.00"): wirkung}, wirkung, NULL)
    return Kassenbewegung.objects.create(kasse=kasse, art=art, betrag=betrag, grund=grund, tse=v, benutzer=benutzer)


# --- Tagesabschluss -------------------------------------------------------------------

def _offene_vorgaenge(kasse):
    return Kassenvorgang.objects.filter(
        kasse=kasse, abschluss__isnull=True, beleg__status=Beleg.ABGESCHLOSSEN
    ).select_related("beleg", "tse")


def offene_zahlen(kasse):
    from .gutscheine import aufteilen

    vorgaenge = list(_offene_vorgaenge(kasse))
    echte = [v for v in vorgaenge if not v.training]
    je_satz = defaultdict(lambda: {"netto": NULL, "steuer": NULL, "brutto": NULL})
    gs_verkauf = gs_einloesung = NULL
    for v in echte:
        saetze, kauf, einl = aufteilen(v.beleg)
        gs_verkauf += kauf
        gs_einloesung -= einl
        for s in saetze:
            z = je_satz[s["satz"]]
            z["netto"] += s["netto"]
            z["steuer"] += s["steuer"]
            z["brutto"] += s["netto"] + s["steuer"]
    bar = sum((v.beleg.summe_brutto for v in echte if v.zahlart == Kassenvorgang.BAR), NULL)
    karte = sum((v.beleg.summe_brutto for v in echte if v.zahlart == Kassenvorgang.KARTE), NULL)
    bewegungen = list(Kassenbewegung.objects.filter(kasse=kasse, abschluss__isnull=True))
    einlagen = sum((b.betrag for b in bewegungen if b.art == Kassenbewegung.EINLAGE), NULL)
    entnahmen = sum((b.betrag for b in bewegungen if b.art == Kassenbewegung.ENTNAHME), NULL)
    anfang = kasse.anfangsbestand()
    return {
        "vorgaenge": vorgaenge,
        "bewegungen": bewegungen,
        "anfangsbestand": anfang,
        "umsatz_bar": bar,
        "umsatz_karte": karte,
        "umsatz_brutto": bar + karte,
        "einlagen": einlagen,
        "entnahmen": entnahmen,
        "bar_soll": anfang + bar + einlagen - entnahmen,
        "je_steuersatz": [
            {"satz": str(satz), "netto": str(z["netto"]), "steuer": str(z["steuer"]), "brutto": str(z["brutto"])}
            for satz, z in sorted(je_satz.items(), reverse=True)
        ],
        "anzahl_bons": sum(1 for v in echte if not v.storno_von_id),
        "anzahl_stornos": sum(1 for v in echte if v.storno_von_id),
        "anzahl_training": len(vorgaenge) - len(echte),
        "gutschein_verkauf": gs_verkauf,
        "gutschein_einloesung": gs_einloesung,
    }


SCHEINE_MUENZEN = ["500", "200", "100", "50", "20", "10", "5", "2", "1", "0.50", "0.20", "0.10", "0.05", "0.02", "0.01"]


@transaction.atomic
def tagesabschluss(kasse, bar_ist, zaehlprotokoll, bemerkung, benutzer):
    kasse = Kasse.objects.select_for_update().get(pk=kasse.pk)
    if offener_bon(kasse) is not None:
        raise KassenFehler("Es ist noch ein Bon offen. Bitte erst bezahlen oder abbrechen.")
    z = offene_zahlen(kasse)
    letzter = kasse.abschluesse.order_by("-nummer").first()
    jetzt = timezone.now()
    bar_ist = Decimal(bar_ist)
    abschluss = Tagesabschluss.objects.create(
        kasse=kasse, nummer=(letzter.nummer + 1) if letzter else 1, beginn=letzter.ende if letzter else None, ende=jetzt,
        anfangsbestand=z["anfangsbestand"], umsatz_brutto=z["umsatz_brutto"], umsatz_bar=z["umsatz_bar"],
        umsatz_karte=z["umsatz_karte"], einlagen=z["einlagen"], entnahmen=z["entnahmen"], bar_soll=z["bar_soll"],
        bar_ist=bar_ist, differenz=bar_ist - z["bar_soll"], anzahl_bons=z["anzahl_bons"],
        anzahl_stornos=z["anzahl_stornos"], je_steuersatz=z["je_steuersatz"], zaehlprotokoll=zaehlprotokoll,
        gutschein_verkauf=z["gutschein_verkauf"], gutschein_einloesung=z["gutschein_einloesung"],
        bemerkung=bemerkung, benutzer=benutzer,
    )
    Kassenvorgang.objects.filter(pk__in=[v.pk for v in z["vorgaenge"]]).update(abschluss=abschluss)
    Kassenbewegung.objects.filter(pk__in=[b.pk for b in z["bewegungen"]]).update(abschluss=abschluss)
    return abschluss
