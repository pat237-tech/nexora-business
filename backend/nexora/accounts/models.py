from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils import timezone

from nexora.core.context import current_user_id
from nexora.core.ids import uuid7
from nexora.core.models import Establishment, TenantManager, TenantScopedModel


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password, full_name, **extra):
        if not email:
            raise ValueError("Adresse e-mail obligatoire.")
        user = self.model(email=self.normalize_email(email).lower(), full_name=full_name, **extra)
        user.set_password(password)
        user.password_changed_at = timezone.now()
        user.save(using=self._db)
        return user

    def create_platform_admin(self, email, password, full_name):
        return self.create_user(email, password, full_name, is_platform_admin=True)


class User(AbstractBaseUser):
    """Compte individuel. Un utilisateur peut appartenir à plusieurs entreprises."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    email = models.EmailField("adresse e-mail", unique=True)
    full_name = models.CharField("nom complet", max_length=200)
    is_active = models.BooleanField(default=True)
    is_platform_admin = models.BooleanField(default=False)
    failed_login_count = models.PositiveIntegerField(default=0)  # statistique : échecs de mot de passe, tous réseaux
    mfa_failed_count = models.PositiveIntegerField(default=0)
    mfa_locked_until = models.DateTimeField(null=True, blank=True)
    password_changed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        db_table = "users"

    def __str__(self):
        return self.email

    # Nexora n'utilise pas l'administration Django : aucun accès « staff ».
    @property
    def is_staff(self):
        return False

    @property
    def is_superuser(self):
        return False

    def has_perm(self, perm, obj=None):
        return False

    def has_module_perms(self, app_label):
        return False

    def mfa_is_locked(self, now=None) -> bool:
        now = now or timezone.now()
        return self.mfa_locked_until is not None and self.mfa_locked_until > now


class RecoveryCode(models.Model):
    """Code de secours à usage unique pour la double authentification. Stocké haché (SHA-256)."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="recovery_codes")
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "mfa_recovery_code"
        indexes = [models.Index(fields=["user", "used_at"], name="mfa_recovery_user_idx")]

    def __str__(self):
        return f"Code de secours {self.pk} ({'utilisé' if self.used_at else 'disponible'})"


class Role(models.TextChoices):
    OWNER = "owner", "Propriétaire"
    ADMIN = "admin", "Administrateur"
    MANAGER = "manager", "Responsable"
    SELLER = "seller", "Vendeur"
    CASHIER = "cashier", "Caissier"
    STOCK = "stock", "Gestionnaire de stock"
    ACCOUNTANT = "accountant", "Comptable"


class UserScopedManager(models.Manager):
    """Appartenances de l'utilisateur connecté, toutes entreprises confondues.

    La politique RLS de la table n'autorise que les lignes de l'entreprise
    active ou de l'utilisateur courant : ce gestionnaire ne peut rien voir d'autre.
    """

    def get_queryset(self):
        user_id = current_user_id()
        if user_id is None:
            raise PermissionError("Aucun utilisateur courant.")
        return super().get_queryset().filter(user_id=user_id)


class Membership(TenantScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="memberships")
    role = models.CharField(max_length=20, choices=Role.choices)
    is_active = models.BooleanField(default=True)
    default_establishment = models.ForeignKey(
        Establishment,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True,
        db_constraint=False,  # remplacée par une clé composée (tenant_id, id)
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()
    of_current_user = UserScopedManager()

    class Meta:
        db_table = "memberships"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "user"], name="memberships_tenant_user_uniq"),
        ]
