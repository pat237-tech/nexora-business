"""Points de contrôle signés et vérification indépendante du journal.

Ces fonctions s'exécutent avec la connexion 'auditor' (lecture seule) et la clé
de signature, idéalement sur le site B, hors de portée de l'administrateur de la base.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
from dataclasses import dataclass, field

from django.db import connections, transaction

from nexora.core.context import apply_db_context
from nexora.core.ids import PLATFORM_SCOPE

from . import keys as K
from .canonical import ZERO_HASH, canonical_json, entry_hash, epoch_us, merkle_root

ALIAS = "auditor"


# ------------------------------------------------------------ lecture en base
def list_scopes() -> list[str]:
    with transaction.atomic(using=ALIAS):
        apply_db_context(None, None, using=ALIAS)
        with connections[ALIAS].cursor() as cur:
            cur.execute("SELECT id::text FROM tenants ORDER BY created_at")
            scopes = [r[0] for r in cur.fetchall()]
    return [str(PLATFORM_SCOPE), *scopes]


def load_entries(scope: str, after_seq: int = 0) -> tuple[list[dict], dict | None]:
    with transaction.atomic(using=ALIAS):
        apply_db_context(scope, None, using=ALIAS)
        with connections[ALIAS].cursor() as cur:
            cur.execute(
                "SELECT seq, prev_hash, hash, created_at, actor_id::text, action, entry_json "
                "FROM audit_log WHERE tenant_id = %s AND seq > %s ORDER BY seq",
                [scope, after_seq],
            )
            rows = cur.fetchall()
            cur.execute("SELECT last_seq, last_hash FROM audit_chain_head WHERE tenant_id = %s", [scope])
            head = cur.fetchone()
    entries = [
        {
            "seq": r[0],
            "prev_hash": r[1],
            "hash": r[2],
            "created_us": epoch_us(r[3]),
            "created_at": r[3],
            "actor_id": r[4],
            "action": r[5],
            "entry_json": r[6],
        }
        for r in rows
    ]
    return entries, ({"last_seq": head[0], "last_hash": head[1]} if head else None)


def _public_entry(e: dict) -> dict:
    return {k: e[k] for k in ("seq", "prev_hash", "hash", "created_us", "actor_id", "action", "entry_json")}


# ------------------------------------------------------------ points de contrôle
def _prefix(scope: str) -> str:
    return f"checkpoints/{scope}/"


def _key(scope: str, to_seq: int) -> str:
    return f"{_prefix(scope)}{to_seq:012d}.json"


def _parse(raw: bytes) -> dict:
    return json.loads(raw.decode("utf-8"))


def latest_checkpoint(store, scope: str):
    keys = store.list(_prefix(scope))
    if not keys:
        return None, None
    raw = store.get(keys[-1])
    return _parse(raw), hashlib.sha256(raw).hexdigest()


def create_checkpoint(store, signing_key, kid: str, scope: str, *, now=None) -> dict | None:
    """Signe les entrées écrites depuis le dernier point de contrôle de cette portée."""
    now = now or dt.datetime.now(dt.UTC)
    prev, prev_digest = latest_checkpoint(store, scope)
    from_seq = prev["doc"]["to_seq"] + 1 if prev else 1
    entries, head = load_entries(scope, after_seq=from_seq - 1)
    if not entries:
        return None
    doc = {
        "version": 1,
        "scope": scope,
        "from_seq": from_seq,
        "to_seq": entries[-1]["seq"],
        "last_hash": entries[-1]["hash"],
        "merkle_root": merkle_root([e["hash"] for e in entries]),
        "entries": [_public_entry(e) for e in entries],
        "prev_checkpoint_sha256": prev_digest,
        "created_at": now.isoformat(),
        "kid": kid,
    }
    if prev and prev["doc"]["kid"] != kid:
        doc["transition_from_kid"] = prev["doc"]["kid"]
    signature = K.sign(signing_key, canonical_json(doc).encode("utf-8"))
    store.put_once(_key(scope, doc["to_seq"]), canonical_json({"doc": doc, "sig": signature}).encode("utf-8"))
    return doc


def checkpoint_all(store, signing_key, kid: str) -> list[dict]:
    return [d for scope in list_scopes() if (d := create_checkpoint(store, signing_key, kid, scope))]


# ------------------------------------------------------------ vérification
@dataclass
class Report:
    anomalies: list[dict] = field(default_factory=list)
    scopes: dict = field(default_factory=dict)

    def add(self, scope, kind, detail, seq_from=None, seq_to=None):
        self.anomalies.append({"scope": scope, "type": kind, "detail": detail, "seq_from": seq_from, "seq_to": seq_to})

    @property
    def ok(self) -> bool:
        return not self.anomalies

    def as_dict(self):
        return {"ok": self.ok, "anomalies": self.anomalies, "scopes": self.scopes}


def _key_valid_for(registry: K.KeyRegistry, kid: str, signed_at: dt.datetime, written_at: dt.datetime | None):
    entry = registry.get(kid)
    if entry is None:
        return None, "clé inconnue"
    if signed_at < dt.datetime.fromisoformat(entry["valid_from"]):
        return None, "signature antérieure à la mise en service de la clé"
    if entry["revoked_at"]:
        revoked_at = dt.datetime.fromisoformat(entry["revoked_at"])
        if signed_at >= revoked_at:
            return None, "signé après la révocation de la clé"
        if written_at is not None and written_at >= revoked_at:
            return None, "écrit dans le stockage après la révocation de la clé"
    return entry, None


def verify_scope(store, registry: K.KeyRegistry, scope: str, report: Report) -> None:
    entries, head = load_entries(scope)
    by_seq = {e["seq"]: e for e in entries}
    # 1. Chaîne en base : continuité, liens et empreintes recalculées.
    prev_hash = ZERO_HASH
    for idx, e in enumerate(entries, start=1):
        if e["seq"] != idx:
            report.add(scope, "sequence_gap", f"numéro attendu {idx}, trouvé {e['seq']}", idx, e["seq"])
            break
        if e["prev_hash"] != prev_hash:
            report.add(scope, "broken_link", "lien vers l'entrée précédente rompu", e["seq"], e["seq"])
        recomputed = entry_hash(e["prev_hash"], e["seq"], scope, e["created_at"], e["entry_json"])
        if recomputed != e["hash"]:
            report.add(scope, "hash_mismatch", "empreinte recalculée différente", e["seq"], e["seq"])
        try:
            payload = json.loads(e["entry_json"])
            if payload.get("action") != e["action"] or (payload.get("actor_id") or None) != (e["actor_id"] or None):
                report.add(scope, "column_mismatch", "colonnes différentes du contenu signé", e["seq"], e["seq"])
        except ValueError:
            report.add(scope, "invalid_json", "contenu illisible", e["seq"], e["seq"])
        prev_hash = e["hash"]
    last_seq = entries[-1]["seq"] if entries else 0
    if head and (head["last_seq"] != last_seq or (entries and head["last_hash"] != entries[-1]["hash"])):
        report.add(
            scope,
            "head_mismatch",
            "la tête de chaîne ne correspond pas à la dernière entrée",
            min(head["last_seq"], last_seq) + 1,
            max(head["last_seq"], last_seq),
        )

    # 2. Points de contrôle signés, stockés hors de la base.
    covered_to, prev_digest, prev_doc = 0, None, None
    chain_readable = True
    # Point de contrôle supprimé (marqueur de suppression) : il disparaît de la liste, il faut le signaler ici.
    for key in store.deleted_keys(_prefix(scope)):
        report.add(scope, "checkpoint_deleted", f"{key} : supprimé (marqueur de suppression)", None, None)
    for key in store.list(_prefix(scope)):
        if store.version_count(key) > 1:
            # Un point de contrôle écrit une seule fois ne doit avoir qu'une version. Plusieurs versions =
            # réécriture (même si la nouvelle version est valide), à signaler.
            report.add(scope, "checkpoint_overwritten", f"{key} : {store.version_count(key)} versions", None, None)
        raw = store.get(key)
        try:
            cp = _parse(raw)
            doc, sig = cp["doc"], cp["sig"]
            signed_at = dt.datetime.fromisoformat(doc["created_at"])
            from_seq, to_seq = int(doc["from_seq"]), int(doc["to_seq"])
            if not isinstance(doc["entries"], list):
                raise TypeError("entries")
        except (ValueError, KeyError, TypeError, AttributeError):
            report.add(scope, "checkpoint_unreadable", f"{key} : contenu illisible ou incomplet", None, None)
            chain_readable = False  # sans ce point, la couverture suivante n'est plus fiable
            break
        written_at = store.written_at(key)
        if key != _key(scope, to_seq):
            report.add(scope, "checkpoint_name_mismatch", f"{key} : nom différent de la plage signée", from_seq, to_seq)
        if doc.get("scope") != scope:
            report.add(scope, "checkpoint_scope_mismatch", f"{key} : signé pour une autre portée", from_seq, to_seq)
        keyinfo, why = _key_valid_for(registry, doc.get("kid", ""), signed_at, written_at)
        if keyinfo is None:
            report.add(scope, "checkpoint_key_invalid", f"{key} : {why}", from_seq, to_seq)
        elif not K.verify(keyinfo["public_key"], canonical_json(doc).encode("utf-8"), sig):
            report.add(scope, "checkpoint_signature_invalid", key, from_seq, to_seq)
        if doc.get("prev_checkpoint_sha256") != prev_digest:
            report.add(scope, "checkpoint_chain_broken", key, from_seq, to_seq)
        if from_seq != covered_to + 1:
            report.add(scope, "checkpoint_gap", key, covered_to + 1, from_seq - 1)
        if prev_doc and doc.get("kid") != prev_doc.get("kid") and doc.get("transition_from_kid") != prev_doc.get("kid"):
            report.add(scope, "key_transition_undeclared", key, from_seq, to_seq)
        seqs = [ce.get("seq") for ce in doc["entries"]]
        if seqs != list(range(from_seq, to_seq + 1)):
            report.add(scope, "checkpoint_range_invalid", f"{key} : plage et entrées incohérentes", from_seq, to_seq)
        if merkle_root([ce.get("hash", "") for ce in doc["entries"]]) != doc.get("merkle_root"):
            report.add(scope, "checkpoint_merkle_mismatch", key, from_seq, to_seq)
        mismatched = [
            ce["seq"] for ce in doc["entries"] if ce.get("seq") not in by_seq or _public_entry(by_seq[ce["seq"]]) != ce
        ]
        if mismatched:
            report.add(
                scope,
                "db_differs_from_checkpoint",
                f"{len(mismatched)} entrée(s) modifiée(s) ou supprimée(s) en base depuis la signature",
                min(mismatched),
                max(mismatched),
            )
        covered_to, prev_digest, prev_doc = to_seq, hashlib.sha256(raw).hexdigest(), doc
    if chain_readable and covered_to > last_seq:
        report.add(scope, "entries_missing", "des entrées signées n'existent plus en base", last_seq + 1, covered_to)
    report.scopes[scope] = {
        "entries": last_seq,
        "covered_by_checkpoints": covered_to,
        "not_yet_checkpointed": max(0, last_seq - covered_to),
    }


def verify_all(store, registry: K.KeyRegistry) -> Report:
    report = Report()
    for scope in list_scopes():
        verify_scope(store, registry, scope, report)
    return report


def witness_summary(store) -> dict:
    """Résumé quotidien envoyé à un témoin indépendant (e-mail à la direction)."""
    rows = []
    for scope in list_scopes():
        cp, digest = latest_checkpoint(store, scope)
        if cp:
            rows.append({"scope": scope, "to_seq": cp["doc"]["to_seq"], "checkpoint_sha256": digest})
    global_digest = hashlib.sha256(canonical_json(rows).encode("utf-8")).hexdigest()
    return {"date": dt.date.today().isoformat(), "scopes": rows, "global_sha256": global_digest}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")
