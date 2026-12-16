"""Lieferanten-Adapter: jede Anbindungsart spricht dieselbe Sprache (Angebote holen, Bestellung senden).

Neue Schnittstellen (TecCom, Händler-APIs) werden als weitere Klasse ergänzt, ohne dass sich
Theke, Bestellvorschlag oder Wareneingang ändern.
"""
import csv
import io

from django.conf import settings
from django.core.mail import EmailMessage

from kern.models import Firma

from .models import Lieferant


class AdapterFehler(Exception):
    pass


class NichtEingerichtet(AdapterFehler):
    pass


def bestell_csv(bestellung):
    text = io.StringIO()
    w = csv.writer(text, delimiter=";", lineterminator="\r\n")
    w.writerow(["Pos", "Lieferanten-Artikelnr", "Herstellernummer", "Bezeichnung", "Menge", "EK netto"])
    for i, p in enumerate(bestellung.positionen.all(), start=1):
        w.writerow([i, p.lieferanten_artnr, p.artikel.herstellernummer if p.artikel else "", p.bezeichnung,
                    f"{p.menge.normalize():f}".replace(".", ","), f"{p.ek_netto:.2f}".replace(".", ",")])
    return "﻿" + text.getvalue()


def bestell_text(bestellung):
    firma = Firma.laden()
    l = bestellung.lieferant
    zeilen = [
        "Sehr geehrte Damen und Herren,",
        "",
        f"bitte liefern Sie uns{f' (Kundennummer {l.kundennummer})' if l.kundennummer else ''} folgende Artikel:",
        "",
    ]
    for p in bestellung.positionen.all():
        zeilen.append(f"  {p.menge.normalize():f} x  {p.lieferanten_artnr or '-'}  {p.bezeichnung}")
    if bestellung.bemerkung:
        zeilen += ["", bestellung.bemerkung]
    zeilen += ["", f"Unsere Bestellnummer: {bestellung.nummer}", "Die Bestellliste hängt zusätzlich als CSV-Datei an.",
               "", "Mit freundlichen Grüßen", firma.name, firma.telefon]
    return "\n".join(z for z in zeilen if z is not None)


class Adapter:
    weg = ""
    beschreibung = ""

    def __init__(self, lieferant):
        self.lieferant = lieferant

    def bestellen(self, bestellung):
        """Sendet die Bestellung. Gibt eine Meldung für den Benutzer zurück."""
        raise NotImplementedError


class EmailAdapter(Adapter):
    weg = "email"
    beschreibung = "per E-Mail mit CSV-Anhang"

    def bestellen(self, bestellung):
        if not self.lieferant.email_bestellung:
            raise AdapterFehler(f"Für {self.lieferant} ist keine Bestell-E-Mail hinterlegt.")
        firma = Firma.laden()
        mail = EmailMessage(
            subject=f"Bestellung {bestellung.nummer} – {firma.name}",
            body=bestell_text(bestellung),
            from_email=firma.email or settings.DEFAULT_FROM_EMAIL,
            to=[self.lieferant.email_bestellung],
            reply_to=[firma.email] if firma.email else None,
        )
        mail.attach(f"Bestellung_{bestellung.nummer}.csv", bestell_csv(bestellung).encode("utf-8"), "text/csv")
        mail.send(fail_silently=False)
        if settings.EMAIL_BACKEND.endswith("filebased.EmailBackend"):
            return (f"E-Mail an {self.lieferant.email_bestellung} NICHT verschickt (kein Mailserver eingerichtet), "
                    f"sondern in daten/mails abgelegt. Bitte selbst weiterleiten oder SMTP einrichten.")
        return f"E-Mail an {self.lieferant.email_bestellung} gesendet."


class ManuellAdapter(Adapter):
    weg = "manuell"
    beschreibung = "per Telefon, Fax oder Ausdruck"

    def bestellen(self, bestellung):
        return "Als bestellt markiert. Bestellformular drucken bzw. telefonisch durchgeben."


class WebshopAdapter(ManuellAdapter):
    weg = "webshop"
    beschreibung = "im Webshop des Lieferanten"

    def bestellen(self, bestellung):
        return "Als bestellt markiert. Bitte die Positionen im Webshop des Lieferanten bestellen."


class TecComAdapter(Adapter):
    weg = "teccom"
    beschreibung = "über TecCom"

    def bestellen(self, bestellung):
        raise NichtEingerichtet("TecCom ist noch nicht eingerichtet (Zugang bei TecAlliance anfragen).")


class ApiAdapter(Adapter):
    weg = "api"
    beschreibung = "über die Händler-API"

    def bestellen(self, bestellung):
        raise NichtEingerichtet(f"Die API von {self.lieferant} ist noch nicht angebunden.")


ADAPTER = {
    Lieferant.EMAIL: EmailAdapter,
    Lieferant.MANUELL: ManuellAdapter,
    Lieferant.WEBSHOP: WebshopAdapter,
    Lieferant.TECCOM: TecComAdapter,
    Lieferant.API: ApiAdapter,
}

WEGE = [("auto", "Wie beim Lieferanten eingestellt"), ("email", "E-Mail mit CSV"), ("manuell", "Telefon / Fax / Ausdruck")]


def adapter_fuer(lieferant, weg="auto"):
    if weg == "email":
        return EmailAdapter(lieferant)
    if weg == "manuell":
        return ManuellAdapter(lieferant)
    klasse = ADAPTER.get(lieferant.anbindung, ManuellAdapter)
    # Schnittstelle noch nicht live -> Fallback (E-Mail, sonst manuell), wie im Konzept vorgesehen
    if lieferant.anbindung in (Lieferant.TECCOM, Lieferant.API) and lieferant.status != Lieferant.LIVE:
        return EmailAdapter(lieferant) if lieferant.email_bestellung else ManuellAdapter(lieferant)
    return klasse(lieferant)
