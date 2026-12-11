"""Écriture dans le journal des actions.

L'application fournit seulement le contenu ; la base calcule le numéro,
l'horodatage et l'empreinte. Aucune fonction de modification n'existe.
"""

from __future__ import annotations

import uuid

from django.db import connections

from nexora.core.ids import PLATFORM_SCOPE

from .canonical import canonical_json


def _client_info(request):
    if request is None:
        return {}
    meta = request.META
    forwarded = meta.get("HTTP_X_FORWARDED_FOR", "")
    ip = forwarded.split(",")[0].strip() if forwarded else meta.get("REMOTE_ADDR", "")
    return {"ip": ip, "user_agent": meta.get("HTTP_USER_AGENT", "")[:200]}


def record(
    action: str,
    *,
    tenant_id,
    actor_id=None,
    establishment_id=None,
    target=None,
    before=None,
    after=None,
    reason: str | None = None,
    request=None,
    using: str = "default",
) -> None:
    """Ajoute une entrée au journal de l'entreprise (ou de la plateforme)."""
    payload = {
        "action": action,
        "tenant_id": str(tenant_id),
        "actor_id": str(actor_id) if actor_id else None,
        "establishment_id": str(establishment_id) if establishment_id else None,
        "target": target,
        "before": before,
        "after": after,
        "reason": reason,
        "client": _client_info(request),
    }
    with connections[using].cursor() as cur:
        cur.execute(
            "INSERT INTO audit_log (tenant_id, actor_id, action, entry_json, seq, prev_hash, hash, created_at) "
            "VALUES (%s, %s, %s, %s, 0, '', '', now())",
            [str(tenant_id), str(actor_id) if actor_id else None, action, canonical_json(payload)],
        )


def record_platform(action: str, *, actor_id, target=None, reason=None, request=None) -> None:
    record(
        action,
        tenant_id=PLATFORM_SCOPE,
        actor_id=actor_id,
        target=target,
        reason=reason,
        request=request,
        using="platform",
    )


def is_platform_scope(tenant_id) -> bool:
    return uuid.UUID(str(tenant_id)) == PLATFORM_SCOPE
