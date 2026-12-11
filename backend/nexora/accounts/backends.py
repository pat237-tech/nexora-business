from django.contrib.auth.backends import BaseBackend

from .models import User


class EmailBackend(BaseBackend):
    """Authentification par e-mail. Le verrouillage est géré par la vue de connexion."""

    def authenticate(self, request, email=None, password=None, **kwargs):
        if not email or not password:
            return None
        try:
            user = User.objects.get(email=email.strip().lower())
        except User.DoesNotExist:
            User().set_password(password)  # temps de réponse constant
            return None
        if user.check_password(password) and user.is_active:
            return user
        return None

    def get_user(self, user_id):
        return User.objects.filter(pk=user_id, is_active=True).first()
