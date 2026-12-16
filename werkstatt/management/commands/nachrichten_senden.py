"""Wartende Kundennachrichten versenden (alle paar Minuten per Cron/Aufgabenplanung)."""
from kern.dienste import ProtokollBefehl
from werkstatt import nachrichten


class Command(ProtokollBefehl):
    dienst = "nachrichten_senden"
    help = "Versendet fällige Kundennachrichten (E-Mail/WhatsApp) aus der Warteschlange."

    def handle(self, *args, **opt):
        gesendet, uebersprungen, fehler = nachrichten.faellige_senden()
        if gesendet or uebersprungen or fehler:
            self.stdout.write(f"Gesendet: {gesendet}, übersprungen: {uebersprungen}, Fehler/später erneut: {fehler}")
