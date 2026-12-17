import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from nexora.audit import keys as K


class Command(BaseCommand):
    help = "Reconstitue la clé privée à partir de 2 parts de secours (lues sur l'entrée standard, une par ligne)."

    def add_arguments(self, parser):
        parser.add_argument("--kid", required=True)
        parser.add_argument("--key-file", default=None)

    def handle(self, *args, kid, key_file, **opts):
        parts = [line.strip() for line in sys.stdin if line.strip()]
        if len(parts) < 2:
            raise CommandError("Au moins 2 parts sont nécessaires.")
        try:
            key = K.key_from_seed(K.shamir_combine(parts[:2]))
        except ValueError as exc:
            raise CommandError(f"Parts refusées : {exc}") from exc
        registry = K.KeyRegistry(settings.NEXORA_AUDIT["KEY_REGISTRY_FILE"])
        entry = registry.get(kid)
        if entry is None or entry["public_key"] != K.public_b64(key):
            raise CommandError("Les parts ne reconstituent pas la clé attendue.")
        K.save_private_key(key, key_file or settings.NEXORA_AUDIT["SIGNING_KEY_FILE"])
        self.stdout.write(self.style.SUCCESS(f"Clé {kid} reconstituée."))
