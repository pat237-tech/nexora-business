from django.db import migrations

from nexora.core.rls import FUNCTIONS_SQL, enable_tenant_rls


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]

    operations = [
        migrations.RunSQL(FUNCTIONS_SQL, migrations.RunSQL.noop),
        enable_tenant_rls("establishments"),
        migrations.RunSQL(
            # Établissements : jamais supprimés par l'application (désactivation seulement).
            "REVOKE DELETE ON establishments FROM nexora_app;",
            migrations.RunSQL.noop,
        ),
    ]
