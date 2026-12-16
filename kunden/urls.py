from django.urls import path

from portal import intern as portal_intern

from . import views

app_name = "kunden"
urlpatterns = [
    path("", views.liste, name="liste"),
    path("neu/", views.bearbeiten, name="neu"),
    path("anrufer/", views.anrufer, name="anrufer"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/bearbeiten/", views.bearbeiten, name="bearbeiten"),
    path("<int:kunde_pk>/fahrzeuge.json", views.fahrzeuge_json, name="fahrzeuge_json"),
    path("gruppen/", views.gruppen, name="gruppen"),
    path("gruppen/neu/", views.gruppe, name="gruppe_neu"),
    path("gruppen/<int:pk>/", views.gruppe, name="gruppe"),
    path("<int:pk>/konditionen/", views.konditionen, name="konditionen"),
    path("<int:kunde_pk>/adresse/neu/", views.adresse, name="adresse_neu"),
    path("<int:kunde_pk>/adresse/<int:pk>/", views.adresse, name="adresse"),
    path("<int:kunde_pk>/adresse/<int:pk>/loeschen/", views.adresse_loeschen, name="adresse_loeschen"),
    path("<int:kunde_pk>/fahrzeug/neu/", views.fahrzeug, name="fahrzeug_neu"),
    path("<int:kunde_pk>/fahrzeug/<int:pk>/", views.fahrzeug, name="fahrzeug"),
    path("<int:kunde_pk>/fahrzeugschein/", views.fahrzeugschein, name="fahrzeugschein"),
    path("<int:kunde_pk>/portal/", portal_intern.zugang, name="portalzugang"),
]
