from kern.dienste import ProtokollBefehl
from plattform import abo


class Command(ProtokollBefehl):
    dienst = "abos_pruefen"
    nur_firma_eins = True  # Plattform-Aufgabe: einmal für alle Firmen, Protokoll beim eigenen Betrieb
    help = "Testphasen (Erinnerung 7/1 Tag, Ablauf), Kündigungen und Abo-Verlängerungen prüfen."

    def handle(self, *args, **options):
        faellig = abo.pruefen(ausgabe=self.stdout)
        self.stdout.write(f"Erledigt. Zur Löschung fällig: {faellig}")
