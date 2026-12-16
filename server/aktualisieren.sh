#!/usr/bin/env bash
# Neue Version von GitHub holen und einspielen (als root):  bash /opt/autivo/app/server/aktualisieren.sh
# Ablauf: Sicherung -> git pull -> Pakete -> Datenbank -> CSS -> Neustart -> Prüfung.
set -euo pipefail
APP=/opt/autivo/app
VENV=/opt/autivo/venv
cd $APP

if [ "${AUTIVO_NACH_PULL:-}" != "1" ]; then
  echo "== Sicherung vor dem Update"
  /usr/local/bin/autivo-backup

  echo "== Neue Version von GitHub (Branch main)"
  alt=$(git rev-parse --short HEAD)
  git pull --ff-only -q origin main
  neu=$(git rev-parse --short HEAD)
  echo "   $alt -> $neu"
  git log --oneline "$alt..$neu" | head -20
  # Ab hier die gerade geholte Fassung dieses Skripts ausführen (sonst liefe der alte Text weiter)
  AUTIVO_NACH_PULL=1 exec bash "$APP/server/aktualisieren.sh"
fi
neu=$(git rev-parse --short HEAD)

chown -R autivo:autivo /opt/autivo
install -m 755 $APP/server/backup.sh /usr/local/bin/autivo-backup
echo "== Pakete, Datenbank, CSS"
# Systembibliotheken für die PDF-Erzeugung (WeasyPrint)
dpkg -s libpango-1.0-0 libpangoft2-1.0-0 >/dev/null 2>&1 || apt-get install -y -q libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core
sudo -u autivo $VENV/bin/pip install -q -r requirements.txt "psycopg[binary]>=3.2,<4"
sudo -u autivo $VENV/bin/python manage.py migrate --noinput
# Plattform (Firmen, Module, Abos) + Datenbanken aller weiteren Firmen auf den neuesten Stand
sudo -u autivo $VENV/bin/python manage.py plattform_einrichten
sudo -u autivo $VENV/bin/python manage.py collectstatic --noinput -v 0

echo "== Zeitpläne"
cat > /etc/cron.d/autivo-belege <<CRON
5 0 * * * autivo cd $APP && $VENV/bin/python manage.py preise_anwenden >> /opt/autivo/belege.log 2>&1
*/15 * * * * autivo cd $APP && $VENV/bin/python manage.py arbeitszeit_pruefen >> /opt/autivo/belege.log 2>&1
*/15 * * * * autivo cd $APP && $VENV/bin/python manage.py shop_domains_pruefen >> /opt/autivo/belege.log 2>&1
30 5 * * * autivo cd $APP && $VENV/bin/python manage.py sammelrechnungen >> /opt/autivo/belege.log 2>&1
30 6 * * * autivo cd $APP && $VENV/bin/python manage.py abos_pruefen >> /opt/autivo/belege.log 2>&1
CRON

echo "== Neustart"
systemctl restart autivo
sleep 3
systemctl is-active autivo
DOMAIN=$(sed -n "s/^AUTIVO_DOMAIN=//p" $APP/daten/einstellungen.env | head -1)
code=$(curl -s -o /dev/null -w "%{http_code}" -H "Host: $DOMAIN" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/anmelden/ || true)
echo "   Anmeldeseite antwortet mit HTTP $code"
[ "$code" = "200" ] || { echo "ACHTUNG: Autivo antwortet nicht richtig – Log: journalctl -u autivo -n 50"; exit 1; }
echo "Fertig: Version $neu läuft."
