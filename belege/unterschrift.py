"""Unterschrift an der Theke: Lieferschein/Auftrag/Rechnung bestätigen oder Einwilligung (Datenschutz, Werbung).

Ablauf: Mitarbeiter fordert an -> Anfrage. Unterschrieben wird auf einer Seite ohne Login (signierter Link, 30 Minuten
gültig): am Theke-Tablet (wartet auf Anfragen, /belege/tablet/) oder per QR-Code am Handy des Kunden. Die Unterschrift
ist ein eigener, unveränderbarer Datensatz mit dem Wortlaut – der abgeschlossene Beleg selbst bleibt unverändert (GoBD).
"""
import base64
import binascii
from datetime import timedelta

from django.core import signing
from django.core.files.base import ContentFile
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from kern.models import Firma

from .models import Beleg, Unterschrift, Unterschriftanfrage

SALZ = "autivo.belege.unterschrift"
GUELTIG_MINUTEN = 30
TABLET_MINUTEN = 10        # so lange holt sich das Theke-Tablet eine offene Anfrage
MAX_BILD = 400_000
BELEG_TYPEN = (Beleg.AUFTRAG, Beleg.LIEFERSCHEIN, Beleg.RECHNUNG)
KANAELE = [("email", "E-Mail"), ("whatsapp", "WhatsApp"), ("sms", "SMS")]


class UnterschriftFehler(Exception):
    pass


def kann_unterschreiben(beleg):
    return beleg.typ in BELEG_TYPEN and beleg.status == Beleg.ABGESCHLOSSEN and beleg.nummer


def beleg_text(beleg):
    datum = f" vom {beleg.datum:%d.%m.%Y}" if beleg.datum else ""
    if beleg.typ == Beleg.AUFTRAG:
        betrag = f"{beleg.summe_brutto:.2f}".replace(".", ",")
        return (f"Ich erteile den Auftrag laut Auftragsbestätigung {beleg.nummer}{datum} über {betrag} € (brutto) "
                "zu den genannten Bedingungen.")
    art = "Lieferschein" if beleg.typ == Beleg.LIEFERSCHEIN else "Rechnung"
    return f"Ich habe die Ware laut {art} {beleg.nummer}{datum} vollständig und unbeschädigt erhalten."


def einwilligung_text(kanaele):
    firma = Firma.laden()
    teile = [f"Ich habe die Datenschutzhinweise von {firma.name} erhalten."]
    if kanaele:
        namen = ", ".join(t for k, t in KANAELE if k in kanaele)
        teile.append(f"Ich willige ein, dass {firma.name} mich per {namen} über Angebote, Aktionen und "
                     "Erinnerungen (z. B. Reifenwechsel, Service) informiert. Die Einwilligung kann ich jederzeit "
                     "widerrufen.")
    return " ".join(teile)


def anfordern(benutzer, beleg=None, kunde=None):
    if beleg is not None:
        if not kann_unterschreiben(beleg):
            raise UnterschriftFehler("Unterschreiben geht nur bei abgeschlossenen Aufträgen, Lieferscheinen und Rechnungen.")
        return Unterschriftanfrage.objects.create(art=Unterschriftanfrage.BELEG, beleg=beleg, kunde=beleg.kunde,
                                                  erstellt_von=benutzer)
    if kunde is None:
        raise UnterschriftFehler("Kein Kunde gewählt.")
    return Unterschriftanfrage.objects.create(art=Unterschriftanfrage.EINWILLIGUNG, kunde=kunde, erstellt_von=benutzer)


def token(anfrage):
    return signing.dumps(anfrage.pk, salt=SALZ)


def aus_token(t):
    try:
        pk = signing.loads(t, salt=SALZ, max_age=GUELTIG_MINUTEN * 60)
    except (signing.BadSignature, signing.SignatureExpired):
        return None
    return Unterschriftanfrage.objects.filter(pk=pk).select_related("beleg", "kunde").first()


def link(anfrage, absolut=True):
    pfad = reverse("unterschrift_oeffentlich", args=[token(anfrage)])
    if not absolut:
        return pfad
    from werkstatt.links import absolut as abs_link

    return abs_link(pfad)


def offen(anfrage):
    return anfrage.erledigt_am is None and not anfrage.abgebrochen


def naechste_fuers_tablet():
    seit = timezone.now() - timedelta(minutes=TABLET_MINUTEN)
    return (Unterschriftanfrage.objects.filter(erledigt_am__isnull=True, abgebrochen=False, erstellt_am__gte=seit)
            .order_by("erstellt_am").first())


def png_aus_daten(daten_url):
    praefix = "data:image/png;base64,"
    if not daten_url or not daten_url.startswith(praefix):
        raise UnterschriftFehler("Bitte im Feld unterschreiben.")
    try:
        roh = base64.b64decode(daten_url[len(praefix):], validate=True)
    except (binascii.Error, ValueError):
        raise UnterschriftFehler("Unterschrift ist beschädigt.")
    if len(roh) > MAX_BILD or not roh.startswith(b"\x89PNG"):
        raise UnterschriftFehler("Unterschrift ist zu groß oder kein Bild.")
    return roh


def unterschreiben(anfrage, daten_url, name, kanaele=()):
    """Speichert die Unterschrift. Bei Einwilligung werden die gewählten Kanäle als Einwilligung eingetragen."""
    name = (name or "").strip()[:100]
    if not name:
        raise UnterschriftFehler("Bitte den Namen angeben.")
    png = png_aus_daten(daten_url)
    kanaele = [k for k, _ in KANAELE if k in kanaele]
    with transaction.atomic():
        a = Unterschriftanfrage.objects.select_for_update().get(pk=anfrage.pk)
        if not offen(a):
            raise UnterschriftFehler("Diese Unterschrift wurde schon geleistet oder abgebrochen.")
        text = beleg_text(a.beleg) if a.art == a.BELEG else einwilligung_text(kanaele)
        u = Unterschrift(art=a.art, beleg=a.beleg, kunde=a.kunde, name=name, text=text, angefordert_von=a.erstellt_von)
        u.bild.save(f"u-{a.pk}.png", ContentFile(png), save=False)
        u.save()
        if a.art == a.EINWILLIGUNG:
            for k in kanaele:
                a.kunde.einwilligung_erteilen(k, "unterschrift", a.erstellt_von, hinweis=f"Unterschrift Nr. {u.pk}")
        a.erledigt_am = timezone.now()
        a.save(update_fields=["erledigt_am"])
    return u
