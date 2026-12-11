"""Réglages de test : base dédiée nexora_test, recréée à chaque campagne."""

import os

os.environ["NEXORA_DB_NAME"] = os.environ.get("NEXORA_TEST_DB_NAME", "nexora_test")

from .settings import *  # noqa: E402,F403
from .settings import REST_FRAMEWORK, env  # noqa: E402

NEXORA_ENV = "test"
DEBUG = False
NEXORA_TEST_SUPERUSER = env("NEXORA_TEST_SUPERUSER", default="postgres")
NEXORA_TEST_SUPERUSER_PASSWORD = env("NEXORA_TEST_SUPERUSER_PASSWORD", default="")
REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    "DEFAULT_THROTTLE_RATES": {"login": "1000/min", "password_reset": "1000/min", "register": "1000/min"},
}
for _alias in DATABASES:  # noqa: F405
    DATABASES[_alias]["CONN_MAX_AGE"] = 0  # noqa: F405
MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
