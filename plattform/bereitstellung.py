"""Neue Firma anlegen: Eintrag in der Plattform-Datenbank, eigene Datenbank, Grundeinrichtung, Admin-Benutzer."""
import io
import re
from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.db import connections, transaction
from django.utils import timezone
from django.utils.text import slugify

from . import mandant as mandanten
from .models import TESTTAGE, Anmeldename, Buchung, Ereignis, Gutschein, Mandant, Modul


class BereitstellungFehler(Exception):
    pass


def freie_kennung(name):
    basis = slugify(name.replace("&", "und"))[:30].strip("-") or "firma"
    if basis in ("www", "app", "api", "admin", "betreiber", "web", "static", "f"):
        basis = f"firma-{basis}"
    kennung, i = basis, 2
    while Mandant.objects.filter(kennung=kennung).exists():
        kennung, i = f"{basis}-{i}", i + 1
    return kennung


def _naechste_nr():
    letzte = Mandant.objects.order_by("-nr").values_list("nr", flat=True).first() or 1
    return max(letzte, 1) + 1


def datenbank_anlegen(m):
    """Leere Datenbank/Schema für die Firma anlegen und alle Migrationen ausführen."""
    if mandanten.verbindung(m.nr).vendor != "sqlite":
        with connections["zentrale"].cursor() as c:
            c.execute(f'CREATE SCHEMA IF NOT EXISTS "{mandanten.schema(m.nr)}"')
    with mandanten.aktiv(m):
        call_command("migrate", database="default", verbosity=0, interactive=False)
        call_command("einrichten", verbosity=0, stdout=io.StringIO())


def anlegen(name, ansprechpartner="", email="", telefon="", grundpaket="handel", addons=(), gutschein=None,
            status=Mandant.TEST, testtage=TESTTAGE, wer="System", admin_name=None):
    """Legt eine Firma komplett an. Gibt (mandant, admin_benutzername, startpasswort) zurück – das Startpasswort
    wird nirgends gespeichert und darf nur einmal angezeigt werden."""
    paket = Modul.objects.get(schluessel=grundpaket) if isinstance(grundpaket, str) else grundpaket
    if paket.kategorie not in (Modul.GRUNDPAKET, Modul.KOMPLETT):
        raise BereitstellungFehler("Bitte ein Grundpaket wählen.")
    admin_name = (admin_name or email or "").strip().lower()
    if not admin_name:
        raise BereitstellungFehler("Für den Admin-Zugang wird eine E-Mail-Adresse gebraucht.")
    if not re.fullmatch(r"[\w.@+-]{3,150}", admin_name):
        raise BereitstellungFehler("Der Benutzername enthält unzulässige Zeichen.")
    if Anmeldename.objects.filter(name=admin_name).exists():
        raise BereitstellungFehler("Für diese E-Mail-Adresse gibt es bereits einen Autivo-Zugang. Bitte melden Sie "
                                   "sich an oder nutzen Sie eine andere Adresse.")
    if isinstance(gutschein, str):
        gutschein = Gutschein.objects.filter(code__iexact=gutschein.strip()).first() if gutschein.strip() else None
    if gutschein is not None and not gutschein.gueltig():
        raise BereitstellungFehler("Der Gutscheincode ist nicht (mehr) gültig.")
    heute = timezone.localdate()
    with transaction.atomic(using="zentrale"):
        m = Mandant.objects.create(
            nr=_naechste_nr(), name=name.strip(), kennung=freie_kennung(name), ansprechpartner=ansprechpartner,
            email=email, telefon=telefon, status=status, grundpaket=paket,
            test_bis=heute + timedelta(days=testtage) if status == Mandant.TEST else None,
            gutschein=gutschein, rabatt_prozent=gutschein.rabatt_prozent if gutschein else 0)
        for schluessel in addons:
            mod = Modul.objects.filter(schluessel=schluessel, kategorie=Modul.ADDON, aktiv=True).first()
            if mod is not None and pruefe_voraussetzung(m, mod):
                Buchung.objects.create(mandant=m, modul=mod, seit=heute)
        if gutschein is not None:
            Gutschein.objects.filter(pk=gutschein.pk).update(eingeloest=gutschein.eingeloest + 1)
        Ereignis.objects.create(mandant=m, wer=wer, art="angelegt",
                                text=f"Paket {paket.name}, Add-ons: {', '.join(addons) or '–'}, Status {m.get_status_display()}")
    try:
        datenbank_anlegen(m)
        with mandanten.aktiv(m):
            passwort = _grunddaten(m, admin_name, ansprechpartner, email, telefon)
    except Exception:
        Ereignis.objects.create(mandant=m, wer=wer, art="fehler", text="Einrichtung der Datenbank fehlgeschlagen")
        raise
    m.db_bereit = True
    m.save(update_fields=["db_bereit"])
    return m, admin_name, passwort


def _grunddaten(m, admin_name, ansprechpartner, email, telefon):
    from kern.models import Firma
    from kern.passwort import startpasswort_setzen
    from kern.rollen import CHEF

    firma = Firma.laden()
    firma.name = m.name
    for feld, wert in (("email", email), ("telefon", telefon)):
        if hasattr(firma, feld) and wert:
            setattr(firma, feld, wert)
    firma.save()
    vorname, _, nachname = (ansprechpartner or "").strip().partition(" ")
    admin = User.objects.create(username=admin_name, email=email, first_name=vorname[:150], last_name=nachname[:150],
                                is_staff=False, is_superuser=False)
    admin.groups.add(Group.objects.get(name=CHEF))
    return startpasswort_setzen(admin, None, neu=True)


def pruefe_voraussetzung(m, modul):
    """Ein Add-on mit Voraussetzung (z. B. Werkstatt nur zu Handel) braucht das passende Grundpaket."""
    if not modul.voraussetzungen or (m.grundpaket and m.grundpaket.kategorie == Modul.KOMPLETT):
        return True
    return bool(m.grundpaket and m.grundpaket.schluessel in modul.voraussetzungen)


def anmeldenamen_abgleichen(m):
    """Verzeichnis Benutzername → Firma für eine Firma neu aufbauen."""
    with mandanten.aktiv(None if m.ist_haupt else m):
        namen = {u.lower() for u in User.objects.values_list("username", flat=True)}
    Anmeldename.objects.filter(mandant=m).exclude(name__in=namen).delete()
    vorhanden = set(Anmeldename.objects.filter(mandant=m).values_list("name", flat=True))
    Anmeldename.objects.bulk_create([Anmeldename(name=n, mandant=m) for n in namen - vorhanden], ignore_conflicts=True)
    return len(namen)


def datenbank_loeschen(m):
    """Firmendatenbank endgültig entfernen (nach Ablauf der Aufbewahrung, nur durch den Betreiber)."""
    import shutil
    from pathlib import Path

    from django.conf import settings

    if m.ist_haupt or m.eigenbetrieb:
        raise BereitstellungFehler("Der eigene Betrieb kann nicht gelöscht werden.")
    conn = mandanten.verbindung(m.nr)
    if conn.vendor == "sqlite":
        pfad = Path(conn.settings_dict["NAME"])
        conn.close()
        mandanten.verbindungen_schliessen()
        if pfad.exists():
            pfad.unlink()
    else:
        with connections["zentrale"].cursor() as c:
            c.execute(f'DROP SCHEMA IF EXISTS "{mandanten.schema(m.nr)}" CASCADE')
    shutil.rmtree(Path(settings.MEDIA_ROOT) / "mandanten" / f"m{m.nr}", ignore_errors=True)
    Anmeldename.objects.filter(mandant=m).delete()
    m.db_bereit = False
    m.save(update_fields=["db_bereit"])
