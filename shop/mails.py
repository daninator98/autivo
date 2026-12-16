"""E-Mails des Shops – Absender und Name der Firma, nur Text (kein Tracking)."""
from django.conf import settings
from django.core.mail import EmailMessage

from kern.models import Firma

from .models import Shopeinstellung


def _senden(an, betreff, text, antwort_an=None):
    firma = Firma.laden()
    if not an:
        return
    try:
        EmailMessage(subject=betreff, body=text, from_email=firma.email or settings.DEFAULT_FROM_EMAIL, to=[an],
                     reply_to=[antwort_an or firma.email] if (antwort_an or firma.email) else None).send(fail_silently=False)
    except Exception:  # noqa: BLE001 – Mail-Ausfall darf die Bestellung nicht verhindern (steht im Büro sichtbar)
        pass


def _shopname():
    e = Shopeinstellung.laden()
    return e.titel or Firma.laden().name


def _fuss():
    f = Firma.laden()
    return "\n\nViele Grüße\n" + "\n".join(t for t in (f.name, f.strasse, f"{f.plz} {f.ort}".strip(), f.telefon, f.email) if t)


def bestaetigung(b):
    zeilen = [f"Guten Tag {b.name},", "", f"vielen Dank für Ihre Bestellung {b.nummer} bei {_shopname()}.", ""]
    for p in b.beleg.positionen.filter(ist_pfand=False).order_by("pos"):
        zeilen.append(f"  {p.menge:g} × {p.bezeichnung} ({p.artikelnummer})")
    zeilen += ["", f"Gesamt: {b.summe_brutto:.2f} € (inkl. MwSt.{', Versand' if b.versandkosten else ''})"]
    if b.gutschein_betrag:
        zeilen.append(f"Gutschein {b.gutschein_code}: − {b.gutschein_betrag:.2f} €, zu zahlen: {b.zu_zahlen:.2f} €")
    zeilen.append(f"Lieferung: {b.get_lieferart_display()} · Zahlung: {b.get_zahlart_display()}")
    if b.zahlart == "vorkasse":
        f = Firma.laden()
        zeilen += ["", "Bitte überweisen Sie den Betrag auf:", f"{f.name}", f"IBAN {f.iban}" if getattr(f, "iban", "") else "",
                   f"Verwendungszweck: {b.nummer}"]
    zeilen += ["", "Wir melden uns, sobald die Ware versendet wird bzw. abholbereit ist."]
    _senden(b.email, f"Bestellbestätigung {b.nummer} – {_shopname()}", "\n".join(z for z in zeilen if z is not None) + _fuss())


def an_firma(b):
    e = Shopeinstellung.laden()
    an = e.email_bestellung or Firma.laden().email
    _senden(an, f"Neue Shop-Bestellung {b.nummer}", f"{b.name} ({b.email}) hat bestellt: {b.summe_brutto:.2f} €, "
            f"{b.get_lieferart_display()}, {b.get_zahlart_display()}.\nAuftrag in Autivo: {b.beleg}", antwort_an=b.email)


def status(b, sendung=None):
    if b.status == b.VERSENDET:
        text = f"Ihre Bestellung {b.nummer} wurde versendet."
        if sendung is not None:
            text += f"\nSendungsnummer: {sendung.nummer} ({sendung.get_dienst_display()})"
            if sendung.link:
                text += f"\nSendungsverfolgung: {sendung.link}"
    elif b.status == b.ABHOLBEREIT:
        e = Shopeinstellung.laden()
        text = f"Ihre Bestellung {b.nummer} liegt zur Abholung bereit." + (f"\n\nÖffnungszeiten:\n{e.oeffnungszeiten}" if e.oeffnungszeiten else "")
    else:
        return
    _senden(b.email, f"{b.get_status_display().capitalize()}: Bestellung {b.nummer}", f"Guten Tag {b.name},\n\n{text}" + _fuss())


def anfrage_eingang(a):
    e = Shopeinstellung.laden()
    _senden(e.email_bestellung or Firma.laden().email, f"Shop: {a.get_art_display()} {a.bestellnummer}",
            f"{a.name} ({a.email}):\n\n{a.text}", antwort_an=a.email)
    _senden(a.email, f"Eingang Ihrer {a.get_art_display()}", f"Guten Tag {a.name},\n\nwir haben Ihre {a.get_art_display()} "
            f"{('zur Bestellung ' + a.bestellnummer) if a.bestellnummer else ''} erhalten und melden uns." + _fuss())
