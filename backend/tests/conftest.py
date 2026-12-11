"""Infrastructure de test.

- La base nexora_test est recréée à chaque campagne (rôles + droits + migrations).
- Les tests travaillent en conditions réelles : chaque requête est validée en base
  (pas de transaction englobante), pour que la RLS et les contextes se comportent
  comme en production. La base est vidée après chaque test, par le superutilisateur.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import psycopg
import pytest
from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.db import connections, transaction
from django_otp.oath import TOTP
from rest_framework.test import APIClient

REPO = Path(__file__).resolve().parents[2]
SQL_DIR = REPO / "infra" / "db" / "sql"
PASSWORD = "Mot-de-passe-solide-2026"

KEEP_TABLES = {
    "django_migrations",
    "django_content_type",
    "auth_permission",
    "security_ddl_log",
    "security_session_log",
}


def db_params(alias="default"):
    d = settings.DATABASES[alias]
    return {"host": d["HOST"], "port": d["PORT"], "dbname": d["NAME"], "user": d["USER"], "password": d["PASSWORD"]}


def superuser_conninfo(dbname=None):
    d = settings.DATABASES["default"]
    return {
        "host": d["HOST"],
        "port": d["PORT"],
        "dbname": dbname or d["NAME"],
        "user": settings.NEXORA_TEST_SUPERUSER,
        "password": settings.NEXORA_TEST_SUPERUSER_PASSWORD,
    }


def superuser_connect(**kw):
    return psycopg.connect(**superuser_conninfo(), autocommit=True, **kw)


def app_connect(alias="default", **kw):
    return psycopg.connect(**db_params(alias), **kw)


@pytest.fixture(scope="session")
def django_db_setup(django_db_blocker):
    name = settings.DATABASES["default"]["NAME"]
    assert name.endswith("_test"), "Les tests ne tournent que sur une base *_test."
    with psycopg.connect(**superuser_conninfo("postgres"), autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{name}"')
    env = {**os.environ, "PGPASSWORD": settings.NEXORA_TEST_SUPERUSER_PASSWORD}
    d = settings.DATABASES["default"]
    subprocess.run(
        [
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "--no-psqlrc",
            "-q",
            "-h",
            d["HOST"],
            "-p",
            str(d["PORT"]),
            "-U",
            settings.NEXORA_TEST_SUPERUSER,
            "-d",
            name,
            "-v",
            f"dbname={name}",
            "-f",
            str(SQL_DIR / "02-database.sql"),
        ],
        check=True,
        env=env,
        capture_output=True,
    )
    with django_db_blocker.unblock():
        call_command("migrate", database="migrator", verbosity=0)
        for conn in connections.all():
            conn.close()


def _truncate_all():
    with superuser_connect() as conn:
        tables = [r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()]
        to_clear = [t for t in tables if t not in KEEP_TABLES]
        conn.execute("SET session_replication_role = replica")  # contourne les déclencheurs de blocage
        conn.execute("TRUNCATE " + ", ".join(f'"{t}"' for t in to_clear) + " RESTART IDENTITY CASCADE")


@pytest.fixture(autouse=True)
def nexora_db(django_db_setup, django_db_blocker):
    cache.clear()
    with django_db_blocker.unblock():
        yield
        for conn in connections.all():
            conn.close()
        _truncate_all()


@pytest.fixture
def api():
    return APIClient()


# ------------------------------------------------------------------ helpers
def totp_now(secret_b32: str, drift: int = 0) -> str:
    import base64
    import time

    t = TOTP(base64.b32decode(secret_b32), step=30, digits=6)
    t.time = time.time() + 30 * drift
    return f"{t.token():06d}"


def reset_totp_replay(email):
    """Autorise la réutilisation du code courant (protection anti-rejeu) entre deux connexions d'un test."""
    from django_otp.plugins.otp_totp.models import TOTPDevice

    with transaction.atomic():
        TOTPDevice.objects.filter(user__email=email).update(last_t=-1, throttling_failure_count=0)


class Owner:
    def __init__(self, email, tenant_id, access, secret, client):
        self.email = email
        self.tenant_id = tenant_id
        self.access = access
        self.secret = secret
        self.client = client  # garde le cookie de renouvellement

    def auth(self, client=None):
        c = client or APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {self.access}")
        return c


def register_owner(company="Boutique A", email="a@exemple.cm", establishment="Akwa"):
    client = APIClient()
    r = client.post(
        "/api/auth/register",
        {
            "company_name": company,
            "establishment_name": establishment,
            "full_name": "Propriétaire Test",
            "email": email,
            "password": PASSWORD,
            "sectors": ["phones"],
        },
        format="json",
    )
    assert r.status_code == 201, r.content
    mfa = r.data["mfa_token"]
    setup = client.post("/api/auth/totp/setup", {"mfa_token": mfa}, format="json")
    assert setup.status_code == 200, setup.content
    secret = setup.data["secret"]
    conf = client.post("/api/auth/totp/confirm", {"mfa_token": mfa, "code": totp_now(secret)}, format="json")
    assert conf.status_code == 200, conf.content
    return Owner(email, r.data["tenant_id"], conf.data["access"], secret, client)


def login(email, secret, client=None):
    client = client or APIClient()
    reset_totp_replay(email)
    r = client.post("/api/auth/login", {"email": email, "password": PASSWORD}, format="json")
    assert r.status_code == 200, r.content
    v = client.post(
        "/api/auth/totp/verify", {"mfa_token": r.data["mfa_token"], "code": totp_now(secret)}, format="json"
    )
    assert v.status_code == 200, v.content
    return client, v.data["access"]


@pytest.fixture
def two_tenants():
    a = register_owner("Boutique A", "a@exemple.cm", "Akwa")
    b = register_owner("Quincaillerie B", "b@exemple.cm", "Bonamoussadi")
    return a, b


def establishments_of(owner):
    r = owner.auth().get("/api/tenant/establishments")
    assert r.status_code == 200
    return r.data["results"]


def travel(minutes):
    """Avance l'horloge du test (jetons, verrouillage)."""
    import datetime as dt

    import time_machine

    return time_machine.travel(dt.datetime.now(dt.UTC) + dt.timedelta(minutes=minutes), tick=True)


def platform_admin(email="admin@nexora.cm"):
    """Crée un administrateur Nexora et le connecte (double authentification configurée)."""
    from nexora.accounts.models import User

    with transaction.atomic():
        User.objects.create_platform_admin(email, PASSWORD, "Admin Nexora")
    client = APIClient()
    r = client.post("/api/auth/login", {"email": email, "password": PASSWORD}, format="json")
    assert r.status_code == 200 and r.data["mfa_required"] == "setup"
    setup = client.post("/api/auth/totp/setup", {"mfa_token": r.data["mfa_token"]}, format="json")
    conf = client.post(
        "/api/auth/totp/confirm",
        {"mfa_token": r.data["mfa_token"], "code": totp_now(setup.data["secret"])},
        format="json",
    )
    assert conf.status_code == 200, conf.content
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {conf.data['access']}")
    return client
