from django.apps import AppConfig
from django.db.backends.signals import connection_created


class CoreConfig(AppConfig):
    name = "nexora.core"
    label = "core"
    verbose_name = "Socle Nexora"

    def ready(self):
        from django.db import connections

        from .guards import install_guard

        connection_created.connect(install_guard, dispatch_uid="nexora_require_transaction")
        # Connexions déjà ouvertes (rare) : on installe aussi le garde-fou.
        for conn in connections.all(initialized_only=True):
            install_guard(None, conn)
