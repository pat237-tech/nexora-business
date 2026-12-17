"""Série 3 — isolation directement dans la base, et non-conservation du contexte d'entreprise."""

import os
import queue
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import psycopg
import pytest
from django.db import transaction

from nexora.core.context import tenant_context
from nexora.core.models import Establishment

from .conftest import app_connect, db_params, establishments_of, register_owner

SET_CTX = "SELECT set_config('app.tenant_id', %s, true)"


@pytest.fixture
def ab(two_tenants):
    return two_tenants


def count_est(cur):
    return cur.execute("SELECT count(*) FROM establishments").fetchone()[0]


def test_no_context_sees_nothing(ab):
    with app_connect() as conn:
        assert count_est(conn.cursor()) == 0
        assert conn.execute("SELECT count(*) FROM memberships").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM tenants").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM audit_log").fetchone()[0] == 0


def test_context_a_sees_only_a(ab):
    a, b = ab
    with app_connect() as conn:
        conn.execute(SET_CTX, [a.tenant_id])
        rows = conn.execute("SELECT DISTINCT tenant_id::text FROM establishments").fetchall()
        assert rows == [(a.tenant_id,)]


def test_insert_for_other_tenant_is_rejected(ab):
    a, b = ab
    with app_connect() as conn:
        conn.execute(SET_CTX, [a.tenant_id])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO establishments (id, tenant_id, code, name, kind, is_active, created_at, updated_at) "
                "VALUES (gen_random_uuid(), %s, 'X9', 'Intrus', 'shop', true, now(), now())",
                [b.tenant_id],
            )


def test_update_cannot_move_row_to_other_tenant(ab):
    a, b = ab
    with app_connect() as conn:
        conn.execute(SET_CTX, [a.tenant_id])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE establishments SET tenant_id = %s", [b.tenant_id])


def test_composite_fk_blocks_cross_tenant_link(ab):
    """Même avec le contexte de l'utilisateur ET celui de l'entreprise A (ce que pose l'application),
    la clé composée interdit de relier une appartenance de A à un établissement de B."""
    a, b = ab
    est_b = establishments_of(b)[0]["id"]
    with app_connect() as conn:
        conn.execute(SET_CTX, [a.tenant_id])
        conn.execute("SELECT set_config('app.user_id', %s, true)", [str(a.user_id)])
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute("UPDATE memberships SET default_establishment_id = %s", [est_b])


# ---------------------------------------------- contexte et connexions réutilisées
def _ctx(cur):
    return cur.execute("SELECT current_setting('app.tenant_id', true)").fetchone()[0] or ""


def test_context_cleared_after_commit(ab):
    a, _ = ab
    with app_connect() as conn:
        with conn.transaction():
            conn.execute(SET_CTX, [a.tenant_id])
            assert count_est(conn.cursor()) == 1
        assert _ctx(conn.cursor()) == ""
        assert count_est(conn.cursor()) == 0


def test_context_cleared_after_rollback(ab):
    a, _ = ab
    with app_connect() as conn:
        with pytest.raises(psycopg.errors.DivisionByZero):
            with conn.transaction():
                conn.execute(SET_CTX, [a.tenant_id])
                conn.execute("SELECT 1/0")
        assert _ctx(conn.cursor()) == ""
        assert count_est(conn.cursor()) == 0


def test_requests_a_then_b_on_same_connection(ab, settings):
    """Avec une connexion persistante, la requête de B ne voit jamais les données de A."""
    a, b = ab
    settings.DATABASES["default"]["CONN_MAX_AGE"] = 600
    from django.db import connections

    connections["default"].close()
    try:
        ra = a.auth().get("/api/tenant/establishments")
        backend_pid_1 = connections["default"].connection.info.backend_pid
        rb = b.auth().get("/api/tenant/establishments")
        backend_pid_2 = connections["default"].connection.info.backend_pid
        assert backend_pid_1 == backend_pid_2  # même connexion physique réutilisée
        assert {e["name"] for e in ra.data["results"]} == {"Akwa"}
        assert {e["name"] for e in rb.data["results"]} == {"Bonamoussadi"}
        with transaction.atomic():
            with connections["default"].cursor() as cur:
                cur.execute("SELECT current_setting('app.tenant_id', true)")
                assert (cur.fetchone()[0] or "") == ""
    finally:
        connections["default"].close()


def test_background_tasks_in_sequence(ab):
    """Même processus, même connexion : une tâche pour A puis une tâche pour B."""
    a, b = ab
    with tenant_context(a.tenant_id):
        names_a = set(Establishment.objects.values_list("name", flat=True))
    with tenant_context(b.tenant_id):
        names_b = set(Establishment.objects.values_list("name", flat=True))
    assert names_a == {"Akwa"} and names_b == {"Bonamoussadi"}


def test_no_session_level_set_in_code():
    """Analyse du code : aucun SET de session, aucun set_config(..., false)."""
    root = Path(__file__).resolve().parents[1] / "nexora"
    offenders = []
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"SET\s+app\.", text, re.I) or re.search(r"set_config\([^)]*false\)", text, re.I):
            offenders.append(str(path))
    assert offenders == []


def test_concurrent_load_never_mixes_tenants():
    """2 000 transactions alternées entre 10 entreprises, sur une réserve de 2 connexions."""
    owners = [register_owner(f"Entreprise {i}", f"o{i}@exemple.cm", f"Site {i}") for i in range(10)]
    expected = {o.tenant_id for o in owners}
    pool: queue.Queue = queue.Queue()
    for _ in range(2):
        pool.put(app_connect())
    errors = []

    def worker(n):
        tid = owners[n % 10].tenant_id
        conn = pool.get()
        try:
            with conn.transaction():
                conn.execute(SET_CTX, [tid])
                seen = {r[0] for r in conn.execute("SELECT tenant_id::text FROM establishments").fetchall()}
            if seen != {tid}:
                errors.append((tid, seen))
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))
        finally:
            pool.put(conn)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(2000)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    while not pool.empty():
        pool.get().close()
    assert errors == []
    assert len(expected) == 10


# ------------------------------------------------------------------ PgBouncer
def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.mark.pgbouncer
@pytest.mark.skipif(shutil.which("pgbouncer") is None, reason="pgbouncer absent")
def test_behind_pgbouncer_transaction_mode(ab):
    a, b = ab
    p = db_params()
    port = _free_port()
    tmp = Path(tempfile.mkdtemp())
    (tmp / "users.txt").write_text(f'"{p["user"]}" "{p["password"]}"\n')
    (tmp / "pgbouncer.ini").write_text(
        f"[databases]\n{p['dbname']} = host={p['host']} port={p['port']} dbname={p['dbname']}\n"
        f"[pgbouncer]\nlisten_addr = 127.0.0.1\nlisten_port = {port}\nauth_type = plain\n"
        f"auth_file = {tmp / 'users.txt'}\npool_mode = transaction\ndefault_pool_size = 1\n"
        f"max_client_conn = 20\nunix_socket_dir =\nlogfile = {tmp / 'pgb.log'}\npidfile = {tmp / 'pgb.pid'}\n"
    )
    cmd = ["pgbouncer", str(tmp / "pgbouncer.ini")]
    if os.geteuid() == 0:  # PgBouncer refuse de tourner en root : compte non privilégié
        shutil.chown(tmp, "postgres")
        for f in tmp.iterdir():
            shutil.chown(f, "postgres")
        cmd = ["pgbouncer", "-u", "postgres", str(tmp / "pgbouncer.ini")]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        kw = {**p, "host": "127.0.0.1", "port": port, "prepare_threshold": None}
        with psycopg.connect(**kw) as c1, psycopg.connect(**kw) as c2:
            with c1.transaction():
                c1.execute(SET_CTX, [a.tenant_id])
                pid1 = c1.execute("SELECT pg_backend_pid()").fetchone()[0]
                assert count_est(c1.cursor()) == 1
            with c2.transaction():
                pid2 = c2.execute("SELECT pg_backend_pid()").fetchone()[0]
                assert pid1 == pid2  # même connexion serveur, autre client
                assert _ctx(c2.cursor()) == ""
                assert count_est(c2.cursor()) == 0
                c2.execute(SET_CTX, [b.tenant_id])
                assert {r[0] for r in c2.execute("SELECT name FROM establishments").fetchall()} == {"Bonamoussadi"}
    finally:
        proc.terminate()
        proc.wait(5)
