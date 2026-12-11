"""Modèles du socle multi-entreprises.

Toute table métier hérite de TenantScopedModel : colonne `tenant_id`,
filtre applicatif automatique, et politique RLS posée par migration.
"""

from django.db import models

from .context import require_tenant_id
from .ids import uuid7


class TenantStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspendue"


class Tenant(models.Model):
    """Entreprise cliente. Table protégée par RLS (visible par ses seuls membres)."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    name = models.CharField("raison sociale", max_length=200)
    niu = models.CharField("numéro d'identifiant unique (NIU)", max_length=40, blank=True)
    sectors = models.JSONField("secteurs d'activité", default=list, blank=True)
    currency = models.CharField(max_length=3, default="XAF")
    status = models.CharField(max_length=16, choices=TenantStatus.choices, default=TenantStatus.ACTIVE)
    suspended_at = models.DateTimeField(null=True, blank=True)
    suspension_reason = models.CharField(max_length=500, blank=True)
    # Métadonnées lisibles par la console Nexora (aucune donnée commerciale).
    user_count = models.PositiveIntegerField(default=0)
    establishment_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tenants"

    def __str__(self):
        return self.name

    @property
    def is_suspended(self) -> bool:
        return self.status == TenantStatus.SUSPENDED


class TenantScopedQuerySet(models.QuerySet):
    pass


class TenantManager(models.Manager.from_queryset(TenantScopedQuerySet)):
    """Filtre automatiquement sur l'entreprise active ; refuse s'il n'y en a pas."""

    def get_queryset(self):
        return super().get_queryset().filter(tenant_id=require_tenant_id())


class TenantScopedModel(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, db_column="tenant_id", editable=False)

    objects = TenantManager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        tenant_id = require_tenant_id()
        if self.tenant_id is None:
            self.tenant_id = tenant_id
        elif self.tenant_id != tenant_id:
            raise PermissionError("Écriture refusée : l'objet appartient à une autre entreprise.")
        super().save(*args, **kwargs)


class Establishment(TenantScopedModel):
    """Établissement (boutique, entrepôt, dépôt) d'une entreprise."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, default="shop")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "establishments"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="establishments_tenant_code_uniq"),
            # Cible des clés étrangères composées (tenant_id, id).
            models.UniqueConstraint(fields=["tenant", "id"], name="establishments_tenant_id_id_uniq"),
        ]

    def __str__(self):
        return f"{self.code} — {self.name}"
