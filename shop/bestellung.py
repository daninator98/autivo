"""Warenkorb (Sitzung) und Bestellung → Auftrag in Autivo (Herkunft „Shop“).

Eine Bestellung wird sofort zum Auftrags-Entwurf: Kundenpreise und Pfand über belege.logik, Ware ab Lager wird
reserviert, fehlende Ware als Rückstand in den Bestell-Entwurf beim besten Lieferanten gelegt, eine freie Kiste
zugeordnet (falls Kisten angelegt sind) und Theke/Büro werden benachrichtigt. Die Rechnung entsteht wie gewohnt im Büro.
"""
from decimal import Decimal, InvalidOperation

from django.db import transaction

from artikel import kalkulation as k
from artikel.models import REGELSTEUERSATZ, Artikel
from belege import logik as beleg_logik
from belege.models import Beleg, Position, runden
from kunden.models import Kunde

from . import katalog
from .models import Shopbestellung, Shopeinstellung

NULL = Decimal("0")
KORB = "shop_korb"
MAX_MENGE = Decimal("999")


class BestellFehler(Exception):
    pass


# --- Warenkorb ----------------------------------------------------------------------------------------------------

def korb(request):
    return request.session.setdefault(KORB, {})


def menge_lesen(text, standard="1"):
    try:
        m = Decimal(str(text or standard).replace(",", "."))
    except InvalidOperation:
        m = Decimal(standard)
    return min(max(m, NULL), MAX_MENGE)


def legen(request, artikel, menge):
    k_ = korb(request)
    neu = menge_lesen(k_.get(str(artikel.pk), "0")) + menge
    if neu > 0:
        k_[str(artikel.pk)] = str(min(neu, MAX_MENGE))
    request.session.modified = True


def setzen(request, artikel_pk, menge):
    k_ = korb(request)
    if menge <= 0:
        k_.pop(str(artikel_pk), None)
    else:
        k_[str(artikel_pk)] = str(menge)
    request.session.modified = True


def leeren(request):
    request.session[KORB] = {}


def positionen(request, kunde=None, einstellung=None):
    """-> (positionen, summen). Position: artikel, menge, preis (katalog.Preis), summe (Anzeige), pfand, ampel."""
    e = einstellung or Shopeinstellung.laden()
    k_ = korb(request)
    artikel = {str(a.pk): a for a in katalog.sichtbar(e).filter(pk__in=[p for p in k_ if p.isdigit()])}
    liste = []
    netto = brutto = pfand_n = pfand_b = NULL
    for pk, m in k_.items():
        a = artikel.get(pk)
        if a is None:
            continue
        menge = menge_lesen(m)
        p = katalog.preis(a, kunde)
        z_netto, z_brutto = runden(p.netto * menge), runden(p.brutto * menge)
        liste.append({"artikel": a, "menge": menge, "preis": p, "summe": z_netto if p.b2b else z_brutto,
                      "pfand": runden(p.pfand_anzeige * menge), "ampel": katalog.ampel(a, e)})
        netto, brutto = netto + z_netto, brutto + z_brutto
        pfand_n, pfand_b = pfand_n + runden(p.pfand_netto * menge), pfand_b + runden(p.pfand_brutto * menge)
    return liste, {"netto": netto, "brutto": brutto, "pfand_netto": pfand_n, "pfand_brutto": pfand_b,
                   "b2b": katalog.ist_geschaeftskunde(kunde)}


def versandkosten(einstellung, lieferart, warenwert_brutto):
    if lieferart != Shopbestellung.VERSAND:
        return NULL
    if einstellung.versandfrei_ab is not None and warenwert_brutto >= einstellung.versandfrei_ab:
        return NULL
    return einstellung.versandkosten or NULL


def zahlarten(einstellung, kunde, lieferart):
    """Erlaubte Zahlungsarten: Rechnung nur für freigegebene Kunden, Lastschrift nur mit aktivem SEPA-Mandat."""
    from sepa.models import aktives_mandat

    arten = []
    if einstellung.zahlung_vorkasse:
        arten.append("vorkasse")
    if einstellung.zahlung_abholung and lieferart == Shopbestellung.ABHOLUNG:
        arten.append("abholung")
    if einstellung.zahlung_online:
        arten.append("online")
    if einstellung.zahlung_rechnung and kunde is not None and kunde.shop_rechnung:
        arten.append("rechnung")
    if einstellung.zahlung_lastschrift and kunde is not None and aktives_mandat(kunde) is not None:
        arten.append("lastschrift")
    return [(a, dict(Shopbestellung.ZAHLARTEN)[a]) for a in arten]


def gutschein_pruefen(code, betrag):
    """-> (Gutschein, anrechenbarer Betrag). Eingelöst wird er erst bei der Rechnung/Kasse (GoBD, Mehrzweck-Gutschein)."""
    from kasse import gutscheine
    from kasse.models import Gutschein

    code = gutscheine.normalisieren(code) or (code or "").strip().upper()
    g = Gutschein.objects.filter(code=code).first()
    if g is None:
        raise BestellFehler("Gutschein nicht gefunden.")
    try:
        gutscheine.pruefen(g)
    except gutscheine.GutscheinFehler as e:
        raise BestellFehler(str(e)) from e
    return g, min(g.restwert, betrag)


# --- Bestellen ----------------------------------------------------------------------------------------------------

def _gastkunde(daten):
    return Kunde.objects.create(
        typ=Kunde.PRIVAT, name=daten["name"][:200], strasse=daten.get("strasse", "")[:200], plz=daten.get("plz", "")[:10],
        ort=daten.get("ort", "")[:100], email=daten["email"], telefon=daten.get("telefon", "")[:50],
        notiz="Shop-Gastbestellung")


@transaction.atomic
def bestellen(request_positionen, daten, kunde=None, benutzer=None, einstellung=None):
    """daten: name, email, telefon, strasse, plz, ort, lieferart, zahlart, kommission, hinweis, gutschein.
    -> Shopbestellung (mit Auftrag)."""
    e = einstellung or Shopeinstellung.laden()
    pos, summen = request_positionen
    if not pos:
        raise BestellFehler("Der Warenkorb ist leer.")
    lieferart = daten.get("lieferart") or Shopbestellung.ABHOLUNG
    if (lieferart == Shopbestellung.VERSAND and not e.versand) or (lieferart == Shopbestellung.ABHOLUNG and not e.abholung) \
            or lieferart not in (Shopbestellung.VERSAND, Shopbestellung.ABHOLUNG):
        raise BestellFehler("Diese Lieferart ist nicht möglich.")
    if lieferart == Shopbestellung.VERSAND and not (daten.get("strasse") and daten.get("plz") and daten.get("ort")):
        raise BestellFehler("Für den Versand bitte die vollständige Anschrift angeben.")
    if not daten.get("name") or not daten.get("email"):
        raise BestellFehler("Bitte Name und E-Mail angeben.")
    warenwert = summen["brutto"] + summen["pfand_brutto"]
    if e.mindestbestellwert and warenwert < e.mindestbestellwert:
        raise BestellFehler(f"Mindestbestellwert {e.mindestbestellwert:.2f} € (brutto) ist noch nicht erreicht.")
    zahlart = daten.get("zahlart")
    if zahlart not in dict(zahlarten(e, kunde, lieferart)):
        raise BestellFehler("Bitte eine verfügbare Zahlungsart wählen.")
    versand = versandkosten(e, lieferart, summen["brutto"])
    gesamt = runden(warenwert + versand)
    gutschein_code, gutschein_betrag = "", NULL
    if daten.get("gutschein"):
        g, gutschein_betrag = gutschein_pruefen(daten["gutschein"], gesamt)
        gutschein_code = g.code
    kunde = kunde or _gastkunde(daten)
    anschrift = "\n".join(t for t in (daten["name"], daten.get("strasse", ""),
                                      f"{daten.get('plz', '')} {daten.get('ort', '')}".strip()) if t)
    b = Shopbestellung.objects.create(
        kunde=kunde, benutzer=benutzer, email=daten["email"], telefon=daten.get("telefon", "")[:40], name=daten["name"][:200],
        anschrift=anschrift, lieferart=lieferart, zahlart=zahlart, summe_brutto=gesamt, versandkosten=versand,
        gutschein_code=gutschein_code, gutschein_betrag=gutschein_betrag, kommission=daten.get("kommission", "")[:100],
        hinweis=daten.get("hinweis", "")[:1000])
    zeilen = [f"Shop-Bestellung {b.nummer} – {b.get_lieferart_display()}, Zahlung: {b.get_zahlart_display()}"]
    if gutschein_code:
        zeilen.append(f"Gutschein {gutschein_code}: {gutschein_betrag:.2f} € bei der Rechnung einlösen.")
    if b.hinweis:
        zeilen.append(f"Hinweis des Kunden: {b.hinweis}")
    lieferadresse = None
    if lieferart == Shopbestellung.VERSAND:
        from kunden.models import Adresse

        lieferadresse = Adresse.objects.create(kunde=kunde, art=Adresse.LIEFER, name=daten["name"][:200],
                                               strasse=daten["strasse"][:200], plz=daten["plz"][:10], ort=daten["ort"][:100])
    auftrag = Beleg.objects.create(typ=Beleg.AUFTRAG, kunde=kunde, quelle=Beleg.SHOP, bemerkung="\n".join(zeilen),
                                   bestellnummer=b.nummer[:50], besteller=daten["name"][:100], lieferadresse=lieferadresse)
    for p in pos:
        position = beleg_logik.artikel_hinzufuegen(auftrag, p["artikel"], p["menge"])
        if b.kommission:
            position.kommission = b.kommission
        if not p["artikel"].set_teile and p["artikel"].frei < p["menge"]:
            position.status = Position.RUECKSTAND
        else:
            position.status = Position.RESERVIERT
        position.save(update_fields=["kommission", "status"])
        if position.status == Position.RUECKSTAND:
            from belege.platz import _nachbestellen

            _nachbestellen(auftrag, position, benutzer)
    if versand:
        beleg_logik.freie_position(auftrag, "Versandkosten", Decimal("1"),
                                   k.netto(versand, REGELSTEUERSATZ), REGELSTEUERSATZ, einheit="psch", ek_netto=NULL)
    b.beleg = auftrag
    b.save(update_fields=["beleg"])
    _kiste_zuordnen(auftrag)
    transaction.on_commit(lambda: _benachrichtigen(b.pk))
    return b


def _kiste_zuordnen(auftrag):
    from kisten import logik as kisten_logik
    from kisten.models import Kiste

    if Kiste.objects.filter(aktiv=True).exists():
        try:
            kisten_logik.zuordnen(beleg=auftrag)
        except kisten_logik.KistenFehler:
            pass


def _benachrichtigen(pk):
    from . import mails

    b = Shopbestellung.objects.select_related("beleg").get(pk=pk)
    mails.bestaetigung(b)
    mails.an_firma(b)
    try:
        from kern.push import an_rollen
        from kern.rollen import BUERO, THEKE

        an_rollen([THEKE, BUERO], "Neue Shop-Bestellung", f"{b.nummer}: {b.name}, {b.summe_brutto:.2f} €", url="/shop/bestellungen/")
    except Exception:  # noqa: BLE001 – Push ist optional
        pass


def nachbestellen(request, beleg, kunde):
    """Positionen eines früheren Belegs wieder in den Warenkorb (nur sichtbare Artikel)."""
    n = 0
    sichtbar = set(katalog.sichtbar().values_list("pk", flat=True))
    for p in beleg.positionen.filter(artikel__isnull=False, ist_pfand=False, menge__gt=0):
        if p.artikel_id in sichtbar:
            legen(request, p.artikel, p.menge)
            n += 1
    return n


def schnellbestellung(request, text):
    """Zeilen „Artikelnummer/EAN [Menge]“ → Warenkorb. -> (gelegt, nicht_gefunden)"""
    from artikel.models import finde_per_code

    gelegt, fehlt = 0, []
    sichtbar = katalog.sichtbar()
    for zeile in (text or "").splitlines()[:100]:
        teile = zeile.replace(";", " ").replace("\t", " ").split()
        if not teile:
            continue
        menge = menge_lesen(teile[1] if len(teile) > 1 else "1")
        a = finde_per_code(teile[0])
        if a is None or not sichtbar.filter(pk=a.pk).exists() or menge <= 0:
            fehlt.append(teile[0])
            continue
        legen(request, a, menge)
        gelegt += 1
    return gelegt, fehlt


def artikel_oder_none(pk):
    return Artikel.objects.filter(pk=pk).first()
