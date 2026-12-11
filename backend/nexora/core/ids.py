"""Identifiants UUID version 7 : triables dans le temps, générables hors ligne."""

import os
import time
import uuid


def uuid7() -> uuid.UUID:
    """Génère un UUIDv7 (RFC 9562) : 48 bits d'horodatage en ms, puis aléatoire."""
    ts_ms = time.time_ns() // 1_000_000
    rand = int.from_bytes(os.urandom(10), "big")
    value = (ts_ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76  # version 7
    value |= ((rand >> 62) & 0xFFF) << 64  # rand_a, 12 bits
    value |= 0b10 << 62  # variante RFC
    value |= rand & ((1 << 62) - 1)  # rand_b, 62 bits
    return uuid.UUID(int=value)


PLATFORM_SCOPE = uuid.UUID(int=0)
"""Portée du journal réservée aux actions de la plateforme Nexora."""
