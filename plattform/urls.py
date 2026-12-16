from django.urls import path

from . import views_abo, views_registrierung, views_zweifaktor

app_name = "plattform"

urlpatterns = [
    path("einstellungen/abo/", views_abo.abo, name="abo"),
    path("einstellungen/abo/buchen/<slug:schluessel>/", views_abo.addon_buchen, name="addon_buchen"),
    path("einstellungen/abo/kuendigen/<int:pk>/", views_abo.addon_kuendigen, name="addon_kuendigen"),
    path("einstellungen/abo/intervall/", views_abo.intervall, name="intervall"),
    path("einstellungen/abo/gutschein/", views_abo.gutschein, name="gutschein"),
    path("einstellungen/abo/zahlung/", views_abo.zahlung_starten, name="zahlung"),
    path("einstellungen/abo/zahlung/test/", views_abo.zahlung_simulation, name="zahlung_simulation"),
    path("einstellungen/abo/kuendigen/", views_abo.kuendigen, name="kuendigen"),
    path("einstellungen/abo/kuendigung-zuruecknehmen/", views_abo.kuendigung_zurueck, name="kuendigung_zurueck"),
    path("einstellungen/abo/support/", views_abo.support, name="support"),
    path("einstellungen/abo/rechnung/<int:pk>/", views_abo.rechnung, name="rechnung"),
    path("einstellungen/abo/export/", views_abo.export, name="export"),
    path("zahlung/stripe/webhook/", views_abo.stripe_webhook, name="stripe_webhook"),
    path("registrieren/", views_registrierung.registrieren, name="registrieren"),
    path("registrieren/bestaetigen/<str:token>/", views_registrierung.bestaetigen, name="bestaetigen"),
    path("einrichtung/", views_registrierung.einrichtung, name="einrichtung"),
    path("zweifaktor/", views_zweifaktor.code_eingeben, name="zweifaktor"),
    path("zweifaktor/einrichten/", views_zweifaktor.einrichten, name="zweifaktor_einrichten"),
    path("status/", views_abo.status, name="status"),
]
