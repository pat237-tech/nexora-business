"""Points d'API d'authentification.

Principe des réponses d'échec : on renvoie une réponse (et non une exception)
lorsque des écritures doivent être conservées malgré l'échec (compteur de
tentatives, journal), car une exception annulerait la transaction.
"""

from __future__ import annotations

import base64
import io
import logging
from datetime import timedelta

import qrcode
import qrcode.image.svg
from django.conf import settings
from django.contrib.auth import authenticate, password_validation
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.backends import TokenBackend
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
from rest_framework_simplejwt.tokens import RefreshToken

from nexora.audit import service as audit
from nexora.core.api import NexoraAPIView
from nexora.core.context import apply_db_context, set_context
from nexora.core.ids import uuid7
from nexora.core.models import Establishment, Tenant

from .models import Membership, Role, User
from .tokens import (
    clear_refresh_cookie,
    issue_tokens,
    make_mfa_token,
    password_stamp,
    read_mfa_token,
    revoke_all_for_user,
    set_refresh_cookie,
)

logger = logging.getLogger("nexora.accounts")

INVALID_CREDENTIALS = {
    "error": "invalid_credentials",
    "detail": "Identifiants invalides ou compte temporairement verrouillé.",
}


def _err(code, detail, http=status.HTTP_400_BAD_REQUEST):
    return Response({"error": code, "detail": detail}, status=http)


def _audit_in_user_tenants(user, action, request, **kwargs):
    """Journalise une action de compte dans chaque entreprise de l'utilisateur."""
    set_context(None, user.id)
    tenant_ids = list(Membership.of_current_user.filter(is_active=True).values_list("tenant_id", flat=True))
    for tid in tenant_ids:
        apply_db_context(tid, user.id)
        audit.record(action, tenant_id=tid, actor_id=user.id, request=request, **kwargs)
    set_context(None, user.id)


def _default_tenant_id(user):
    set_context(None, user.id)
    m = Membership.of_current_user.filter(is_active=True).order_by("created_at").first()
    return m.tenant_id if m else None


def _token_response(user, tenant_id, http=status.HTTP_200_OK):
    tokens = issue_tokens(user, tenant_id)
    response = Response({"access": tokens["access"], "tenant_id": str(tenant_id) if tenant_id else None}, status=http)
    set_refresh_cookie(response, tokens["refresh"])
    return response


# ---------------------------------------------------------------- inscription
class RegisterSerializer(serializers.Serializer):
    company_name = serializers.CharField(max_length=200)
    niu = serializers.CharField(max_length=40, required=False, allow_blank=True)
    sectors = serializers.ListField(child=serializers.CharField(max_length=40), required=False)
    establishment_name = serializers.CharField(max_length=200)
    full_name = serializers.CharField(max_length=200)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, max_length=200)

    def validate_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        probe = User(email=attrs["email"], full_name=attrs["full_name"])
        try:
            password_validation.validate_password(attrs["password"], user=probe)
        except ValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        return attrs


class RegisterView(NexoraAPIView):
    """Crée une entreprise, son premier établissement et son Propriétaire."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"

    def post(self, request):
        s = RegisterSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if User.objects.filter(email=d["email"]).exists():
            return _err("email_taken", "Cette adresse e-mail est déjà utilisée.")
        tenant_id = uuid7()
        set_context(tenant_id, None)
        tenant = Tenant.objects.create(
            id=tenant_id, name=d["company_name"], niu=d.get("niu", ""), sectors=d.get("sectors", [])
        )
        user = User.objects.create_user(d["email"], d["password"], d["full_name"])
        set_context(tenant_id, user.id)
        est = Establishment.objects.create(code="E01", name=d["establishment_name"])
        Membership.objects.create(user=user, role=Role.OWNER, default_establishment=est)
        tenant.user_count = 1
        tenant.establishment_count = 1
        tenant.save(update_fields=["user_count", "establishment_count", "updated_at"])
        audit.record(
            "tenant.created",
            tenant_id=tenant_id,
            actor_id=user.id,
            request=request,
            after={"name": tenant.name, "niu": tenant.niu, "sectors": tenant.sectors},
        )
        audit.record(
            "establishment.created",
            tenant_id=tenant_id,
            actor_id=user.id,
            establishment_id=est.id,
            request=request,
            after={"code": est.code, "name": est.name},
        )
        audit.record(
            "membership.created",
            tenant_id=tenant_id,
            actor_id=user.id,
            request=request,
            target={"user_id": str(user.id)},
            after={"role": Role.OWNER},
        )
        return Response(
            {"tenant_id": str(tenant_id), "mfa_required": "setup", "mfa_token": make_mfa_token(user, "setup")},
            status=status.HTTP_201_CREATED,
        )


# ------------------------------------------------------------------ connexion
class LoginView(NexoraAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        email = str(request.data.get("email", "")).strip().lower()
        password = str(request.data.get("password", ""))
        now = timezone.now()
        user = User.objects.filter(email=email).first() if email else None
        if user is not None and user.is_locked(now):
            _audit_in_user_tenants(user, "auth.login_refused_locked", request)
            return Response(INVALID_CREDENTIALS, status=status.HTTP_401_UNAUTHORIZED)
        authed = authenticate(request, email=email, password=password)
        if authed is None:
            if user is not None:
                user.failed_login_count += 1
                threshold = settings.NEXORA_LOCKOUT_THRESHOLD
                if user.failed_login_count % threshold == 0:
                    rounds = user.failed_login_count // threshold
                    minutes = min(settings.NEXORA_LOCKOUT_BASE_MINUTES * 2 ** (rounds - 1), 24 * 60)
                    user.locked_until = now + timedelta(minutes=minutes)
                user.save(update_fields=["failed_login_count", "locked_until"])
                _audit_in_user_tenants(
                    user,
                    "auth.login_failed",
                    request,
                    after={
                        "failed_count": user.failed_login_count,
                        "locked_until": user.locked_until.isoformat() if user.locked_until else None,
                    },
                )
            return Response(INVALID_CREDENTIALS, status=status.HTTP_401_UNAUTHORIZED)
        if authed.failed_login_count or authed.locked_until:
            authed.failed_login_count = 0
            authed.locked_until = None
            authed.save(update_fields=["failed_login_count", "locked_until"])
        has_totp = TOTPDevice.objects.filter(user=authed, confirmed=True).exists()
        stage = "verify" if has_totp else "setup"
        _audit_in_user_tenants(authed, "auth.password_ok", request, after={"next": f"mfa_{stage}"})
        return Response({"mfa_required": stage, "mfa_token": make_mfa_token(authed, stage)})


class _MfaBase(NexoraAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def _user_for(self, request, stage):
        data = read_mfa_token(str(request.data.get("mfa_token", "")))
        if not data or data.get("stage") != stage:
            return None
        user = User.objects.filter(pk=data["uid"], is_active=True).first()
        if user is None or user.is_locked():
            return None
        return user


class TotpSetupView(_MfaBase):
    """Prépare la double authentification : secret et QR code à scanner."""

    def post(self, request):
        user = self._user_for(request, "setup")
        if user is None:
            return _err("invalid_mfa_token", "Session de vérification expirée.", status.HTTP_401_UNAUTHORIZED)
        if TOTPDevice.objects.filter(user=user, confirmed=True).exists():
            return _err("mfa_already_configured", "La double authentification est déjà configurée.")
        TOTPDevice.objects.filter(user=user, confirmed=False).delete()
        device = TOTPDevice.objects.create(user=user, name="Application d'authentification", confirmed=False)
        uri = device.config_url
        img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage)
        buf = io.BytesIO()
        img.save(buf)
        return Response(
            {
                "otpauth_uri": uri,
                "secret": base64.b32encode(device.bin_key).decode("ascii"),
                "qr_svg": buf.getvalue().decode("utf-8"),
            }
        )


class TotpConfirmView(_MfaBase):
    def post(self, request):
        user = self._user_for(request, "setup")
        if user is None:
            return _err("invalid_mfa_token", "Session de vérification expirée.", status.HTTP_401_UNAUTHORIZED)
        device = TOTPDevice.objects.filter(user=user, confirmed=False).order_by("-id").first()
        code = str(request.data.get("code", "")).strip()
        if device is None or not device.verify_token(code):
            _audit_in_user_tenants(user, "auth.mfa_setup_failed", request)
            return _err("invalid_code", "Code incorrect.", status.HTTP_401_UNAUTHORIZED)
        device.confirmed = True
        device.save(update_fields=["confirmed"])
        _audit_in_user_tenants(user, "auth.mfa_enabled", request)
        tenant_id = _default_tenant_id(user)
        _audit_in_user_tenants(user, "auth.login_succeeded", request)
        return _token_response(user, tenant_id)


class TotpVerifyView(_MfaBase):
    def post(self, request):
        user = self._user_for(request, "verify")
        if user is None:
            return _err("invalid_mfa_token", "Session de vérification expirée.", status.HTTP_401_UNAUTHORIZED)
        code = str(request.data.get("code", "")).strip()
        device = TOTPDevice.objects.filter(user=user, confirmed=True).first()
        if device is None or not device.verify_token(code):
            _audit_in_user_tenants(user, "auth.mfa_failed", request)
            return _err("invalid_code", "Code incorrect.", status.HTTP_401_UNAUTHORIZED)
        _audit_in_user_tenants(user, "auth.login_succeeded", request)
        return _token_response(user, _default_tenant_id(user))


# ----------------------------------------------------------- session & jetons
def _read_refresh_cookie(request):
    return request.COOKIES.get(settings.NEXORA_REFRESH_COOKIE["name"], "")


def _decode_refresh(raw):
    backend = TokenBackend(settings.SIMPLE_JWT["ALGORITHM"], signing_key=settings.SIMPLE_JWT["SIGNING_KEY"])
    payload = backend.decode(raw, verify=True)
    if payload.get("token_type") != "refresh":
        raise TokenError("Type de jeton invalide.")
    return payload


class RefreshView(NexoraAPIView):
    """Renouvelle la session. Un jeton déjà utilisé révèle un vol : toutes les sessions sont fermées."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        raw = _read_refresh_cookie(request)
        unauthorized = _err("session_expired", "Session expirée.", status.HTTP_401_UNAUTHORIZED)
        if not raw:
            return unauthorized
        try:
            payload = _decode_refresh(raw)
        except Exception:
            clear_refresh_cookie(unauthorized)
            return unauthorized
        user = User.objects.filter(pk=payload.get("sub"), is_active=True).first()
        if user is None:
            return unauthorized
        if BlacklistedToken.objects.filter(token__jti=payload.get("jti")).exists():
            revoked = revoke_all_for_user(user)
            _audit_in_user_tenants(user, "auth.refresh_reuse_detected", request, after={"revoked": revoked})
            response = _err(
                "token_reuse", "Session révoquée par sécurité. Reconnectez-vous.", status.HTTP_401_UNAUTHORIZED
            )
            clear_refresh_cookie(response)
            return response
        if payload.get("pwd") != password_stamp(user):
            return unauthorized
        tenant_id = payload.get("tid")
        if tenant_id:
            set_context(None, user.id)
            if not Membership.of_current_user.filter(tenant_id=tenant_id, is_active=True).exists():
                tenant_id = _default_tenant_id(user)
        RefreshToken(raw).blacklist()
        return _token_response(user, tenant_id)


class LogoutView(NexoraAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        raw = _read_refresh_cookie(request)
        if raw:
            try:
                payload = _decode_refresh(raw)
                RefreshToken(raw).blacklist()
                user = User.objects.filter(pk=payload.get("sub")).first()
                if user:
                    _audit_in_user_tenants(user, "auth.logout", request)
            except Exception:  # noqa: BLE001 - jeton déjà invalide : la déconnexion réussit quand même
                logger.info("Déconnexion avec un jeton déjà invalide")
        response = Response(status=status.HTTP_204_NO_CONTENT)
        clear_refresh_cookie(response)
        return response


class MeView(NexoraAPIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        memberships = Membership.of_current_user.filter(is_active=True).select_related("tenant").order_by("created_at")
        return Response(
            {
                "id": str(user.id),
                "email": user.email,
                "full_name": user.full_name,
                "is_platform_admin": user.is_platform_admin,
                "active_tenant_id": request.auth.get("tid"),
                "memberships": [
                    {
                        "tenant_id": str(m.tenant_id),
                        "tenant_name": m.tenant.name,
                        "tenant_status": m.tenant.status,
                        "role": m.role,
                    }
                    for m in memberships
                ],
            }
        )


class SwitchTenantView(NexoraAPIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        tenant_id = str(request.data.get("tenant_id", ""))
        try:
            ok = Membership.of_current_user.filter(tenant_id=tenant_id, is_active=True).exists()
        except (ValueError, ValidationError):
            ok = False
        if not ok:
            return _err("forbidden", "Vous n'êtes pas membre de cette entreprise.", status.HTTP_403_FORBIDDEN)
        raw = _read_refresh_cookie(request)
        if raw:
            try:
                RefreshToken(raw).blacklist()
            except TokenError:
                pass
        apply_db_context(tenant_id, request.user.id)
        audit.record("auth.tenant_switched", tenant_id=tenant_id, actor_id=request.user.id, request=request)
        return _token_response(request.user, tenant_id)


# -------------------------------------------------------- mot de passe oublié
class PasswordForgotView(NexoraAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request):
        email = str(request.data.get("email", "")).strip().lower()
        user = User.objects.filter(email=email, is_active=True).first() if email else None
        if user is not None:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            link = f"{settings.NEXORA_FRONTEND_URL}/reinitialisation?uid={uid}&token={token}"
            try:
                send_mail(
                    "Nexora Business — réinitialisation du mot de passe",
                    "Bonjour,\n\nPour choisir un nouveau mot de passe, ouvrez ce lien (valable peu de temps) :\n"
                    f"{link}\n\nSi vous n'êtes pas à l'origine de cette demande, ignorez ce message.\n",
                    None,
                    [user.email],
                )
            except Exception:  # noqa: BLE001 - l'échec d'envoi ne doit rien révéler au demandeur
                logger.exception("Envoi de l'e-mail de réinitialisation impossible")
            _audit_in_user_tenants(user, "auth.password_reset_requested", request)
        return Response(
            {"detail": "Si un compte correspond à cette adresse, un e-mail a été envoyé."},
            status=status.HTTP_202_ACCEPTED,
        )


class PasswordResetView(NexoraAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request):
        invalid = _err("invalid_link", "Lien invalide ou expiré.")
        try:
            uid = force_str(urlsafe_base64_decode(str(request.data.get("uid", ""))))
            user = User.objects.filter(pk=uid, is_active=True).first()
        except (ValueError, ValidationError, TypeError):
            user = None
        if user is None or not default_token_generator.check_token(user, str(request.data.get("token", ""))):
            return invalid
        password = str(request.data.get("password", ""))
        try:
            password_validation.validate_password(password, user=user)
        except ValidationError as exc:
            return Response({"error": "invalid_password", "password": list(exc.messages)}, status=400)
        user.set_password(password)
        user.password_changed_at = timezone.now()
        user.failed_login_count = 0
        user.locked_until = None
        user.save(update_fields=["password", "password_changed_at", "failed_login_count", "locked_until"])
        revoked = revoke_all_for_user(user)
        _audit_in_user_tenants(user, "auth.password_reset_completed", request, after={"revoked_sessions": revoked})
        return Response({"detail": "Mot de passe modifié. Vous pouvez vous connecter."})


class DefaultEstablishmentView(NexoraAPIView):
    """Choix de l'établissement par défaut du membre, dans l'entreprise active."""

    tenant_required = True
    permission_classes = [IsAuthenticated]

    def put(self, request):
        est_id = str(request.data.get("establishment_id", ""))
        try:
            est = Establishment.objects.filter(id=est_id).first()
        except (ValueError, ValidationError):
            est = None
        if est is None:
            return _err("not_found", "Établissement introuvable.", status.HTTP_404_NOT_FOUND)
        membership = request.membership
        before = str(membership.default_establishment_id) if membership.default_establishment_id else None
        membership.default_establishment_id = est.id
        try:
            with transaction.atomic():
                membership.save(update_fields=["default_establishment"])
        except IntegrityError:
            return _err("not_found", "Établissement introuvable.", status.HTTP_404_NOT_FOUND)
        audit.record(
            "membership.default_establishment_changed",
            tenant_id=request.tenant.id,
            actor_id=request.user.id,
            request=request,
            before={"establishment_id": before},
            after={"establishment_id": str(est.id)},
        )
        return Response({"default_establishment_id": str(est.id)})
