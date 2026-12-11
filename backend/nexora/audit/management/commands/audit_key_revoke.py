import datetime as dt

from django.conf import settings
from django.core.management.base import BaseCommand

from nexora.audit import keys as K


class Command(BaseCommand):
    help = "Révoque une clé (vol ou compromission). Les signatures postérieures seront rejetées."

    def add_arguments(self, parser):
        parser.add_argument("--kid", required=True)
        parser.add_argument("--at", default=None, help="Date ISO de révocation (défaut : maintenant)")

    def handle(self, *args, kid, at, **opts):
        registry = K.KeyRegistry(settings.NEXORA_AUDIT["KEY_REGISTRY_FILE"])
        when = dt.datetime.fromisoformat(at) if at else dt.datetime.now(dt.UTC)
        registry.revoke(kid, when)
        registry.save()
        self.stdout.write(self.style.SUCCESS(f"Clé {kid} révoquée au {when.isoformat()}."))
