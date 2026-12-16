"""Reifenlager: einlagern, auslagern, umlagern, Profil messen – jede Aktion landet in der Historie."""
import re

from django.db import IntegrityError, transaction
from django.db.models import Q, Value
from django.db.models.functions import Replace, Upper
from django.utils import timezone

from .models import Einstellung, ReifenHistorie, Reifenlagerort, Reifensatz

PROFILFELDER = ["profil_vl", "profil_vr", "profil_hl", "profil_hr"]


class PlatzBelegt(Exception):
    pass


def _historie(satz, aktion, benutzer, notiz="", lagerort=None):
    ort = lagerort if lagerort is not None else satz.lagerort
    return ReifenHistorie.objects.create(
        satz=satz, aktion=aktion, benutzer=benutzer, notiz=notiz[:300], lagerort=ort.code if ort else "",
        **{f: getattr(satz, f) for f in PROFILFELDER})


def _platz_speichern(satz, felder):
    """Speichert; ein schon belegter Platz löst PlatzBelegt aus (Datenbankregel, auch bei gleichzeitigen Zugriffen)."""
    if satz.lagerort_id and Reifensatz.objects.filter(
            lagerort_id=satz.lagerort_id, status__in=Reifensatz.IM_LAGER).exclude(pk=satz.pk).exists():
        raise PlatzBelegt(f"Lagerplatz {satz.lagerort} ist schon belegt.")
    try:
        with transaction.atomic():
            satz.save(update_fields=felder) if satz.pk and felder else satz.save()
    except IntegrityError:
        raise PlatzBelegt(f"Lagerplatz {satz.lagerort} wurde gerade belegt – bitte einen anderen wählen.")


@transaction.atomic
def einlagern(satz, lagerort=None, benutzer=None, notiz=""):
    """Lagert einen (neuen oder ausgelagerten) Satz ein. Ohne Platz wird der erste freie vorgeschlagen."""
    lagerort = lagerort or Reifenlagerort.vorschlag()
    if lagerort is None:
        raise PlatzBelegt("Kein freier Lagerplatz mehr – bitte Plätze anlegen.")
    neu = satz.pk is None
    satz.lagerort = lagerort
    satz.status = Reifensatz.EINGELAGERT
    satz.eingelagert_am = timezone.localdate()
    if not satz.lagergebuehr:
        satz.lagergebuehr = Einstellung.laden().lagergebuehr
    _platz_speichern(satz, None)
    _historie(satz, ReifenHistorie.EINGELAGERT, benutzer, notiz or ("neu angelegt" if neu else ""))
    return satz


@transaction.atomic
def umlagern(satz, lagerort, benutzer=None):
    if not satz.im_lager:
        raise PlatzBelegt("Nur eingelagerte Sätze können umgelagert werden.")
    alt = satz.lagerort
    satz.lagerort = lagerort
    _platz_speichern(satz, ["lagerort"])
    _historie(satz, ReifenHistorie.UMGELAGERT, benutzer, f"von {alt}" if alt else "")
    return satz


@transaction.atomic
def bereitstellen(satz, benutzer=None):
    """Zur Abholung/Montage bereitgelegt – der Platz bleibt reserviert, bis der Satz wirklich weg ist."""
    satz.status = Reifensatz.ABHOLBEREIT
    satz.save(update_fields=["status"])
    _historie(satz, ReifenHistorie.ABHOLBEREIT, benutzer)
    return satz


@transaction.atomic
def auslagern(satz, benutzer=None, notiz=""):
    ort = satz.lagerort
    satz.status, satz.lagerort = Reifensatz.AUSGELAGERT, None
    satz.save(update_fields=["status", "lagerort"])
    _historie(satz, ReifenHistorie.AUSGELAGERT, benutzer, notiz, lagerort=ort)
    return satz


@transaction.atomic
def entsorgen(satz, benutzer=None, notiz=""):
    ort = satz.lagerort
    satz.status, satz.lagerort = Reifensatz.ENTSORGT, None
    satz.save(update_fields=["status", "lagerort"])
    _historie(satz, ReifenHistorie.ENTSORGT, benutzer, notiz, lagerort=ort)
    return satz


@transaction.atomic
def profil_messen(satz, werte, benutzer=None, notiz=""):
    """werte: dict profil_vl … profil_hr (Decimal oder None)."""
    for f in PROFILFELDER:
        if werte.get(f) is not None:
            setattr(satz, f, werte[f])
    satz.save(update_fields=PROFILFELDER)
    _historie(satz, ReifenHistorie.PROFIL, benutzer, notiz)
    return satz


def lagerorte_anlegen(halle, regal_von, regal_bis, ebenen, plaetze):
    """Legt alle Plätze eines Bereichs an (vorhandene bleiben unverändert). Gibt die Anzahl neuer Plätze zurück."""
    neu = 0
    for regal in range(regal_von, regal_bis + 1):
        for ebene in range(1, ebenen + 1):
            for platz in range(1, plaetze + 1):
                _, angelegt = Reifenlagerort.objects.get_or_create(halle=halle.strip().upper(), regal=regal,
                                                                  ebene=ebene, platz=platz)
                neu += angelegt
    return neu


def auslastung():
    gesamt = Reifenlagerort.objects.filter(aktiv=True).count()
    belegt = Reifensatz.objects.filter(status__in=Reifensatz.IM_LAGER, lagerort__isnull=False).count()
    je_saison = {s: Reifensatz.objects.filter(status__in=Reifensatz.IM_LAGER, saison=s).count()
                 for s, _ in Reifensatz.SAISONS}
    return {"gesamt": gesamt, "belegt": belegt, "frei": max(gesamt - belegt, 0),
            "prozent": round(belegt * 100 / gesamt) if gesamt else 0, "je_saison": je_saison}


def suche(q, qs=None):
    """Kennzeichen (egal ob mit Leerzeichen/Bindestrich), Kundenname/-nummer, Lagerplatz oder Satznummer R123."""
    qs = (qs if qs is not None else Reifensatz.objects.all()).select_related("kunde", "fahrzeug", "lagerort")
    q = (q or "").strip()
    if not q:
        return qs
    m = re.fullmatch(r"[Rr]-?0*(\d+)", q)
    if m:
        return qs.filter(pk=int(m[1]))
    ort = Reifenlagerort.aus_code(q)
    if ort:
        return qs.filter(lagerort=ort)
    kz = re.sub(r"[^0-9A-ZÄÖÜ]", "", q.upper())
    qs = qs.annotate(kz_norm=Replace(Replace(Upper("fahrzeug__kennzeichen"), Value(" "), Value("")), Value("-"), Value("")))
    name = Q()
    for teil in q.split():
        name &= Q(kunde__name__icontains=teil)
    filt = name | Q(kunde__kundennummer__iexact=q)
    if len(kz) >= 2:
        filt |= Q(kz_norm__contains=kz)
    return qs.filter(filt)
