from django.urls import path

from . import views

app_name = "kisten"
urlpatterns = [
    path("", views.uebersicht, name="uebersicht"),
    path("etiketten/", views.etiketten, name="etiketten"),
    path("packen/", views.packen, name="packen"),
    path("zuordnen/", views.zuordnen, name="zuordnen"),
    path("leergut/", views.leergut, name="leergut"),
    path("<int:pk>/", views.kiste, name="kiste"),
    path("<int:pk>/loesen/", views.loesen, name="loesen"),
]
