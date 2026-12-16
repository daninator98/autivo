"""Dashboard (Zahlen und Listen, früher auf der Startseite) und die neutralen Zahlen-Hinweise (Badges) der Start-Icons.

Kacheln: KACHELN = [(schlüssel, titel, rollen)] – Reihenfolge = Standard. Jede Kachel liefert ihre Daten über
`_daten_<schlüssel>(benutzer, heute)`; der Link kommt nur mit, wenn der Benutzer die Zielseite auch öffnen darf.
Wer das Dashboard überhaupt sieht, steht in `Firma.dashboard_rollen` (Chef immer, Steuerberater nie).
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, F, Sum, Value
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

from .rollen import ALLE_ROLLEN, BUERO, CHEF, LAGER, STEUERBERATER, THEKE, WERKSTATT, hat_rolle, ist_nur_steuerberater

# Rollen, die im Dashboard-Schalter auswählbar sind (Chef sieht es immer, Steuerberater nie)
WAEHLBARE_ROLLEN = [r for r in ALLE_ROLLEN if r not in (CHEF, STEUERBERATER)]

KACHELN = [
    ("umsatz", "Umsatz & Rohertrag", None),
    ("op", "Offene Posten", None),
    ("entwuerfe", "Offene Entwürfe", None),
    ("werkstatt", "Heute in der Werkstatt", [WERKSTATT, THEKE, BUERO]),
    ("abholbereit", "Abholbereit für Kunden", None),
    ("webbestellungen", "Webbestellungen aus dem Portal", None),
    ("wareneingang", "Wareneingang & Bestellungen", None),
    ("bestand", "Bestand 0 / unter Mindestbestand", None),
    ("letzte", "Zuletzt abgeschlossen", None),
]
TITEL = {k: t for k, t, _ in KACHELN}


def darf_dashboard(benutzer):
    from .models import Firma

    if not getattr(benutzer, "is_authenticated", False) or ist_nur_steuerberater(benutzer):
        return False
    rollen = [r.strip() for r in (Firma.laden().dashboard_rollen or "").split(",") if r.strip()]
    return hat_rolle(benutzer, *rollen)


def _link(benutzer, url_name, *rollen, suffix=""):
    return reverse(url_name) + suffix if hat_rolle(benutzer, *rollen) else None


def reihenfolge(gespeichert, standard):
    """Gespeicherte Reihenfolge anwenden: bekannte Schlüssel zuerst in gespeicherter Folge, neue hinten (Standardfolge)."""
    bekannt = [k for k in (gespeichert or []) if k in standard]
    return bekannt + [k for k in standard if k not in bekannt]


def kacheln_fuer(benutzer):
    """[(schlüssel, titel)] in der Reihenfolge des Benutzers, nur erlaubte Kacheln (auch ausgeblendete)."""
    from .models import Benutzereinstellung

    erlaubt = [k for k, _, rollen in KACHELN if rollen is None or hat_rolle(benutzer, *rollen)]
    e = Benutzereinstellung.fuer(benutzer)
    return [(k, TITEL[k]) for k in reihenfolge(e.dashboard_reihenfolge, erlaubt)], set(e.dashboard_aus or [])


def daten(benutzer, schluessel, heute=None):
    heute = heute or timezone.localdate()
    return globals()["_daten_" + schluessel](benutzer, heute)


# ---------------------------------------------------------------- Kacheln

def _daten_umsatz(benutzer, heute):
    from belege import auswertung

    def zeitraum(von):
        s = auswertung.summe(auswertung.auswerten(von, heute))
        return {"umsatz": s["umsatz"], "rohertrag": s["rohertrag"], "marge": s["marge"], "belege": s.get("belege", 0)}

    return {
        "zeitraeume": [("Heute", zeitraum(heute)), ("Diese Woche", zeitraum(heute - timedelta(days=heute.weekday()))),
                       ("Diesen Monat", zeitraum(heute.replace(day=1)))],
        "rohertrag_sichtbar": hat_rolle(benutzer, BUERO),
        "link": _link(benutzer, "belege:auswertung", BUERO),
    }


def _daten_op(benutzer, heute):
    from belege.models import Beleg

    offen = [r for r in Beleg.objects.filter(typ=Beleg.RECHNUNG, status=Beleg.ABGESCHLOSSEN).prefetch_related("zahlungen")
             if r.offen > 0]
    ueber = [r for r in offen if r.faellig_am and r.faellig_am < heute]
    return {
        "summe": sum((r.offen for r in offen), Decimal("0")), "anzahl": len(offen),
        "ueberfaellig": len(ueber), "ueberfaellig_summe": sum((r.offen for r in ueber), Decimal("0")),
        "link": _link(benutzer, "belege:offene_posten", BUERO),
    }


def _daten_entwuerfe(benutzer, heute):
    from belege.models import Beleg

    qs = Beleg.objects.filter(status=Beleg.ENTWURF).exclude(typ=Beleg.KASSENBON)
    namen = dict(Beleg.TYPEN)
    je_typ = [(namen.get(t, t), n) for t, n in qs.values_list("typ").annotate(n=Count("pk")).order_by("typ")]
    return {
        "je_typ": je_typ, "liste": list(qs.select_related("kunde").order_by("-erstellt_am")[:8]),
        "link": _link(benutzer, "belege:liste", THEKE, BUERO, suffix="?status=" + Beleg.ENTWURF),
        "neu": hat_rolle(benutzer, THEKE, BUERO),
    }


def _daten_werkstatt(benutzer, heute):
    from werkstatt import heute as werkstatt_heute

    return {"w": werkstatt_heute.heute(heute), "link": reverse("werkstatt:tafel")}


def _daten_abholbereit(benutzer, heute):
    from einkauf.models import Benachrichtigung
    from werkstatt.models import Auftrag

    return {
        "ware": list(Benachrichtigung.objects.filter(erledigt_am__isnull=True).select_related("kunde")[:8]),
        "ware_anzahl": Benachrichtigung.objects.filter(erledigt_am__isnull=True).count(),
        "werkstatt": list(Auftrag.objects.filter(status=Auftrag.FERTIG).select_related("kunde", "fahrzeug")[:6])
        if hat_rolle(benutzer, WERKSTATT, THEKE, BUERO) else [],
        "link": _link(benutzer, "einkauf:benachrichtigungen", THEKE, LAGER, BUERO),
    }


def _daten_webbestellungen(benutzer, heute):
    from belege.models import Beleg

    qs = Beleg.objects.filter(quelle=Beleg.PORTAL, status=Beleg.ENTWURF).select_related("kunde")
    return {"liste": list(qs[:10]), "anzahl": qs.count(),
            "link": _link(benutzer, "belege:liste", THEKE, BUERO, suffix="?status=" + Beleg.ENTWURF)}


def _daten_wareneingang(benutzer, heute):
    from einkauf.models import Annahme, Bestellung

    return {
        "annahmen": Annahme.objects.filter(status=Annahme.OFFEN).count(),
        "unterwegs": Bestellung.objects.filter(status__in=[Bestellung.BESTELLT, Bestellung.TEILGELIEFERT]).count(),
        "entwuerfe": Bestellung.objects.filter(status=Bestellung.ENTWURF).count(),
        "link": _link(benutzer, "einkauf:bestellungen", THEKE, LAGER, BUERO),
        "link_annahme": _link(benutzer, "einkauf:annahmen", LAGER, THEKE, BUERO),
    }


def _daten_bestand(benutzer, heute):
    from artikel.models import Artikel

    mit_bestand = (Artikel.objects.filter(aktiv=True)
                   .annotate(lagerbestand=Coalesce(Sum("lagerbewegungen__menge"), Value(0), output_field=DecimalField()),
                             bewegungen=Count("lagerbewegungen")))
    unter_min = mit_bestand.filter(mindestbestand__gt=0, lagerbestand__lt=F("mindestbestand"))
    return {
        "unter_min": list(unter_min.order_by("artikelnummer")[:8]), "unter_min_anzahl": unter_min.count(),
        "null_anzahl": mit_bestand.filter(bewegungen__gt=0, lagerbestand__lte=0).count(),
        "aktiv": Artikel.objects.filter(aktiv=True).count(),
        "link": _link(benutzer, "einkauf:vorschlag", LAGER, BUERO),
    }


def _daten_letzte(benutzer, heute):
    from belege.models import Beleg

    return {"liste": list(Beleg.objects.filter(status=Beleg.ABGESCHLOSSEN).select_related("kunde").order_by("-abgeschlossen_am")[:8]),
            "link": _link(benutzer, "belege:liste", THEKE, BUERO, STEUERBERATER)}


# ---------------------------------------------------------------- Badges der Start-Icons (nur Anzahlen)

def _badge_wareneingang():
    from einkauf.models import Annahme

    return Annahme.objects.filter(status=Annahme.OFFEN).count()


def _badge_termine():
    from werkstatt import heute as werkstatt_heute

    w = werkstatt_heute.heute()
    return w["termine_offen"] + w["anfragen"]


def _badge_rueckstaende():
    from belege.models import Beleg, Position, offene_positionen

    return offene_positionen(Position.RUECKSTAND).filter(beleg__status=Beleg.ABGESCHLOSSEN).values("beleg").distinct().count()


def _badge_nachrichten():
    from werkstatt.models import Nachricht

    return Nachricht.objects.filter(status=Nachricht.FEHLER).count()


def _badge_eingang():
    from einkauf.models import Eingangsrechnung

    return Eingangsrechnung.objects.filter(status=Eingangsrechnung.OFFEN).count()


BADGES = {"wareneingang": _badge_wareneingang, "termine": _badge_termine, "rueckstaende": _badge_rueckstaende,
          "nachrichten": _badge_nachrichten, "eingang": _badge_eingang}


def badges(schluessel):
    """{app: anzahl} für die übergebenen sichtbaren Apps; 0 und Fehler werden weggelassen."""
    from .models import Firma

    if not Firma.laden().start_badges:
        return {}
    ergebnis = {}
    for k in schluessel:
        if k in BADGES:
            try:
                n = BADGES[k]()
            except Exception:  # noqa: BLE001 – ein Hinweis darf die Startseite nie verhindern
                continue
            if n:
                ergebnis[k] = n
    return ergebnis


__all__ = ["KACHELN", "WAEHLBARE_ROLLEN", "badges", "daten", "darf_dashboard", "kacheln_fuer", "reihenfolge"]
