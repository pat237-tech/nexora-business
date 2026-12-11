"""Vues de base. Toute vue de l'API hérite de NexoraAPIView.

Ordre des contrôles pour une vue d'entreprise :
1. remise à zéro du contexte (application et base) ;
2. authentification (jeton) ;
3. vérification que l'utilisateur est membre actif de l'entreprise du jeton ;
4. pose du contexte d'entreprise dans la transaction ;
5. règle de suspension.
L'entreprise vient uniquement du jeton signé : aucun en-tête ni paramètre client n'est lu.
"""

from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.views import APIView

from .context import apply_db_context, clear_context, set_context
from .exceptions import NoActiveTenant, TenantSuspended
from .models import Tenant


class NexoraAPIView(APIView):
    tenant_required = False
    allow_read_when_suspended = False

    def initial(self, request, *args, **kwargs):
        # Reprise de APIView.initial, avec la résolution de l'entreprise placée
        # entre l'authentification et le contrôle des permissions.
        clear_context()
        apply_db_context(None, None)  # contexte vide explicite dans cette transaction
        self.format_kwarg = self.get_format_suffix(**kwargs)
        neg = self.perform_content_negotiation(request)
        request.accepted_renderer, request.accepted_media_type = neg
        version, scheme = self.determine_version(request, *args, **kwargs)
        request.version, request.versioning_scheme = version, scheme
        self.perform_authentication(request)
        user = getattr(request, "user", None)
        request.tenant = None
        request.membership = None
        if user is not None and getattr(user, "is_authenticated", False):
            set_context(None, user.id)
            if self.tenant_required:
                self._resolve_tenant(request, user)
        self.check_permissions(request)
        self.check_throttles(request)

    def _resolve_tenant(self, request, user):
        from nexora.accounts.models import Membership

        tid = request.auth.get("tid") if request.auth is not None else None
        if not tid:
            raise NoActiveTenant()
        membership = Membership.of_current_user.filter(tenant_id=tid, is_active=True).first()
        if membership is None:
            raise NoActiveTenant("Vous n'êtes pas membre de cette entreprise.")
        tenant = Tenant.objects.filter(id=tid).first()
        if tenant is None:
            raise NoActiveTenant()
        set_context(tenant.id, user.id)
        request.tenant = tenant
        request.membership = membership
        if tenant.is_suspended:
            allowed = request.method in SAFE_METHODS and self.allow_read_when_suspended and membership.role == "owner"
            if not allowed:
                raise TenantSuspended()


class TenantAPIView(NexoraAPIView):
    tenant_required = True


class IsOwner(BasePermission):
    message = "Action réservée au Propriétaire."

    def has_permission(self, request, view):
        membership = getattr(request, "membership", None)
        return membership is not None and membership.role == "owner"


class IsPlatformAdmin(BasePermission):
    message = "Accès réservé à l'administration Nexora."

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        return bool(user is not None and getattr(user, "is_platform_admin", False))
