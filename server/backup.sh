#!/usr/bin/env bash
# Tägliche Sicherung: Datenbank (pg_dump) + hochgeladene Dateien + Schlüsseldateien. Behält 14 Tage.
set -euo pipefail
melden() { (cd /opt/autivo/app && sudo -u autivo /opt/autivo/venv/bin/python manage.py dienst_melden backup "$@") >/dev/null 2>&1 || true; }
trap 'melden --fehler "Abbruch in Zeile $LINENO"' ERR
ZIEL=/opt/autivo/backups
STAMP=$(date +%Y-%m-%d_%H%M)
mkdir -p "$ZIEL"
sudo -u postgres pg_dump -Fc autivo > "$ZIEL/autivo_$STAMP.dump"
tar -czf "$ZIEL/daten_$STAMP.tar.gz" -C /opt/autivo/app daten
chmod 600 "$ZIEL"/*_"$STAMP".*
find "$ZIEL" -type f -mtime +14 -delete
melden --ok "Sicherung $STAMP: $(du -ch "$ZIEL"/*_"$STAMP".* | tail -1 | cut -f1)"
