"""Stockage des points de contrôle, en écriture unique.

- FileStore : développement. Écriture exclusive et fichiers en lecture seule.
  Ne résiste pas à un administrateur du système : réservé au poste local.
- S3Store : recette et production (MinIO, Backblaze B2...). Chaque objet est
  verrouillé en mode COMPLIANCE : personne, administrateur compris, ne peut le
  supprimer ni l'écraser avant la fin de sa durée de conservation.
"""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

from django.conf import settings


class AlreadyExists(Exception):
    pass


class DeletionRefused(Exception):
    pass


class FileStore:
    def __init__(self, root: str):
        self.root = Path(root)

    def version_count(self, key: str) -> int:
        """Un fichier n'a qu'une version : l'écriture exclusive l'interdit (voir put_once)."""
        return 1 if (self.root / key).exists() else 0

    def put_once(self, key: str, data: bytes) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
        except FileExistsError as exc:
            raise AlreadyExists(key) from exc
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)

    def get(self, key: str) -> bytes:
        return (self.root / key).read_bytes()

    def list(self, prefix: str) -> list[str]:
        base = self.root / prefix
        if not base.exists():
            return []
        # Clés toujours au format POSIX (« / »), quel que soit le système : elles sont signées et comparées.
        return sorted(p.relative_to(self.root).as_posix() for p in base.rglob("*.json"))

    def deleted_keys(self, prefix: str) -> list[str]:
        """Un fichier supprimé n'est plus listé : sa disparition ne peut pas être détectée ici.
        Limite connue du poste de développement, qui n'est pas un stockage de recette."""
        return []

    def written_at(self, key: str) -> dt.datetime:
        return dt.datetime.fromtimestamp((self.root / key).stat().st_mtime, tz=dt.UTC)

    def delete(self, key: str) -> None:
        raise DeletionRefused("Les points de contrôle ne se suppriment pas.")


class S3Store:
    def __init__(self, bucket: str, *, endpoint_url=None, retention_days: int = 3650, client=None):
        import boto3

        self.bucket = bucket
        self.retention_days = retention_days
        self.client = client or boto3.client("s3", endpoint_url=endpoint_url)

    def put_once(self, key: str, data: bytes) -> None:
        """Écriture conditionnelle atomique (If-None-Match: *) : le serveur refuse toute écrasement,
        sans course entre une vérification et l'écriture."""
        from botocore.exceptions import ClientError

        until = dt.datetime.now(dt.UTC) + dt.timedelta(days=self.retention_days)
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=data,
                ContentType="application/json",
                ObjectLockMode="COMPLIANCE",
                ObjectLockRetainUntilDate=until,
                IfNoneMatch="*",
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("PreconditionFailed", "412", "ConditionalRequestConflict"):
                raise AlreadyExists(key) from exc
            raise

    def version_count(self, key: str) -> int:
        """Nombre de versions de la clé. Plus d'une version signifie qu'un objet a été réécrit."""
        resp = self.client.list_object_versions(Bucket=self.bucket, Prefix=key)
        return sum(1 for v in resp.get("Versions", []) if v.get("Key") == key)

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def list(self, prefix: str) -> list[str]:
        keys, token = [], None
        while True:
            kwargs = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            resp = self.client.list_objects_v2(**kwargs)
            keys += [o["Key"] for o in resp.get("Contents", [])]
            if not resp.get("IsTruncated"):
                return sorted(keys)
            token = resp["NextContinuationToken"]

    def deleted_keys(self, prefix: str) -> list[str]:
        """Clés dont la version la plus récente est un marqueur de suppression.
        Un marqueur de suppression fait disparaître l'objet de list() sans supprimer la version verrouillée :
        sans cette lecture, la suppression du dernier point de contrôle passerait inaperçue."""
        keys, key_marker, version_marker = set(), None, None
        while True:
            kwargs = {"Bucket": self.bucket, "Prefix": prefix}
            if key_marker:
                kwargs["KeyMarker"] = key_marker
                kwargs["VersionIdMarker"] = version_marker
            resp = self.client.list_object_versions(**kwargs)
            for m in resp.get("DeleteMarkers", []):
                if m.get("IsLatest"):
                    keys.add(m["Key"])
            if not resp.get("IsTruncated"):
                return sorted(keys)
            key_marker, version_marker = resp.get("NextKeyMarker"), resp.get("NextVersionIdMarker")

    def written_at(self, key: str) -> dt.datetime:
        return self.client.head_object(Bucket=self.bucket, Key=key)["LastModified"]

    def delete(self, key: str) -> None:
        from botocore.exceptions import ClientError

        versions = self.client.list_object_versions(Bucket=self.bucket, Prefix=key).get("Versions", [])
        try:
            for v in versions:
                self.client.delete_object(Bucket=self.bucket, Key=key, VersionId=v["VersionId"])
        except ClientError as exc:
            raise DeletionRefused(str(exc)) from exc


def default_store():
    cfg = settings.NEXORA_AUDIT
    if cfg["STORE"] == "s3":
        return S3Store(cfg["S3_BUCKET"], endpoint_url=cfg["S3_ENDPOINT"], retention_days=cfg["S3_RETENTION_DAYS"])
    return FileStore(cfg["FILE_DIR"])
