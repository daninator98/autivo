"""Einstellungen für Autivo – Warenwirtschaft & Kasse für den Kfz-Teilehandel."""
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Geheime Zugangsdaten (fiskaly, SMTP …) aus daten/geheim.env laden: eine Zeile NAME=WERT.
# Die Datei liegt im Ordner daten/ (nicht in der Versionsverwaltung) und wird von dir selbst angelegt.
# Zusätzlich daten/einstellungen.env für nicht-geheime Betriebswerte (z. B. AUTIVO_DOMAIN).
for _datei in (BASE_DIR / "daten" / "geheim.env", BASE_DIR / "daten" / "einstellungen.env"):
    if _datei.exists():
        for _zeile in _datei.read_text(encoding="utf-8-sig").splitlines():
            _zeile = _zeile.strip()
            if _zeile and not _zeile.startswith("#") and "=" in _zeile:
                _name, _wert = _zeile.split("=", 1)
                os.environ.setdefault(_name.strip(), _wert.strip().strip('"').strip("'"))

# Tests rufen nie die echte KI auf (Kosten, Netz): Tests, die einen Schlüssel brauchen, setzen selbst einen Dummy.
if len(sys.argv) > 1 and sys.argv[1] == "test":
    os.environ.pop("ANTHROPIC_API_KEY", None)

DEBUG = os.environ.get("AUTIVO_DEBUG", "1") == "1"
# AUTIVO_TEILEN=1: Betrieb hinter einem HTTPS-Tunnel (z. B. Cloudflare), siehe teilen.bat
TEILEN = os.environ.get("AUTIVO_TEILEN") == "1"
# Feste Adresse über einen benannten Cloudflare-Tunnel, z. B. AUTIVO_DOMAIN=test.autivo-beispiel.de
DOMAIN = os.environ.get("AUTIVO_DOMAIN", "").strip().lower()
HTTPS = TEILEN or bool(DOMAIN) or os.environ.get("AUTIVO_HTTPS") == "1"


def _geheimer_schluessel():
    if os.environ.get("AUTIVO_SECRET_KEY"):
        return os.environ["AUTIVO_SECRET_KEY"]
    if DEBUG:
        return "dev-nur-fuer-entwicklung-nicht-produktiv-nutzen"
    # Ohne DEBUG nie den Entwicklungsschlüssel benutzen: einmalig zufällig erzeugen und merken
    import secrets
    datei = BASE_DIR / "daten" / "secret_key.txt"
    if not datei.exists():
        datei.parent.mkdir(exist_ok=True)
        datei.write_text(secrets.token_urlsafe(50), encoding="utf-8")
    return datei.read_text(encoding="utf-8").strip()


SECRET_KEY = _geheimer_schluessel()
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("AUTIVO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("AUTIVO_CSRF_ORIGINS", "").split(",") if o.strip()]
if DEBUG and "AUTIVO_ALLOWED_HOSTS" not in os.environ:
    ALLOWED_HOSTS.append("10.0.2.2")  # Android-Emulator erreicht den Entwicklungsserver über diese Adresse
if TEILEN:
    ALLOWED_HOSTS.append(".trycloudflare.com")
    CSRF_TRUSTED_ORIGINS.append("https://*.trycloudflare.com")
if DOMAIN:
    ALLOWED_HOSTS.append(DOMAIN)
    CSRF_TRUSTED_ORIGINS.append(f"https://{DOMAIN}")

# Sitzung & Cookies: nach 12 Stunden neu anmelden; Cookies nicht per JavaScript lesbar
SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
if HTTPS:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # Nur HTTPS: Browser merken sich das ein Jahr (ohne Subdomains – die Domain kann noch wechseln)
    SECURE_HSTS_SECONDS = int(os.environ.get("AUTIVO_HSTS_SEKUNDEN", "31536000"))

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "kern",
    "artikel",
    "lager",
    "kunden",
    "belege",
    "kasse",
    "einkauf",
    "portal",
    "sepa",
    "flyer",
    "werkstatt",
    "auswertung",
    "touren",
    "kisten",
    "shop",
    "mitarbeiter",
    "plattform",
    "webseite",
]

MIDDLEWARE = [
    "shop.middleware.ShopHostMiddleware",  # zuerst: unbekannte Hosts abweisen (bei AUTIVO_SHOPS=1), TLS-Freigabe für Caddy
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # liefert CSS/JS auch ohne DEBUG aus
    "plattform.middleware.MandantMiddleware",  # VOR der Sitzung: Datenbank der Firma wählen (plattform/mandant.py)
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "kern.geraete.AppSicherheitMiddleware",  # CORS nur für /api/app/ und unsere Apps, Permissions-Policy
    "kern.geraete.GeraetTokenMiddleware",  # Geräte-Token (nur /api/app/) – vor den Zugangsprüfungen, damit sie auch hier gelten
    "kern.middleware.AktuellerBenutzerMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",  # vor den Zugangs-Prüfungen, damit sie Hinweise zeigen können
    "portal.middleware.PortalTrennungMiddleware",  # zuerst: gesperrte Portalzugänge abmelden
    "touren.middleware.FahrerTrennungMiddleware",  # reine Fahrer sehen nur die Fahrer-App
    "kern.passwort.PasswortPflichtMiddleware",  # Startpasswort: erst eigenes Passwort festlegen, sonst nichts
    "kern.steuerberater.SteuerberaterMiddleware",
    "plattform.middleware.ModulMiddleware",  # nicht gebuchte Module gesperrt, gekündigte nur lesen
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "wawi.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "kern.context_processors.autivo",
            ],
        },
    },
]

WSGI_APPLICATION = "wawi.wsgi.application"

# Entwicklung: SQLite. Echtbetrieb: PostgreSQL über Umgebungsvariablen.
if os.environ.get("AUTIVO_DB_NAME"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["AUTIVO_DB_NAME"],
            "USER": os.environ.get("AUTIVO_DB_USER", "autivo"),
            "PASSWORD": os.environ.get("AUTIVO_DB_PASSWORD", ""),
            "HOST": os.environ.get("AUTIVO_DB_HOST", "localhost"),
            "PORT": os.environ.get("AUTIVO_DB_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "daten" / "autivo.sqlite3",
        }
    }

# Plattform-Datenbank „zentrale“ (Firmen, Module, Abos – plattform/router.py). Jede Firma ab Nr. 2 hat eine eigene
# Datenbank: SQLite-Datei in AUTIVO_MANDANTEN_DIR bzw. eigenes PostgreSQL-Schema m<Nr> (plattform/mandant.py).
if DATABASES["default"]["ENGINE"].endswith("postgresql"):
    DATABASES["zentrale"] = {**DATABASES["default"],
                             "OPTIONS": {**DATABASES["default"].get("OPTIONS", {}), "options": "-c search_path=plattform"}}
else:
    DATABASES["zentrale"] = {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "daten" / "zentrale.sqlite3"}
DATABASE_ROUTERS = ["plattform.router.PlattformRouter"]
AUTIVO_MANDANTEN_DIR = Path(os.environ.get("AUTIVO_MANDANTEN_DIR", BASE_DIR / "daten" / "mandanten"))
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                      "KEY_FUNCTION": "plattform.mandant.cache_schluessel"}}
STORAGES = {"default": {"BACKEND": "plattform.speicher.MandantenSpeicher"},
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
TEST_RUNNER = "plattform.testlauf.Testlauf"
# Öffentliche Webseite (webseite/): Hosts, unter denen statt der App die Webseite erscheint, z. B. autivode.online
AUTIVO_WEBSEITE_HOSTS = [h.strip().lower() for h in os.environ.get("AUTIVO_WEBSEITE_HOSTS", "").split(",") if h.strip()]
# Adresse der Plattform für Links von der Webseite (Anmelden, Registrierung)
AUTIVO_APP_URL = os.environ.get("AUTIVO_APP_URL", f"https://{DOMAIN}" if DOMAIN else "").rstrip("/")
for _h in AUTIVO_WEBSEITE_HOSTS:
    if _h not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_h)
        CSRF_TRUSTED_ORIGINS.append(f"https://{_h}")
# Testbetrieb: Hinweis auf der Webseite, keine Indexierung, Bestätigungslink ohne Mailserver direkt anzeigen
AUTIVO_TESTBETRIEB = os.environ.get("AUTIVO_TESTBETRIEB") == "1"
# Zahlungsanbieter (plattform/zahlung.py): ohne Schlüssel läuft die Simulation. Schlüssel nur in daten/geheim.env.
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "").strip()
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip()
AUTIVO_ZAHLUNG_LIVE = os.environ.get("AUTIVO_ZAHLUNG_LIVE") == "1"  # erst nach Freigabe durch den Betreiber
# Fehler-Mails an den Betreiber (Fehler-Monitoring)
ADMINS = [("Autivo-Betrieb", a.strip()) for a in os.environ.get("AUTIVO_FEHLER_EMAIL", "").split(",") if a.strip()]
SERVER_EMAIL = os.environ.get("AUTIVO_MAIL_ABSENDER", "fehler@localhost")

# Passwörter als Argon2-Hash; ältere PBKDF2-Hashes bleiben gültig und werden beim nächsten Anmelden umgestellt.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    {"NAME": "kern.passwort.AutivoPasswortValidator"},  # Name nicht enthalten, Sperrliste, genug verschiedene Zeichen
]

LANGUAGE_CODE = "de-de"
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "start"
# Fahrer melden sich auf derselben Seite mit Kürzel + PIN an (touren/anmeldung.py)
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend", "touren.anmeldung.FahrerPinBackend"]
LOGOUT_REDIRECT_URL = "login"

BACKUP_DIR = BASE_DIR / "daten" / "backups"
# Kontakt/Support in „Über Autivo“ (daten/einstellungen.env); leer = Platzhalter
AUTIVO_SUPPORT_EMAIL = os.environ.get("AUTIVO_SUPPORT_EMAIL", "").strip()
AUTIVO_SUPPORT_WEB = os.environ.get("AUTIVO_SUPPORT_WEB", "").strip()

# --- PC-Programm, Handy-Apps, Web-App ---------------------------------------------------------------------------------
# Eine Versionsnummer für Server, PC-Programm und Apps: Datei VERSION im Projektordner (npm run version:sync verteilt sie).
AUTIVO_VERSION = (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip() if (BASE_DIR / "VERSION").exists() else "0.0.0"
# Ältere Apps werden beim Start zum Aktualisieren aufgefordert
APP_MIN_VERSION = os.environ.get("AUTIVO_APP_MIN_VERSION", "1.0.0")
# Geräte-Anmeldung (Fingerabdruck/Face ID, Push): gilt so viele Tage, danach normale Anmeldung
GERAET_TAGE = int(os.environ.get("AUTIVO_GERAET_TAGE", "30"))
# Ursprünge, die /api/app/ per CORS aufrufen dürfen: nur unsere Apps (Capacitor/Tauri) und die eigene Domain
APP_URSPRUENGE = [r"capacitor://localhost", r"https?://localhost", r"https?://tauri\.localhost", r"tauri://localhost"]
if DOMAIN:
    APP_URSPRUENGE.append("https://" + DOMAIN.replace(".", r"\."))
# Push über Firebase (Dienstkonto-JSON, nicht versioniert)
FCM_DIENSTKONTO = os.environ.get("AUTIVO_FCM_DIENSTKONTO", str(BASE_DIR / "daten" / "firebase-dienstkonto.json"))

# Hochgeladene Originaldateien (Eingangsrechnungen, Fotos). Nur über angemeldete Ansichten abrufbar.
MEDIA_ROOT = BASE_DIR / "daten" / "dateien"
# Installer und Updates der Apps (öffentlich unter /downloads/pc/ und /downloads/android/, siehe ANLEITUNG-APPS.md)
DOWNLOADS_ROOT = Path(os.environ.get("AUTIVO_DOWNLOADS", BASE_DIR / "daten" / "downloads"))
MEDIA_URL = "/dateien/"
DATA_UPLOAD_MAX_MEMORY_SIZE = 25 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 25 * 1024 * 1024

# KI (Claude). Schlüssel in daten/geheim.env: ANTHROPIC_API_KEY=...
KI_MODELL = os.environ.get("AUTIVO_KI_MODELL", "claude-opus-5-5")

# WhatsApp Business Cloud API (Meta) und Spam-Schutz für die öffentliche Terminbuchung – Werte in daten/geheim.env
WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_APP_SECRET = os.environ.get("WHATSAPP_APP_SECRET", "")
WHATSAPP_VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
TURNSTILE_SITE_KEY = os.environ.get("TURNSTILE_SITE_KEY", "")
TURNSTILE_SECRET_KEY = os.environ.get("TURNSTILE_SECRET_KEY", "")
# Öffentliche Adresse für Links in Nachrichten (z. B. https://termine.meine-domain.online)
OEFFENTLICHE_URL = os.environ.get("AUTIVO_OEFFENTLICHE_URL", f"https://{DOMAIN}" if DOMAIN else "http://localhost:8000").rstrip("/")

# E-Mail (Bestellungen an Lieferanten). Ohne SMTP-Einstellungen landen Mails als Datei in daten/mails –
# so kann nichts versehentlich verschickt werden.
if os.environ.get("AUTIVO_SMTP_HOST"):
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = os.environ["AUTIVO_SMTP_HOST"]
    EMAIL_PORT = int(os.environ.get("AUTIVO_SMTP_PORT", "587"))
    EMAIL_HOST_USER = os.environ.get("AUTIVO_SMTP_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("AUTIVO_SMTP_PASSWORD", "")
    EMAIL_USE_TLS = True
else:
    EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
    EMAIL_FILE_PATH = BASE_DIR / "daten" / "mails"
DEFAULT_FROM_EMAIL = os.environ.get("AUTIVO_MAIL_ABSENDER", "bestellung@localhost")

# Routenberechnung für Touren (touren/routen.py). Schlüssel nur in daten/geheim.env:
# GOOGLE_MAPS_API_KEY=… (Routes API) oder ORS_API_KEY=… (OpenRouteService). Anbieter wählbar per AUTIVO_ROUTEN_ANBIETER.
GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
ORS_API_KEY = os.environ.get("ORS_API_KEY", "").strip()
AUTIVO_ROUTEN_ANBIETER = os.environ.get("AUTIVO_ROUTEN_ANBIETER", "").strip().lower()
# Kartenkacheln der Fahrer-Navigation. Standard: OpenStreetMap (nur geringe Nutzung erlaubt, Namensnennung Pflicht).
# Bei mehr Fahrern einen Kachel-Anbieter eintragen (z. B. MapTiler/Stadia, URL mit {z}/{x}/{y} und Schlüssel).
AUTIVO_KARTEN_KACHELN = os.environ.get("AUTIVO_KARTEN_KACHELN", "https://tile.openstreetmap.org/{z}/{x}/{y}.png").strip()
AUTIVO_KARTEN_QUELLE = os.environ.get("AUTIVO_KARTEN_QUELLE", "© OpenStreetMap-Mitwirkende").strip()

# --- Autivo Shop (shop/) ---------------------------------------------------------------------------------------
# Basis-Domain für Shops: Kunden-Domains zeigen per CNAME auf shops.<Basis>, Vorschau unter <kennung>.vorschau.<Basis>.
AUTIVO_SHOP_BASIS = os.environ.get("AUTIVO_SHOP_DOMAIN", "").strip().lower() or (
    DOMAIN[4:] if DOMAIN.startswith("app.") else DOMAIN)
AUTIVO_SHOP_ZIEL = f"shops.{AUTIVO_SHOP_BASIS}" if AUTIVO_SHOP_BASIS else ""
AUTIVO_SERVER_IP = os.environ.get("AUTIVO_SERVER_IP", "").strip()  # für A-Einträge (Domain ohne www)
AUTIVO_SERVER_IPV6 = os.environ.get("AUTIVO_SERVER_IPV6", "").strip()

# --- Fernwartung (Bildschirm, eigener RustDesk-Server, plattform/fernwartung.py) -----------------------------------
# Beide Werte sind nicht geheim (der private Schlüssel bleibt auf dem Server). Leer = Fernwartung wird nicht angezeigt.
AUTIVO_FERNWARTUNG_HOST = os.environ.get("AUTIVO_FERNWARTUNG_HOST", "").strip()
AUTIVO_FERNWARTUNG_KEY = os.environ.get("AUTIVO_FERNWARTUNG_KEY", "").strip()
# AUTIVO_SHOPS=1: beliebige Hosts annehmen; shop.middleware.ShopHostMiddleware prüft dann selbst (App-Hosts, Webseite,
# Vorschau, eingetragene Shop-Domains) und antwortet sonst mit einer neutralen Fehlerseite.
AUTIVO_SHOPS = os.environ.get("AUTIVO_SHOPS") == "1"
AUTIVO_APP_HOSTS = list(ALLOWED_HOSTS)
if AUTIVO_SHOPS:
    ALLOWED_HOSTS = ["*"]
# Zahlungen der Shops (Stripe Connect / Mollie Connect): Plattform-Schlüssel nur in daten/geheim.env
SHOP_STRIPE_SECRET_KEY = os.environ.get("SHOP_STRIPE_SECRET_KEY", "").strip()
SHOP_STRIPE_WEBHOOK_SECRET = os.environ.get("SHOP_STRIPE_WEBHOOK_SECRET", "").strip()
SHOP_MOLLIE_KEY = os.environ.get("SHOP_MOLLIE_KEY", "").strip()

# Fehlerprotokoll für den Entwickler-Bereich (/betreiber/system/fehler/): HTTP-500-Fehler zusätzlich in plattform.Fehlermeldung
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "konsole": {"class": "logging.StreamHandler"},
        "fehlerprotokoll": {"class": "plattform.fehler.FehlerHandler", "level": "ERROR"},
    },
    "loggers": {
        "django.request": {"handlers": ["konsole", "fehlerprotokoll"], "level": "ERROR", "propagate": False},
    },
}
