"""Fahrer, die vergessen haben sich abzumelden: erinnern und den Tag zur Prüfung markieren (alle 15 Minuten)."""
from kern.dienste import ProtokollBefehl
from touren.navigation import spur_aufraeumen
from touren.zeiten import vergessene_pruefen


class Command(ProtokollBefehl):
    dienst = "arbeitszeit_pruefen"
    help = "Markiert Arbeitstage, die länger als eingestellt laufen, und erinnert die Fahrer."

    def handle(self, *args, **optionen):
        self.stdout.write(self.style.SUCCESS(f"{vergessene_pruefen()} Arbeitstag(e) zur Prüfung markiert."))
        geloescht = spur_aufraeumen()
        if geloescht:
            self.stdout.write(f"{geloescht} alte GPS-Punkte gelöscht.")
