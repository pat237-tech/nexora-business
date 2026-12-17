#!/bin/sh
# Initialisation du stockage verrouillé du site B (MinIO). Exécuté une fois par « minio-init ».
#  1. Bucket des points de contrôle avec verrouillage d'objets (Object Lock, versioning inclus).
#  2. Identité « auditeur » dédiée, avec la politique infra/minio/auditor-policy.json :
#     écriture et lecture des checkpoints, AUCUNE suppression, AUCUNE modification de bucket.
#  3. Vérification : l'identité auditeur doit porter exactement cette politique.
# Les identifiants racine ne sont jamais transmis aux services applicatifs.
set -eu

BUCKET="nexora-audit-checkpoints"
ALIAS="siteb"
POLICY_NAME="nexora-auditor"
# Dans Docker : http://minio:9000 et /init. Hors Docker, ces variables sont redéfinies (tests locaux).
ENDPOINT="${MINIO_ENDPOINT:-http://minio:9000}"
INIT_DIR="${INIT_DIR:-/init}"

# Attend que le serveur réponde ET accepte les identifiants racine (il peut démarrer lentement).
# L'alias n'est créé qu'à l'intérieur de la boucle : un échec transitoire ne fait plus échouer le script.
i=0
until mc alias set "$ALIAS" "$ENDPOINT" "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null 2>&1 && mc ls "$ALIAS" >/dev/null 2>&1; do
  i=$((i + 1))
  if [ "$i" -gt 60 ]; then
    echo "ERREUR : MinIO ne répond pas ou refuse les identifiants racine." >&2
    exit 1
  fi
  sleep 2
done

mc mb --ignore-existing --with-lock "$ALIAS/$BUCKET"
mc version enable "$ALIAS/$BUCKET" >/dev/null

if ! mc admin user info "$ALIAS" "$MINIO_AUDITOR_ACCESS_KEY" >/dev/null 2>&1; then
  mc admin user add "$ALIAS" "$MINIO_AUDITOR_ACCESS_KEY" "$MINIO_AUDITOR_SECRET_KEY"
fi

mc admin policy create "$ALIAS" "$POLICY_NAME" "$INIT_DIR/auditor-policy.json"
mc admin policy attach "$ALIAS" "$POLICY_NAME" --user "$MINIO_AUDITOR_ACCESS_KEY" >/dev/null 2>&1 || true

if ! mc admin user info "$ALIAS" "$MINIO_AUDITOR_ACCESS_KEY" | grep -q "$POLICY_NAME"; then
  echo "ERREUR : la politique $POLICY_NAME n'est pas attachée à l'identité auditeur." >&2
  exit 1
fi

mc stat "$ALIAS/$BUCKET" >/dev/null

echo "MinIO initialisé : bucket $BUCKET (Object Lock), identité auditeur avec politique $POLICY_NAME."
