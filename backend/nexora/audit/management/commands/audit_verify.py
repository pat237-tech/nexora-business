import json
import sys

from django.conf import settings
from django.core.management.base import BaseCommand

from nexora.audit import keys as K
from nexora.audit.checkpoints import verify_all
from nexora.audit.store import default_store


class Command(BaseCommand):
    help = "Vérifie toute la chaîne du journal et la compare aux points de contrôle signés."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true")

    def handle(self, *args, json_output=False, **opts):
        report = verify_all(default_store(), K.KeyRegistry(settings.NEXORA_AUDIT["KEY_REGISTRY_FILE"]))
        if opts.get("json"):
            self.stdout.write(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
        else:
            for scope, info in report.scopes.items():
                self.stdout.write(f"{scope} : {info['entries']} entrées, {info['covered_by_checkpoints']} signées")
            for a in report.anomalies:
                self.stdout.write(
                    self.style.ERROR(
                        f"ANOMALIE {a['type']} — portée {a['scope']} — "
                        f"entrées {a['seq_from']} à {a['seq_to']} : {a['detail']}"
                    )
                )
        if report.ok:
            self.stdout.write(self.style.SUCCESS("Journal intègre."))
        else:
            sys.exit(1)
