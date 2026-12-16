from django.urls import path

from . import views

app_name = "portal"
urlpatterns = [
    path("", views.start, name="start"),
    path("teile/", views.artikel, name="artikel"),
    path("warenkorb/", views.warenkorb, name="warenkorb"),
    path("belege/", views.belege, name="belege"),
    path("belege/<int:pk>/", views.beleg, name="beleg"),
    path("belege/<int:pk>/druck/", views.beleg_druck, name="druck"),
    path("belege/<int:pk>/xrechnung.xml", views.beleg_xrechnung, name="xrechnung"),
    path("belege/<int:pk>/nachbestellen/", views.nachbestellen, name="nachbestellen"),
    path("passwort/", views.PasswortAendern.as_view(), name="passwort"),
]
