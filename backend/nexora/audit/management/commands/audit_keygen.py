import datetime as dt

from django.conf import settings
from django.core.management.base import BaseCommand

from nexora.audit import keys as K


class Command(BaseCommand):
    help = "Crée une nouvelle clé de signature Ed25519 et l'inscrit au registre des clés publiques."

    def add_arguments(self, parser):
        parser.add_argument("--kid", required=True, help="Identifiant de la clé, par exemple k2026-01")
        parser.add_argument("--key-file", default=None)
        parser.add_argument("--split", action="store_true", help="Affiche 3 parts de secours (2 suffisent)")

    def handle(self, *args, kid, key_file, split, **opts):
        cfg = settings.NEXORA_AUDIT
        path = key_file or cfg["SIGNING_KEY_FILE"]
        key = K.generate_private_key()
        registry = K.KeyRegistry(cfg["KEY_REGISTRY_FILE"])
        registry.add(kid, K.public_b64(key), dt.datetime.now(dt.UTC))
        K.save_private_key(key, path)
        registry.save()
        self.stdout.write(self.style.SUCCESS(f"Clé {kid} créée : {path}"))
        self.stdout.write(f"Clé publique : {K.public_b64(key)}")
        if split:
            self.stdout.write("Parts de secours (à confier à 3 personnes ou coffres distincts) :")
            for part in K.shamir_split(K.private_seed(key), 3, 2):
                self.stdout.write(f"  {part}")
