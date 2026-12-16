from django.urls import path

from . import views

app_name = "shop"
urlpatterns = [
    path("", views.start, name="start"),
    path("allgemein/", views.allgemein, name="allgemein"),
    path("recht/", views.recht, name="recht"),
    path("zahlung/", views.zahlung_seite, name="zahlung"),
    path("domain/", views.domain, name="domain"),
    path("vorschau/", views.vorschau, name="vorschau"),
    path("bestellungen/", views.bestellungen, name="bestellungen"),
    path("bestellungen/<int:pk>/status/", views.bestellung_status, name="bestellung_status"),
    path("anfragen/", views.anfragen, name="anfragen"),
]
