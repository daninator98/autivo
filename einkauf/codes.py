"""Artikel zu einem gescannten oder eingetippten Code finden: Barcode/EAN, eigene Artikelnummer,
Hersteller-, Lieferanten- oder Vergleichsnummer – ein Eingabefeld für alles."""
import re

ART_EAN, ART_NUMMER = "ean", "nummer"


def art_der_eingabe(code):
    """Nur Ziffern mit 8, 12, 13 oder 14 Stellen = Barcode/EAN, sonst Artikelnummer."""
    code = (code or "").strip()
    return ART_EAN if re.fullmatch(r"\d{8}|\d{12,14}", code) else ART_NUMMER


def finde(code, limit=10):
    """-> Liste passender aktiver Artikel (genaue Treffer, beste zuerst, ohne Dubletten)."""
    from django.db.models import Q

    from artikel.models import Artikel, Vergleichsnummer, nummer_norm

    from .models import Codezuordnung, Lieferantenartikel

    code = (code or "").strip()
    if not code:
        return []
    treffer = []

    def dazu(qs):
        for a in qs:
            if a.aktiv and a not in treffer:
                treffer.append(a)

    dazu(a.artikel for a in Codezuordnung.objects.filter(code__iexact=code).select_related("artikel"))
    dazu(Artikel.objects.filter(Q(ean=code) | Q(artikelnummer__iexact=code) | Q(zusatzcodes__code=code)).distinct())
    n = nummer_norm(code)
    if len(n) >= 3:
        dazu(a for a in Artikel.objects.filter(suchindex__contains=n.lower())[:50]
             if n in (nummer_norm(a.herstellernummer), nummer_norm(a.artikelnummer), nummer_norm(a.ean)))
        dazu(la.artikel for la in Lieferantenartikel.objects.filter(Q(ean=code) | Q(hnr_norm=n))
             .exclude(artikel__isnull=True).select_related("artikel")[:20])
        dazu(la.artikel for la in Lieferantenartikel.objects.filter(lieferanten_artnr__iexact=code)
             .exclude(artikel__isnull=True).select_related("artikel")[:20])
        dazu(v.artikel for v in Vergleichsnummer.objects.filter(nummer_norm=n).select_related("artikel")[:20])
    return treffer[:limit]


def merken(code, artikel):
    """Unbekannten Barcode/EAN einem Artikel zuordnen – beim nächsten Scan wird er sofort erkannt."""
    from .models import Codezuordnung

    code = (code or "").strip()[:60]
    if not code:
        return None
    if art_der_eingabe(code) == ART_EAN and not artikel.ean:
        artikel.ean = code
        artikel.save(update_fields=["ean", "suchindex"] if hasattr(artikel, "suchindex") else ["ean"])
    elif art_der_eingabe(code) == ART_EAN:
        from artikel.models import zusatzcode_hinzufuegen

        zusatzcode_hinzufuegen(artikel, code)  # zweite EAN (andere Verpackung) am Artikel merken
    z, _ = Codezuordnung.objects.update_or_create(code=code, defaults={"artikel": artikel})
    return z
