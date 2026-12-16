from django.urls import path

from . import views

app_name = "kasse"
urlpatterns = [
    path("", views.kasse, name="kasse"),
    path("waehlen/", views.kasse_waehlen, name="waehlen"),
    path("scannen/", views.scannen, name="scannen"),
    path("position/<int:pk>/", views.position_menge, name="position"),
    path("bezahlen/", views.bezahlen, name="bezahlen"),
    path("abbrechen/", views.abbrechen, name="abbrechen"),
    path("bon/<int:pk>/", views.bon, name="bon"),
    path("bons/", views.bons, name="bons"),
    path("gutschein/einloesen/", views.gutschein_einloesen, name="gutschein_einloesen"),
    path("gutschein/verkaufen/", views.gutschein_verkaufen, name="gutschein_verkaufen"),
    path("gutscheine/", views.gutscheine_liste, name="gutscheine"),
    path("gutscheine/<int:pk>/", views.gutschein, name="gutschein"),
    path("gutscheine/<int:pk>/druck/", views.gutschein_druck, name="gutschein_druck"),
    path("storno/<int:pk>/", views.storno, name="storno"),
    path("geld/", views.geld, name="geld"),
    path("buch/", views.kassenbuch, name="kassenbuch"),
    path("abschluss/", views.abschluss, name="abschluss"),
    path("abschluss/<int:pk>/", views.zbon, name="zbon"),
    path("abschluss/<int:pk>/dsfinvk.zip", views.export, name="export"),
    path("export/", views.export_zeitraum, name="export_zeitraum"),
    path("einstellungen/", views.einstellungen, name="neu"),
    path("einstellungen/<int:pk>/", views.einstellungen, name="einstellungen"),
    path("elster/", views.elster, name="elster"),
]
