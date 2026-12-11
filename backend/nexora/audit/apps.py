from django.apps import AppConfig


class AuditConfig(AppConfig):
    name = "nexora.audit"
    label = "audit"
    verbose_name = "Journal des actions"
