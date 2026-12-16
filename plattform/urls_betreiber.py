from django.urls import path

from . import views_betreiber as v

app_name = "betreiber"

urlpatterns = [
    path("", v.uebersicht, name="uebersicht"),
    path("anmelden/", v.anmelden, name="anmelden"),
    path("anmelden/code/", v.zweiter_faktor, name="zweiter_faktor"),
    path("abmelden/", v.abmelden, name="abmelden"),
    path("firma/neu/", v.neue_firma, name="firma_neu"),
    path("firma/<int:nr>/", v.firma, name="firma"),
    path("module/", v.module_view, name="module"),
    path("gutscheine/", v.gutscheine, name="gutscheine"),
    path("shops/", v.shops, name="shops"),
    path("shops/<int:nr>/", v.shop_firma, name="shop_firma"),
    path("shops/<int:nr>/vorschau/", v.shop_vorschau, name="shop_vorschau"),
    path("system/", v.system, name="system"),
    path("system/fehler/", v.fehler, name="fehler"),
    path("system/hinweise/", v.hinweise, name="hinweise"),
    path("system/fernwartung/", v.fernwartung_seite, name="fernwartung"),
    path("anfrage/<int:pk>/erledigt/", v.anfrage_erledigt, name="anfrage_erledigt"),
]
