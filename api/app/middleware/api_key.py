"""API key authentication for internal/machine endpoints.

Two kinds of key are accepted in ``X-API-Key``:

* a per-booth key (only its sha256 is stored on the ``pos`` row) — the route
  learns which booth is calling and refuses requests for other booths' gates;
* the global ``INTERNAL_API_KEY`` (legacy) — booth unknown, allowed while
  ``ALLOW_GLOBAL_BOOTH_KEY`` is true so booths enrolled before per-booth keys
  keep working.
"""

import hashlib
import logging
import secrets
from typing import Any

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.models.gate import Gate
from api.app.models.pos import Pos
from api.database import get_db
from shared.config import get_settings

logger = logging.getLogger(__name__)

# Booth identity handed to routes; None = legacy global key (booth unknown).
Booth = dict[str, Any] | None

_legacy_logged = False
# sha256 of per-booth keys seen valid by this process: lets the rate limiter
# give booths their authenticated bucket without a DB lookup per request.
# ponytail: never pruned, a rotated key only keeps its bucket choice, not access.
known_booth_key_hashes: set[str] = set()


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_booth_key(pos: Pos) -> str:
    """Give ``pos`` a fresh key; only its hash is stored. Caller commits."""
    key = secrets.token_urlsafe(32)
    pos.api_key_hash = hash_key(key)
    return key


def _forbidden(detail: str = "Invalid API key") -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


async def require_api_key(
    x_api_key: str = Header(default="", alias="X-API-Key"),
    db: AsyncSession = Depends(get_db),
) -> Booth:
    """Validate X-API-Key; return the calling booth, or None for the global key."""
    global _legacy_logged
    if not x_api_key:
        raise _forbidden()
    settings = get_settings()
    expected = settings.internal_api_key
    if expected and secrets.compare_digest(expected, x_api_key):
        if not settings.allow_global_booth_key:
            logger.warning("legacy_global_api_key_rejected")
            raise _forbidden()
        if not _legacy_logged:
            _legacy_logged = True
            logger.warning("legacy_global_api_key_used")
        return None

    digest = hash_key(x_api_key)
    pos = (
        await db.execute(
            select(Pos).where(Pos.api_key_hash == digest, Pos.is_active.is_(True))
        )
    ).scalar_one_or_none()
    if pos is None:
        raise _forbidden()
    known_booth_key_hashes.add(digest)
    return {"pos_id": pos.id, "pos_code": pos.code, "default_gate_id": pos.default_gate_id}


def ensure_booth_code(booth: Booth, booth_code: str) -> None:
    """403 when a per-booth key acts for another booth code."""
    if booth is not None and booth["pos_code"] != booth_code:
        raise _forbidden("API key belongs to another booth")


async def ensure_booth_gate(
    db: AsyncSession,
    booth: Booth,
    *,
    gate_id: int | None = None,
    gate_code: str | None = None,
) -> None:
    """403 unless the gate (by id and/or code) belongs to the calling booth.

    A gate belongs to a booth when it is assigned to it (``gate.pos_id``) or is
    the booth's default lane (set by self-registration). No-op for the legacy key.
    """
    if booth is None:
        return
    for column, value in ((Gate.id, gate_id), (Gate.code, gate_code)):
        if value is None:
            continue
        gate = (await db.execute(select(Gate).where(column == value))).scalar_one_or_none()
        if gate is None or (
            gate.pos_id != booth["pos_id"] and gate.id != booth["default_gate_id"]
        ):
            raise _forbidden("Gate does not belong to this booth")
