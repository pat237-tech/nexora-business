"""Contexte d'entreprise.

Deux barrières indépendantes :
1. Applicative : une variable de contexte Python lue par le gestionnaire des modèles.
2. Base de données : `set_config(..., true)` équivalent à SET LOCAL, effacé par
   PostgreSQL à la fin de chaque transaction (validation ou annulation).

Règle : le contexte n'est JAMAIS posé au niveau de la session de connexion.
"""

from __future__ import annotations

import contextvars
import uuid
from contextlib import contextmanager

from django.db import connections, transaction

_current_tenant: contextvars.ContextVar[uuid.UUID | None] = contextvars.ContextVar(
    "nexora_current_tenant", default=None
)
_current_user: contextvars.ContextVar[uuid.UUID | None] = contextvars.ContextVar("nexora_current_user", default=None)


class TenantContextError(RuntimeError):
    """Accès à une donnée d'entreprise sans entreprise active."""


class TransactionRequiredError(RuntimeError):
    """Requête exécutée hors transaction sur une connexion protégée."""


def current_tenant_id() -> uuid.UUID | None:
    return _current_tenant.get()


def current_user_id() -> uuid.UUID | None:
    return _current_user.get()


def require_tenant_id() -> uuid.UUID:
    tenant_id = _current_tenant.get()
    if tenant_id is None:
        raise TenantContextError("Aucune entreprise active : accès refusé.")
    return tenant_id


def _as_text(value) -> str:
    return "" if value is None else str(value)


def apply_db_context(tenant_id=None, user_id=None, using: str = "default") -> None:
    """Pose le contexte dans la transaction en cours (portée : transaction)."""
    conn = connections[using]
    if not conn.in_atomic_block:
        raise TransactionRequiredError("Le contexte d'entreprise ne peut être posé qu'à l'intérieur d'une transaction.")
    with conn.cursor() as cur:
        cur.execute(
            "SELECT set_config('app.tenant_id', %s, true), set_config('app.user_id', %s, true)",
            [_as_text(tenant_id), _as_text(user_id)],
        )


def set_context(tenant_id=None, user_id=None, using: str = "default") -> None:
    """Pose le contexte applicatif ET le contexte base de données.

    Ordre : la base d'abord. Si la pose en base échoue (hors transaction, identifiant
    invalide), le contexte Python précédent reste inchangé : aucune demi-pose ne subsiste.
    """
    tenant = uuid.UUID(str(tenant_id)) if tenant_id else None
    user = uuid.UUID(str(user_id)) if user_id else None
    apply_db_context(tenant, user, using=using)
    _current_tenant.set(tenant)
    _current_user.set(user)


def clear_context() -> None:
    _current_tenant.set(None)
    _current_user.set(None)


@contextmanager
def tenant_context(tenant_id, user_id=None, using: str = "default"):
    """Exécute un bloc dans une transaction, au nom d'une entreprise.

    À utiliser pour les tâches de fond et les commandes : chaque appel ouvre sa
    propre transaction ; le contexte disparaît à sa sortie.
    """
    token_t = _current_tenant.set(uuid.UUID(str(tenant_id)) if tenant_id else None)
    token_u = _current_user.set(uuid.UUID(str(user_id)) if user_id else None)
    try:
        with transaction.atomic(using=using):
            apply_db_context(tenant_id, user_id, using=using)
            yield
    finally:
        _current_tenant.reset(token_t)
        _current_user.reset(token_u)
