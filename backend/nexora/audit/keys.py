"""Clés de signature des points de contrôle (Ed25519) et registre des clés publiques.

La vérification n'utilise que les clés publiques : perdre une clé privée
n'empêche jamais de vérifier les anciens points de contrôle.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


class KeyError_(Exception):
    pass


def generate_private_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


def private_seed(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())


def key_from_seed(seed: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(seed)


def public_b64(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


# Dossiers où une clé privée ne doit JAMAIS être écrite : ils contiennent les sauvegardes
# qu'elle doit protéger (dépôts pgBackRest) ou les données de la base.
FORBIDDEN_KEY_DIRS = (
    "/var/lib/pgbackrest",
    "/var/lib/pgbackrest-offline",
    "/var/lib/postgresql",
    "/var/spool/pgbackrest",
)


def check_key_location(path: str, forbidden=FORBIDDEN_KEY_DIRS) -> None:
    """Refuse un emplacement de clé situé dans un dépôt de sauvegarde ou dans les données de la base."""
    resolved = Path(path).as_posix()
    for base in forbidden:
        if resolved == base or resolved.startswith(base.rstrip("/") + "/"):
            raise KeyError_(
                f"Emplacement refusé pour une clé de signature : {path} est dans {base}. "
                "La clé doit être séparée des sauvegardes qu'elle protège."
            )


def save_private_key(key: Ed25519PrivateKey, path: str) -> None:
    check_key_location(path)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(pem)


def load_private_key(path: str) -> Ed25519PrivateKey:
    try:
        data = Path(path).read_bytes()
    except FileNotFoundError as exc:
        raise KeyError_(f"Clé de signature introuvable : {path}") from exc
    key = serialization.load_pem_private_key(data, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise KeyError_("La clé de signature doit être une clé Ed25519.")
    return key


def sign(key: Ed25519PrivateKey, message: bytes) -> str:
    return base64.b64encode(key.sign(message)).decode("ascii")


def verify(public_key_b64: str, message: bytes, signature_b64: str) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64)).verify(
            base64.b64decode(signature_b64), message
        )
        return True
    except (InvalidSignature, ValueError):
        return False


# --------------------------------------------------------------- registre
class KeyRegistry:
    """Registre JSON : {"keys": [{kid, public_key, valid_from, revoked_at}]}."""

    def __init__(self, path: str):
        self.path = Path(path)
        self.data = {"keys": []}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, kid: str, public_key: str, valid_from: dt.datetime) -> None:
        if self.get(kid):
            raise KeyError_(f"Identifiant de clé déjà utilisé : {kid}")
        self.data["keys"].append(
            {"kid": kid, "public_key": public_key, "valid_from": valid_from.isoformat(), "revoked_at": None}
        )

    def revoke(self, kid: str, when: dt.datetime) -> None:
        entry = self.get(kid)
        if entry is None:
            raise KeyError_(f"Clé inconnue : {kid}")
        entry["revoked_at"] = when.isoformat()

    def get(self, kid: str) -> dict | None:
        return next((k for k in self.data["keys"] if k["kid"] == kid), None)

    def current_kid(self) -> str | None:
        active = [k for k in self.data["keys"] if not k["revoked_at"]]
        return active[-1]["kid"] if active else None


# -------------------------------------------- partage de secret (Shamir, GF(256))
def _gf_mul(a: int, b: int) -> int:
    r = 0
    while b:
        if b & 1:
            r ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11B
        b >>= 1
    return r


def _gf_inv(a: int) -> int:
    if a == 0:
        raise ZeroDivisionError
    r = 1
    for _ in range(254):  # a^254 = a^-1 dans GF(256)
        r = _gf_mul(r, a)
    return r


def shamir_split(secret: bytes, n: int = 3, k: int = 2) -> list[str]:
    """Découpe un secret en n parts, dont k suffisent à le reconstituer."""
    if not 2 <= k <= n <= 255:
        raise ValueError("Paramètres de partage invalides.")
    shares = {x: bytearray() for x in range(1, n + 1)}
    for byte in secret:
        coeffs = [byte] + [secrets.randbelow(256) for _ in range(k - 1)]
        for x in shares:
            y, xp = 0, 1
            for c in coeffs:
                y ^= _gf_mul(c, xp)
                xp = _gf_mul(xp, x)
            shares[x].append(y)
    return [f"{x}-{bytes(v).hex()}" for x, v in shares.items()]


def shamir_combine(parts: list[str]) -> bytes:
    points = []
    for part in parts:
        x_str, hex_str = part.strip().split("-", 1)
        points.append((int(x_str), bytes.fromhex(hex_str)))
    if len({x for x, _ in points}) != len(points):
        raise ValueError("Parts en double : chaque part doit être utilisée une seule fois.")
    if len({len(y) for _, y in points}) != 1:
        raise ValueError("Parts incompatibles : longueurs différentes.")
    length = len(points[0][1])
    out = bytearray()
    for i in range(length):
        secret = 0
        for j, (xj, yj) in enumerate(points):
            num, den = 1, 1
            for m, (xm, _) in enumerate(points):
                if m != j:
                    num = _gf_mul(num, xm)
                    den = _gf_mul(den, xj ^ xm)
            secret ^= _gf_mul(yj[i], _gf_mul(num, _gf_inv(den)))
        out.append(secret)
    return bytes(out)
