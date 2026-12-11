from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from nexora.core.api import IsOwner, TenantAPIView

from .models import AuditEntry


class AuditEntriesView(TenantAPIView):
    """Consultation du journal de l'entreprise. Aucune modification n'est possible."""

    permission_classes = [IsAuthenticated, IsOwner]
    allow_read_when_suspended = True
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        try:
            limit = max(1, min(int(request.query_params.get("limit", 100)), 500))
        except ValueError:
            limit = 100
        entries = AuditEntry.objects.filter(tenant_id=request.tenant.id).order_by("-seq")[:limit]
        return Response(
            {
                "results": [
                    {
                        "seq": e.seq,
                        "created_at": e.created_at.isoformat(),
                        "action": e.action,
                        "actor_id": str(e.actor_id) if e.actor_id else None,
                        "hash": e.hash,
                    }
                    for e in entries
                ]
            }
        )
