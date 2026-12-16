"""Abo-Vorgänge einer Firma: Add-on buchen/kündigen, Abo kündigen, Gutschein, Support-Freigabe, Erinnerungen.
Jede Änderung landet im Plattform-Protokoll (`Ereignis`)."""
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from . import zahlung
from .models import AUFBEWAHRUNG_TAGE, Buchung, Ereignis, Gutschein, Mandant, Modul


class AboFehler(Exception):
    pass


def addon_buchen(m, modul, menge=1, wer=""):
    """Add-on sofort freischalten. Früher gekündigte Buchung wird wieder aufgenommen (Daten sind ja noch da)."""
    from .bereitstellung import pruefe_voraussetzung

    if modul.kategorie != Modul.ADDON or not modul.aktiv:
        raise AboFehler("Dieses Modul kann nicht dazugebucht werden.")
    if not pruefe_voraussetzung(m, modul):
        raise AboFehler(f"„{modul.name}“ setzt ein anderes Grundpaket voraus.")
    if m.status in (Mandant.GESPERRT,):
        raise AboFehler("Der Zugang ist gesperrt.")
    heute = timezone.localdate()
    menge = max(1, int(menge or 1)) if modul.mengenbasiert else 1
    b = m.buchungen.filter(modul=modul).order_by("-seit").first()
    if b is not None and not modul.mengenbasiert:
        if b.bis is None:
            raise AboFehler(f"„{modul.name}“ ist bereits gebucht.")
        b.bis = None
        b.seit = min(b.seit, heute)
        b.save()
    elif b is not None and b.bis is None:
        b.menge += menge
        b.save()
    else:
        b = Buchung.objects.create(mandant=m, modul=modul, menge=menge, seit=heute)
    if m.status == Mandant.AKTIV:
        zahlung.anbieter().addon_gebucht(m, b)
    Ereignis.objects.create(mandant=m, wer=wer, art="addon_gebucht", text=f"{modul.name} × {menge}")
    m._bausteine = None
    return b


def addon_kuendigen(m, buchung, wer=""):
    """In der Testphase sofort, sonst zum Ende des bezahlten Zeitraums. Danach: Daten nur lesbar."""
    heute = timezone.localdate()
    if m.status == Mandant.AKTIV and m.periode_bis and m.periode_bis >= heute:
        buchung.bis = m.periode_bis
    else:
        buchung.bis = heute - timedelta(days=1)
    buchung.save(update_fields=["bis"])
    if m.status == Mandant.AKTIV:
        zahlung.anbieter().addon_gekuendigt(m, buchung)
    Ereignis.objects.create(mandant=m, wer=wer, art="addon_gekuendigt",
                            text=f"{buchung.modul.name} zum {buchung.bis:%d.%m.%Y}")
    m._bausteine = None
    return buchung.bis


def kuendigen(m, wer=""):
    """Abo kündigen: zum Ende des Zeitraums (Testphase: Ende der Testphase). Danach nur lesen, 60 Tage Aufbewahrung."""
    heute = timezone.localdate()
    if m.status == Mandant.TEST:
        zum = min(m.test_bis or heute, heute)
    else:
        zum = m.periode_bis or heute
    zahlung.anbieter().kuendigen(m)
    m.status = Mandant.GEKUENDIGT
    m.gekuendigt_zum = zum
    m.save(update_fields=["status", "gekuendigt_zum"])
    Ereignis.objects.create(mandant=m, wer=wer, art="gekuendigt", text=f"zum {zum:%d.%m.%Y}")
    return zum


def kuendigung_zuruecknehmen(m, wer=""):
    if m.status != Mandant.GEKUENDIGT or (m.gekuendigt_zum and m.gekuendigt_zum < timezone.localdate()):
        raise AboFehler("Die Kündigung kann nicht mehr zurückgenommen werden – bitte neu buchen.")
    m.status, m.gekuendigt_zum = (Mandant.AKTIV if m.anbieter_abo else Mandant.TEST), None
    m.save(update_fields=["status", "gekuendigt_zum"])
    Ereignis.objects.create(mandant=m, wer=wer, art="kuendigung_zurueck")


def gutschein_einloesen(m, code, wer=""):
    g = Gutschein.objects.filter(code__iexact=(code or "").strip()).first()
    if g is None or not g.gueltig():
        raise AboFehler("Dieser Gutscheincode ist nicht gültig.")
    if m.gutschein_id == g.pk:
        raise AboFehler("Dieser Gutschein ist bereits eingelöst.")
    m.gutschein, m.rabatt_prozent = g, max(m.rabatt_prozent, g.rabatt_prozent)
    m.save(update_fields=["gutschein", "rabatt_prozent"])
    Gutschein.objects.filter(pk=g.pk).update(eingeloest=g.eingeloest + 1)
    Ereignis.objects.create(mandant=m, wer=wer, art="gutschein", text=f"{g.code}: {g.rabatt_prozent} %")
    return g


def support_erlauben(m, tage, wer=""):
    m.support_erlaubt_bis = timezone.now() + timedelta(days=tage) if tage else None
    m.save(update_fields=["support_erlaubt_bis"])
    Ereignis.objects.create(mandant=m, wer=wer, art="support_freigabe",
                            text=f"Support-Zugang {'erlaubt für ' + str(tage) + ' Tag(e)' if tage else 'entzogen'}")


def mail(m, betreff, text):
    if not m.email:
        return False
    try:
        send_mail(f"Autivo: {betreff}", text, settings.DEFAULT_FROM_EMAIL, [m.email], fail_silently=False)
    except Exception as f:  # Mailserver weg – im Protokoll sichtbar, Ablauf geht weiter
        Ereignis.objects.create(mandant=m, wer="System", art="mail_fehler", text=f"{betreff}: {f}")
        return False
    return True


def pruefen(heute=None, ausgabe=None):
    """Täglicher Lauf (Befehl abos_pruefen): Erinnerungen, Ablauf der Testphase, Kündigungen, Verlängerungen."""
    heute = heute or timezone.localdate()
    log = ausgabe.write if ausgabe else (lambda s: None)
    app = settings.AUTIVO_APP_URL or ""
    for m in Mandant.objects.filter(eigenbetrieb=False, status=Mandant.TEST, test_bis__isnull=False):
        rest = (m.test_bis - heute).days
        if rest < 0:
            m.status, m.abgelaufen_seit = Mandant.ABGELAUFEN, m.test_bis + timedelta(days=1)
            m.save(update_fields=["status", "abgelaufen_seit"])
            Ereignis.objects.create(mandant=m, wer="System", art="test_abgelaufen")
            mail(m, "Ihre Testphase ist beendet", f"Ihre 30-tägige Testphase von Autivo ist beendet. Ihre Daten bleiben "
                 f"{AUFBEWAHRUNG_TAGE} Tage lesbar erhalten. Jetzt buchen: {app}/einstellungen/abo/")
            log(f"Firma {m.nr}: Testphase abgelaufen\n")
        elif rest <= 1 and not m.erinnert_1:
            mail(m, "Ihre Testphase endet morgen", f"Ihre Testphase endet am {m.test_bis:%d.%m.%Y}. Damit Sie ohne "
                 f"Unterbrechung weiterarbeiten, hinterlegen Sie bitte Ihre Zahlungsdaten: {app}/einstellungen/abo/")
            m.erinnert_1 = m.erinnert_7 = True
            m.save(update_fields=["erinnert_1", "erinnert_7"])
            log(f"Firma {m.nr}: Erinnerung 1 Tag\n")
        elif rest <= 7 and not m.erinnert_7:
            mail(m, "Ihre Testphase endet in 7 Tagen", f"Ihre Testphase endet am {m.test_bis:%d.%m.%Y}. Hinterlegen Sie "
                 f"Ihre Zahlungsdaten, um Autivo weiter zu nutzen: {app}/einstellungen/abo/")
            m.erinnert_7 = True
            m.save(update_fields=["erinnert_7"])
            log(f"Firma {m.nr}: Erinnerung 7 Tage\n")
    for m in Mandant.objects.filter(status=Mandant.GEKUENDIGT, gekuendigt_zum__lt=heute):
        m.status, m.abgelaufen_seit = Mandant.ABGELAUFEN, m.gekuendigt_zum + timedelta(days=1)
        m.save(update_fields=["status", "abgelaufen_seit"])
        Ereignis.objects.create(mandant=m, wer="System", art="abo_beendet")
        log(f"Firma {m.nr}: Abo beendet (nur lesen)\n")
    anbieter = zahlung.anbieter()
    if not getattr(anbieter, "verlaengert_selbst", False):
        for m in Mandant.objects.filter(eigenbetrieb=False, status=Mandant.AKTIV, periode_bis__lt=heute):
            while m.periode_bis < heute:
                r = anbieter.verlaengern(m)
                log(f"Firma {m.nr}: Rechnung {r.nummer} über {r.brutto} €\n")
    faellig = Mandant.objects.filter(status=Mandant.ABGELAUFEN, abgelaufen_seit__lt=heute - timedelta(days=AUFBEWAHRUNG_TAGE))
    for m in faellig:
        log(f"Firma {m.nr}: Aufbewahrungsfrist abgelaufen – Löschung im Betreiber-Bereich bestätigen\n")
    return faellig.count()
