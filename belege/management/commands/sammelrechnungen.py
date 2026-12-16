"""Sammelrechnungen nach Kunden-Intervall als Entwürfe anlegen (täglich per Zeitplan aufrufen, idempotent).

    manage.py sammelrechnungen

Abschließen bleibt Handarbeit im Büro – die Entwürfe erscheinen in der Vorgangsleiste.
"""
from belege.logik import sammelrechnungen_faellig
from kern.dienste import ProtokollBefehl


class Command(ProtokollBefehl):
    dienst = "sammelrechnungen"
    help = "Legt fällige Sammelrechnungen (Woche/Monat laut Kundenstamm) als Rechnungsentwürfe an."

    def handle(self, *args, **optionen):
        erstellt = sammelrechnungen_faellig()
        for re in erstellt:
            self.stdout.write(f"Entwurf {re.pk} für {re.kunde}: {re.positionen.count()} Positionen")
        self.stdout.write(self.style.SUCCESS(f"{len(erstellt)} Sammelrechnung(en) angelegt."))
