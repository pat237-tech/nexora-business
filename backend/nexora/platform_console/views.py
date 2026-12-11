"""Console Nexora : métadonnées des entreprises uniquement.

Ces vues utilisent la connexion 'platform' (rôle nexora_platform), qui n'a aucun
droit sur les tables métier. Elles ne peuvent donc pas lire de donnée commerciale,
même en cas d'erreur de programmation.
"""

from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from nexora.audit import service as audit
from nexora.core.api import IsPlatformAdmin, NexoraAPIView
from nexora.core.context import apply_db_context
from nexora.core.models import Tenant, TenantStatus

METADATA_FIELDS = ("id", "name", "status", "created_at", "suspended_at", "user_count", "establishment_count")


def _meta(t):
    return {
        "id": str(t.id),
        "name": t.name,
        "status": t.status,
        "created_at": t.created_at.isoformat(),
        "suspended_at": t.suspended_at.isoformat() if t.suspended_at else None,
        "user_count": t.user_count,
        "establishment_count": t.establishment_count,
    }


class PlatformView(NexoraAPIView):
    permission_classes = [IsAuthenticated, IsPlatformAdmin]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        apply_db_context(None, request.user.id, using="platform")

    def _tenants(self):
        return Tenant.objects.using("platform").only(*METADATA_FIELDS)


class PlatformTenantListView(PlatformView):
    def get(self, request):
        return Response({"results": [_meta(t) for t in self._tenants().order_by("created_at")]})


class _StatusChangeView(PlatformView):
    new_status = None
    action = None

    def post(self, request, pk):
        try:
            tenant = self._tenants().filter(id=pk).first()
        except (ValueError, ValidationError):
            tenant = None
        if tenant is None:
            return Response({"error": "not_found", "detail": "Entreprise introuvable."}, status=404)
        reason = str(request.data.get("reason", "")).strip()[:500]
        if self.new_status == TenantStatus.SUSPENDED and not reason:
            return Response({"error": "reason_required", "detail": "Motif obligatoire."}, status=400)
        before = tenant.status
        tenant.status = self.new_status
        tenant.suspended_at = timezone.now() if self.new_status == TenantStatus.SUSPENDED else None
        tenant.suspension_reason = reason if self.new_status == TenantStatus.SUSPENDED else ""
        tenant.save(using="platform", update_fields=["status", "suspended_at", "suspension_reason", "updated_at"])
        target = {"tenant_id": str(tenant.id)}
        audit.record_platform(self.action, actor_id=request.user.id, target=target, reason=reason, request=request)
        # Même événement dans le journal de l'entreprise concernée, visible par son Propriétaire.
        apply_db_context(tenant.id, request.user.id, using="platform")
        audit.record(
            self.action,
            tenant_id=tenant.id,
            actor_id=request.user.id,
            before={"status": before},
            after={"status": self.new_status},
            reason=reason,
            request=request,
            using="platform",
        )
        apply_db_context(None, request.user.id, using="platform")
        return Response(_meta(tenant), status=status.HTTP_200_OK)


class PlatformSuspendView(_StatusChangeView):
    new_status = TenantStatus.SUSPENDED
    action = "platform.tenant_suspended"


class PlatformReactivateView(_StatusChangeView):
    new_status = TenantStatus.ACTIVE
    action = "platform.tenant_reactivated"
