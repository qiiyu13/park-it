"""Issue (or replace) a booth's own API key and print it once.

Migrates a booth off the server-wide INTERNAL_API_KEY without re-enrolling.
The previous key of that booth stops working immediately.

Usage (on the server, from the repo root):
    .venv/bin/python -m scripts.issue_booth_key BOOTH_CODE
"""

import asyncio
import sys

from sqlalchemy import select

from api.app.middleware.api_key import new_booth_key
from api.app.models.pos import Pos
from api.database import AsyncSessionLocal


async def issue(booth_code: str) -> str | None:
    async with AsyncSessionLocal() as session:
        pos = (
            await session.execute(select(Pos).where(Pos.code == booth_code))
        ).scalar_one_or_none()
        if pos is None:
            return None
        key = new_booth_key(pos)
        await session.commit()
        return key


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m scripts.issue_booth_key BOOTH_CODE")
    key = asyncio.run(issue(sys.argv[1]))
    if key is None:
        sys.exit(f"No POS with code {sys.argv[1]!r} (see Device → POS)")
    print(key)
