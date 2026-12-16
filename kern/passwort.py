"""Startpasswort und Pflicht zur Passwortänderung.

- `startpasswort_setzen()` vergibt ein (zufälliges oder vom Admin gewähltes) Startpasswort, das nur begrenzt gilt
  (`Firma.startpasswort_tage`), und setzt „Passwort muss geändert werden“.
- `PasswortPflichtMiddleware` sperrt für solche Benutzer serverseitig jede Seite und jeden API-Aufruf außer
  „Eigenes Passwort festlegen“ und „Abmelden“.
- `AutivoPasswortValidator` ergänzt die Django-Regeln (Mindestlänge 10 steht in den Settings): kein Name drin,
  keine Sperrwörter wie „Passwort123“/„Autivo2026“, nicht nur Ziffern, genug verschiedene Zeichen.

Das Startpasswort steht nie in Protokoll, Logs oder gespeicherten E-Mails: Es wird nur als Hash am Benutzer
abgelegt und dem Admin einmal angezeigt.
"""
import re
import secrets
import unicodedata
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

# Gut ablesbar: ohne 0/O, 1/l/I
ZEICHEN = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"

FREI = ("/passwort/", "/abmelden/", "/static/", "/anmelden/", "/downloads/", "/sw.js", "/manifest.webmanifest", "/offline/", "/design/", "/touren/fahrer/anmelden/",
        "/api/app/konfig.json", "/api/app/ich/", "/api/app/abmelden/")

# Zu einfache Wortkerne: was nach Entfernen von Ziffern/Sonderzeichen übrig bleibt
SPERRWOERTER = {
    "passwort", "password", "passwd", "pass", "kennwort", "geheim", "secret", "autivo", "admin", "administrator",
    "root", "login", "benutzer", "user", "test", "start", "willkommen", "welcome", "hallo", "hello", "qwertz",
    "qwerty", "asdf", "asdfgh", "asdfghjkl", "yxcvbnm", "abc", "abcd", "abcdef", "abcdefg", "abcdefgh", "iloveyou",
    "ichliebedich", "sommer", "winter", "fruehling", "herbst", "januar", "dezember", "letmein", "master",
    "dragon", "monkey", "fussball", "football", "autoteile", "teile", "werkstatt", "kfz", "auto", "chef",
    "theke", "lager", "buero", "kasse", "firma", "deutschland", "berlin", "changeme", "aendern", "startpasswort",
}


def erzeuge_startpasswort(benutzer=None):
    """12 zufällige, gut lesbare Zeichen in Dreiergruppen (z. B. „Kp7-mXq-3Rt-a9W“)."""
    for _ in range(50):
        roh = "".join(secrets.choice(ZEICHEN) for _ in range(12))
        pw = "-".join(roh[i:i + 3] for i in range(0, 12, 3))
        try:
            validate_password(pw, benutzer)
        except ValidationError:
            continue
        return pw
    raise RuntimeError("Konnte kein gültiges Startpasswort erzeugen.")


def gueltig_bis():
    from .models import Firma

    return timezone.now() + timedelta(days=Firma.laden().startpasswort_tage or 7)


def protokolliere(benutzer, ereignis, von=None, **daten):
    """Ereignis zum Zugang ins (unveränderbare) Änderungsprotokoll – nie mit Passwort."""
    from .models import Protokoll

    Protokoll.objects.create(benutzer=von, aktion=ereignis[:20], modell="Zugang", objekt_id=str(benutzer.pk),
                             objekt_text=benutzer.username, aenderungen={k: str(v) for k, v in daten.items()})


def startpasswort_setzen(benutzer, admin, passwort=None, neu=False):
    """Startpasswort vergeben (neu anlegen oder zurücksetzen). Gibt das Klartext-Passwort zurück – nur zum
    einmaligen Anzeigen/Versenden, es wird nirgends gespeichert. Alte Sitzungen des Benutzers enden dadurch."""
    from .models import Zugang

    passwort = passwort or erzeuge_startpasswort(benutzer)
    benutzer.set_password(passwort)
    benutzer.save()
    jetzt = timezone.now()
    zugang, _ = Zugang.objects.get_or_create(benutzer=benutzer)
    zugang.muss_aendern = True
    zugang.start_gueltig_bis = gueltig_bis()
    if neu:
        zugang.angelegt_am, zugang.angelegt_von = jetzt, admin
    else:
        zugang.zurueckgesetzt_am, zugang.zurueckgesetzt_von = jetzt, admin
    zugang.save()
    # Zurücksetzen beendet auch alle Geräte-Anmeldungen (PC-Programm, Apps)
    from .models import Geraet

    Geraet.objects.filter(benutzer=benutzer, widerrufen_am__isnull=True).update(widerrufen_am=jetzt, push_token="")
    protokolliere(benutzer, "angelegt" if neu else "zurückgesetzt", von=admin,
                  **{"Startpasswort gültig bis": timezone.localtime(zugang.start_gueltig_bis).strftime("%d.%m.%Y %H:%M")})
    return passwort


def zugang_von(user):
    from .models import Zugang

    if not getattr(user, "is_authenticated", False):
        return None
    return Zugang.objects.filter(benutzer=user).first()


def smtp_eingerichtet():
    return settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"


def _will_json(request):
    return (request.content_type == "application/json" or "application/json" in request.headers.get("Accept", "")
            or request.path.endswith(".json") or request.path.startswith("/api/")
            or request.headers.get("X-Requested-With") == "XMLHttpRequest")


class PasswortPflichtMiddleware:
    """Solange „Passwort muss geändert werden“ gesetzt ist: nur Passwort festlegen und Abmelden."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(request, "shop", None) is not None:  # Firmen-Shop: eigene Regeln (shop/)
            return self.get_response(request)
        user = getattr(request, "user", None)
        if getattr(user, "is_authenticated", False) and not request.path.startswith(FREI):
            zugang = zugang_von(user)
            if zugang is not None and zugang.muss_aendern:
                if zugang.abgelaufen:
                    logout(request)
                    from django.contrib import messages

                    messages.error(request, "Das Startpasswort ist abgelaufen. Bitte beim Administrator ein neues anfordern.")
                    return redirect("login")
                if _will_json(request):
                    return JsonResponse({"ok": False, "passwort_aendern": True,
                                         "fehler": "Bitte zuerst ein eigenes Passwort festlegen."}, status=403)
                return redirect(reverse("passwort_festlegen"))
        return self.get_response(request)


def _einfach(text):
    """Kleinbuchstaben, Umlaute ausgeschrieben, Akzente weg."""
    text = text.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def _leet(text):
    return text.translate(str.maketrans({"@": "a", "4": "a", "3": "e", "1": "i", "!": "i", "0": "o", "$": "s", "5": "s", "7": "t"}))


class AutivoPasswortValidator:
    """Zusätzliche Regeln für alle Passwörter in Autivo (deutsche Meldungen)."""

    def validate(self, password, user=None):
        einfach = _einfach(password)
        fehler = []
        if user is not None:
            teile = set()
            for wert in (getattr(user, "username", ""), getattr(user, "first_name", ""), getattr(user, "last_name", "")):
                wert = _einfach(wert or "")
                if len(wert) >= 3:
                    teile.add(wert)
                teile.update(t for t in re.split(r"[\s._@+-]+", wert) if len(t) >= 3)
            if any(t in einfach or t in _leet(einfach) for t in teile):
                fehler.append(ValidationError("Das Passwort darf weder Benutzernamen noch Vor- oder Nachnamen enthalten.",
                                              code="name_enthalten"))
        buchstaben = re.sub(r"[^a-z]", "", einfach)
        # „P@ssw0rt2026“: Ziffern/Zeichen am Rand weg, dann Ersatzzeichen (@→a, 0→o …) zurückübersetzen
        kern = re.sub(r"^[\d\W_]+|[\d\W_]+$", "", einfach)
        buchstaben_leet = re.sub(r"[^a-z]", "", _leet(kern))
        if not buchstaben:
            fehler.append(ValidationError("Das Passwort braucht auch Buchstaben – nur Ziffern und Zeichen sind zu leicht zu erraten.",
                                          code="nur_ziffern"))
        elif buchstaben in SPERRWOERTER or buchstaben_leet in SPERRWOERTER or len(set(buchstaben)) == 1:
            fehler.append(ValidationError("Das Passwort ist zu einfach (z. B. „Passwort123“ oder „Autivo2026“). "
                                          "Bitte etwas Eigenes wählen, gern einen kurzen Satz.", code="sperrliste"))
        if len(set(password)) < 5:
            fehler.append(ValidationError("Das Passwort braucht mindestens 5 verschiedene Zeichen.", code="zu_gleichfoermig"))
        if fehler:
            raise ValidationError(fehler)

    def get_help_text(self):
        return ("Nicht Ihr Name oder Benutzername, keine einfachen Wörter wie „Passwort“ oder „Autivo“ "
                "mit angehängten Zahlen.")
