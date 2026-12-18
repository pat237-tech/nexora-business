#!/bin/sh
# Initialisation du stockage verrouillé du site B (MinIO). Exécuté une fois par « minio-init » (idempotent).
#
# Deux espaces STRICTEMENT séparés :
#   PRODUCTION  : bucket nexora-audit-checkpoints, identité nexora-auditor (infra/minio/auditor-policy.json).
#                 Écriture et lecture des checkpoints, aucune suppression, aucune modification de bucket.
#   TESTS       : bucket nexora-test-checkpoints, identité nexora-test (infra/minio/test-policy.json).
#                 Accès uniquement à ce bucket. Ne voit jamais le bucket de production.
# Les identifiants racine ne sont jamais transmis aux services applicatifs.
set -eu

ALIAS="siteb"
# Dans Docker : http://minio:9000 et /init. Hors Docker, ces variables sont redéfinies (tests locaux).
ENDPOINT="${MINIO_ENDPOINT:-http://minio:9000}"
INIT_DIR="${INIT_DIR:-/init}"

# --- production (inchangé) ---
BUCKET="nexora-audit-checkpoints"
POLICY_NAME="nexora-auditor"

# --- tests (isolé) ---
TEST_BUCKET="nexora-test-checkpoints"
TEST_POLICY_NAME="nexora-test"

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

# ------------------------------------------------------------------ production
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

# ------------------------------------------------------------------ tests
mc mb --ignore-existing --with-lock "$ALIAS/$TEST_BUCKET"
mc version enable "$ALIAS/$TEST_BUCKET" >/dev/null

if ! mc admin user info "$ALIAS" "$MINIO_TEST_ACCESS_KEY" >/dev/null 2>&1; then
  mc admin user add "$ALIAS" "$MINIO_TEST_ACCESS_KEY" "$MINIO_TEST_SECRET_KEY"
fi

mc admin policy create "$ALIAS" "$TEST_POLICY_NAME" "$INIT_DIR/test-policy.json"
mc admin policy attach "$ALIAS" "$TEST_POLICY_NAME" --user "$MINIO_TEST_ACCESS_KEY" >/dev/null 2>&1 || true

# L'identité de test doit porter SA politique, et elle seule (aucune politique auditeur).
test_info=$(mc admin user info "$ALIAS" "$MINIO_TEST_ACCESS_KEY")
if ! printf '%s' "$test_info" | grep -q "$TEST_POLICY_NAME"; then
  echo "ERREUR : la politique $TEST_POLICY_NAME n'est pas attachée à l'identité de test." >&2
  exit 1
fi
if printf '%s' "$test_info" | grep -q "$POLICY_NAME"; then
  echo "ERREUR : l'identité de test porte la politique de production." >&2
  exit 1
fi

mc stat "$ALIAS/$TEST_BUCKET" >/dev/null

echo "MinIO initialisé : production (bucket $BUCKET, identité auditeur, politique $POLICY_NAME) ;"
echo "                   tests (bucket $TEST_BUCKET, identité de test, politique $TEST_POLICY_NAME)."
