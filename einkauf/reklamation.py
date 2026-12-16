"""Reklamationen (Kunde -> Händler -> Lieferant) und Lieferanten-Retouren.

Lager: Eine Retoure bucht beim Versenden einen Abgang (wenn die Ware im Lager war), eine abgelehnte Retoure
auf Wunsch wieder einen Zugang. Nummern RK… / RT… über den Nummernkreis."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from kern.models import Nummernkreis
from lager.models import Lagerbewegung, buchen

from .models import Lieferantenartikel, Reklamation, ReklamationEreignis, Retoure, RetourePosition

FOTO_ENDUNGEN = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".pdf")
FOTO_MAX = 15 * 1024 * 1024


class ReklamationFehler(ValueError):
    pass


def ereignis(rek, text, benutzer, status=""):
    return ReklamationEreignis.objects.create(reklamation=rek, text=text, benutzer=benutzer, status=status)


@transaction.atomic
def anlegen(benutzer, **felder):
    rek = Reklamation(erstellt_von=benutzer, **felder)
    if rek.kundenbeleg_id and not rek.kunde_id:
        rek.kunde = rek.kundenbeleg.kunde
    if rek.artikel_id and not rek.bezeichnung:
        rek.bezeichnung = f"{rek.artikel.artikelnummer} {rek.artikel.bezeichnung}"[:300]
    if rek.artikel_id and not rek.lieferant_id:
        rek.lieferant = letzter_lieferant(rek.artikel)
    rek.nummer = Nummernkreis.ziehe("reklamation", "RK")
    rek.save()
    ereignis(rek, f"Reklamation angelegt ({rek.get_art_display()})" + (f": {rek.beschreibung}" if rek.beschreibung else ""),
             benutzer, rek.status)
    return rek


def letzter_lieferant(artikel):
    from .models import Bestellposition

    p = (Bestellposition.objects.filter(artikel=artikel).exclude(bestellung__bestellt_am=None)
         .select_related("bestellung__lieferant").order_by("-bestellung__bestellt_am").first())
    return p.bestellung.lieferant if p else artikel.hauptlieferant


def status_setzen(rek, status, text, benutzer, kunden_gutschrift=None):
    if status not in dict(Reklamation.STATUS):
        raise ReklamationFehler("Unbekannter Status.")
    alt = rek.get_status_display()
    rek.status = status
    if kunden_gutschrift is not None:
        rek.kunden_gutschrift = kunden_gutschrift
    rek.erledigt_am = None if status in Reklamation.OFFENE else (rek.erledigt_am or timezone.now())
    rek.save()
    zeile = f"Status: {alt} → {rek.get_status_display()}" if alt != rek.get_status_display() else "Notiz"
    if kunden_gutschrift is not None:
        zeile += f" · Kunden-Gutschrift {kunden_gutschrift.nummer}"
    ereignis(rek, zeile + (f" – {text}" if text else ""), benutzer, status)


def foto_pruefen(datei):
    if not datei.name.lower().endswith(FOTO_ENDUNGEN):
        raise ReklamationFehler("Bitte ein Foto (JPG, PNG, WEBP, HEIC) oder PDF hochladen.")
    if datei.size > FOTO_MAX:
        raise ReklamationFehler("Die Datei ist größer als 15 MB.")


# --- Retouren ---------------------------------------------------------------------------

def retoure_entwurf(lieferant, benutzer):
    r = Retoure.objects.filter(lieferant=lieferant, status=Retoure.ENTWURF).order_by("pk").first()
    return r or Retoure.objects.create(lieferant=lieferant, erstellt_von=benutzer)


def position_hinzufuegen(retoure, artikel, menge, reklamation=None, bezeichnung=""):
    if retoure.status != Retoure.ENTWURF:
        raise ReklamationFehler("Die Retoure ist schon versendet.")
    menge = Decimal(menge)
    if menge <= 0:
        raise ReklamationFehler("Die Menge muss größer als 0 sein.")
    la = Lieferantenartikel.objects.filter(lieferant=retoure.lieferant, artikel=artikel).first() if artikel else None
    return RetourePosition.objects.create(
        retoure=retoure, artikel=artikel, menge=menge, reklamation=reklamation,
        lieferanten_artnr=la.lieferanten_artnr if la else "",
        bezeichnung=(bezeichnung or (artikel.bezeichnung if artikel else ""))[:300] or "Teil",
        ek_netto=(la.ek_netto if la else (artikel.ek_netto if artikel else Decimal("0"))))


@transaction.atomic
def retoure_aus_reklamation(rek, benutzer):
    if not rek.lieferant_id:
        raise ReklamationFehler("Bitte zuerst den Lieferanten der Reklamation eintragen.")
    if rek.retourepositionen.exists():
        raise ReklamationFehler("Für diese Reklamation gibt es schon eine Retoure.")
    retoure = retoure_entwurf(rek.lieferant, benutzer)
    position_hinzufuegen(retoure, rek.artikel, rek.menge, reklamation=rek, bezeichnung=rek.bezeichnung)
    grund = f"Reklamation {rek.nummer} ({rek.get_art_display()})" + (f": {rek.beschreibung}" if rek.beschreibung else "")
    retoure.grund = "\n".join(x for x in (retoure.grund, grund) if x)
    retoure.save(update_fields=["grund"])
    status_setzen(rek, Reklamation.BEIM_LIEFERANTEN, "Retoure an den Lieferanten vorbereitet", benutzer)
    return retoure


@transaction.atomic
def retoure_versenden(retoure, benutzer, lager_buchen=True):
    retoure = Retoure.objects.select_for_update().get(pk=retoure.pk)
    if retoure.status != Retoure.ENTWURF:
        raise ReklamationFehler("Die Retoure wurde bereits versendet.")
    positionen = list(retoure.positionen.select_related("artikel", "reklamation"))
    if not positionen:
        raise ReklamationFehler("Die Retoure ist leer.")
    retoure.nummer = Nummernkreis.ziehe("retoure", "RT")
    if lager_buchen:
        for p in positionen:
            if p.artikel_id:
                buchen(p.artikel, -p.menge, Lagerbewegung.ABGANG, f"Retoure {retoure.nummer} an {retoure.lieferant}")
    retoure.status, retoure.versendet_am, retoure.lager_gebucht = Retoure.VERSENDET, timezone.now(), lager_buchen
    retoure.save()
    for rek in {p.reklamation for p in positionen if p.reklamation_id}:
        ereignis(rek, f"Retoure {retoure.nummer} an {retoure.lieferant} versendet", benutzer, rek.status)
    return retoure


@transaction.atomic
def retoure_abschliessen(retoure, ergebnis, benutzer, betrag=None, zurueck_ins_lager=False, notiz=""):
    """ergebnis: gutgeschrieben | abgelehnt. Verknüpfte Reklamationen bekommen den passenden Status."""
    retoure = Retoure.objects.select_for_update().get(pk=retoure.pk)
    if retoure.status != Retoure.VERSENDET:
        raise ReklamationFehler("Nur versendete Retouren können abgeschlossen werden.")
    if ergebnis not in (Retoure.GUTGESCHRIEBEN, Retoure.ABGELEHNT):
        raise ReklamationFehler("Unbekanntes Ergebnis.")
    positionen = list(retoure.positionen.select_related("artikel", "reklamation"))
    if ergebnis == Retoure.ABGELEHNT and zurueck_ins_lager and retoure.lager_gebucht:
        for p in positionen:
            if p.artikel_id:
                buchen(p.artikel, p.menge, Lagerbewegung.ZUGANG, f"Retoure {retoure.nummer} abgelehnt – Ware zurück")
    retoure.status, retoure.erledigt_am = ergebnis, timezone.now()
    retoure.gutschrift_betrag = betrag if ergebnis == Retoure.GUTGESCHRIEBEN else None
    if notiz:
        retoure.notiz = "\n".join(x for x in (retoure.notiz, notiz) if x)
    retoure.save()
    rek_status = Reklamation.GUTGESCHRIEBEN if ergebnis == Retoure.GUTGESCHRIEBEN else Reklamation.ABGELEHNT
    for rek in {p.reklamation for p in positionen if p.reklamation_id}:
        status_setzen(rek, rek_status, f"Lieferant: Retoure {retoure.nummer} {retoure.get_status_display().lower()}"
                      + (f" ({betrag} € netto)" if betrag else ""), benutzer)
    return retoure
