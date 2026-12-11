from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from nexora.audit import keys as K
from nexora.audit.checkpoints import checkpoint_all
from nexora.audit.store import default_store


class Command(BaseCommand):
    help = "Signe les nouvelles entrées du journal et les dépose dans le stockage verrouillé (toutes les 15 min)."

    def handle(self, *args, **opts):
        cfg = settings.NEXORA_AUDIT
        registry = K.KeyRegistry(cfg["KEY_REGISTRY_FILE"])
        kid = registry.current_kid()
        if not kid:
            raise CommandError("Aucune clé active dans le registre : lancez audit_keygen.")
        key = K.load_private_key(cfg["SIGNING_KEY_FILE"])
        if registry.get(kid)["public_key"] != K.public_b64(key):
            raise CommandError("La clé privée ne correspond pas à la clé active du registre.")
        docs = checkpoint_all(default_store(), key, kid)
        for d in docs:
            self.stdout.write(f"{d['scope']} : entrées {d['from_seq']} à {d['to_seq']} signées ({kid})")
        self.stdout.write(self.style.SUCCESS(f"{len(docs)} point(s) de contrôle créé(s)."))
