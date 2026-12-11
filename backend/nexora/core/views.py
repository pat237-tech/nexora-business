from django.core.exceptions import ValidationError
from django.db import connection
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from nexora.audit import service as audit
from nexora.audit.models import AuditEntry

from .api import IsOwner, NexoraAPIView, TenantAPIView
from .models import Establishment


class HealthView(NexoraAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        return Response({"status": "ok"})


def tenant_payload(tenant):
    return {
        "id": str(tenant.id),
        "name": tenant.name,
        "niu": tenant.niu,
        "sectors": tenant.sectors,
        "currency": tenant.currency,
        "status": tenant.status,
        "created_at": tenant.created_at.isoformat(),
    }


class TenantUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200, required=False)
    niu = serializers.CharField(max_length=40, required=False, allow_blank=True)
    sectors = serializers.ListField(child=serializers.CharField(max_length=40), required=False)


class TenantView(TenantAPIView):
    permission_classes = [IsAuthenticated]
    allow_read_when_suspended = True

    def get_permissions(self):
        perms = super().get_permissions()
        if self.request.method not in ("GET", "HEAD", "OPTIONS"):
            perms.append(IsOwner())
        return perms

    def get(self, request):
        return Response(tenant_payload(request.tenant))

    def patch(self, request):
        s = TenantUpdateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        tenant = request.tenant
        before = tenant_payload(tenant)
        for field, value in s.validated_data.items():
            setattr(tenant, field, value)
        tenant.save(update_fields=[*s.validated_data.keys(), "updated_at"])
        after = tenant_payload(tenant)
        audit.record(
            "tenant.updated",
            tenant_id=tenant.id,
            actor_id=request.user.id,
            request=request,
            before={k: before[k] for k in s.validated_data},
            after={k: after[k] for k in s.validated_data},
        )
        return Response(after)


def establishment_payload(e):
    return {"id": str(e.id), "code": e.code, "name": e.name, "kind": e.kind, "is_active": e.is_active}


class EstablishmentListView(TenantAPIView):
    permission_classes = [IsAuthenticated]
    allow_read_when_suspended = True

    def get(self, request):
        items = Establishment.objects.order_by("code")
        return Response({"results": [establishment_payload(e) for e in items]})


class EstablishmentUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200, required=False)
    is_active = serializers.BooleanField(required=False)


class EstablishmentDetailView(TenantAPIView):
    permission_classes = [IsAuthenticated]
    allow_read_when_suspended = True

    def get_permissions(self):
        perms = super().get_permissions()
        if self.request.method not in ("GET", "HEAD", "OPTIONS"):
            perms.append(IsOwner())
        return perms

    def _get(self, pk):
        try:
            return Establishment.objects.filter(id=pk).first()
        except (ValueError, ValidationError):
            return None

    def get(self, request, pk):
        est = self._get(pk)
        if est is None:
            return Response({"error": "not_found", "detail": "Introuvable."}, status=404)
        return Response(establishment_payload(est))

    def patch(self, request, pk):
        est = self._get(pk)
        if est is None:
            return Response({"error": "not_found", "detail": "Introuvable."}, status=404)
        s = EstablishmentUpdateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        before = establishment_payload(est)
        for field, value in s.validated_data.items():
            setattr(est, field, value)
        est.save(update_fields=[*s.validated_data.keys(), "updated_at"])
        audit.record(
            "establishment.updated",
            tenant_id=request.tenant.id,
            actor_id=request.user.id,
            establishment_id=est.id,
            request=request,
            before={k: before[k] for k in s.validated_data},
            after={k: getattr(est, k) for k in s.validated_data},
        )
        return Response(establishment_payload(est))

    def delete(self, request, pk):
        return Response(
            {"error": "forbidden", "detail": "Un établissement ne se supprime pas : désactivez-le."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )


class TenantExportView(TenantAPIView):
    """Export complet des données de l'entreprise (y compris si elle est suspendue)."""

    permission_classes = [IsAuthenticated, IsOwner]
    allow_read_when_suspended = True

    def get(self, request):
        from nexora.accounts.models import Membership

        tenant = request.tenant
        members = Membership.objects.select_related("user").order_by("created_at")
        entries = AuditEntry.objects.filter(tenant_id=tenant.id).order_by("seq")
        audit.record("tenant.exported", tenant_id=tenant.id, actor_id=request.user.id, request=request)
        return Response(
            {
                "format": "nexora-export-v1",
                "tenant": tenant_payload(tenant),
                "establishments": [establishment_payload(e) for e in Establishment.objects.order_by("code")],
                "members": [
                    {
                        "user_id": str(m.user_id),
                        "email": m.user.email,
                        "full_name": m.user.full_name,
                        "role": m.role,
                        "is_active": m.is_active,
                    }
                    for m in members
                ],
                "audit_log": [
                    {
                        "seq": e.seq,
                        "created_at": e.created_at.isoformat(),
                        "action": e.action,
                        "hash": e.hash,
                        "prev_hash": e.prev_hash,
                        "entry": e.entry_json,
                    }
                    for e in entries
                ],
            }
        )
