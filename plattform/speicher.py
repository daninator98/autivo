"""Dateiablage je Firma: Firma 1 wie bisher (daten/dateien), andere Firmen unter daten/dateien/mandanten/m<Nr>/."""
from django.core.files.storage import FileSystemStorage

from .mandant import medien_ordner


class MandantenSpeicher(FileSystemStorage):
    @property
    def base_location(self):
        return str(medien_ordner())

    @property
    def location(self):
        return str(medien_ordner().resolve())
