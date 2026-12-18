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

# has_policy INFO NOM : vrai seulement si la ligne « PolicyName: NOM » exacte figure dans la sortie de user info.
# (Une simple recherche de sous-chaîne est fausse : la clé d'accès contient souvent le nom de la politique.)
has_policy() {
  printf "%s\n" "$1" | grep -Eq "PolicyName:[[:space:]]+$2[[:space:]]*$"
}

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

if ! has_policy "$(mc admin user info "$ALIAS" "$MINIO_AUDITOR_ACCESS_KEY")" "$POLICY_NAME"; then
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
if ! has_policy "$test_info" "$TEST_POLICY_NAME"; then
  echo "ERREUR : la politique $TEST_POLICY_NAME n'est pas attachée à l'identité de test." >&2
  exit 1
fi
if has_policy "$test_info" "$POLICY_NAME"; then
  echo "ERREUR : l'identité de test porte la politique de production." >&2
  exit 1
fi

mc stat "$ALIAS/$TEST_BUCKET" >/dev/null

# ------------------------------------------------------------------ tests : identité privilégiée (bucket de test seul)
# Droits objet étendus sur le bucket de test uniquement ; aucune action de configuration de bucket, aucune administration.
PRIV_POLICY_NAME="nexora-test-privileged"

if ! mc admin user info "$ALIAS" "$MINIO_TEST_PRIV_ACCESS_KEY" >/dev/null 2>&1; then
  mc admin user add "$ALIAS" "$MINIO_TEST_PRIV_ACCESS_KEY" "$MINIO_TEST_PRIV_SECRET_KEY"
fi

mc admin policy create "$ALIAS" "$PRIV_POLICY_NAME" "$INIT_DIR/test-privileged-policy.json"
mc admin policy attach "$ALIAS" "$PRIV_POLICY_NAME" --user "$MINIO_TEST_PRIV_ACCESS_KEY" >/dev/null 2>&1 || true

priv_info=$(mc admin user info "$ALIAS" "$MINIO_TEST_PRIV_ACCESS_KEY")
if ! has_policy "$priv_info" "$PRIV_POLICY_NAME"; then
  echo "ERREUR : la politique $PRIV_POLICY_NAME n'est pas attachée à l'identité privilégiée de test." >&2
  exit 1
fi
for forbidden in "$POLICY_NAME" "$TEST_POLICY_NAME" consoleAdmin readwrite writeonly readonly diagnostics; do
  if has_policy "$priv_info" "$forbidden"; then
    echo "ERREUR : l'identité privilégiée de test porte la politique non prévue $forbidden." >&2
    exit 1
  fi
done

echo "MinIO initialisé : production (bucket $BUCKET, identité auditeur, politique $POLICY_NAME) ;"
echo "                   tests (bucket $TEST_BUCKET, identité de test $TEST_POLICY_NAME, identité privilégiée $PRIV_POLICY_NAME)."
