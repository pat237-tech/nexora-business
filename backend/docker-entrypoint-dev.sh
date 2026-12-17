#!/usr/bin/env bash
# Démarrage du backend en développement.
# Les migrations ne sont PAS lancées ici : elles relèvent du service « migrate » (rôle de migration,
# ponctuel). Ce script n'a besoin que du rôle applicatif.
set -euo pipefail
until pg_isready -h "$NEXORA_DB_HOST" -p "${NEXORA_DB_PORT:-5432}" -q; do
  echo "Attente de PostgreSQL…"
  sleep 2
done
exec python manage.py runserver 0.0.0.0:8000
