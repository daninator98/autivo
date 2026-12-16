from django.urls import path

from . import views

app_name = "mitarbeiter"
urlpatterns = [
    path("", views.start, name="start"),
    path("stempeln/", views.stempeln, name="stempeln"),
    path("monat/", views.monat, name="monat"),
    path("paket/", views.paket, name="paket"),
    path("tagesbericht/", views.tagesbericht, name="tagesbericht"),
    path("fahrt/<int:pk>/strecke/", views.strecke, name="strecke"),
]
