#!/usr/bin/env python3
"""Vérifie le fichier .env avant le premier lancement.

Refuse : les valeurs d'exemple (« changer-moi »), les secrets vides ou trop courts, et les secrets
identiques entre deux variables. Ne lit ni n'affiche jamais une valeur.

Usage : python scripts/verifier_env.py [chemin/vers/.env]
Sortie : code 0 si tout est correct, 1 sinon (liste des variables en cause, sans leur valeur).
"""

import sys
from pathlib import Path

REQUIRED_SECRETS = [
    "DJANGO_SECRET_KEY",
    "POSTGRES_PASSWORD",
    "NEXORA_MIGRATE_PASSWORD",
    "NEXORA_APP_PASSWORD",
    "NEXORA_PLATFORM_PASSWORD",
    "NEXORA_AUDITOR_PASSWORD",
    "BACKUP_CIPHER_PASS",
    "MINIO_ROOT_USER",
    "MINIO_ROOT_PASSWORD",
    "MINIO_AUDITOR_ACCESS_KEY",
    "MINIO_AUDITOR_SECRET_KEY",
    "MINIO_TEST_ACCESS_KEY",
    "MINIO_TEST_SECRET_KEY",
    "MINIO_TEST_PRIV_ACCESS_KEY",
    "MINIO_TEST_PRIV_SECRET_KEY",
]
MIN_LENGTH = 16
EXAMPLE_VALUE = "changer-moi"
IDENTIFIERS = {"MINIO_ROOT_USER", "MINIO_AUDITOR_ACCESS_KEY", "MINIO_TEST_ACCESS_KEY", "MINIO_TEST_PRIV_ACCESS_KEY"}  # noms d'utilisateur, pas des secrets


def parse(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def check(values: dict[str, str]) -> list[str]:
    problems = []
    for name in REQUIRED_SECRETS:
        value = values.get(name)
        if value is None or value == "":
            problems.append(f"{name} : absente ou vide")
        elif value == EXAMPLE_VALUE or EXAMPLE_VALUE in value:
            problems.append(f"{name} : valeur d'exemple à remplacer")
        elif len(value) < MIN_LENGTH and name not in IDENTIFIERS:
            problems.append(f"{name} : moins de {MIN_LENGTH} caractères")
    # Les identifiants (noms d'utilisateur) peuvent être identiques ; les secrets doivent être distincts.
    seen: dict[str, str] = {}
    for name in REQUIRED_SECRETS:
        value = values.get(name, "")
        if not value or name in IDENTIFIERS:
            continue
        if value in seen:
            problems.append(f"{name} : identique à {seen[value]} (chaque secret doit être distinct)")
        seen.setdefault(value, name)
    return problems


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1] / ".env"
    if not path.exists():
        print(f"Fichier introuvable : {path}. Copiez .env.example vers .env puis remplacez les valeurs.")
        return 1
    problems = check(parse(path))
    if problems:
        print("Fichier .env incorrect :")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("Fichier .env vérifié : toutes les valeurs requises sont renseignées et distinctes.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
