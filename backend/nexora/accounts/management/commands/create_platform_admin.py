import getpass
import os

from django.contrib.auth import password_validation
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from nexora.accounts.models import User


class Command(BaseCommand):
    help = "Crée un compte d'administration Nexora (console). Mot de passe demandé ou lu dans NEXORA_ADMIN_PASSWORD."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--full-name", required=True)

    def handle(self, *args, email, full_name, **opts):
        password = os.environ.get("NEXORA_ADMIN_PASSWORD") or getpass.getpass("Mot de passe : ")
        probe = User(email=email, full_name=full_name)
        try:
            password_validation.validate_password(password, user=probe)
        except Exception as exc:  # noqa: BLE001
            raise CommandError(f"Mot de passe refusé : {exc}") from exc
        # Seul le rôle de migration (propriétaire des tables) peut poser is_platform_admin :
        # l'application, même compromise, ne peut pas créer d'administrateur Nexora.
        with transaction.atomic(using="migrator"):
            manager = User.objects.db_manager("migrator")
            if manager.filter(email=email.lower()).exists():
                raise CommandError("Cette adresse existe déjà.")
            manager.create_platform_admin(email, password, full_name)
        self.stdout.write(
            self.style.SUCCESS("Compte créé. La double authentification sera demandée à la première connexion.")
        )
