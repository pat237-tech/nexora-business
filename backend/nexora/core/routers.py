class MigrationRouter:
    """Les migrations ne s'exécutent que par la connexion 'migrator' (rôle propriétaire)."""

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        return db == "migrator"
