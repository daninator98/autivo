"""URLs eines Firmen-Shops (eigene Domain oder Vorschau). Wird von MandantMiddleware für Shop-Hosts gesetzt."""
from django.urls import include, path

from . import views_laden as v

muster = [
    path("", v.start, name="start"),
    path("suche/", v.suche, name="suche"),
    path("kategorie/<slug:slug>/", v.kategorie, name="kategorie"),
    path("artikel/<int:pk>-<slug:slug>/", v.artikel, name="artikel"),
    path("artikel/<int:pk>/", v.artikel, name="artikel_kurz"),
    path("bild/<int:pk>/", v.artikel_bild, name="bild"),
    path("warenkorb/", v.warenkorb, name="warenkorb"),
    path("warenkorb/legen/", v.korb_legen, name="korb_legen"),
    path("merkzettel/", v.merkzettel, name="merkzettel"),
    path("kasse/", v.kasse, name="kasse"),
    path("bestellung/<str:token>/", v.bestellung, name="bestellung"),
    path("zahlung/<str:token>/", v.zahlung_simulieren, name="zahlung"),
    path("zahlung-stripe/webhook/", v.stripe_webhook, name="stripe_webhook"),
    path("konto/", v.konto, name="konto"),
    path("konto/anmelden/", v.anmelden, name="anmelden"),
    path("konto/registrieren/", v.registrieren, name="registrieren"),
    path("konto/abmelden/", v.abmelden, name="abmelden"),
    path("konto/beleg/<int:pk>/", v.beleg_pdf, name="beleg"),
    path("konto/nachbestellen/<int:pk>/", v.nachbestellen, name="nachbestellen"),
    path("konto/schnellbestellung/", v.schnellbestellung, name="schnellbestellung"),
    path("info/<slug:seite>/", v.recht, name="recht"),
    path("service/<slug:art>/", v.anfrage, name="anfrage"),
    path("robots.txt", v.robots, name="robots"),
    path("sitemap.xml", v.sitemap, name="sitemap"),
    path("_vorschau/<str:token>/", v.vorschau_einloesen, name="vorschau"),
]

# Namensraum „shop_laden“: in der obersten URL-Datei zählt app_name nicht, daher per include
urlpatterns = [path("", include((muster, "shop_laden")))]
