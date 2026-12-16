"""Hersteller-/Markenerkennung: Schreibweisen („BOSCH“, „Robert Bosch GmbH“) auf eine Marke abbilden.

Gilt beim Speichern von Artikeln und Lieferantenartikeln (also auch bei jedem Import)."""
import re


def schluessel(text):
    """Vergleichsschlüssel: Großbuchstaben, Umlaute ausgeschrieben, nur A–Z/0–9 („Robert-Bosch GmbH“ -> ROBERTBOSCHGMBH)."""
    from .models import such_falten

    return re.sub(r"[^0-9A-Z]", "", such_falten(text or "").upper())


def neu_laden():
    """Platzhalter: Synonyme werden je Aufruf frisch gelesen (kein Zwischenspeicher, der veralten könnte)."""


def marke_normal(text):
    """Einheitliche Marke zu einer Schreibweise; unbekannte Schreibweisen bleiben, wie sie sind."""
    from .models import Markensynonym

    text = (text or "").strip()
    if not text:
        return ""
    treffer = Markensynonym.objects.filter(schluessel=schluessel(text)[:100]).values_list("marke", flat=True).first()
    return treffer or text


def uebersicht():
    """Alle vorkommenden Schreibweisen, gruppiert nach Schlüssel/Marke: [{'marke', 'schreibweisen': [(name, anzahl)]}]."""
    from collections import defaultdict

    from django.db.models import Count

    from einkauf.models import Lieferantenartikel

    from .models import Artikel

    zaehler = defaultdict(int)
    for qs in (Artikel.objects, Lieferantenartikel.objects):
        for z in qs.exclude(hersteller="").values("hersteller").annotate(n=Count("pk")):
            zaehler[z["hersteller"]] += z["n"]
    gruppen = defaultdict(list)
    for name, n in zaehler.items():
        gruppen[schluessel(name)].append((name, n))
    ergebnis = []
    for s, namen in gruppen.items():
        namen.sort(key=lambda x: -x[1])
        ergebnis.append({"schluessel": s, "schreibweisen": namen, "uneinheitlich": len(namen) > 1,
                         "anzahl": sum(n for _, n in namen)})
    ergebnis.sort(key=lambda g: (not g["uneinheitlich"], g["schreibweisen"][0][0].lower()))
    return ergebnis


def vereinheitlichen():
    """Synonyme auf vorhandene Artikel und Lieferantenartikel anwenden. -> Anzahl geänderter Datensätze"""
    from einkauf.models import Lieferantenartikel

    from .models import Artikel

    neu_laden()
    n = 0
    for a in Artikel.objects.exclude(hersteller=""):
        marke = marke_normal(a.hersteller)
        if marke != a.hersteller:
            a.hersteller = marke
            a.save(update_fields=["hersteller", "geaendert"])
            n += 1
    for name in set(Lieferantenartikel.objects.exclude(hersteller="").values_list("hersteller", flat=True)):
        marke = marke_normal(name)
        if marke != name:
            n += Lieferantenartikel.objects.filter(hersteller=name).update(hersteller=marke)
    return n
