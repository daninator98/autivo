from django.urls import path

from . import views

app_name = "artikel"
urlpatterns = [
    path("", views.liste, name="liste"),
    path("neu/", views.bearbeiten, name="neu"),
    path("import/", views.import_csv, name="import"),
    path("margenschutz/", views.margenschutz, name="margenschutz"),
    path("aktionen/", views.aktionen, name="aktionen"),
    path("kalkulation/", views.kalkulation, name="kalkulation"),
    path("bestandsplanung/", views.bestandsplanung, name="bestandsplanung"),
    path("marken/", views.marken, name="marken"),
    path("etiketten/", views.etiketten, name="etiketten"),
    path("<int:pk>/preis/", views.preis_setzen, name="preis_setzen"),
    path("<int:pk>/marktpreise/", views.marktpreise, name="marktpreise"),
    path("preis/<int:pk>/loeschen/", views.preis_geplant_loeschen, name="preis_geplant_loeschen"),
    path("<int:pk>/aktion/", views.aktion_neu, name="aktion_neu"),
    path("aktion/<int:pk>/loeschen/", views.aktion_loeschen, name="aktion_loeschen"),
    path("<int:pk>/vergleichsnummer/", views.vergleichsnummer, name="vergleichsnummer"),
    path("<int:pk>/bestandteil/", views.bestandteil, name="bestandteil"),
    path("<int:pk>/bezug/", views.bezug, name="bezug"),
    path("<int:pk>/verkaufstext/", views.verkaufstext, name="verkaufstext"),
    path("vorlage.csv", views.vorlage, name="vorlage"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/bearbeiten/", views.bearbeiten, name="bearbeiten"),
]
