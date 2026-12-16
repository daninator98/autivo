"""Tägliche Erinnerungen vormerken (Saison-Reifenwechsel). Versand danach über nachrichten_senden."""
from kern.dienste import ProtokollBefehl
from werkstatt import erinnerungen


class Command(ProtokollBefehl):
    dienst = "erinnerungen"
    help = "Merkt Saison-Erinnerungen für eingelagerte Reifen vor (einmal je Satz und Jahr)."

    def handle(self, *args, **opt):
        n = erinnerungen.saison_erinnern()
        self.stdout.write(f"Neu vorgemerkt: {n}")
