"""Inline-Anlage: Formulare (Kunde, Fahrzeug, Artikel) laufen in einem Seitenfenster über dem offenen Vorgang.

Aufruf mit ?inline=1 -> schlankes Layout ohne Menü (Vorlage inline_basis.html). Nach dem Speichern meldet
die Seite das neue Objekt per postMessage an die Elternseite (nur gleiche Herkunft), die es sofort auswählt.
Einbetten ist nur für diese Ansichten und nur von Autivo selbst erlaubt (X-Frame-Options SAMEORIGIN).
"""
from django.shortcuts import render


def ist_inline(request):
    return request.GET.get("inline") == "1"


def fertig(request, art, obj, text, url, **extra):
    """Antwort nach dem Speichern im Seitenfenster."""
    daten = {"autivo": "angelegt", "art": art, "pk": obj.pk, "text": text, "url": url, **extra}
    return render(request, "kern/inline_fertig.html", {"daten": daten, "text": text, "url": url})
