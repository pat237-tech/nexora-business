"""Garde-fous sur les connexions protégées.

Toute requête SQL envoyée hors transaction sur une connexion protégée
(application, console) est refusée : sans transaction, le contexte d'entreprise
ne serait pas effacé de façon garantie.
"""

from django.conf import settings

from .context import TransactionRequiredError

# Requêtes techniques émises par Django lui-même à l'ouverture d'une connexion.
_ALLOWED_OUTSIDE_TX = ("SET TIME ZONE", "SHOW ", "SELECT 1")
# Lectures du catalogue système et de l'historique des migrations (au démarrage du
# serveur) : elles ne contiennent aucune donnée d'entreprise.
_SYSTEM_ONLY = ("PG_CATALOG.", "INFORMATION_SCHEMA.", '"DJANGO_MIGRATIONS"')


def require_transaction(execute, sql, params, many, context):
    conn = context["connection"]
    if not conn.in_atomic_block:
        head = (sql or "").lstrip().upper()
        system_read = head.startswith("SELECT") and any(m in head for m in _SYSTEM_ONLY)
        if not head.startswith(_ALLOWED_OUTSIDE_TX) and not system_read:
            raise TransactionRequiredError(
                "Requête refusée hors transaction sur la connexion "
                f"'{conn.alias}'. Utilisez transaction.atomic() ou tenant_context()."
            )
    return execute(sql, params, many, context)


def install_guard(sender, connection, **kwargs):
    aliases = getattr(settings, "NEXORA_ENFORCE_ATOMIC_ALIASES", ())
    if connection.alias in aliases and require_transaction not in connection.execute_wrappers:
        connection.execute_wrappers.append(require_transaction)
