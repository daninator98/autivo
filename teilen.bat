@echo off
rem Startet Autivo im "Teilen"-Modus fuer einen HTTPS-Tunnel (Cloudflare).
rem Danach in einem ZWEITEN Fenster:  cloudflared tunnel --url http://localhost:8080
cd /d "%~dp0"
set AUTIVO_DEBUG=0
set AUTIVO_TEILEN=1
".venv\Scripts\python.exe" manage.py migrate --noinput
".venv\Scripts\python.exe" manage.py collectstatic --noinput >nul
echo.
echo  Autivo laeuft jetzt lokal auf http://localhost:8080 (nur fuer den Tunnel).
echo  Zweites Fenster oeffnen und eingeben:  cloudflared tunnel --url http://localhost:8080
echo  Den angezeigten https://....trycloudflare.com-Link an deinen Kumpel schicken.
echo  Beenden: dieses Fenster schliessen (Strg+C).
echo.
".venv\Scripts\waitress-serve.exe" --listen=127.0.0.1:8080 --threads=8 --trusted-proxy=127.0.0.1 --trusted-proxy-headers="x-forwarded-for x-forwarded-proto" --clear-untrusted-proxy-headers wawi.wsgi:application
