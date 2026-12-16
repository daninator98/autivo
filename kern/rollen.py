"""Rollen: Theke, Lager, Büro, Werkstatt, Fahrer, Azubi, Chef, Steuerberater. Chef (und Superuser) dürfen alles.

Azubi: darf, was das Lager darf (ERBT), sieht aber standardmäßig keine EK/Marge (Sonderrecht in kern.models.Rollenvorgabe).

Steuerberater: nur lesen – Belege, Kassenbuch, Offene Posten, Eingangsrechnungen, DATEV, Protokoll.
Das „nur lesen“ erzwingt zusätzlich die SteuerberaterMiddleware für jede Anfrage.
"""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

THEKE, LAGER, BUERO, CHEF, STEUERBERATER = "Theke", "Lager", "Büro", "Chef", "Steuerberater"
WERKSTATT = "Werkstatt"
FAHRER = "Fahrer"
AZUBI = "Azubi"
ALLE_ROLLEN = [THEKE, LAGER, BUERO, WERKSTATT, CHEF, STEUERBERATER, FAHRER, AZUBI]
# Rolle → zusätzlich enthaltene Rollen (nur für die Rechteprüfung)
ERBT = {AZUBI: {LAGER}}


def _gruppen(user):
    if not hasattr(user, "_autivo_gruppen"):
        namen = set(user.groups.values_list("name", flat=True))
        for r in list(namen):
            namen |= ERBT.get(r, set())
        user._autivo_gruppen = namen
    return user._autivo_gruppen


def hat_rolle(user, *rollen):
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    namen = _gruppen(user)
    return CHEF in namen or bool(namen.intersection(rollen))


def ist_nur_fahrer(user):
    """Fahrer ohne jede andere Rolle: sieht nur die Fahrer-App (touren/middleware.py)."""
    if not getattr(user, "is_authenticated", False) or user.is_superuser:
        return False
    namen = _gruppen(user)
    return FAHRER in namen and not namen.intersection({THEKE, LAGER, BUERO, WERKSTATT, CHEF, STEUERBERATER, AZUBI})


def ist_nur_steuerberater(user):
    """Steuerberater ohne jede andere Rolle (dann gilt strikt: nur lesen)."""
    if not getattr(user, "is_authenticated", False) or user.is_superuser:
        return False
    namen = _gruppen(user)
    return STEUERBERATER in namen and not namen.intersection({THEKE, LAGER, BUERO, WERKSTATT, CHEF, FAHRER, AZUBI})


def rolle(*rollen):
    """View-Decorator: Zugriff nur mit einer der genannten Rollen."""

    def deko(view):
        @login_required
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not hat_rolle(request.user, *rollen):
                messages.error(request, "Dafür fehlt dir die Berechtigung.")
                return redirect("start")
            return view(request, *args, **kwargs)

        # Der App-Katalog (kern/menue.py) liest daraus, wer ein Icon sieht – so passen Icon und Zugriff immer zusammen.
        wrapper.autivo_rollen = rollen
        return wrapper

    return deko
