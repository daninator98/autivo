"""Belege als PDF erzeugen und per E-Mail verschicken."""
from django import forms
from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import render_to_string

from kern import pdf as kern_pdf
from kern.models import Firma

from .models import Beleg, BelegVersand

E_RECHNUNG_TYPEN = (Beleg.RECHNUNG, Beleg.GUTSCHRIFT)


def dateiname(beleg, endung="pdf"):
    return f"{beleg.nummer or f'Entwurf-{beleg.pk}'}.{endung}"


def ist_e_rechnung_moeglich(beleg):
    from .erechnung import fehlende_angaben

    return beleg.typ in E_RECHNUNG_TYPEN and not fehlende_angaben(beleg)


def pdf_erzeugen(beleg, request=None, einbetten=True):
    """-> (pdf_bytes, zugferd: bool). Rechnungen/Gutschriften mit vollständigen Angaben werden ZUGFeRD-PDF/A-3
    (außer einbetten=False: XML geht dann als eigene Datei mit)."""
    from . import zugferd
    from .views import druck_kontext

    html = render_to_string("belege/druck.html", druck_kontext(beleg), request=request)
    if einbetten and ist_e_rechnung_moeglich(beleg):
        return zugferd.zugferd_pdf(beleg, html), True
    return kern_pdf.html_zu_pdf(html), False


def mail_text(beleg):
    firma = Firma.laden()
    art = {Beleg.ANGEBOT: "unser Angebot", Beleg.AUFTRAG: "unsere Auftragsbestätigung", Beleg.LIEFERSCHEIN: "unseren Lieferschein",
           Beleg.RECHNUNG: "unsere Rechnung", Beleg.GUTSCHRIFT: "unsere Gutschrift"}.get(beleg.typ, beleg.get_typ_display())
    ersetzen = {"{beleg}": f"{art} {beleg.nummer}" + (f" vom {beleg.datum:%d.%m.%Y}" if beleg.datum else ""),
                "{nummer}": beleg.nummer or "", "{kunde}": beleg.kunde.name if beleg.kunde else "", "{firma}": firma.name}
    text = firma.mail_text
    for platzhalter, wert in ersetzen.items():
        text = text.replace(platzhalter, wert)
    return text


class VersandForm(forms.Form):
    an = forms.EmailField(label="An")
    bcc = forms.EmailField(label="Blindkopie an", required=False, help_text="z. B. die eigene Adresse fürs Archiv")
    betreff = forms.CharField(label="Betreff", max_length=200)
    text = forms.CharField(label="Text", widget=forms.Textarea(attrs={"rows": 9}))
    pdf = forms.BooleanField(label="PDF anhängen", required=False)
    xrechnung = forms.BooleanField(label="XRechnung (XML) anhängen", required=False,
                                   help_text="Für Behörden/Firmen, die XRechnung verlangen. Mit PDF zusammen wird das PDF "
                                             "ohne eingebettete Daten erzeugt (keine doppelte E-Rechnung).")

    def __init__(self, *args, beleg, **kwargs):
        super().__init__(*args, **kwargs)
        self.beleg = beleg
        if not kern_pdf.verfuegbar():
            self.fields["pdf"].disabled = True
            self.fields["pdf"].help_text = "Auf diesem Rechner nicht verfügbar (PDF-Erzeugung fehlt)."
        if not ist_e_rechnung_moeglich(beleg):
            del self.fields["xrechnung"]

    def clean(self):
        daten = super().clean()
        if not daten.get("pdf") and not daten.get("xrechnung"):
            raise forms.ValidationError("Bitte mindestens einen Anhang wählen.")
        return daten


def format_des_kunden(beleg):
    """'' (ZUGFeRD-PDF), 'getrennt' (PDF + XML) oder 'xml' – nur für Rechnung/Gutschrift, sonst ''."""
    if beleg.typ not in E_RECHNUNG_TYPEN or not beleg.kunde:
        return ""
    if beleg.kunde.erechnung_format:
        return beleg.kunde.erechnung_format
    return "getrennt" if beleg.kunde.leitweg_id else ""   # Behörden verlangen XRechnung


def startwerte(beleg):
    firma = Firma.laden()
    fmt = format_des_kunden(beleg) if ist_e_rechnung_moeglich(beleg) else ""
    pdf_da = kern_pdf.verfuegbar()
    return {"an": beleg.kunde.email if beleg.kunde else "", "betreff": f"{beleg.get_typ_display()} {beleg.nummer} – {firma.name}",
            "text": mail_text(beleg), "pdf": pdf_da and fmt != "xml",
            "xrechnung": fmt in ("getrennt", "xml") or (bool(fmt == "" and beleg.kunde and beleg.kunde.leitweg_id) and not pdf_da)}


def senden(beleg, daten, benutzer=None, request=None):
    """Mail mit Anhängen verschicken und festhalten. -> (ok, meldung)"""
    from .erechnung import xrechnung

    firma = Firma.laden()
    anhaenge = []
    mail = EmailMessage(subject=daten["betreff"], body=daten["text"], from_email=firma.email or settings.DEFAULT_FROM_EMAIL,
                        to=[daten["an"]], bcc=[daten["bcc"]] if daten.get("bcc") else None,
                        reply_to=[firma.email] if firma.email else None)
    try:
        if daten.get("pdf"):
            pdf, zugferd = pdf_erzeugen(beleg, request, einbetten=not daten.get("xrechnung"))
            mail.attach(dateiname(beleg), pdf, "application/pdf")
            anhaenge.append("PDF (ZUGFeRD)" if zugferd else "PDF")
        if daten.get("xrechnung"):
            mail.attach(f"XRechnung_{beleg.nummer}.xml", xrechnung(beleg), "application/xml")
            anhaenge.append("XRechnung")
        mail.send(fail_silently=False)
    except Exception as fehler:
        BelegVersand.objects.create(beleg=beleg, benutzer=benutzer, an=daten["an"], betreff=daten["betreff"][:200],
                                    anhaenge=", ".join(anhaenge), ok=False, meldung=str(fehler)[:300])
        return False, f"Versand fehlgeschlagen: {fehler}"
    abgelegt = settings.EMAIL_BACKEND.endswith("filebased.EmailBackend")
    meldung = ("NICHT verschickt (kein Mailserver eingerichtet), sondern in daten/mails abgelegt." if abgelegt
               else f"E-Mail an {daten['an']} gesendet ({', '.join(anhaenge)}).")
    BelegVersand.objects.create(beleg=beleg, benutzer=benutzer, an=daten["an"], betreff=daten["betreff"][:200],
                                anhaenge=", ".join(anhaenge), ok=not abgelegt, meldung=meldung[:300])
    return not abgelegt, meldung
