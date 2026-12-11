import json

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError

from nexora.audit.checkpoints import witness_summary
from nexora.audit.store import default_store


class Command(BaseCommand):
    help = "Envoie le témoin quotidien (empreinte globale des points de contrôle) à la direction."

    def handle(self, *args, **opts):
        summary = witness_summary(default_store())
        body = json.dumps(summary, indent=2, ensure_ascii=False)
        self.stdout.write(body)
        to = settings.NEXORA_AUDIT["WITNESS_EMAIL"]
        if to:
            try:
                send_mail(f"Nexora Business — témoin du journal {summary['date']}", body, None, [to])
            except OSError as exc:
                raise CommandError(f"ALERTE NEXORA : témoin non envoyé à {to} ({exc}).") from exc
            self.stdout.write(self.style.SUCCESS(f"Témoin envoyé à {to}."))
