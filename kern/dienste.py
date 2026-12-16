"""Hintergrunddienste: was zeitgesteuert läuft, wann es zuletzt lief und ob es geklappt hat.

Jeder Verwaltungsbefehl, der von `ProtokollBefehl` erbt, schreibt bei jedem Lauf einen `Laufprotokoll`-Eintrag –
egal ob per Cron/Aufgabenplanung oder per Knopf „Jetzt ausführen“. Die Datensicherung (Shell-Skript als root) meldet
sich über `manage.py dienst_melden backup`.
"""
import io
from datetime import timedelta

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

AUFBEWAHREN = timedelta(days=30)

DIENSTE = [
    {"schluessel": "nachrichten_senden", "titel": "Kundennachrichten senden", "zeitplan": "alle 5 Minuten",
     "intervall": timedelta(minutes=5), "manuell": True, "text": "E-Mail/WhatsApp aus der Warteschlange versenden"},
    {"schluessel": "erinnerungen", "titel": "Saison-Erinnerungen", "zeitplan": "täglich 06:00",
     "intervall": timedelta(days=1), "manuell": True, "text": "Reifenwechsel-Erinnerungen vormerken"},
    {"schluessel": "preise_anwenden", "titel": "Geplante Preise", "zeitplan": "täglich 00:05",
     "intervall": timedelta(days=1), "manuell": True, "text": "Preisänderungen mit erreichtem Stichtag ausführen"},
    {"schluessel": "sammelrechnungen", "titel": "Sammelrechnungen", "zeitplan": "täglich 05:30",
     "intervall": timedelta(days=1), "manuell": True, "text": "Entwürfe nach Kunden-Intervall anlegen"},
    {"schluessel": "arbeitszeit_pruefen", "titel": "Fahrer-Arbeitszeit prüfen", "zeitplan": "alle 15 Minuten",
     "intervall": timedelta(minutes=15), "manuell": True, "text": "Vergessene Abmeldung: Fahrer erinnern, Tag markieren"},
    {"schluessel": "abos_pruefen", "titel": "Abos & Testphasen", "zeitplan": "täglich 06:30",
     "intervall": timedelta(days=1), "manuell": True, "nur_firma_eins": True,
     "text": "Erinnerungen vor Ende der Testphase, Ablauf, Kündigungen, Abo-Rechnungen"},
    {"schluessel": "shop_domains_pruefen", "titel": "Shop-Domains prüfen", "zeitplan": "alle 15 Minuten",
     "intervall": timedelta(minutes=15), "manuell": True, "nur_firma_eins": True,
     "text": "Eigene Shop-Domains: DNS und Zertifikat prüfen, Status aktualisieren"},
    {"schluessel": "backup", "titel": "Datensicherung", "zeitplan": "täglich 03:15",
     "intervall": timedelta(days=1), "manuell": False, "text": "Datenbank + Dateien sichern (14 Tage)"},
]
STATUS_TEXT = {"ok": "läuft", "fehler": "Fehler", "ueberfaellig": "überfällig", "nie": "noch nie gelaufen"}


def finde(schluessel):
    return next((d for d in DIENSTE if d["schluessel"] == schluessel), None)


def melden(dienst, ok, meldung="", start=None, von=""):
    """Einen Lauf festhalten und alte Einträge dieses Dienstes aufräumen."""
    from .models import Laufprotokoll

    jetzt = timezone.now()
    eintrag = Laufprotokoll.objects.create(dienst=dienst, start=start or jetzt, ende=jetzt, ok=ok,
                                           meldung=(meldung or "").strip()[-4000:], ausgeloest_von=von or "")
    Laufprotokoll.objects.filter(dienst=dienst, start__lt=jetzt - AUFBEWAHREN).delete()
    return eintrag


class _Tee:
    """Schreibt Befehlsausgabe weiter und merkt sie sich fürs Protokoll."""

    def __init__(self, ziel):
        self.ziel, self.puffer = ziel, io.StringIO()

    def write(self, text):
        self.puffer.write(text)
        if self.ziel is not None:
            self.ziel.write(text)

    def flush(self):
        if self.ziel is not None and hasattr(self.ziel, "flush"):
            self.ziel.flush()

    def isatty(self):
        return False


class ProtokollBefehl(BaseCommand):
    """Basis für zeitgesteuerte Befehle: jeder Lauf landet im Laufprotokoll (Fehler werden weitergereicht)."""
    dienst = None

    def create_parser(self, prog_name, subcommand, **kwargs):
        parser = super().create_parser(prog_name, subcommand, **kwargs)
        parser.add_argument("--von", default="", help="Wer den Lauf ausgelöst hat (leer = Zeitplan).")
        parser.add_argument("--nur-diese-firma", action="store_true",
                            help="Nur für die aktive Firma (ohne: Firma 1 und danach alle weiteren Firmen).")
        return parser

    def execute(self, *args, **options):
        """Mehrere Firmen: Vom Zeitplan aus (keine Firma aktiv) läuft der Befehl nacheinander in der Datenbank jeder
        Firma – jede bekommt ihren eigenen Laufprotokoll-Eintrag. Ein Fehler bei einer Firma hält die anderen nicht auf."""
        from plattform import mandant as mandanten

        if getattr(self, "nur_firma_eins", False):
            if mandanten.aktueller() is not None:
                raise CommandError("Dieser Dienst läuft nur beim Plattform-Betreiber (Firma 1).")
            return self._einmal(*args, **options)
        if options.get("nur_diese_firma") or mandanten.aktueller() is not None:
            return self._einmal(*args, **options)
        fehler, ergebnis = None, None
        try:
            ergebnis = self._einmal(*args, **dict(options))
        except Exception as f:
            fehler = f
        for m in mandanten.weitere_firmen():
            with mandanten.aktiv(m):
                try:
                    self._einmal(*args, **dict(options))
                except Exception as f:
                    fehler = fehler or f
        if fehler is not None:
            raise fehler
        return ergebnis

    def _einmal(self, *args, **options):
        import sys

        tee = _Tee(options.get("stdout") or sys.stdout)
        options["stdout"] = tee
        start = timezone.now()
        try:
            ergebnis = super().execute(*args, **options)
        except Exception as fehler:
            melden(self.dienst, False, f"{tee.puffer.getvalue()}\n{type(fehler).__name__}: {fehler}", start, options.get("von"))
            raise
        melden(self.dienst, True, tee.puffer.getvalue(), start, options.get("von"))
        return ergebnis


def ausfuehren(schluessel, benutzer=None):
    """„Jetzt ausführen“ von der Dienste-Seite. -> (ok, meldung)"""
    d = finde(schluessel)
    if not d or not d["manuell"]:
        return False, "Dieser Dienst kann nicht von Hand gestartet werden."
    ausgabe = io.StringIO()
    try:
        call_command(schluessel, von=getattr(benutzer, "username", "") or "", stdout=ausgabe, nur_diese_firma=True)
    except Exception as fehler:  # steht auch im Laufprotokoll
        return False, f"{type(fehler).__name__}: {fehler}"
    return True, ausgabe.getvalue().strip() or "Erledigt."


def status(d, letzter, jetzt=None):
    if letzter is None:
        return "nie"
    if not letzter.ok:
        return "fehler"
    jetzt = jetzt or timezone.now()
    if jetzt - letzter.start > d["intervall"] * 1.5 + timedelta(minutes=15):
        return "ueberfaellig"
    return "ok"


def uebersicht(jetzt=None):
    from plattform.mandant import aktueller

    from .models import Laufprotokoll

    jetzt = jetzt or timezone.now()
    zeilen = []
    for d in DIENSTE:
        if d.get("nur_firma_eins") and aktueller() is not None:
            continue
        laeufe = Laufprotokoll.objects.filter(dienst=d["schluessel"])
        letzter = laeufe.first()
        st = status(d, letzter, jetzt)
        zeilen.append({**d, "letzter": letzter, "letzter_ok": laeufe.filter(ok=True).first(), "status": st,
                       "status_text": STATUS_TEXT[st],
                       "fehler_24h": laeufe.filter(ok=False, start__gte=jetzt - timedelta(days=1)).count()})
    return zeilen


def probleme():
    """Dienste mit Fehler oder überfällig – für den Hinweis auf der Startseite (noch nie gelaufen zählt nicht)."""
    return [z for z in uebersicht() if z["status"] in ("fehler", "ueberfaellig")]
