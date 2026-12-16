"""Katalog des Shops: sichtbare Artikel, Suche, Kategorien (Warengruppen), Preise, Bestandsampel – alles live aus Autivo.

Preise kommen ausschließlich aus artikel.preise.preis_fuer (Kundenpreise für angemeldete Geschäftskunden),
Brutto nur über artikel.kalkulation. EK, Marge o. Ä. werden hier nie geladen oder ausgegeben.
"""
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Count
from django.utils.text import slugify

from artikel import kalkulation as k
from artikel.models import Artikel
from artikel.preise import preis_fuer

from .models import Shopeinstellung

NULL = Decimal("0")
SORTIERUNGEN = [("relevanz", "Relevanz"), ("preis", "Preis aufsteigend"), ("preis_ab", "Preis absteigend"),
                ("name", "Bezeichnung"), ("verfuegbar", "Verfügbarkeit")]


def ist_geschaeftskunde(kunde):
    return kunde is not None and kunde.typ != kunde.PRIVAT


def sichtbar(einstellung=None):
    """Aktive Artikel mit Preis, die im Shop erscheinen dürfen (Auslaufartikel nur solange Bestand – siehe zeilen())."""
    return Artikel.objects.filter(aktiv=True, im_shop=True, vk_netto__gt=0)


def suchen(q, qs=None):
    from artikel.views import suche_artikel

    return suche_artikel(q.strip(), qs if qs is not None else sichtbar())


def kategorien(qs=None):
    """Warengruppen als Kacheln: [(slug, name, anzahl)]"""
    qs = qs if qs is not None else sichtbar()
    zeilen = qs.exclude(warengruppe="").values("warengruppe").annotate(n=Count("pk")).order_by("warengruppe")
    return [(slugify(z["warengruppe"]) or "x", z["warengruppe"], z["n"]) for z in zeilen]


def kategorie_name(slug):
    return next((n for s, n, _ in kategorien() if s == slug), None)


@dataclass
class Preis:
    netto: Decimal  # je Einheit nach Rabatt
    brutto: Decimal
    liste_netto: Decimal  # vor Kundenrabatt
    rabatt: Decimal
    pfand_netto: Decimal
    pfand_brutto: Decimal
    b2b: bool

    @property
    def anzeige(self):
        return self.netto if self.b2b else self.brutto

    @property
    def pfand_anzeige(self):
        return self.pfand_netto if self.b2b else self.pfand_brutto


def preis(artikel, kunde=None):
    p = preis_fuer(artikel, kunde)
    netto = p.effektiv
    pfand = artikel.pfand_netto or NULL
    return Preis(netto=netto, brutto=k.brutto(netto, artikel.steuersatz), liste_netto=p.preis_netto,
                 rabatt=p.rabatt_prozent, pfand_netto=pfand, pfand_brutto=k.brutto(pfand, artikel.steuersatz) if pfand else NULL,
                 b2b=ist_geschaeftskunde(kunde))


@dataclass
class Ampel:
    farbe: str  # gruen | gelb | rot
    text: str
    menge: Decimal | None = None


def ampel(artikel, einstellung=None):
    from einkauf.models import Lieferantenartikel

    e = einstellung or Shopeinstellung.laden()
    frei = artikel.frei
    if frei > 0:
        return Ampel("gruen", "sofort lieferbar" + (f" ({frei:g} Stk.)" if e.bestand_anzeige == e.ZAHL else ""), frei)
    if e.lieferantenbestand and not artikel.auslauf:
        tage = [a.tage for a in Lieferantenartikel.objects.filter(artikel=artikel, lieferant__aktiv=True).select_related("lieferant")
                if a.verfuegbar is not None and a.verfuegbar > 0]
        if tage:
            t = min(tage)
            return Ampel("gelb", "morgen abholbereit" if t <= 1 else f"in {t} Tagen lieferbar")
    return Ampel("rot", "nicht mehr lieferbar" if artikel.auslauf else "auf Anfrage")


def sortieren(liste, nach):
    """liste = [(artikel, preis, ampel)]"""
    if nach == "preis":
        return sorted(liste, key=lambda t: t[1].anzeige)
    if nach == "preis_ab":
        return sorted(liste, key=lambda t: -t[1].anzeige)
    if nach == "name":
        return sorted(liste, key=lambda t: t[0].bezeichnung.lower())
    if nach == "verfuegbar":
        reihenfolge = {"gruen": 0, "gelb": 1, "rot": 2}
        return sorted(liste, key=lambda t: reihenfolge[t[2].farbe])
    return liste


def filtern(qs, hersteller=""):
    if hersteller:
        qs = qs.filter(hersteller__iexact=hersteller)
    return qs


def hersteller_liste(qs):
    return list(qs.exclude(hersteller="").values_list("hersteller", flat=True).distinct().order_by("hersteller")[:60])


def zeilen(qs, kunde, einstellung, sort="relevanz", nur_lager=False, limit=60):
    liste = []
    for a in qs[:limit]:
        amp = ampel(a, einstellung)
        if nur_lager and amp.farbe != "gruen":
            continue
        if a.auslauf and amp.farbe == "rot":
            continue
        liste.append((a, preis(a, kunde), amp))
    return sortieren(liste, sort)


def oft_zusammen(artikel, n=4):
    """„Oft zusammen gekauft“: Zubehör-Bezüge, sonst Artikel, die am häufigsten mit diesem auf Belegen standen."""
    from artikel.models import Artikelbezug
    from belege.models import Position

    ziele = list(Artikel.objects.filter(pk__in=Artikelbezug.objects.filter(artikel=artikel).values("ziel"), aktiv=True,
                                        im_shop=True)[:n])
    if len(ziele) < n:
        belege = Position.objects.filter(artikel=artikel).values("beleg")[:300]
        haeufig = (Position.objects.filter(beleg__in=belege, artikel__isnull=False, artikel__aktiv=True,
                                           artikel__im_shop=True, ist_pfand=False)
                   .exclude(artikel=artikel).exclude(artikel__in=ziele)
                   .values("artikel").annotate(n=Count("pk")).order_by("-n")[: n - len(ziele)])
        ziele += list(Artikel.objects.filter(pk__in=[h["artikel"] for h in haeufig]))
    return ziele


def vergleichsnummern(artikel):
    return list(artikel.vergleichsnummern.all()[:30]) if hasattr(artikel, "vergleichsnummern") else []

