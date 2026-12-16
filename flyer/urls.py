from django.urls import path

from . import views

app_name = "flyer"
urlpatterns = [
    path("", views.liste, name="liste"),
    path("<int:pk>/", views.bearbeiten, name="bearbeiten"),
    path("<int:pk>/druck/", views.druck, name="druck"),
    path("<int:pk>/loeschen/", views.loeschen, name="loeschen"),
]
