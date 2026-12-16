from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("kunden", "0009_e5d_touren")]
    operations = [
        migrations.AddField("kunde", "erechnung_format", models.CharField(
            "E-Rechnung als", max_length=10, blank=True, choices=[
                ("", "PDF mit eingebetteter E-Rechnung (ZUGFeRD)"),
                ("getrennt", "PDF und XRechnung (XML) als getrennte Dateien"),
                ("xml", "nur XRechnung (XML, ohne PDF)")],
            help_text="Welche Dateien der Kunde beim Versand von Rechnungen und Gutschriften bekommt.")),
        migrations.AddField("kunde", "kostenstelle", models.CharField(
            "Kostenstelle beim Kunden", max_length=60, blank=True,
            help_text="Steht in der E-Rechnung (Buchungsreferenz des Käufers), wenn der Kunde sie verlangt.")),
        migrations.AddField("kunde", "erechnung_kaeufer_id", models.CharField(
            "Abweichende Kundennummer (E-Rechnung)", max_length=60, blank=True,
            help_text="Nur wenn der Kunde seine eigene Nummer im Feld „Käuferkennung“ verlangt. Achtung: weicht dann von "
                      "unserer Kundennummer ab – vorher mit dem Steuerberater klären.")),
    ]
