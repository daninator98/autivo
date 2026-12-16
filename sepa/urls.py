from django.urls import path

from . import views

app_name = "sepa"
urlpatterns = [
    path("", views.liste, name="liste"),
    path("lauf/<int:pk>/", views.lauf, name="lauf"),
    path("lauf/<int:pk>/bankdatei.xml", views.bankdatei, name="bankdatei"),
    path("kunde/<int:kunde_pk>/mandat/", views.mandat, name="mandat"),
    path("kunde/<int:kunde_pk>/mandat-drucken/", views.mandat_druck, name="mandat_druck"),
    path("mandat/<int:pk>/widerrufen/", views.widerrufen, name="widerrufen"),
    path("ueberweisungen/", views.ueberweisungen, name="ueberweisungen"),
    path("ueberweisungen/<int:pk>/", views.ueberweisungslauf, name="ueberweisungslauf"),
    path("ueberweisungen/<int:pk>/datei.xml", views.ueberweisungsdatei, name="ueberweisungsdatei"),
]
