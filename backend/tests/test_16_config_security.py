"""Série 16 — configuration de déploiement : moindre privilège vérifié statiquement.

Lit docker-compose.yml, les Dockerfiles et la politique MinIO, et vérifie qu'aucun identifiant
privilégié n'est transmis à un service qui n'en a pas besoin. Ces contrôles ne dépendent pas de
Docker : ils tournent partout (poste de développement, CI). Ils ne remplacent pas les tests
réels du profil « test » de Docker Compose.
"""

import json
import os
import re
from pathlib import Path

import yaml

REPO = Path(os.environ.get("NEXORA_REPO_ROOT") or Path(__file__).resolve().parents[2])
BACKEND = Path(__file__).resolve().parents[1]
COMPOSE = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]


def env_of(service):
    return {k: str(v) for k, v in (SERVICES[service].get("environment") or {}).items()}


def services_with(*names):
    return {s for s in SERVICES if any(n in env_of(s) for n in names)}


# ------------------------------------------------------------------ superutilisateur et migration
def test_postgres_superuser_password_only_reaches_db_and_tests():
    assert services_with("POSTGRES_PASSWORD") == {"db"}
    assert services_with("NEXORA_TEST_SUPERUSER_PASSWORD") == {"tests"}


def test_migration_credentials_only_reach_migrate_and_tests():
    assert services_with("NEXORA_DB_MIGRATE_PASSWORD") == {"migrate", "tests"}
    assert services_with("NEXORA_DB_MIGRATE_USER") == {"migrate", "tests"}


def test_migrate_service_runs_once_and_exits():
    migrate = SERVICES["migrate"]
    assert migrate.get("restart") == "no"
    assert migrate["command"][:4] == ["python", "manage.py", "migrate", "--database"]
    assert "migrator" in migrate["command"]


def test_backend_starts_only_after_migration_completed():
    deps = SERVICES["backend"]["depends_on"]
    assert deps["migrate"]["condition"] == "service_completed_successfully"


def test_backend_has_only_the_application_and_console_roles():
    env = env_of("backend")
    for forbidden in (
        "NEXORA_DB_MIGRATE_USER",
        "NEXORA_DB_MIGRATE_PASSWORD",
        "NEXORA_DB_AUDITOR_USER",
        "NEXORA_DB_AUDITOR_PASSWORD",
        "NEXORA_TEST_SUPERUSER",
        "NEXORA_TEST_SUPERUSER_PASSWORD",
        "POSTGRES_PASSWORD",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "MINIO_ROOT_USER",
        "MINIO_ROOT_PASSWORD",
        "NEXORA_AUDIT_S3_ENDPOINT",
        "NEXORA_AUDIT_STORE",
    ):
        assert forbidden not in env, f"le backend ne doit pas recevoir {forbidden}"
    assert env["NEXORA_DB_APP_USER"] == "nexora_app"
    assert env["NEXORA_DB_PLATFORM_USER"] == "nexora_platform"


def test_auditor_has_read_role_and_its_own_storage_identity_only():
    env = env_of("auditor")
    assert env["NEXORA_DB_AUDITOR_USER"] == "nexora_auditor"
    for forbidden in (
        "NEXORA_DB_APP_USER",
        "NEXORA_DB_APP_PASSWORD",
        "NEXORA_DB_MIGRATE_USER",
        "NEXORA_DB_PLATFORM_USER",
        "MINIO_ROOT_USER",
        "MINIO_ROOT_PASSWORD",
        "POSTGRES_PASSWORD",
        "NEXORA_TEST_SUPERUSER_PASSWORD",
    ):
        assert forbidden not in env, f"l'auditeur ne doit pas recevoir {forbidden}"
    assert "MINIO_AUDITOR_ACCESS_KEY" in str(SERVICES["auditor"]["environment"]["AWS_ACCESS_KEY_ID"])


def test_backup_service_has_no_database_password():
    env = env_of("backup")
    assert not [k for k in env if "PASSWORD" in k and not k.startswith("PGBACKREST")]


# ------------------------------------------------------------------ stockage MinIO
def test_minio_root_credentials_only_reach_minio_services():
    assert services_with("MINIO_ROOT_USER", "MINIO_ROOT_PASSWORD") == {"minio", "minio-init"}


def test_minio_auditor_identity_is_limited_to_auditor_and_init():
    # L'identité auditeur de PRODUCTION n'atteint jamais le service « tests ».
    referencing = {s for s in SERVICES if "MINIO_AUDITOR_SECRET_KEY" in str(SERVICES[s].get("environment") or {})}
    assert referencing == {"minio-init", "auditor"}


def test_tests_service_receives_no_minio_root_credentials():
    env_tests = SERVICES["tests"].get("environment") or {}
    assert not any("MINIO_ROOT" in name for name in env_tests)


def test_minio_test_identity_is_separate_from_production_and_limited_to_test_bucket():
    env_tests = SERVICES["tests"].get("environment") or {}
    assert SERVICES["tests"].get("profiles") == ["test"]
    # Bucket et identité de test : seuls « minio-init » (création) et « tests » (série 17) les reçoivent.
    referencing = {s for s in SERVICES if "MINIO_TEST_SECRET_KEY" in str(SERVICES[s].get("environment") or {})}
    assert referencing == {"minio-init", "tests"}
    assert env_tests.get("NEXORA_MINIO_TEST_BUCKET") == "nexora-test-checkpoints"
    assert "nexora-audit-checkpoints" not in str(env_tests)
    # Le secret de test n'est jamais le secret auditeur.
    assert env_tests.get("NEXORA_MINIO_TEST_SECRET_KEY") == "${MINIO_TEST_SECRET_KEY:?}"
    assert env_tests.get("NEXORA_MINIO_TEST_ACCESS_KEY") == "${MINIO_TEST_ACCESS_KEY:?}"


def test_test_policy_targets_only_the_test_bucket():
    policy = json.loads((REPO / "infra" / "minio" / "test-policy.json").read_text(encoding="utf-8"))
    resources = {r for st in policy["Statement"] for r in st["Resource"]}
    assert resources and all("nexora-test-checkpoints" in r for r in resources)
    assert not any("nexora-audit-checkpoints" in r for r in resources)
    actions = {a for st in policy["Statement"] for a in st["Action"]}
    assert "s3:DeleteObject" not in actions and "s3:DeleteBucket" not in actions
    assert "s3:PutBucketVersioning" not in actions and "s3:PutBucketObjectLockConfiguration" not in actions


def test_auditor_minio_policy_cannot_delete_or_change_bucket():
    policy = json.loads((REPO / "infra" / "minio" / "auditor-policy.json").read_text(encoding="utf-8"))
    actions = {
        a
        for st in policy["Statement"]
        if st["Effect"] == "Allow"
        for a in (st["Action"] if isinstance(st["Action"], list) else [st["Action"]])
    }
    dangerous = {
        a
        for a in actions
        if re.search(
            r"Delete|PutBucket|DeleteBucket|PutBucketPolicy|PutBucketLock|"
            r"BypassGovernance|PutBucketVersioning|\*",
            a,
        )
    }
    assert dangerous == set(), f"actions interdites accordées : {dangerous}"
    assert "s3:PutObject" in actions  # l'écriture des points de contrôle reste possible


def test_minio_init_creates_identity_with_policy_and_verifies_it():
    script = (REPO / "infra" / "minio" / "init-minio.sh").read_text(encoding="utf-8")
    assert "--with-lock" in script
    assert "mc admin policy create" in script and "auditor-policy.json" in script
    # Politique vérifiée sur la ligne « PolicyName » exacte (pas par sous-chaîne : la clé d'accès la contient).
    assert "has_policy" in script and "PolicyName:" in script


# ------------------------------------------------------------------ secrets dans le fichier
def test_no_literal_secret_in_compose_file():
    for name, svc in SERVICES.items():
        for key, value in (svc.get("environment") or {}).items():
            if re.search(r"PASSWORD|SECRET|CIPHER", key):
                assert "${" in str(value), f"{name}.{key} doit venir de .env, pas d'une valeur écrite"


def test_tests_service_is_opt_in_and_requires_explicit_reset_flag():
    assert SERVICES["tests"]["profiles"] == ["test"]
    assert SERVICES["tests"]["environment"]["NEXORA_TEST_ALLOW_RESET"] == "yes"
    assert "backend" not in SERVICES["tests"].get("depends_on", {})


def test_runtime_image_does_not_ship_test_tools():
    dockerfile = (REPO / "backend" / "Dockerfile").read_text(encoding="utf-8")
    runtime = dockerfile.split("FROM base AS runtime", 1)[1].split("FROM base AS dev", 1)[0]
    assert "requirements-dev" not in runtime
    assert "requirements.txt" in runtime and "--require-hashes" in runtime


def test_entrypoints_do_not_depend_on_executable_bit():
    assert SERVICES["backend"]["command"][:2] == ["bash", "docker-entrypoint-dev.sh"]
    assert SERVICES["auditor"]["command"][:2] == ["bash", "auditor-loop.sh"]


def test_no_migration_is_run_by_the_backend_entrypoint():
    script = (REPO / "backend" / "docker-entrypoint-dev.sh").read_text(encoding="utf-8")
    code = "\n".join(line for line in script.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"manage\.py\s+migrate", code)


# ------------------------------------------------------------------ garde-fou de production
def _import_settings(env_overrides):
    import os
    import subprocess
    import sys

    env = {
        k: v for k, v in os.environ.items() if not k.startswith("NEXORA_THROTTLE_")
    }  # isolation : pas de surcharge locale héritée
    env.update({"NEXORA_TEST_DB_NAME": "nexora_test", **env_overrides})
    backend = BACKEND
    return subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        cwd=backend,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


PRODUCTION_OK = {
    "NEXORA_ENV": "production",
    "DJANGO_DEBUG": "false",
    "DJANGO_SECRET_KEY": "p" * 60,
    "NEXORA_CACHE_BACKEND": "django_redis.cache.RedisCache",
    "NEXORA_COOKIE_SECURE": "true",
    "NEXORA_AUDIT_STORE": "s3",
}


def test_production_refuses_development_settings():
    result = _import_settings(
        {
            **PRODUCTION_OK,
            "DJANGO_DEBUG": "true",
            "NEXORA_CACHE_BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "NEXORA_COOKIE_SECURE": "false",
            "NEXORA_AUDIT_STORE": "file",
            "DJANGO_SECRET_KEY": "changer-moi",
        }
    )
    assert result.returncode != 0
    assert "Configuration de production refusée" in result.stderr
    for fragment in ("DEBUG", "cache local", "COOKIE_SECURE", "SECRET_KEY", "NEXORA_AUDIT_STORE"):
        assert fragment in result.stderr


def test_production_accepts_a_hardened_configuration():
    result = _import_settings(PRODUCTION_OK)
    assert result.returncode == 0, result.stderr


def test_only_the_tests_service_uses_the_dev_image():
    """Les outils de test (pytest, moto, hypothesis, ruff) ne sont présents que dans le profil « tests »."""
    targets = {
        name: svc.get("build", {}).get("target")
        for name, svc in SERVICES.items()
        if isinstance(svc.get("build"), dict) and svc["build"].get("context") == "./backend"
    }
    assert targets["tests"] == "dev"
    assert {targets[n] for n in ("migrate", "backend", "auditor")} == {"runtime"}


def test_backend_image_context_excludes_secrets_and_tests():
    rules = [
        line.strip()
        for line in (REPO / "backend" / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    for required in (".env", "var/", "tests/"):
        assert required in rules, f".dockerignore doit exclure {required}"


def test_every_required_compose_variable_is_documented_in_env_example():
    """Une variable obligatoire de docker-compose.yml doit figurer dans .env.example.

    Sinon l'installation échoue sans explication."""
    compose_text = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    required = set(re.findall(r"\$\{([A-Z0-9_]+):\?", compose_text))
    example = (REPO / ".env.example").read_text(encoding="utf-8")
    documented = set(re.findall(r"^([A-Z0-9_]+)=", example, re.M))
    assert required, "aucune variable obligatoire détectée : contrôle inopérant"
    assert required - documented == set(), f"variables non documentées : {sorted(required - documented)}"


def test_tests_service_mounts_tests_read_only_and_never_the_env_file():
    """Le profil « tests » voit les tests en lecture seule, mais jamais le fichier .env du dépôt."""
    volumes = SERVICES["tests"].get("volumes", [])
    assert "./backend/tests:/app/tests:ro" in volumes
    sources = [v.split(":")[0] for v in volumes]
    assert "./.env" not in sources and not any(s.endswith("/.env") for s in sources)
    assert all(v.endswith(":ro") for v in volumes), "tous les montages du profil tests doivent être en lecture seule"


def test_runtime_targets_do_not_mount_tests():
    for name in ("backend", "migrate", "auditor"):
        assert not any("tests" in str(v) for v in (SERVICES[name].get("volumes") or [])), name


def test_compose_throttle_defaults_are_the_production_values():
    """Les variables de débit n'ont que des défauts de production ; l'assouplissement ne vient que du .env local."""
    lines = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    assert "NEXORA_THROTTLE_LOGIN: ${NEXORA_THROTTLE_LOGIN:-20/min}" in lines
    assert "NEXORA_THROTTLE_REGISTER: ${NEXORA_THROTTLE_REGISTER:-10/hour}" in lines


def test_relaxed_throttle_values_are_never_documented_as_defaults():
    example = "\n".join(
        line
        for line in (REPO / ".env.example").read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    compose = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    for relaxed in ("200/min", "100/hour"):
        assert relaxed not in compose, "valeur locale présente dans docker-compose.yml"
        assert (
            f"NEXORA_THROTTLE_LOGIN={relaxed}" not in example and f"NEXORA_THROTTLE_REGISTER={relaxed}" not in example
        )


def test_production_refuses_relaxed_throttle_limits():
    result = _import_settings({**PRODUCTION_OK, "NEXORA_THROTTLE_LOGIN": "200/min"})
    assert result.returncode != 0 and "plus permissive" in result.stderr
    result = _import_settings({**PRODUCTION_OK, "NEXORA_THROTTLE_REGISTER": "100/hour"})
    assert result.returncode != 0 and "plus permissive" in result.stderr


def test_production_accepts_the_default_or_stricter_throttle_limits():
    assert _import_settings({**PRODUCTION_OK, "NEXORA_THROTTLE_LOGIN": "20/min"}).returncode == 0
    assert (
        _import_settings(
            {**PRODUCTION_OK, "NEXORA_THROTTLE_LOGIN": "5/min", "NEXORA_THROTTLE_REGISTER": "3/hour"}
        ).returncode
        == 0
    )


def test_minio_privileged_test_identity_is_limited_to_init_and_tests():
    referencing = {s for s in SERVICES if "MINIO_TEST_PRIV_SECRET_KEY" in str(SERVICES[s].get("environment") or {})}
    assert referencing == {"minio-init", "tests"}
    assert SERVICES["tests"].get("profiles") == ["test"]
    env_tests = SERVICES["tests"].get("environment") or {}
    assert env_tests.get("NEXORA_MINIO_TEST_PRIVILEGED_SECRET_KEY") == "${MINIO_TEST_PRIV_SECRET_KEY:?}"
    # Ni racine ni identifiant MinIO auditeur (le rôle PostgreSQL auditeur reste légitime).
    assert not any("MINIO_ROOT" in name or ("MINIO" in name and "AUDITOR" in name) for name in env_tests)


def test_test_privileged_policy_is_bucket_scoped_without_configuration_or_admin():
    policy = json.loads((REPO / "infra" / "minio" / "test-privileged-policy.json").read_text(encoding="utf-8"))
    resources = {r for st in policy["Statement"] for r in st["Resource"]}
    assert resources and all("nexora-test-checkpoints" in r for r in resources)
    assert not any("nexora-audit-checkpoints" in r for r in resources)
    actions = {a for st in policy["Statement"] for a in st["Action"]}
    forbidden = {
        "s3:DeleteBucket",
        "s3:PutBucketPolicy",
        "s3:PutBucketVersioning",
        "s3:PutBucketObjectLockConfiguration",
        "s3:PutBucketAcl",
        "s3:PutBucketAnonymous",
    }
    assert not (actions & forbidden)
    assert not any(a.startswith("admin:") or a == "s3:*" or a.endswith(":*") for a in actions)
