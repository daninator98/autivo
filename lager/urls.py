from django.urls import path

from . import views

app_name = "lager"
urlpatterns = [
    path("", views.journal, name="journal"),
    path("buchung/", views.buchung, name="buchung"),
    path("inventur/", views.inventur_view, name="inventur"),
    path("mindestbestand/", views.mindestbestand, name="mindestbestand"),
    path("plaetze/", views.plaetze, name="plaetze"),
]
