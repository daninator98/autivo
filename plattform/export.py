"""Datenexport einer Firma: jede Tabelle als CSV (Semikolon, UTF-8 mit BOM – öffnet direkt in Excel) in einer ZIP.
Passwörter, PINs, Token-Hashes und Geheimnisse werden nie exportiert."""
import csv
import io
import zipfile

from django.apps import apps

AUSLASSEN_APPS = {"sessions", "contenttypes", "admin", "plattform", "webseite"}
AUSLASSEN_MODELLE = {"auth.permission"}
GEHEIME_FELDER = ("password", "passwort", "pin", "hash", "geheim", "token", "secret", "schluessel_hash")


def _geheim(feldname):
    n = feldname.lower()
    return any(t in n for t in GEHEIME_FELDER)


def export_zip():
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        inhalt = ["Autivo-Datenexport", "Je Tabelle eine CSV-Datei (Trennzeichen Semikolon, UTF-8).", ""]
        for model in apps.get_models():
            meta = model._meta
            if meta.app_label in AUSLASSEN_APPS or meta.label_lower in AUSLASSEN_MODELLE or meta.proxy:
                continue
            felder = [f for f in meta.concrete_fields if not _geheim(f.name)]
            text = io.StringIO()
            w = csv.writer(text, delimiter=";")
            w.writerow([f.attname for f in felder])
            anzahl = 0
            for zeile in model._default_manager.using("default").values_list(*[f.attname for f in felder]).iterator():
                w.writerow(["" if v is None else v for v in zeile])
                anzahl += 1
            if anzahl:
                z.writestr(f"{meta.app_label}/{meta.model_name}.csv", "﻿" + text.getvalue())
                inhalt.append(f"{meta.app_label}/{meta.model_name}.csv – {meta.verbose_name_plural}: {anzahl}")
        z.writestr("LIESMICH.txt", "\n".join(inhalt))
    return puffer.getvalue()
