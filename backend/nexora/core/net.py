"""Adresse IP du client, sans confiance accordée aux en-têtes non vérifiés.

Par défaut (NEXORA_TRUSTED_PROXIES=0), seule l'adresse de connexion (REMOTE_ADDR) est utilisée :
un client ne peut pas choisir son adresse en envoyant X-Forwarded-For.
Si l'application est derrière N reverse proxies de confiance, on prend l'entrée située
N positions avant la fin de la chaîne X-Forwarded-For, ajoutée par le proxy le plus proche.
"""

from django.conf import settings


def client_ip(request) -> str:
    remote = request.META.get("REMOTE_ADDR", "") or ""
    trusted = int(getattr(settings, "NEXORA_TRUSTED_PROXIES", 0) or 0)
    if trusted <= 0:
        return remote
    chain = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
    if len(chain) < trusted:
        return remote
    return chain[-trusted]
