from django.urls import path

from . import views

app_name = "webseite"

urlpatterns = [
    path("", views.start, name="start"),
    path("preise/", views.preis_seite, name="preise"),
    path("preise/rechnen.json", views.preis_rechnen, name="preis_rechnen"),
    path("kontakt/", views.kontakt, name="kontakt"),
    path("demo/", views.demo, name="demo"),
    path("sitemap.xml", views.sitemap, name="sitemap"),
    path("robots.txt", views.robots, name="robots"),
    path("<slug:name>/", views.seite, name="seite"),
]
