from django.urls import path

from . import views, views_fahrer, views_fahrten

app_name = "touren"
urlpatterns = [
    path("", views.planung, name="planung"),
    path("touren/", views.touren, name="touren"),
    path("tour/neu/", views.tour, name="tour_neu"),
    path("tour/<int:pk>/", views.tour, name="tour"),
    path("fahrt/neu/", views.fahrt_neu, name="fahrt_neu"),
    path("fahrt/<int:pk>/", views.fahrt, name="fahrt"),
    path("fahrt/<int:pk>/pickliste/", views.pickliste, name="pickliste"),
    path("fahrt/<int:pk>/scannen/", views.scannen, name="scannen"),
    path("kunden.json", views.kunde_suche, name="kunde_suche"),
    path("stopp/<int:pk>/<str:art>/", views.stopp_datei, name="stopp_datei"),
    # Fahrer-App
    path("fahrer/anmelden/", views_fahrer.anmelden, name="fahrer_anmelden"),
    path("fahrer/pin/", views_fahrer.pin_aendern, name="fahrer_pin"),
    path("fahrer/", views_fahrer.start, name="fahrer"),
    path("fahrer/zeit/", views_fahrer.zeit, name="fahrer_zeit"),
    path("fahrer/feierabend/", views_fahrer.feierabend, name="fahrer_feierabend"),
    path("fahrer/zeiten/", views_fahrer.meine_zeiten, name="fahrer_zeiten"),
    path("fahrer/fahrt/<int:pk>/", views_fahrer.fahrt, name="fahrer_fahrt"),
    path("fahrer/stopp/<int:pk>/", views_fahrer.stopp, name="fahrer_stopp"),
    path("fahrer/fahrt/<int:pk>/navi/", views_fahrer.navi, name="fahrer_navi"),
    path("fahrer/fahrt/<int:pk>/scannen/", views_fahrer.scannen, name="fahrer_scannen"),
    path("fahrer/leergut/", views_fahrer.leergut, name="fahrer_leergut"),
    path("fahrer/fahrt/<int:pk>/navi/route/", views_fahrer.navi_route, name="fahrer_navi_route"),
    path("fahrer/fahrt/<int:pk>/spur/", views_fahrer.spur, name="fahrer_spur"),
    # Fahrer & Fahrten (Auswertung)
    path("fahrten/", views_fahrten.uebersicht, name="fahrten"),
    path("fahrten/stundenzettel/<int:pk>/", views_fahrten.stundenzettel, name="fahrten_stundenzettel"),
    path("fahrten/fahrtenbuch/<int:pk>/", views_fahrten.fahrtenbuch, name="fahrten_fahrtenbuch"),
    path("fahrten/arbeitstag/<int:pk>/", views_fahrten.arbeitstag, name="fahrten_arbeitstag"),
    path("fahrten/nachtragen/", views_fahrten.nachtragen, name="fahrten_nachtragen"),
    path("fahrten/monat/", views_fahrten.monat, name="fahrten_monat"),
    path("fahrten/stammdaten/", views_fahrten.stammdaten, name="fahrer_stammdaten"),
    path("fahrten/fahrer/neu/", views_fahrten.fahrer_bearbeiten, name="fahrer_neu"),
    path("fahrten/fahrer/<int:pk>/", views_fahrten.fahrer_bearbeiten, name="fahrer_bearbeiten"),
    path("fahrten/fahrzeug/neu/", views_fahrten.fahrzeug_bearbeiten, name="fahrzeug_neu"),
    path("fahrten/fahrzeug/<int:pk>/", views_fahrten.fahrzeug_bearbeiten, name="fahrzeug_bearbeiten"),
    path("fahrten/einstellungen/", views_fahrten.einstellungen, name="fahrten_einstellungen"),
]
