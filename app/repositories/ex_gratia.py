from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import Scheme
from app.models.billing import BenefitBalance
from app.models.claims import Claim, ExGratiaOverride


class ExGratiaRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, override_id: int, scheme_id: Optional[int]) -> Optional[ExGratiaOverride]:
        q = select(ExGratiaOverride).where(ExGratiaOverride.id == override_id)
        if scheme_id is not None:
            q = q.where(ExGratiaOverride.scheme_id == scheme_id)
        return (await self.db.execute(q.with_for_update())).scalar_one_or_none()

    async def list_for_claim(self, claim_id: int, scheme_id: int) -> List[ExGratiaOverride]:
        q = (
            select(ExGratiaOverride)
            .where(ExGratiaOverride.claim_id == claim_id, ExGratiaOverride.scheme_id == scheme_id)
            .order_by(ExGratiaOverride.id.desc())
        )
        return list((await self.db.execute(q)).scalars().all())

    async def list_for_year(self, year: int, scheme_id: Optional[int]) -> List[Tuple[ExGratiaOverride, Optional[str]]]:
        start = datetime(year, 1, 1, tzinfo=timezone.utc)
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
        q = (
            select(ExGratiaOverride, Claim.claim_number)
            .outerjoin(Claim, (Claim.id == ExGratiaOverride.claim_id) & (Claim.scheme_id == ExGratiaOverride.scheme_id))
            .where(ExGratiaOverride.proposed_at >= start, ExGratiaOverride.proposed_at < end)
            .order_by(ExGratiaOverride.proposed_at, ExGratiaOverride.id)
        )
        if scheme_id is not None:
            q = q.where(ExGratiaOverride.scheme_id == scheme_id)
        return [(o, n) for o, n in (await self.db.execute(q)).all()]

    async def get_cap(self, scheme_id: int) -> Optional[int]:
        return (await self.db.execute(select(Scheme.ex_gratia_cap_cents).where(Scheme.id == scheme_id))).scalar_one_or_none()

    async def get_balance(self, member_id: int, scheme_id: int, category: str, year: int) -> Optional[BenefitBalance]:
        q = select(BenefitBalance).where(
            BenefitBalance.member_id == member_id, BenefitBalance.scheme_id == scheme_id,
            BenefitBalance.benefit_category == category, BenefitBalance.benefit_year == year,
        )
        return (await self.db.execute(q)).scalar_one_or_none()

    async def add(self, obj: object) -> None:
        self.db.add(obj)
        await self.db.flush()

    async def flush(self) -> None:
        await self.db.flush()
