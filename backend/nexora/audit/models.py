"""Journal des actions.

Les colonnes seq, prev_hash, hash et created_at sont calculées par un
déclencheur PostgreSQL : l'application ne peut pas les choisir. La table est
en ajout seul (droits + déclencheurs de blocage).
"""

from django.db import models


class AuditEntry(models.Model):
    id = models.BigAutoField(primary_key=True)
    tenant_id = models.UUIDField(db_index=True)  # entreprise, ou portée plateforme (UUID nul)
    seq = models.BigIntegerField()
    prev_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64)
    created_at = models.DateTimeField()
    actor_id = models.UUIDField(null=True, blank=True)
    action = models.CharField(max_length=100)
    entry_json = models.TextField()

    class Meta:
        db_table = "audit_log"
        constraints = [models.UniqueConstraint(fields=["tenant_id", "seq"], name="audit_log_tenant_seq_uniq")]
        ordering = ["tenant_id", "seq"]

    def __str__(self):
        return f"{self.tenant_id} #{self.seq} {self.action}"


class AuditChainHead(models.Model):
    tenant_id = models.UUIDField(primary_key=True)
    last_seq = models.BigIntegerField()
    last_hash = models.CharField(max_length=64)

    class Meta:
        db_table = "audit_chain_head"

    def __str__(self):
        return f"{self.tenant_id} -> #{self.last_seq}"
