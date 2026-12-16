from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from belege import views_unterschrift as beleg_unterschrift
from kern import views as kern
from kern import views_app as app
from kern import views_benutzer as benutzer
from kern import views_design as design
from kern import views_einstellungen as einst
from kern import views_shell as rahmen
from kern import views_start as startseite
from kern import views_ustid as ustid
from kern.anmeldung import AbmeldeAnsicht, AnmeldeAnsicht
from werkstatt import views_nachrichten as werkstatt_nachrichten
from werkstatt import views_oeffentlich as werkstatt_oeffentlich
from werkstatt import views_werkstatt as werkstatt_werkstatt

admin.site.site_header = "Autivo – Verwaltung"
admin.site.site_title = "Autivo"
admin.site.index_title = "Benutzer, Rechte und Grundeinstellungen"

urlpatterns = [
    path("", startseite.start, name="start"),
    path("start/reihenfolge/", startseite.start_reihenfolge, name="start_reihenfolge"),
    path("start/layout/", rahmen.start_layout, name="start_layout"),
    path("apps/", rahmen.alle_apps, name="alle_apps"),
    path("suche/schnell.json", rahmen.schnellsuche, name="schnellsuche"),
    path("thema/", rahmen.thema, name="thema"),
    path("einstellungen/", einst.einstellungen, name="einstellungen"),
    path("einstellungen/rechte/", einst.rechte, name="rechte"),
    path("einstellungen/vorlagen/", einst.startvorlagen, name="startvorlagen"),
    path("einstellungen/vorlagen/<str:rolle_name>/", einst.startvorlage_speichern, name="startvorlage_speichern"),
    path("einstellungen/system/", einst.system, name="system"),
    path("einstellungen/design/", design.design, name="design"),
    # Öffentlich (Logo auf der Anmeldeseite): nur Logo hell/dunkel und Hintergrundbild
    path("design/<str:feld>/", design.design_datei, name="design_datei"),
    path("ueber/", einst.ueber, name="ueber"),
    path("dashboard/", startseite.dashboard, name="dashboard"),
    path("dashboard/anpassen/", startseite.dashboard_anpassen, name="dashboard_anpassen"),
    path("anmelden/", AnmeldeAnsicht.as_view(), name="login"),
    path("abmelden/", AbmeldeAnsicht.as_view(), name="logout"),
    # Nur EIN Eingang: die Verwaltungs-Anmeldung leitet auf die geschützte Hauptanmeldung um
    path("verwaltung/login/", RedirectView.as_view(pattern_name="login", query_string=True)),
    path("verwaltung/logout/", AbmeldeAnsicht.as_view()),
    path("passwort/", benutzer.passwort_festlegen, name="passwort_festlegen"),
    # Web-App (PWA) + Schnittstelle für PC-Programm und Handy-Apps
    path("manifest.webmanifest", app.manifest, name="manifest"),
    path("sw.js", app.service_worker, name="service_worker"),
    path("offline/", app.offline, name="offline"),
    path("api/app/konfig.json", app.konfig, name="app_konfig"),
    path("downloads/<str:bereich>/<str:datei>", app.download, name="app_download"),
    path("api/app/ich/", app.ich, name="app_ich"),
    path("api/app/geraet/", app.geraet_anmelden, name="app_geraet"),
    path("api/app/sitzung/", app.sitzung, name="app_sitzung"),
    path("api/app/push/", app.push_melden, name="app_push"),
    path("api/app/abmelden/", app.geraet_abmelden, name="app_abmelden"),
    path("geraete/", app.meine_geraete, name="meine_geraete"),
    path("benutzer/", benutzer.liste, name="benutzer_liste"),
    path("benutzer/neu/", benutzer.neu, name="benutzer_neu"),
    path("benutzer/einstellungen/", benutzer.einstellungen, name="benutzer_einstellungen"),
    path("benutzer/<int:pk>/", benutzer.detail, name="benutzer_detail"),
    path("benutzer/<int:pk>/zuruecksetzen/", benutzer.zuruecksetzen, name="benutzer_zuruecksetzen"),
    path("benutzer/<int:pk>/rechte/", benutzer.rechte, name="benutzer_rechte"),
    path("benutzer/<int:pk>/geraete-abmelden/", benutzer.geraete_abmelden, name="benutzer_geraete_abmelden"),
    path("firma/", kern.firma, name="firma"),
    path("protokoll/", kern.protokoll, name="protokoll"),
    path("ki/", kern.ki_verbrauch, name="ki_verbrauch"),
    path("dienste/", kern.dienste_view, name="dienste"),
    path("demo/", kern.demo_view, name="demo"),
    path("preis/", kern.preispruefer, name="preispruefer"),
    path("datev/", kern.datev, name="datev"),
    path("ustid/<str:art>/<int:pk>/", ustid.pruefung, name="ustid"),
    path("suche/", kern.suche_view, name="suche"),
    path("suche/foto/", kern.fotosuche, name="fotosuche"),
    path("kundenansicht/", kern.kundenansicht_umschalten, name="kundenansicht"),
    path("dateien/<path:pfad>", kern.datei, name="datei"),
    path("sepa/", include("sepa.urls")),
    path("werkstatt/", include("werkstatt.urls")),
    # Öffentlich ohne Login (Kunden): Online-Terminbuchung und Termin verwalten per signiertem Link
    path("termin/", werkstatt_oeffentlich.buchen, name="termin_buchen"),
    path("termin/v/<str:token>/", werkstatt_oeffentlich.verwalten, name="termin_verwalten"),
    path("freigabe/<str:token>/", werkstatt_werkstatt.zusatz_freigabe, name="zusatz_freigabe"),
    path("unterschrift/<str:token>/", beleg_unterschrift.oeffentlich, name="unterschrift_oeffentlich"),
    path("nachrichten/abmelden/<str:token>/", werkstatt_nachrichten.abmelden, name="nachrichten_abmelden"),
    path("flyer/", include("flyer.urls")),
    path("artikel/", include("artikel.urls")),
    path("lager/", include("lager.urls")),
    path("kunden/", include("kunden.urls")),
    path("belege/", include("belege.urls")),
    path("kasse/", include("kasse.urls")),
    path("einkauf/", include("einkauf.urls")),
    path("auswertung/", include("auswertung.urls")),
    path("touren/", include("touren.urls")),
    path("kisten/", include("kisten.urls")),
    path("shop/", include("shop.urls")),
    path("mitarbeiter/", include("mitarbeiter.urls")),
    path("portal/", include("portal.urls")),
    path("", include("plattform.urls")),
    path("betreiber/", include("plattform.urls_betreiber")),
    path("web/", include("webseite.urls")),
    path("verwaltung/", admin.site.urls),
]
