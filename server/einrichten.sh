#!/usr/bin/env bash
# Richtet Autivo auf einem frischen Ubuntu-24.04- oder Debian-12-Server ein (als root ausführen).
# Der Code liegt bereits in /opt/autivo/app (wird von deinem PC hochgeladen, siehe server/LIESMICH.md).
#
#   bash /opt/autivo/app/server/einrichten.sh <domain>
#   <domain> = z. B. autivo.deine-domain.de  oder vorläufig  <IP-mit-Bindestrichen>.sslip.io
#
# Idempotent: kann gefahrlos erneut ausgeführt werden.
set -euo pipefail

DOMAIN="${1:?Bitte Domain angeben, z. B. autivo.deine-domain.de}"
BASIS=/opt/autivo
APP=$BASIS/app
VENV=$BASIS/venv
DATEN=$APP/daten

echo "== Pakete installieren"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-pip postgresql nginx certbot python3-certbot-nginx ufw unattended-upgrades git curl \
  libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core

echo "== Systembenutzer 'autivo'"
id autivo >/dev/null 2>&1 || useradd --system --home-dir $BASIS --shell /usr/sbin/nologin autivo
mkdir -p "$DATEN" $BASIS/backups

echo "== Datenbank (PostgreSQL)"
touch "$DATEN/geheim.env"
if ! grep -q '^AUTIVO_DB_PASSWORD=' "$DATEN/geheim.env"; then
  PW=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
  if sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='autivo'" | grep -q 1; then
    sudo -u postgres psql -q -c "ALTER ROLE autivo WITH LOGIN PASSWORD '$PW'"
  else
    sudo -u postgres psql -q -c "CREATE ROLE autivo WITH LOGIN PASSWORD '$PW'"
  fi
  {
    echo ""
    echo "# Datenbank (vom Einrichtungsskript erzeugt)"
    echo "AUTIVO_DB_NAME=autivo"
    echo "AUTIVO_DB_USER=autivo"
    echo "AUTIVO_DB_PASSWORD=$PW"
    echo "AUTIVO_DB_HOST=localhost"
  } >> "$DATEN/geheim.env"
fi
sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='autivo'" | grep -q 1 \
  || sudo -u postgres createdb -O autivo -E UTF8 autivo

echo "== Betriebseinstellungen"
cat > "$DATEN/einstellungen.env" <<EOF
# Vom Einrichtungsskript erzeugt
AUTIVO_DEBUG=0
AUTIVO_DOMAIN=$DOMAIN
AUTIVO_ALLOWED_HOSTS=localhost,127.0.0.1
EOF
chown -R autivo:autivo $BASIS
chmod 700 "$DATEN"
chmod 600 "$DATEN/geheim.env" "$DATEN/einstellungen.env"

echo "== Python-Umgebung"
[ -x $VENV/bin/python ] || sudo -u autivo python3 -m venv $VENV
sudo -u autivo $VENV/bin/pip install -q --upgrade pip
sudo -u autivo $VENV/bin/pip install -q -r $APP/requirements.txt "psycopg[binary]>=3.2,<4"

echo "== Datenbank-Tabellen und Grundeinrichtung"
cd $APP
sudo -u autivo $VENV/bin/python manage.py migrate --noinput
sudo -u autivo $VENV/bin/python manage.py plattform_einrichten
sudo -u autivo $VENV/bin/python manage.py collectstatic --noinput -v 0
sudo -u autivo $VENV/bin/python manage.py einrichten

echo "== Dienst (startet automatisch, auch nach Neustart oder Absturz)"
install -m 644 $APP/server/autivo.service /etc/systemd/system/autivo.service
systemctl daemon-reload
systemctl enable --now autivo
systemctl restart autivo

echo "== Webserver (nginx)"
sed "s/__DOMAIN__/$DOMAIN/g" $APP/server/nginx-autivo.conf > /etc/nginx/sites-available/autivo
ln -sf /etc/nginx/sites-available/autivo /etc/nginx/sites-enabled/autivo
rm -f /etc/nginx/sites-enabled/default
# Manche Anbieter-Images (z. B. 1blu) haben Apache vorinstalliert, der Port 80 belegt -> abschalten (nicht löschen)
if systemctl list-unit-files apache2.service >/dev/null 2>&1; then systemctl disable --now apache2 || true; fi
nginx -t
systemctl enable nginx
systemctl restart nginx

echo "== Firewall: nur SSH, HTTP und HTTPS"
ufw allow OpenSSH >/dev/null
ufw allow 'Nginx Full' >/dev/null
ufw --force enable >/dev/null

echo "== Tägliche Datensicherung (03:15 Uhr, 14 Tage aufbewahrt)"
install -m 755 $APP/server/backup.sh /usr/local/bin/autivo-backup
echo "15 3 * * * root /usr/local/bin/autivo-backup" > /etc/cron.d/autivo-backup

echo "== Kundennachrichten (alle 5 Minuten senden, Saison-Erinnerungen täglich 06:00)"
M="cd $APP && $VENV/bin/python manage.py"
cat > /etc/cron.d/autivo-nachrichten <<CRON
*/5 * * * * autivo $M nachrichten_senden >> /opt/autivo/nachrichten.log 2>&1
0 6 * * * autivo $M erinnerungen >> /opt/autivo/nachrichten.log 2>&1
CRON

echo "== Sammelrechnungen (täglich 05:30 Entwürfe nach Kunden-Intervall)"
cat > /etc/cron.d/autivo-belege <<CRON
5 0 * * * autivo $M preise_anwenden >> /opt/autivo/belege.log 2>&1
*/15 * * * * autivo $M arbeitszeit_pruefen >> /opt/autivo/belege.log 2>&1
*/15 * * * * autivo $M shop_domains_pruefen >> /opt/autivo/belege.log 2>&1
30 5 * * * autivo $M sammelrechnungen >> /opt/autivo/belege.log 2>&1
30 6 * * * autivo $M abos_pruefen >> /opt/autivo/belege.log 2>&1
CRON

echo "== Automatische Sicherheitsupdates"
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null

echo ""
echo "Fertig. Autivo läuft intern auf 127.0.0.1:8000, nginx leitet $DOMAIN weiter."
echo "Nächster Schritt: HTTPS-Zertifikat mit  certbot --nginx -d $DOMAIN"
