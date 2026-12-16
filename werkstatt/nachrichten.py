"""Benachrichtigungen an Kunden: Vorlagen füllen, in die Warteschlange stellen, im Hintergrund versenden.

Regeln:
- Service-Nachrichten zu einem Termin/Auftrag (Bestätigung, Erinnerung, „fertig“, Zusatzarbeit) gehen über den
  bevorzugten Kontaktkanal des Kunden – den hat er selbst gewählt (Buchung, Theke).
- Werbliche Erinnerungen (Saison, Profil) nur mit gültiger Einwilligung für den Kanal (DSGVO/UWG).
- Jede Nachricht enthält einen Abmeldelink. Ein Widerruf stoppt auch bereits wartende Nachrichten.
- Versand nie im Web-Request, sondern per `manage.py nachrichten_senden` (Cron/Aufgabe alle paar Minuten).
- Ohne SMTP landen E-Mails als Datei in daten/mails; ohne WhatsApp-Zugang wird auf E-Mail ausgewichen.
"""
import json
import logging
import re
import urllib.error
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.mail import EmailMessage
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import formats, timezone

from .models import Nachricht, Vorlage

log = logging.getLogger(__name__)

WERBUNG = {"saison_winter", "saison_sommer", "profil_gering"}
MAX_VERSUCHE = 3
SALZ_ABMELDEN = "autivo.werkstatt.abmelden"

STANDARD = {
    "termin_bestaetigt": ("Ihr Termin am {termin}", "Hallo {name},\n\nIhr Termin bei {firma} ist bestätigt: {termin}"
                          "{kennzeichen_text}.\n{details}\n\nVerschieben oder absagen: {link}\n\nBis bald!\n{firma} · {telefon}"),
    "termin_erinnerung": ("Erinnerung: Termin morgen", "Hallo {name},\n\nwir erinnern an Ihren Termin bei {firma}: {termin}"
                          "{kennzeichen_text}.\n\nVerschieben oder absagen: {link}\n\n{firma} · {telefon}"),
    "termin_storniert": ("Ihr Termin wurde storniert", "Hallo {name},\n\nIhr Termin am {termin} wurde storniert."
                         "\nNeuen Termin buchen: {link}\n\n{firma} · {telefon}"),
    "termin_verschoben": ("Neuer Termin: {termin}", "Hallo {name},\n\nIhr Termin wurde verschoben auf {termin}"
                          "{kennzeichen_text}.\n\nDetails: {link}\n\n{firma} · {telefon}"),
    "auftrag_in_arbeit": ("Wir arbeiten an Ihrem Fahrzeug", "Hallo {name},\n\nwir haben mit der Arbeit an Ihrem Fahrzeug"
                          "{kennzeichen_text} begonnen. Wir melden uns, sobald es fertig ist.\n\n{firma} · {telefon}"),
    "auftrag_fertig": ("Ihr Fahrzeug ist fertig", "Hallo {name},\n\nIhr Fahrzeug{kennzeichen_text} ist fertig und kann "
                       "abgeholt werden.\n{details}\n\n{firma} · {telefon}"),
    "zusatzarbeit": ("Bitte um Freigabe: Zusatzarbeit", "Hallo {name},\n\nbei Ihrem Fahrzeug{kennzeichen_text} haben wir "
                     "etwas festgestellt:\n{details}\n\nBitte hier mit Ja oder Nein antworten: {link}\n\n{firma} · {telefon}"),
    "saison_winter": ("Zeit für Winterreifen", "Hallo {name},\n\nder Winter kommt – Ihre Winterreifen{kennzeichen_text} "
                      "liegen bei uns bereit.\n{details}\nTermin für den Wechsel buchen: {link}\n\n{firma} · {telefon}"),
    "saison_sommer": ("Zeit für Sommerreifen", "Hallo {name},\n\nes wird Frühling – Ihre Sommerreifen{kennzeichen_text} "
                      "liegen bei uns bereit.\n{details}\nTermin für den Wechsel buchen: {link}\n\n{firma} · {telefon}"),
    "ware_da": ("Ihre Bestellung ist da", "Hallo {name},\n\nIhre bestellte Ware ist eingetroffen und liegt für Sie "
                "zur Abholung bereit:\n{details}\n\n{firma} · {telefon}"),
    "sepa_vorab": ("Ankündigung SEPA-Lastschrift", "Hallo {name},\n\n{details}\n\nBitte sorgen Sie für ausreichende "
                   "Deckung.\n\n{firma} · {telefon}"),
    "profil_gering": ("Hinweis zu Ihren Reifen", "Hallo {name},\n\nbei Ihren eingelagerten Reifen{kennzeichen_text} ist "
                      "die Profiltiefe gering: {details}\nWir beraten Sie gern zu neuen Reifen: {link}\n\n{firma} · {telefon}"),
}


_PLATZHALTER = re.compile(r"\{(\w+)\}")


def fuellen(text, werte):
    """Nur {wort}-Platzhalter ersetzen; Unbekanntes wird leer, einzelne Klammern bleiben stehen.
    Bewusst kein str.format: Vorlagen werden im Büro bearbeitet und dürfen nie einen Fehler auslösen."""
    return _PLATZHALTER.sub(lambda m: str(werte.get(m.group(1), "")), text or "")


def vorlagen_anlegen():
    for ausloeser, (betreff, text) in STANDARD.items():
        Vorlage.objects.get_or_create(ausloeser=ausloeser, defaults={"betreff": betreff, "text": text})


def vorlage(ausloeser):
    v = Vorlage.objects.filter(ausloeser=ausloeser).first()
    if v is None and ausloeser in STANDARD:
        vorlagen_anlegen()
        v = Vorlage.objects.filter(ausloeser=ausloeser).first()
    return v


def whatsapp_bereit():
    from plattform.module import hat

    return bool(settings.WHATSAPP_TOKEN and settings.WHATSAPP_PHONE_NUMBER_ID) and hat("whatsapp")


def kanal_fuer(kunde, ausloeser, v=None):
    """-> (kanal, empfaenger, grund). kanal None = nicht senden, grund sagt warum."""
    werbung = ausloeser in WERBUNG
    wunsch = kunde.kontaktkanal
    if wunsch == "keiner":  # „keiner“ heißt: der Kunde möchte keine Nachrichten (auch nach Abmeldung)
        return None, "", "Kunde möchte keine Nachrichten (Kontaktkanal „keiner“)"
    if werbung and not kunde.darf_kontaktieren(wunsch):
        return None, "", f"Keine Einwilligung für {wunsch}"
    if wunsch == "whatsapp":
        if kunde.mobil and whatsapp_bereit() and v is not None and v.whatsapp_vorlage:
            return "whatsapp", kunde.mobil, ""
        wunsch = "email"  # Ausweichen, wenn WhatsApp (noch) nicht eingerichtet ist
        if werbung and not kunde.darf_kontaktieren("email"):
            return None, "", "WhatsApp nicht eingerichtet, keine Einwilligung für E-Mail"
    if wunsch == "sms":
        wunsch = "email"  # SMS-Anbieter ist noch nicht angebunden
        if werbung and not kunde.darf_kontaktieren("email"):
            return None, "", "SMS nicht eingerichtet, keine Einwilligung für E-Mail"
    if wunsch == "email":
        if kunde.email:
            return "email", kunde.email, ""
        return None, "", "Keine E-Mail-Adresse"
    return None, "", "Kein Kontaktkanal"


def abmelde_token(kunde):
    return signing.dumps(kunde.pk, salt=SALZ_ABMELDEN)


def kunde_aus_abmelde_token(token):
    from kunden.models import Kunde

    try:
        pk = signing.loads(token, salt=SALZ_ABMELDEN)
    except signing.BadSignature:
        return None
    return Kunde.objects.filter(pk=pk).first()


def abmelde_link(kunde):
    from .links import absolut

    return absolut(reverse("nachrichten_abmelden", args=[abmelde_token(kunde)]))


def _termin_text(dt):
    if not dt:
        return ""
    lokal = timezone.localtime(dt)
    return formats.date_format(lokal, "l, d.m.Y") + " um " + lokal.strftime("%H:%M") + " Uhr"


def parameter_fuer(kunde, termin=None, auftrag=None, reifensatz=None, link="", details=""):
    from kern.models import Firma

    firma = Firma.laden()
    fahrzeug = (getattr(termin, "fahrzeug", None) or getattr(auftrag, "fahrzeug", None)
                or getattr(reifensatz, "fahrzeug", None))
    kz = fahrzeug.kennzeichen if fahrzeug and fahrzeug.kennzeichen else ""
    return {"name": kunde.name, "kennzeichen": kz, "kennzeichen_text": f" ({kz})" if kz else "",
            "termin": _termin_text(getattr(termin, "beginn", None)), "link": link, "details": details,
            "firma": getattr(firma, "name", ""), "telefon": getattr(firma, "telefon", "")}


def _kanal_anzeige(kunde):
    return kunde.kontaktkanal if kunde.kontaktkanal in ("email", "whatsapp", "sms") else "email"


def einreihen(kunde, ausloeser, *, termin=None, auftrag=None, reifensatz=None, link="", details="",
              senden_ab=None, schluessel=None):
    """Nachricht vormerken. Gibt die Nachricht zurück (auch „übersprungen“ – als Nachweis), oder None ohne Vorlage."""
    v = vorlage(ausloeser)
    if v is None:
        return None
    if schluessel:
        vorhanden = Nachricht.objects.filter(schluessel=schluessel).first()
        if vorhanden:
            return vorhanden
    p = parameter_fuer(kunde, termin, auftrag, reifensatz, link, details)
    kanal, empfaenger, grund = kanal_fuer(kunde, ausloeser, v)
    status = Nachricht.WARTEND
    if not v.aktiv:
        status, grund = Nachricht.UEBERSPRUNGEN, "Vorlage ist abgeschaltet"
    elif kanal is None:
        status = Nachricht.UEBERSPRUNGEN
    try:
        with transaction.atomic():
            return Nachricht.objects.create(
                kunde=kunde, ausloeser=ausloeser, kanal=kanal or _kanal_anzeige(kunde),
                empfaenger=empfaenger, betreff=fuellen(v.betreff, p)[:200], text=fuellen(v.text, p),
                parameter=p, status=status, fehler=grund, schluessel=schluessel, termin=termin, auftrag=auftrag,
                reifensatz=reifensatz, senden_ab=senden_ab, status_am=timezone.now() if status != Nachricht.WARTEND else None)
    except IntegrityError:  # gleichzeitig schon vorgemerkt (schluessel)
        return Nachricht.objects.filter(schluessel=schluessel).first()


# --- Versand --------------------------------------------------------------------------------------

class VersandFehler(Exception):
    pass


def _noch_aktuell(n):
    """Erinnerungen nur, wenn der Termin noch so stattfindet. Widerruf/Kanalwechsel seit dem Vormerken beachten."""
    from .models import Termin

    if n.ausloeser == "termin_erinnerung":
        t = n.termin
        if t is None or t.status not in Termin.BELEGEND or t.beginn <= timezone.now():
            return "Termin findet nicht mehr statt"
        if n.parameter.get("termin") != _termin_text(t.beginn):
            return "Termin wurde verschoben"
    kanal, _, grund = kanal_fuer(n.kunde, n.ausloeser, vorlage(n.ausloeser))
    if kanal is None:
        return grund
    return ""


def _email(n):
    from kern.models import Firma

    firma = Firma.laden()
    text = n.text + f"\n\n—\nKeine Nachrichten mehr von uns? Abmelden: {abmelde_link(n.kunde)}"
    mail = EmailMessage(n.betreff or "Nachricht", text, to=[n.empfaenger],
                        reply_to=[firma.email] if firma and firma.email else None)
    mail.send(fail_silently=False)
    return ""


def _whatsapp_nummer(nummer):
    ziffern = "".join(c for c in nummer if c.isdigit() or c == "+")
    if ziffern.startswith("+"):
        return ziffern[1:]
    if ziffern.startswith("00"):
        return ziffern[2:]
    if ziffern.startswith("0"):
        return "49" + ziffern[1:]
    return ziffern


def _whatsapp(n):
    """WhatsApp Cloud API: nur von Meta freigegebene Vorlagen. Parameter in fester Reihenfolge {{1}}..{{4}}."""
    v = vorlage(n.ausloeser)
    p = n.parameter
    werte = [p.get("name", ""), p.get("termin") or p.get("kennzeichen", ""), p.get("details", "") or "-", p.get("link", "") or "-"]
    daten = {"messaging_product": "whatsapp", "to": _whatsapp_nummer(n.empfaenger), "type": "template",
             "template": {"name": v.whatsapp_vorlage, "language": {"code": v.whatsapp_sprache or "de"},
                          "components": [{"type": "body", "parameters": [{"type": "text", "text": w[:1000]} for w in werte]}]}}
    url = f"https://graph.facebook.com/v21.0/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages"
    anfrage = urllib.request.Request(url, data=json.dumps(daten).encode(), method="POST", headers={
        "Authorization": f"Bearer {settings.WHATSAPP_TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(anfrage, timeout=20) as antwort:
            ergebnis = json.loads(antwort.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise VersandFehler(f"WhatsApp meldet Fehler {e.code}: {e.read()[:300].decode(errors='replace')}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise VersandFehler(f"WhatsApp nicht erreichbar: {e}")
    return (ergebnis.get("messages") or [{}])[0].get("id", "")


def senden(n):
    """Eine wartende Nachricht senden. Fehler werden gezählt; nach 3 Versuchen bleibt sie auf „Fehler“."""
    grund = _noch_aktuell(n)
    jetzt = timezone.now()
    if grund:
        n.status, n.fehler, n.status_am = Nachricht.UEBERSPRUNGEN, grund, jetzt
        n.save(update_fields=["status", "fehler", "status_am"])
        return n
    n.versuche += 1
    try:
        extern = _whatsapp(n) if n.kanal == "whatsapp" else _email(n)
    except Exception as e:  # SMTP- und Netzfehler aller Art: protokollieren, später erneut
        log.warning("Nachricht %s nicht gesendet: %s", n.pk, e)
        n.fehler = str(e)[:1000]
        n.status = Nachricht.FEHLER if n.versuche >= MAX_VERSUCHE else Nachricht.WARTEND
        n.senden_ab = jetzt + timedelta(minutes=10 * n.versuche)
        n.status_am = jetzt
        n.save(update_fields=["versuche", "fehler", "status", "senden_ab", "status_am"])
        return n
    n.status, n.extern_id, n.gesendet_am, n.status_am, n.fehler = Nachricht.GESENDET, extern or "", jetzt, jetzt, ""
    n.save(update_fields=["versuche", "status", "extern_id", "gesendet_am", "status_am", "fehler"])
    return n


def faellige_senden(limit=100):
    """Alle fälligen Nachrichten senden. -> Anzahl (gesendet, übersprungen, Fehler)."""
    from django.db.models import Q

    jetzt = timezone.now()
    ids = list(Nachricht.objects.filter(status=Nachricht.WARTEND).filter(Q(senden_ab__isnull=True) | Q(senden_ab__lte=jetzt))
               .order_by("erstellt").values_list("pk", flat=True)[:limit])
    zaehler = {Nachricht.GESENDET: 0, Nachricht.UEBERSPRUNGEN: 0, Nachricht.FEHLER: 0, Nachricht.WARTEND: 0}
    for pk in ids:
        with transaction.atomic():
            n = Nachricht.objects.select_for_update(skip_locked=True).filter(pk=pk, status=Nachricht.WARTEND).first()
            if n is None:
                continue
            senden(n)
            zaehler[n.status] = zaehler.get(n.status, 0) + 1
    return zaehler[Nachricht.GESENDET], zaehler[Nachricht.UEBERSPRUNGEN], zaehler[Nachricht.FEHLER] + zaehler[Nachricht.WARTEND]


def abmelden(kunde):
    """Widerruf über den Link: alle Kanäle, Kontaktkanal „keiner“, wartende Nachrichten stoppen."""
    for kanal in ("email", "whatsapp", "sms"):
        kunde.einwilligung_widerrufen(kanal, "link")
    if kunde.kontaktkanal != "keiner":
        kunde.kontaktkanal = "keiner"
        kunde.save(update_fields=["kontaktkanal"])
    Nachricht.objects.filter(kunde=kunde, status=Nachricht.WARTEND).update(
        status=Nachricht.UEBERSPRUNGEN, fehler="Kunde hat sich abgemeldet", status_am=timezone.now())
