from django.urls import path

from . import views

app_name = "auswertung"

urlpatterns = [
    path("", views.start, name="start"),
    path("lagerwert/", views.lagerwert, name="lagerwert"),
    path("lageranalyse/", views.lageranalyse, name="lageranalyse"),
    path("zaehlliste/", views.zaehlliste, name="zaehlliste"),
    path("verdichtung/", views.verdichtung_view, name="verdichtung"),
    path("jahresvergleich/", views.jahresvergleich, name="jahresvergleich"),
    path("nein-verkaeufe.csv", views.nein_verkauf_csv, name="nein_verkauf_csv"),
    path("konditionen/", views.konditionen, name="konditionen"),
    path("provision/", views.provision, name="provision"),
    path("vertreter/neu/", views.vertreter, name="vertreter_neu"),
    path("vertreter/<int:pk>/", views.vertreter, name="vertreter"),
    path("bonus/", views.bonus, name="bonus"),
    path("kundenliste/", views.kundenliste, name="kundenliste"),
    path("preisliste/", views.preisliste, name="preisliste"),
]
