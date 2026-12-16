from .rollen import BUERO, CHEF, LAGER, THEKE, WERKSTATT, hat_rolle, ist_nur_fahrer, ist_nur_steuerberater

# Kacheln, die nur interne Zahlen zeigen: in der Kundenansicht nicht im Menü
INTERNE_APPS = {"rohertrag", "kalkulation", "margenschutz", "lagerwert", "konditionen"}

# Funktionstasten für die Theke (F1 Hilfe und F5 Neu laden bleiben dem Browser). F2 = neuer Auftrag, F3 = Schnellsuche
# (Strg+K), beide in base.html
F_TASTEN = [("F4", "fotosuche"), ("F6", "kasse"), ("F7", "kunden"), ("F8", "einkauf"), ("F9", "belege")]


def _offene_vorgaenge(user):
    """Entwürfe der letzten 14 Tage (eigene zuerst) für die Vorgangsleiste – nur auf Abruf im Template."""
    def laden():
        from datetime import timedelta

        from django.db.models import Case, IntegerField, Value, When
        from django.utils import timezone

        from belege.models import Beleg

        return list(Beleg.objects.filter(status=Beleg.ENTWURF, erstellt_am__gte=timezone.now() - timedelta(days=14))
                    .exclude(typ=Beleg.KASSENBON).select_related("kunde")
                    .annotate(eigen=Case(When(erstellt_von=user, then=Value(0)), default=Value(1), output_field=IntegerField()))
                    .order_by("eigen", "-erstellt_am")[:8])
    return laden


def _design():
    from . import design as dz
    from .models import Design

    d = Design.laden()
    return {"design": d, "design_css": dz.css_variablen(d), "design_klassen": dz.body_klassen(d),
            "design_name": dz.name(d)}


def _systemhinweise():
    """Wartungshinweise des Betreibers (zentral, für alle Firmen) – 60 s zwischengespeichert."""
    from django.core.cache import cache

    liste = cache.get("systemhinweise")
    if liste is None:
        from django.utils import timezone

        from plattform.models import Systemhinweis

        try:
            jetzt = timezone.now()
            liste = list(Systemhinweis.objects.filter(von__lte=jetzt, bis__gte=jetzt).values("text", "art"))
        except Exception:  # noqa: BLE001 – Plattform-DB nicht erreichbar: ohne Hinweise weiter
            liste = []
        cache.set("systemhinweise", liste, 60)
    return liste


def autivo(request):
    from django.conf import settings

    basis = {"autivo_version": settings.AUTIVO_VERSION}
    if request.path.startswith(("/api/", "/verwaltung/")) and not request.path.startswith("/verwaltung/login"):
        return basis
    basis.update(_design())
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return basis
    if getattr(request, "portal_kunde", None) is not None:
        from .models import Firma

        return {**basis, "firma_name": Firma.laden().name}
    from . import startlayout
    from .menue import app_zum_pfad, apps_fuer, gruppiert
    from .models import Benutzereinstellung, Firma, darf_ek_sehen, kundenansicht_aktiv

    kundenansicht = kundenansicht_aktiv(user)
    apps = apps_fuer(user, request.path)
    if kundenansicht:
        apps = [a for a in apps if a["schluessel"] not in INTERNE_APPS]
    inline = request.GET.get("inline") == "1"
    darf_theke = hat_rolle(user, THEKE, BUERO)
    urls = {a["schluessel"]: a["url"] for a in apps}
    aktuell = app_zum_pfad(request.path) if request.path != "/" else None
    aktuelle_app = next((a for a in apps if aktuell and a["schluessel"] == aktuell[0]), None)
    einstellung = Benutzereinstellung.fuer(user)

    def schnellstart():
        """Erste Apps der eigenen Startseite: Strg+1–9 überall und Favoritenleiste am Handy (nur auf Abruf)."""
        layout, _ = startlayout.layout_fuer(user)
        ausblenden = INTERNE_APPS if kundenansicht else ()
        return startlayout.schnellstart(startlayout.anzeige(user, layout, ausblenden))

    return {
        **basis,
        "f_tasten": [{"taste": t, "url": urls[s], "titel": next(a["titel"] for a in apps if a["schluessel"] == s)}
                     for t, s in F_TASTEN if s in urls],
        "offene_vorgaenge": _offene_vorgaenge(user) if darf_theke and not inline else None,
        "inline": inline,
        "basis": "inline_basis.html" if inline else "base.html",
        # intern=False: EK, Rohertrag, Marge, Aufschlag, Margen-Warnungen und interne Notizen werden nicht gerendert
        "kundenansicht": kundenansicht,
        "intern": not kundenansicht,
        "ek_erlaubt": darf_ek_sehen(user),
        "mindestmarge": None if kundenansicht else Firma.laden().mindestmarge_prozent,
        "apps": apps,
        "apps_gruppen": gruppiert(apps),
        "aktuelle_app": aktuelle_app,
        "schnellstart": schnellstart,
        "thema": einstellung.thema,
        "nur_steuerberater": ist_nur_steuerberater(user),
        "nur_fahrer": ist_nur_fahrer(user),
        "systemhinweise": _systemhinweise,
        "support_aktiv": user.get_username().startswith("support.m"),
        "darf": {
            "theke": darf_theke,
            "lager": hat_rolle(user, LAGER, BUERO),
            "buero": hat_rolle(user, BUERO),
            "chef": hat_rolle(user, CHEF),
            "reifen": hat_rolle(user, THEKE, WERKSTATT, LAGER, BUERO),
            "werkstatt": hat_rolle(user, WERKSTATT, THEKE, BUERO),
        },
    }
