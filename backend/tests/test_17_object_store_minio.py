"""Série 17 — stockage verrouillé contre un VRAI serveur compatible S3 (MinIO).

Ces tests ne sont pas des simulations : ils s'exécutent contre un serveur MinIO réel, avec les identités
créées par infra/minio/init-minio.sh. Ils écrivent sous un préfixe unique « tests/<uuid>/ » dans le bucket
de checkpoints : les objets restent verrouillés pendant la durée de conservation. Ils ne doivent donc JAMAIS
être lancés contre un MinIO de production. Garde-fou : NEXORA_MINIO_TEST_ALLOW=yes et un point d'accès local
ou nommé « minio » (service de CI).

Sans ces variables, la série est IGNORÉE (et le rapport le dit) : elle n'est jamais comptée comme réussie.
"""

import os
import uuid
from urllib.parse import urlparse

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError

from nexora.audit.store import AlreadyExists, DeletionRefused, S3Store

ENV = {
    "endpoint": os.environ.get("NEXORA_MINIO_TEST_ENDPOINT", ""),
    # Identité privilégiée de TEST (optionnelle) : preuve d'absence de suppression sur le bucket de test.
    "priv_key": os.environ.get("NEXORA_MINIO_TEST_PRIVILEGED_ACCESS_KEY", ""),
    "priv_secret": os.environ.get("NEXORA_MINIO_TEST_PRIVILEGED_SECRET_KEY", ""),
    # Identité DE TEST (« nexora-test ») : elle écrit dans le bucket de test uniquement.
    "auditor_key": os.environ.get("NEXORA_MINIO_TEST_ACCESS_KEY", ""),
    "auditor_secret": os.environ.get("NEXORA_MINIO_TEST_SECRET_KEY", ""),
    "bucket": os.environ.get("NEXORA_MINIO_TEST_BUCKET", "nexora-test-checkpoints"),
    # Bucket de PRODUCTION (journal d'audit) : les tests ne doivent jamais y écrire ni y lire.
    "prod_bucket": "nexora-audit-checkpoints",
    "retention": int(os.environ.get("NEXORA_MINIO_TEST_RETENTION_DAYS", "1")),
}

pytestmark = [
    pytest.mark.minio,
    pytest.mark.skipif(
        not all(ENV[k] for k in ("endpoint", "auditor_key", "auditor_secret"))
        or os.environ.get("NEXORA_MINIO_TEST_ALLOW") != "yes",
        reason="MinIO réel non fourni (NEXORA_MINIO_TEST_* et NEXORA_MINIO_TEST_ALLOW=yes) : série ignorée",
    ),
]


def _host_is_test_service(endpoint: str) -> bool:
    host = urlparse(endpoint).hostname or ""
    return host in {"127.0.0.1", "localhost", "minio"}


@pytest.fixture(scope="module")
def clients():
    if not _host_is_test_service(ENV["endpoint"]):
        pytest.fail("Refus : l'endpoint ne ressemble pas à un service de test (127.0.0.1, localhost ou minio).")
    cfg = Config(retries={"max_attempts": 1})
    common = {"endpoint_url": ENV["endpoint"], "region_name": "us-east-1", "config": cfg}
    # Aucune racine MinIO : identité de test, et identité privilégiée de test si elle est fournie.
    root = (
        boto3.client("s3", aws_access_key_id=ENV["priv_key"], aws_secret_access_key=ENV["priv_secret"], **common)
        if ENV["priv_key"] and ENV["priv_secret"]
        else None
    )
    auditor = boto3.client(
        "s3", aws_access_key_id=ENV["auditor_key"], aws_secret_access_key=ENV["auditor_secret"], **common
    )
    return root, auditor


PRIVILEGED_REASON = (
    "identité privilégiée de test non fournie (NEXORA_MINIO_TEST_PRIVILEGED_*) : test non exécuté. "
    "Décision requise : voir docs/stockage-audit-minio.md"
)


@pytest.fixture
def prefix():
    return f"tests/{uuid.uuid4().hex}/"


def denied(fn, *codes):
    with pytest.raises(ClientError) as info:
        fn()
    assert info.value.response["Error"]["Code"] in codes, info.value.response["Error"]


def test_bucket_has_object_lock_and_versioning(clients):
    _, auditor = clients
    assert (
        auditor.get_object_lock_configuration(Bucket=ENV["bucket"])["ObjectLockConfiguration"]["ObjectLockEnabled"]
        == "Enabled"
    )
    assert auditor.get_bucket_versioning(Bucket=ENV["bucket"]).get("Status") == "Enabled"


def test_auditor_writes_a_checkpoint_once_through_the_application_store(clients, prefix):
    _, auditor = clients
    store = S3Store(ENV["bucket"], endpoint_url=ENV["endpoint"], retention_days=ENV["retention"], client=auditor)
    key = prefix + "000000000001.json"
    store.put_once(key, b'{"doc":{}}')
    assert store.get(key) == b'{"doc":{}}'
    with pytest.raises(AlreadyExists):
        store.put_once(key, b'{"doc":"autre"}')  # If-None-Match: * refusé par le serveur
    assert store.version_count(key) == 1


def test_a_raw_overwrite_creates_a_visible_second_version(clients, prefix):
    """Une réécriture directe est possible pour l'identité auditeur (PutObject) : elle n'est pas silencieuse.
    Le vérificateur compte les versions et signale tout point de contrôle réécrit."""
    _, auditor = clients
    store = S3Store(ENV["bucket"], endpoint_url=ENV["endpoint"], retention_days=ENV["retention"], client=auditor)
    key = prefix + "000000000002.json"
    store.put_once(key, b'{"doc":"original"}')
    auditor.put_object(Bucket=ENV["bucket"], Key=key, Body=b'{"doc":"reecrit"}')
    assert store.version_count(key) == 2


def test_auditor_cannot_delete_checkpoints(clients, prefix):
    _, auditor = clients
    store = S3Store(ENV["bucket"], endpoint_url=ENV["endpoint"], retention_days=ENV["retention"], client=auditor)
    key = prefix + "000000000003.json"
    store.put_once(key, b"{}")
    with pytest.raises(DeletionRefused):
        store.delete(key)
    denied(lambda: auditor.delete_object(Bucket=ENV["bucket"], Key=key), "AccessDenied")


def test_auditor_cannot_reconfigure_the_bucket(clients):
    _, auditor = clients
    denied(
        lambda: auditor.put_bucket_versioning(Bucket=ENV["bucket"], VersioningConfiguration={"Status": "Suspended"}),
        "AccessDenied",
    )
    denied(lambda: auditor.delete_bucket(Bucket=ENV["bucket"]), "AccessDenied")


def test_privileged_identity_cannot_delete_a_locked_version(clients, prefix):
    """Même une identité à droits étendus (hors racine) ne supprime pas une version verrouillée en COMPLIANCE."""
    root, auditor = clients
    if root is None:
        pytest.skip(PRIVILEGED_REASON)
    store = S3Store(ENV["bucket"], endpoint_url=ENV["endpoint"], retention_days=ENV["retention"], client=auditor)
    key = prefix + "000000000004.json"
    store.put_once(key, b"{}")
    version = root.list_object_versions(Bucket=ENV["bucket"], Prefix=key)["Versions"][0]["VersionId"]
    denied(
        lambda: root.delete_object(Bucket=ENV["bucket"], Key=key, VersionId=version), "InvalidRequest", "AccessDenied"
    )
    head = root.head_object(Bucket=ENV["bucket"], Key=key)
    assert head["ObjectLockMode"] == "COMPLIANCE"


def test_privileged_delete_marker_hides_nothing_silently(clients, prefix):
    """Une identité privilégiée peut poser un marqueur de suppression (sans version) : l'objet disparaît de la liste,
    mais la version verrouillée subsiste et le stockage signale la suppression (contrôle du vérificateur)."""
    root, auditor = clients
    if root is None:
        pytest.skip(PRIVILEGED_REASON)
    store = S3Store(ENV["bucket"], endpoint_url=ENV["endpoint"], retention_days=ENV["retention"], client=auditor)
    key = prefix + "000000000005.json"
    store.put_once(key, b"{}")
    root.delete_object(Bucket=ENV["bucket"], Key=key)  # sans VersionId : marqueur de suppression
    assert key not in store.list(prefix)
    assert key in store.deleted_keys(prefix)
    assert store.version_count(key) == 1  # la version verrouillée subsiste


def test_test_bucket_is_not_the_production_bucket():
    assert ENV["bucket"] != ENV["prod_bucket"]


def test_test_identity_cannot_list_or_read_the_production_bucket(clients):
    """L'identité de test n'a aucun droit sur le bucket de production (lecture refusée)."""
    _, auditor = clients
    denied(lambda: auditor.list_objects_v2(Bucket=ENV["prod_bucket"], MaxKeys=1), "AccessDenied")
    denied(lambda: auditor.list_object_versions(Bucket=ENV["prod_bucket"], MaxKeys=1), "AccessDenied")


def test_test_identity_cannot_write_the_production_bucket(clients, prefix):
    """Sonde sans écriture : un condensat volontairement faux. Si l'écriture était autorisée, MinIO
    refuserait pour mauvais condensat (BadDigest) et rien ne serait écrit. Un refus d'accès est attendu."""
    import base64
    import hashlib

    _, auditor = clients
    wrong_md5 = base64.b64encode(hashlib.md5(b"autre contenu").digest()).decode()

    def attempt():
        auditor.put_object(Bucket=ENV["prod_bucket"], Key=prefix + "sonde.json", Body=b"{}", ContentMD5=wrong_md5)

    denied(attempt, "AccessDenied")


def test_test_identity_cannot_change_bucket_policy_or_lock_configuration(clients):
    """L'identité de test ne peut pas se donner de droits : ni politique de bucket, ni configuration de verrouillage."""
    _, auditor = clients
    bucket = ENV["bucket"]
    policy = (
        '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":"*","Action":"s3:*",'
        f'"Resource":["arn:aws:s3:::{bucket}","arn:aws:s3:::{bucket}/*"]}}]}}'
    )
    denied(lambda: auditor.put_bucket_policy(Bucket=bucket, Policy=policy), "AccessDenied")
    lock = {"ObjectLockEnabled": "Enabled", "Rule": {"DefaultRetention": {"Mode": "GOVERNANCE", "Days": 1}}}
    denied(
        lambda: auditor.put_object_lock_configuration(Bucket=bucket, ObjectLockConfiguration=lock),
        "AccessDenied",
    )


def test_test_identity_cannot_read_bucket_policy_of_production(clients):
    _, auditor = clients
    denied(lambda: auditor.get_bucket_policy(Bucket=ENV["prod_bucket"]), "AccessDenied")


def test_privileged_control_deletes_an_unlocked_version(clients, prefix):
    """Contrôle positif : sans verrou, l'identité privilégiée supprime une version. Le refus des deux tests COMPLIANCE
    tient donc bien au verrouillage, et non à un manque de droits."""
    root, _ = clients
    if root is None:
        pytest.skip(PRIVILEGED_REASON)
    key = prefix + "000000000006.json"
    version = root.put_object(Bucket=ENV["bucket"], Key=key, Body=b"{}")["VersionId"]
    root.delete_object(Bucket=ENV["bucket"], Key=key, VersionId=version)
    listing = root.list_object_versions(Bucket=ENV["bucket"], Prefix=key)
    assert not any(v["VersionId"] == version for v in listing.get("Versions", []))
