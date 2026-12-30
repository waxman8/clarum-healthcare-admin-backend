from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuditLog
from app.models.claims import ClaimHold


def open_hold_claim_ids(reason: str, scheme_id: Optional[int] = None):
    """Subquery of claim ids whose open hold has the given reason."""
    q = select(ClaimHold.claim_id).where(ClaimHold.reason == reason, ClaimHold.released_at.is_(None))
    if scheme_id is not None:
        q = q.where(ClaimHold.scheme_id == scheme_id)
    return q


class ClaimHoldRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_for_claim(self, claim_id: int, scheme_id: int) -> List[ClaimHold]:
        q = (
            select(ClaimHold)
            .where(ClaimHold.claim_id == claim_id, ClaimHold.scheme_id == scheme_id)
            .order_by(ClaimHold.id.desc())
        )
        return list((await self.db.execute(q)).scalars().all())

    async def get_open(self, claim_id: int, scheme_id: int) -> Optional[ClaimHold]:
        q = (
            select(ClaimHold)
            .where(ClaimHold.claim_id == claim_id, ClaimHold.scheme_id == scheme_id, ClaimHold.released_at.is_(None))
            .order_by(ClaimHold.id.desc())
        )
        return (await self.db.execute(q)).scalars().first()

    async def add(self, obj: ClaimHold | AuditLog) -> None:
        self.db.add(obj)
        await self.db.flush()

    async def flush(self) -> None:
        await self.db.flush()
