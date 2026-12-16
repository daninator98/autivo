"""Testlauf: Tests dürfen neben der Firmen-Datenbank auch die Plattform-Datenbank „zentrale“ benutzen
(Anmeldung schlägt dort den Benutzernamen nach, die Middleware lädt die Firma). Datenbanken weiterer Firmen
landen in einem Temp-Ordner, nie in daten/mandanten."""
import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import TestCase, TransactionTestCase
from django.test.runner import DiscoverRunner


class Testlauf(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        for klasse in (TestCase, TransactionTestCase):
            if klasse.databases == {"default"}:
                klasse.databases = {"default", "zentrale"}
        self._ordner = tempfile.mkdtemp(prefix="autivo-mandanten-")
        settings.AUTIVO_MANDANTEN_DIR = Path(self._ordner)

    def teardown_test_environment(self, **kwargs):
        from plattform.testhilfe import firmen_verbindungen_schliessen

        firmen_verbindungen_schliessen()
        shutil.rmtree(self._ordner, ignore_errors=True)
        super().teardown_test_environment(**kwargs)
