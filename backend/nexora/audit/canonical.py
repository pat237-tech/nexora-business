"""Forme normalisée et calculs d'empreintes, partagés par l'application et le vérificateur."""

from __future__ import annotations

import datetime as dt
import hashlib
import json

EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
ZERO_HASH = "0" * 64


def canonical_json(data) -> str:
    """JSON déterministe : clés triées, sans espaces, UTF-8 conservé."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def epoch_us(value: dt.datetime) -> int:
    return (value - EPOCH) // dt.timedelta(microseconds=1)


def entry_hash(prev_hash: str, seq: int, tenant_id, created_at: dt.datetime, entry_json: str) -> str:
    """Même formule que le déclencheur PostgreSQL audit_log_chain()."""
    payload = f"{prev_hash}|{seq}|{tenant_id}|{epoch_us(created_at)}|{entry_json}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def merkle_root(hashes: list[str]) -> str:
    """Racine de Merkle (SHA-256) d'une liste d'empreintes hexadécimales."""
    if not hashes:
        return ZERO_HASH
    level = [bytes.fromhex(h) for h in hashes]
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [hashlib.sha256(level[i] + level[i + 1]).digest() for i in range(0, len(level), 2)]
    return level[0].hex()
