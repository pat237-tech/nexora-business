#!/usr/bin/env bash
# Démarrage en développement : migrations (rôle de migration), puis serveur.
set -euo pipefail
until pg_isready -h "$NEXORA_DB_HOST" -p "${NEXORA_DB_PORT:-5432}" -q; do echo "Attente de PostgreSQL…"; sleep 2; done
python manage.py migrate --database migrator --noinput
exec python manage.py runserver 0.0.0.0:8000
