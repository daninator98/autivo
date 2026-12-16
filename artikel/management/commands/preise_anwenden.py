"""Geplante Preisänderungen mit erreichtem Stichtag ausführen (täglich per Zeitplan, idempotent)."""
from artikel.preispflege import geplante_anwenden
from kern.dienste import ProtokollBefehl


class Command(ProtokollBefehl):
    dienst = "preise_anwenden"
    help = "Führt fällige geplante Preisänderungen aus."

    def handle(self, *args, **optionen):
        self.stdout.write(self.style.SUCCESS(f"{geplante_anwenden()} Preisänderung(en) angewendet."))
