"""Série 11 — coût en performance des politiques RLS.

Compare, sur un jeu de données fictif, la même requête exécutée :
- par le rôle applicatif (RLS active) avec le contexte d'une entreprise ;
- par le superutilisateur (RLS ignorée) avec un filtre WHERE équivalent.
Le résultat est écrit dans var/perf-rls.json.
"""

import json
import statistics
import time
import uuid
from pathlib import Path

import pytest

from .conftest import app_connect, superuser_connect

TENANTS = 200
EST_PER_TENANT = 50
AUDIT_PER_TENANT = 500


def _seed():
    with superuser_connect() as conn:
        conn.execute("SET session_replication_role = replica")
        tids = [str(uuid.uuid4()) for _ in range(TENANTS)]
        with conn.cursor().copy(
            "COPY tenants (id, name, niu, sectors, currency, status, suspension_reason, "
            "user_count, establishment_count, created_at, updated_at) FROM STDIN"
        ) as cp:
            for i, t in enumerate(tids):
                cp.write_row(
                    [t, f"Entreprise {i}", "", "[]", "XAF", "active", "", 1, EST_PER_TENANT, "2026-01-01", "2026-01-01"]
                )
        with conn.cursor().copy(
            "COPY establishments (id, tenant_id, code, name, kind, is_active, created_at, updated_at) FROM STDIN"
        ) as cp:
            for t in tids:
                for j in range(EST_PER_TENANT):
                    cp.write_row(
                        [str(uuid.uuid4()), t, f"E{j:03d}", f"Site {j}", "shop", True, "2026-01-01", "2026-01-01"]
                    )
        with conn.cursor().copy(
            "COPY audit_log (tenant_id, seq, prev_hash, hash, created_at, action, entry_json) FROM STDIN"
        ) as cp:
            for t in tids:
                for s in range(1, AUDIT_PER_TENANT + 1):
                    cp.write_row([t, s, "0" * 64, "0" * 64, "2026-01-01", "perf", "{}"])
        conn.execute("ANALYZE")
        return tids


def _timeit(fn, n=200):
    samples = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000)
    return {"median_ms": round(statistics.median(samples), 3), "p95_ms": round(sorted(samples)[int(n * 0.95)], 3)}


@pytest.mark.perf
def test_rls_overhead_is_acceptable():
    tids = _seed()
    target = tids[len(tids) // 2]
    queries = {
        "establishments": "SELECT id, code, name FROM establishments {where} ORDER BY code",
        "audit_last_100": "SELECT seq, action FROM audit_log {where} ORDER BY seq DESC LIMIT 100",
    }
    results = {}
    with app_connect() as app, superuser_connect() as su:
        for name, sql in queries.items():

            def with_rls():
                with app.transaction():
                    app.execute("SELECT set_config('app.tenant_id', %s, true)", [target])
                    app.execute(sql.format(where="")).fetchall()

            def without_rls():
                su.execute(sql.format(where="WHERE tenant_id = %s"), [target]).fetchall()

            r_rls, r_plain = _timeit(with_rls), _timeit(without_rls)
            results[name] = {
                "avec_rls": r_rls,
                "sans_rls": r_plain,
                "surcout_ms": round(r_rls["median_ms"] - r_plain["median_ms"], 3),
            }
    results["volume"] = {
        "entreprises": TENANTS,
        "etablissements": TENANTS * EST_PER_TENANT,
        "entrees_journal": TENANTS * AUDIT_PER_TENANT,
    }
    out = Path(__file__).resolve().parents[1] / "var" / "perf-rls.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False))
    print(json.dumps(results, indent=2, ensure_ascii=False))
    for name in queries:
        # Seuil d'alerte : la requête protégée reste sous 20 ms en médiane sur ce volume.
        assert results[name]["avec_rls"]["median_ms"] < 20, results
