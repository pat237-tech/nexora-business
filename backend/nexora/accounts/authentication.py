from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import User
from .tokens import password_stamp


class NexoraJWTAuthentication(JWTAuthentication):
    """Jeton d'accès court. Refusé si la double authentification n'a pas été faite,
    si le compte est désactivé, ou si le mot de passe a changé depuis l'émission."""

    def get_user(self, validated_token):
        if validated_token.get("mfa") is not True:
            raise AuthenticationFailed("Double authentification requise.", code="mfa_required")
        user = User.objects.filter(pk=validated_token.get("sub")).first()
        if user is None or not user.is_active:
            raise AuthenticationFailed("Compte inactif ou introuvable.", code="user_inactive")
        if validated_token.get("pwd") != password_stamp(user):
            raise AuthenticationFailed("Session expirée : le mot de passe a changé.", code="password_changed")
        return user
