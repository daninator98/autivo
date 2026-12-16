@echo off
rem Startet Autivo unter der festen Adresse (benannter Cloudflare-Tunnel).
rem Voraussetzung: einmalige Einrichtung (daten\cloudflared.yml und AUTIVO_DOMAIN in daten\einstellungen.env).
cd /d "%~dp0"
if not exist "daten\cloudflared.yml" (
  echo Der feste Tunnel ist noch nicht eingerichtet. Siehe LIESMICH.md, Abschnitt "Feste Adresse".
  pause
  exit /b 1
)
set AUTIVO_DEBUG=0
".venv\Scripts\python.exe" manage.py migrate --noinput
".venv\Scripts\python.exe" manage.py collectstatic --noinput >nul
start "Autivo Tunnel" cloudflared tunnel --config "daten\cloudflared.yml" run
echo.
echo  Autivo ist online. Adresse siehe daten\einstellungen.env (AUTIVO_DOMAIN).
echo  Beenden: dieses Fenster und das Fenster "Autivo Tunnel" schliessen.
echo.
".venv\Scripts\waitress-serve.exe" --listen=127.0.0.1:8080 --threads=8 --trusted-proxy=127.0.0.1 --trusted-proxy-headers="x-forwarded-for x-forwarded-proto" --clear-untrusted-proxy-headers wawi.wsgi:application
