"""Configuration Django de Nexora Business.

Toute la configuration vient des variables d'environnement (voir .env.example).
Aucune adresse de serveur ni aucun secret n'est écrit dans le code.
"""

from datetime import timedelta
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

NEXORA_ENV = env("NEXORA_ENV", default="development")
SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "drf_spectacular",
    "nexora.core",
    "nexora.accounts",
    "nexora.audit",
    "nexora.platform_console",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "nexora.core.middleware.TenantContextResetMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    }
]


def _db(user_var, password_var, *, atomic, role=None):
    """Connexion d'un rôle. Identifiants vides si le service ne possède pas ce rôle :
    Django ne se connecte qu'à l'utilisation, donc un service sans ce rôle démarre quand même
    et échoue seulement s'il tente d'utiliser une connexion qui ne lui appartient pas."""
    options = {"application_name": "nexora-business"}
    if role:
        options["options"] = f"-c role={role}"
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("NEXORA_DB_NAME", default="nexora"),
        "HOST": env("NEXORA_DB_HOST", default="localhost"),
        "PORT": env("NEXORA_DB_PORT", default="5432"),
        "USER": env(user_var, default=""),
        "PASSWORD": env(password_var, default=""),
        "ATOMIC_REQUESTS": atomic,
        "CONN_MAX_AGE": env.int("NEXORA_DB_CONN_MAX_AGE", default=60),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": options,
        "TEST": {"NAME": env("NEXORA_TEST_DB_NAME", default="nexora_test")},
    }


# Quatre connexions, quatre rôles PostgreSQL distincts (voir docs/architecture.md).
DATABASES = {
    # Application : soumise à la RLS, chaque requête HTTP dans une transaction.
    "default": _db("NEXORA_DB_APP_USER", "NEXORA_DB_APP_PASSWORD", atomic=True),
    # Migrations : prend le rôle propriétaire, lancées manuellement.
    "migrator": _db("NEXORA_DB_MIGRATE_USER", "NEXORA_DB_MIGRATE_PASSWORD", atomic=False, role="nexora_owner"),
    # Console Nexora : métadonnées uniquement.
    "platform": _db("NEXORA_DB_PLATFORM_USER", "NEXORA_DB_PLATFORM_PASSWORD", atomic=True),
    # Vérificateur du journal : lecture seule.
    "auditor": _db("NEXORA_DB_AUDITOR_USER", "NEXORA_DB_AUDITOR_PASSWORD", atomic=False),
}
DATABASE_ROUTERS = ["nexora.core.routers.MigrationRouter"]
NEXORA_ENFORCE_ATOMIC_ALIASES = ("default", "platform")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["nexora.accounts.backends.EmailBackend"]

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "full_name")},
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "fr"
LANGUAGES = [("fr", "Français"), ("en", "English")]
TIME_ZONE = "Africa/Douala"
USE_I18N = True
USE_TZ = True

CACHES = {
    "default": {
        "BACKEND": env("NEXORA_CACHE_BACKEND", default="django.core.cache.backends.locmem.LocMemCache"),
        "LOCATION": env("NEXORA_CACHE_LOCATION", default="nexora"),
        "KEY_PREFIX": "nexora",
    }
}

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["nexora.accounts.authentication.NexoraJWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_RATES": {
        "login": env("NEXORA_THROTTLE_LOGIN", default="20/min"),
        "password_reset": env("NEXORA_THROTTLE_PASSWORD_RESET", default="5/hour"),
        "register": env("NEXORA_THROTTLE_REGISTER", default="10/hour"),
    },
    "EXCEPTION_HANDLER": "nexora.core.exceptions.nexora_exception_handler",
    "UNAUTHENTICATED_USER": None,
    # X-Forwarded-For n'est lu que pour un nombre explicite de proxies de confiance.
    "NUM_PROXIES": env.int("NEXORA_TRUSTED_PROXIES", default=0),
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("NEXORA_ACCESS_TOKEN_MINUTES", default=15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("NEXORA_REFRESH_TOKEN_DAYS", default=7)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": False,
    "ALGORITHM": "HS256",
    "SIGNING_KEY": env("NEXORA_JWT_SIGNING_KEY", default=SECRET_KEY),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "sub",
}
NEXORA_REFRESH_COOKIE = {
    "name": "nexora_refresh",
    "path": "/api/auth/",
    "secure": env.bool("NEXORA_COOKIE_SECURE", default=not DEBUG),
    "samesite": "Strict",
}
NEXORA_MFA_TOKEN_SECONDS = 300
# Verrou du mot de passe : par couple (compte, adresse IP), jamais global au compte.
NEXORA_LOCKOUT_THRESHOLD = env.int("NEXORA_LOCKOUT_THRESHOLD", default=5)
NEXORA_LOCKOUT_BASE_MINUTES = env.int("NEXORA_LOCKOUT_BASE_MINUTES", default=15)
NEXORA_LOCKOUT_MAX_MINUTES = env.int("NEXORA_LOCKOUT_MAX_MINUTES", default=60)
# Double authentification : verrou TOTP par compte (les codes de secours restent utilisables).
NEXORA_MFA_MAX_FAILURES = env.int("NEXORA_MFA_MAX_FAILURES", default=5)
NEXORA_MFA_LOCK_BASE_MINUTES = env.int("NEXORA_MFA_LOCK_BASE_MINUTES", default=5)
NEXORA_MFA_LOCK_MAX_MINUTES = env.int("NEXORA_MFA_LOCK_MAX_MINUTES", default=60)
NEXORA_MFA_IP_MAX_FAILURES = env.int("NEXORA_MFA_IP_MAX_FAILURES", default=30)
NEXORA_MFA_IP_WINDOW_SECONDS = env.int("NEXORA_MFA_IP_WINDOW_SECONDS", default=900)
NEXORA_RECOVERY_CODES_COUNT = 10
# Durée de vie d'une configuration TOTP non confirmée : au-delà, elle est remplacée et ne peut plus être confirmée.
NEXORA_TOTP_SETUP_TTL_MINUTES = env.int("NEXORA_TOTP_SETUP_TTL_MINUTES", default=15)
# Nombre de reverse proxies de confiance devant l'application (0 = aucun : REMOTE_ADDR seul).
NEXORA_TRUSTED_PROXIES = env.int("NEXORA_TRUSTED_PROXIES", default=0)

SPECTACULAR_SETTINGS = {"TITLE": "Nexora Business API", "VERSION": "0.1.0-phase1"}

CORS_ALLOWED_ORIGINS = env.list("NEXORA_CORS_ORIGINS", default=["http://localhost:5173"])
CORS_ALLOW_CREDENTIALS = True

MAILERS = {
    "default": {
        "BACKEND": env("NEXORA_EMAIL_BACKEND", default="django.core.mail.backends.smtp.EmailBackend"),
        "OPTIONS": {
            "host": env("NEXORA_EMAIL_HOST", default="localhost"),
            "port": env.int("NEXORA_EMAIL_PORT", default=1025),
        },
    }
}
DEFAULT_FROM_EMAIL = env("NEXORA_EMAIL_FROM", default="Nexora Business <no-reply@nexora.local>")
NEXORA_FRONTEND_URL = env("NEXORA_FRONTEND_URL", default="http://localhost:5173")

# Journal des actions : points de contrôle signés (voir docs/journal-des-actions.md).
NEXORA_AUDIT = {
    "STORE": env("NEXORA_AUDIT_STORE", default="file"),  # file | s3
    "FILE_DIR": env("NEXORA_AUDIT_FILE_DIR", default=str(BASE_DIR / "var" / "audit-checkpoints")),
    "S3_BUCKET": env("NEXORA_AUDIT_S3_BUCKET", default="nexora-audit-checkpoints"),
    "S3_ENDPOINT": env("NEXORA_AUDIT_S3_ENDPOINT", default=None),
    "S3_RETENTION_DAYS": env.int("NEXORA_AUDIT_S3_RETENTION_DAYS", default=3650),
    "SIGNING_KEY_FILE": env("NEXORA_AUDIT_SIGNING_KEY_FILE", default=""),
    "KEY_REGISTRY_FILE": env("NEXORA_AUDIT_KEY_REGISTRY_FILE", default=str(BASE_DIR / "var" / "audit-keys.json")),
    "WITNESS_EMAIL": env("NEXORA_AUDIT_WITNESS_EMAIL", default=""),
}

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_CSP = {"default-src": ["'none'"], "frame-ancestors": ["'none'"]}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("NEXORA_LOG_LEVEL", default="INFO")},
}


def _rate_per_hour(rate: str) -> float:
    """Convertit une limite DRF (« 20/min », « 10/hour ») en requêtes par heure, pour comparaison."""
    count, _, unit = rate.partition("/")
    seconds = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit.strip()[0]]
    return float(count) * 3600 / seconds


# ---------------------------------------------------------------- garde-fou de production
# Un démarrage en production avec une configuration de développement est refusé, plutôt que de tourner en silence.
if NEXORA_ENV == "production":
    _problems = []
    if DEBUG:
        _problems.append("DJANGO_DEBUG doit être faux")
    if "LocMem" in CACHES["default"]["BACKEND"]:
        _problems.append("cache local interdit : les verrous doivent être partagés entre processus (Redis)")
    if not NEXORA_REFRESH_COOKIE["secure"]:
        _problems.append("NEXORA_COOKIE_SECURE doit être vrai (HTTPS obligatoire)")
    if len(SECRET_KEY) < 50 or "changer-moi" in SECRET_KEY:
        _problems.append("DJANGO_SECRET_KEY trop courte ou valeur d'exemple")
    if NEXORA_AUDIT["STORE"] != "s3":
        _problems.append("NEXORA_AUDIT_STORE doit être s3 (stockage verrouillé)")
    # Les limites de débit locales (assouplies pour les tests Docker) ne doivent jamais partir en production.
    for _var, _default in (("NEXORA_THROTTLE_LOGIN", "20/min"), ("NEXORA_THROTTLE_REGISTER", "10/hour")):
        _value = env(_var, default=_default)
        if _rate_per_hour(_value) > _rate_per_hour(_default):
            _problems.append(f"{_var} plus permissive que la valeur de production ({_default})")
    if _problems:
        raise ImproperlyConfigured("Configuration de production refusée : " + " ; ".join(_problems))
