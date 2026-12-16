from django.urls import path

from . import views_nachrichten as nachrichten
from . import views_reifen as reifen
from . import views_termine as termine
from . import views_werkstatt as werkstatt

app_name = "werkstatt"
urlpatterns = [
    path("", werkstatt.tafel, name="tafel"),
    path("auftrag/neu/", werkstatt.auftrag_neu, name="auftrag_neu"),
    path("auftrag/<int:pk>/", werkstatt.auftrag, name="auftrag"),
    path("reifen/", reifen.liste, name="reifen"),
    path("reifen/einlagern/", reifen.kunde_waehlen, name="reifen_kunde"),
    path("reifen/einlagern/<int:kunde_pk>/", reifen.neu, name="reifen_neu"),
    path("reifen/lagerplaetze/", reifen.lagerplaetze, name="reifen_plaetze"),
    path("reifen/<int:pk>/", reifen.detail, name="reifen_detail"),
    path("reifen/<int:pk>/bearbeiten/", reifen.bearbeiten, name="reifen_bearbeiten"),
    path("reifen/<int:pk>/aktion/", reifen.aktion, name="reifen_aktion"),
    path("reifen/<int:pk>/etikett/", reifen.etikett, name="reifen_etikett"),
    path("reifen/foto/<int:pk>/", reifen.foto, name="reifen_foto"),
    path("reifen/foto/<int:pk>/loeschen/", reifen.foto_loeschen, name="reifen_foto_loeschen"),
    path("termine/", termine.kalender, name="termine"),
    path("termine/neu/", termine.neu, name="termin_neu"),
    path("termine/einstellungen/", termine.einstellungen, name="termine_einstellungen"),
    path("termine/leistung/neu/", termine.leistung, name="leistung_neu"),
    path("termine/leistung/<int:pk>/", termine.leistung, name="leistung"),
    path("termine/<int:pk>/", termine.detail, name="termin"),
    path("aufgabe/<int:pk>/erledigt/", termine.aufgabe_erledigt, name="aufgabe_erledigt"),
    path("nachrichten/", nachrichten.uebersicht, name="nachrichten"),
    path("nachrichten/senden/", nachrichten.jetzt_senden, name="nachrichten_senden"),
    path("nachrichten/<int:pk>/", nachrichten.detail, name="nachricht"),
    path("nachrichten/<int:pk>/erneut/", nachrichten.erneut, name="nachricht_erneut"),
    path("nachrichten/vorlage/<int:pk>/", nachrichten.vorlage, name="nachricht_vorlage"),
    path("nachrichten/kunde/<int:pk>/", nachrichten.kunde_kontakt, name="kunde_kontakt"),
]
