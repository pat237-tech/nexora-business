#!/usr/bin/env bash
# Initialisation de PostgreSQL pour Nexora Business.
# Exécuté automatiquement par l'image Docker officielle au premier démarrage,
# ou manuellement : NEXORA_SQL_DIR=infra/db/sql bash infra/db/init/10-nexora-setup.sh
set -euo pipefail

SQL_DIR="${NEXORA_SQL_DIR:-/nexora-sql}"
SUPERUSER="${POSTGRES_USER:-postgres}"
DATABASES="${NEXORA_DATABASES:-nexora}"
PSQL=(psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$SUPERUSER")
if [[ -n "${NEXORA_PGHOST:-}" ]]; then PSQL+=(--host "$NEXORA_PGHOST"); fi
if [[ -n "${NEXORA_PGPORT:-}" ]]; then PSQL+=(--port "$NEXORA_PGPORT"); fi

: "${NEXORA_MIGRATE_PASSWORD:?NEXORA_MIGRATE_PASSWORD manquant}"
: "${NEXORA_APP_PASSWORD:?NEXORA_APP_PASSWORD manquant}"
: "${NEXORA_PLATFORM_PASSWORD:?NEXORA_PLATFORM_PASSWORD manquant}"
: "${NEXORA_AUDITOR_PASSWORD:?NEXORA_AUDITOR_PASSWORD manquant}"

"${PSQL[@]}" --dbname postgres \
  -v migrate_pw="$NEXORA_MIGRATE_PASSWORD" \
  -v app_pw="$NEXORA_APP_PASSWORD" \
  -v platform_pw="$NEXORA_PLATFORM_PASSWORD" \
  -v auditor_pw="$NEXORA_AUDITOR_PASSWORD" \
  -f "$SQL_DIR/01-roles.sql"

for db in $DATABASES; do
  exists=$("${PSQL[@]}" --dbname postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$db'")
  if [[ "$exists" != "1" ]]; then
    "${PSQL[@]}" --dbname postgres -c "CREATE DATABASE \"$db\""
  fi
  "${PSQL[@]}" --dbname "$db" -v dbname="$db" -f "$SQL_DIR/02-database.sql"
  echo "Base $db préparée."
done
