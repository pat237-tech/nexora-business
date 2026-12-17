"""Garde-fous sur les connexions protégées (application, console).

Toute requête SQL envoyée hors transaction sur une connexion protégée est refusée :
sans transaction, le contexte d'entreprise ne serait pas effacé de façon garantie.

Exceptions strictement limitées :
- les requêtes techniques exactes émises par Django à l'ouverture d'une connexion ;
- les lectures dont TOUTES les tables référencées sont des catalogues système
  (pg_catalog, information_schema) ou l'historique des migrations.
Toute autre table, toute fonction de contexte (set_config, current_setting) et tout
texte ambigu sont refusés.
"""

import re

from django.conf import settings

from .context import TransactionRequiredError

_EXACT = {"SELECT 1", "SELECT 1;"}
_PREFIX_OK = ("SET TIME ZONE ", "SHOW ")
# Catalogues système : pg_* (pg_catalog implicite ou explicite), information_schema, historique des migrations.
_SYSTEM_PREFIXES = ("pg_", "information_schema.")
_SYSTEM_EXACT = {"django_migrations", '"django_migrations"'}
_FROM_OR_JOIN = re.compile(
    r"\b(?:FROM|JOIN)\s+((?:\"[^\"]+\"|[A-Za-z_][\w$.]*)(?:\s*,\s*(?:\"[^\"]+\"|[A-Za-z_][\w$.]*))*)", re.I
)
_FORBIDDEN_FUNCTIONS = re.compile(r"\b(set_config|current_setting|nexora_current_|pg_sleep)\b", re.I)


def _is_system_read(sql: str) -> bool:
    text = sql.strip().rstrip(";")
    if not text.upper().startswith("SELECT") or _FORBIDDEN_FUNCTIONS.search(text):
        return False
    targets = []
    for match in _FROM_OR_JOIN.finditer(text):
        for name in match.group(1).split(","):
            targets.append(name.strip().strip('"').lower())
    if not targets:
        return False
    return all(t.startswith(_SYSTEM_PREFIXES) or t in _SYSTEM_EXACT for t in targets)


def allowed_outside_transaction(sql: str) -> bool:
    if sql is None:
        return False
    text = sql.strip()
    if text.upper() in _EXACT or text.upper().startswith(_PREFIX_OK):
        return True
    return _is_system_read(text)


def require_transaction(execute, sql, params, many, context):
    conn = context["connection"]
    if not conn.in_atomic_block and not allowed_outside_transaction(sql):
        raise TransactionRequiredError(
            "Requête refusée hors transaction sur la connexion "
            f"'{conn.alias}'. Utilisez transaction.atomic() ou tenant_context()."
        )
    return execute(sql, params, many, context)


def install_guard(sender, connection, **kwargs):
    aliases = getattr(settings, "NEXORA_ENFORCE_ATOMIC_ALIASES", ())
    if connection.alias in aliases and require_transaction not in connection.execute_wrappers:
        connection.execute_wrappers.append(require_transaction)
